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
from platform_core.modules.benchmark.models import BenchmarkSlot, ExperimentManifest
from platform_core.modules.benchmark.scripts import BenchmarkFake, ScriptBook
from platform_core.modules.datasets.loader import resolve_task, validate_manifest
from platform_core.modules.datasets.models import DatasetManifest
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evaluation.evaluation_config import EvaluationConfig
from platform_core.modules.evaluation.evaluation_context import EvaluationContext
from platform_core.modules.evaluation.orchestration import EvaluationOrchestrator
from platform_core.modules.evaluation.run_records import BenchmarkIdentity
from platform_core.modules.evaluation.run_session import utc_now
from platform_core.modules.framework.registry import FrameworkSnapshot
from platform_core.modules.llm.fake import FakeClient
from platform_core.modules.llm.port import LLMClient
from platform_core.modules.task.errors import TaskError
from platform_core.modules.task.prepare import digest


def _case_factory(
    scripts: ScriptBook,
    contexts: dict[str, EvaluationContext],
    framework: FrameworkSnapshot,
) -> Callable[[EvaluationContext, int], LLMClient]:
    tasks = {context.task.content.task.task_id: context for context in contexts.values()}
    cases = {case.task_id: case for case in scripts.cases}
    if len(cases) != len(scripts.cases) or not cases.keys() <= tasks.keys():
        raise EvaluationError("INPUT_INVALID", "Scripts reference unknown or duplicate tasks.")
    for case in cases.values():
        ids = {claim.criterion_id for claim in case.claims}
        if len(ids) != len(case.claims) or not framework.criteria_by_id.keys() >= ids:
            raise EvaluationError(
                "INPUT_INVALID", "Scripts reference unknown or duplicate criteria."
            )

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
    repeats: int = 3,
    scripts: ScriptBook | None = None,
    client_factory: Callable[[EvaluationContext, int], LLMClient] | None = None,
) -> ExperimentManifest:
    validate_manifest(dataset, framework)
    if not 1 <= repeats <= 50 or len(dataset.tasks) * repeats > 5000:
        raise EvaluationError("INPUT_INVALID", "Benchmark plan exceeds the local run limit.")
    if any(not ref.synthetic for ref in dataset.tasks):
        raise EvaluationError("INPUT_INVALID", "M4 benchmark execution is synthetic only.")
    if scripts is not None and client_factory is not None:
        raise EvaluationError("INPUT_INVALID", "Choose one fake response source.")
    refs = sorted(dataset.tasks, key=lambda ref: ref.task_key)
    contexts = {ref.task_revision_id: resolve_task(ref, store.tasks, framework) for ref in refs}
    evaluator = EvaluationOrchestrator(config, FakeClient(), store)
    fingerprints = {evaluator.config_fingerprint(context) for context in contexts.values()}
    if len(fingerprints) != 1:
        raise EvaluationError("VERSION_MISMATCH", "Benchmark must use one effective configuration.")
    factory = client_factory or _case_factory(scripts or ScriptBook(), contexts, framework)
    manifest = ExperimentManifest(
        experiment_id=uuid4().hex,
        dataset=dataset,
        config_fingerprint=fingerprints.pop(),
        script_hash=digest(scripts.model_dump(mode="json")) if scripts is not None else None,
        repeats=repeats,
        started_at=utc_now(),
        slots=tuple(
            BenchmarkSlot(task_revision_id=ref.task_revision_id, replicate=i, run_id=uuid4().hex)
            for ref in refs
            for i in range(1, repeats + 1)
        ),
    )
    with experiment_writer(store, manifest.experiment_id, create=True):
        persist_experiment(store, manifest, create=True)
        return await _execute_slots(store, manifest, contexts, config, factory)


async def _execute_slots(
    store: RunWorkspace,
    manifest: ExperimentManifest,
    contexts: dict[str, EvaluationContext],
    config: EvaluationConfig,
    factory: Callable[[EvaluationContext, int], LLMClient],
) -> ExperimentManifest:
    slots = list(manifest.slots)
    for index, slot in enumerate(slots):
        context = contexts[slot.task_revision_id]
        try:
            client = factory(context, slot.replicate)
            result = await EvaluationOrchestrator(config, client, store).evaluate(
                context,
                run_id=slot.run_id,
                benchmark=BenchmarkIdentity(
                    experiment_id=manifest.experiment_id,
                    dataset_hash=manifest.dataset.dataset_hash,
                    replicate=slot.replicate,
                    script_hash=manifest.script_hash,
                ),
            )
            slots[index] = slot.model_copy(
                update={"status": result.status, "error_code": result.error_code}
            )
        except asyncio.CancelledError:
            # Leave a recoverable checkpoint if M3 could not record the cancellation.
            with suppress(EvaluationError):
                cancelled = store.read_manifest(slot.run_id)
                if cancelled.status == "CANCELLED":
                    slots[index] = slot.model_copy(
                        update={"status": cancelled.status, "error_code": cancelled.error_code}
                    )
                    seal_experiment(
                        store, manifest.model_copy(update={"slots": tuple(slots)}), "CANCELLED"
                    )
            raise
        except (TaskError, EvaluationError) as error:
            if error.code in {"PERSIST_FAILED", "RUN_ACTIVE"}:
                raise
            slots[index] = slot.model_copy(update={"status": "FAILED", "error_code": error.code})
        manifest = manifest.model_copy(update={"slots": tuple(slots)})
        persist_experiment(store, manifest)
    return seal_experiment(store, manifest, "FINISHED")
