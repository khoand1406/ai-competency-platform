"""Run a sealed synthetic benchmark plan through the existing M3 pipeline."""

import asyncio
from collections.abc import Callable
from contextlib import suppress
from uuid import uuid4

from platform_core.adapters.run_workspace import RunWorkspace
from platform_core.modules.benchmark.ledger import experiment_path as experiment_path
from platform_core.modules.benchmark.ledger import (
    experiment_writer,
    persist_experiment,
    seal_experiment,
)
from platform_core.modules.benchmark.ledger import plan_digest as plan_digest
from platform_core.modules.benchmark.models import (
    BenchmarkProtocol,
    BenchmarkSlot,
    ExperimentManifest,
    experiment_stop_reason,
)
from platform_core.modules.benchmark.protocol_lock import (
    prepare_benchmark,
    validate_metrics_version,
    validate_protocol,
)
from platform_core.modules.benchmark.scripts import BenchmarkFake, ScriptBook, ScriptCase
from platform_core.modules.datasets.loader import resolve_task
from platform_core.modules.datasets.models import DatasetManifest
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evaluation.evaluation_config import EvaluationConfig
from platform_core.modules.evaluation.evaluation_context import EvaluationContext
from platform_core.modules.evaluation.orchestration import EvaluationOrchestrator
from platform_core.modules.evaluation.run_records import BenchmarkIdentity
from platform_core.modules.evaluation.run_session import ExperimentBudget, utc_now
from platform_core.modules.framework.registry import FrameworkSnapshot
from platform_core.modules.llm.fake import FakeClient
from platform_core.modules.llm.port import LLMClient
from platform_core.modules.task.errors import TaskError


def _case_factory(
    cases: dict[str, ScriptCase],
) -> Callable[[EvaluationContext, int], LLMClient]:
    def create(context: EvaluationContext, _replicate: int) -> LLMClient:
        case = cases.get(context.task.content.task.task_id)
        return BenchmarkFake(case) if case is not None else FakeClient()

    return create


async def run_benchmark(
    dataset: DatasetManifest,
    framework: FrameworkSnapshot,
    config: EvaluationConfig,
    store: RunWorkspace,
    *,
    protocol: BenchmarkProtocol,
    repeats: int = 3,
    scripts: ScriptBook | None = None,
) -> ExperimentManifest:
    validate_protocol(protocol)
    validate_metrics_version(protocol)
    if protocol.schema_version != "1.2.0" or protocol.max_experiment_tokens is None:
        raise EvaluationError(
            "CONFIG_INVALID", "Lock a new protocol for the current execution policy."
        )
    inputs, contexts, cases = prepare_benchmark(dataset, framework, config, store, repeats, scripts)
    if inputs != protocol.execution:
        changed = [
            field
            for field, value in inputs.model_dump().items()
            if value != getattr(protocol.execution, field)
        ]
        raise EvaluationError(
            "PROTOCOL_MISMATCH",
            f"Execution differs from the locked protocol for {', '.join(changed)}.",
        )
    manifest = ExperimentManifest(
        schema_version="1.3.0",
        experiment_id=uuid4().hex,
        dataset=dataset,
        config_fingerprint=inputs.config_fingerprint,
        script_hash=inputs.script_hash,
        repeats=repeats,
        started_at=utc_now(),
        slots=tuple(
            BenchmarkSlot(task_revision_id=revision, replicate=i, run_id=uuid4().hex)
            for revision in contexts
            for i in range(1, repeats + 1)
        ),
        protocol=protocol,
        reserved_tokens=0,
        usage_overage_tokens=0,
    )
    with experiment_writer(store, manifest.experiment_id, create=True):
        persist_experiment(store, manifest, create=True)
        return await _execute_slots(
            store,
            manifest,
            contexts,
            config,
            _case_factory(cases),
            ExperimentBudget(protocol.max_experiment_tokens),
        )


def _checkpoint_cancelled_slot(
    store: RunWorkspace,
    manifest: ExperimentManifest,
    slot: BenchmarkSlot,
    slots: list[BenchmarkSlot],
    index: int,
    budget: ExperimentBudget,
) -> None:
    with suppress(EvaluationError):
        cancelled = store.read_manifest(slot.run_id)
        if cancelled.status != "CANCELLED":
            return
        slots[index] = slot.model_copy(
            update={"status": cancelled.status, "error_code": cancelled.error_code}
        )
        checkpoint = manifest.model_copy(
            update={
                "slots": tuple(slots),
                "reserved_tokens": budget.reserved_tokens,
                "usage_overage_tokens": budget.usage_overage_tokens,
            }
        )
        if budget.reserved_tokens + budget.usage_overage_tokens > budget.max_tokens:
            stopped = checkpoint.model_copy(
                update={"stop_reason": "EXPERIMENT_BUDGET_EXCEEDED"}
            )
            seal_experiment(store, stopped, "STOPPED")
        else:
            seal_experiment(store, checkpoint, "CANCELLED")


async def _execute_slots(
    store: RunWorkspace,
    manifest: ExperimentManifest,
    contexts: dict[str, EvaluationContext],
    config: EvaluationConfig,
    factory: Callable[[EvaluationContext, int], LLMClient],
    budget: ExperimentBudget,
) -> ExperimentManifest:
    slots = list(manifest.slots)
    refs = {ref.task_revision_id: ref for ref in manifest.dataset.tasks}
    for index, slot in enumerate(slots):
        try:
            ref = refs[slot.task_revision_id]
            context = resolve_task(ref, store.tasks, contexts[slot.task_revision_id].framework)
            client = factory(context, slot.replicate)
            result = await EvaluationOrchestrator(config, client, store).evaluate(
                context,
                run_id=slot.run_id,
                benchmark=BenchmarkIdentity(
                    experiment_id=manifest.experiment_id,
                    dataset_hash=manifest.dataset.dataset_hash,
                    replicate=slot.replicate,
                    script_hash=manifest.script_hash,
                    protocol_hash=manifest.protocol_hash,
                    expected_model_revision=manifest.expected_model_revision,
                ),
                experiment_budget=budget,
            )
            slots[index] = slot.model_copy(
                update={"status": result.status, "error_code": result.error_code}
            )
        except asyncio.CancelledError:
            # Leave a recoverable checkpoint if M3 could not record the cancellation.
            _checkpoint_cancelled_slot(store, manifest, slot, slots, index, budget)
            raise
        except (TaskError, EvaluationError) as error:
            if error.code in {"PERSIST_FAILED", "RUN_ACTIVE"}:
                raise
            slots[index] = slot.model_copy(update={"status": "FAILED", "error_code": error.code})
        manifest = manifest.model_copy(
            update={
                "slots": tuple(slots),
                "reserved_tokens": budget.reserved_tokens,
                "usage_overage_tokens": budget.usage_overage_tokens,
            }
        )
        if (reason := experiment_stop_reason(slots[index].error_code)) is not None:
            return seal_experiment(
                store, manifest.model_copy(update={"stop_reason": reason}), "STOPPED"
            )
        persist_experiment(store, manifest)
    return seal_experiment(store, manifest, "FINISHED")
