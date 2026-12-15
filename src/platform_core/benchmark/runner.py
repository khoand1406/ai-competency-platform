"""Run a sealed synthetic benchmark plan through the existing M3 pipeline."""

import asyncio
import re
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Literal
from uuid import uuid4

from platform_core.adapters.run_workspace import RunWorkspace
from platform_core.adapters.task_workspace import _read, _safe_path, _write
from platform_core.benchmark.models import BenchmarkSlot, ExperimentManifest
from platform_core.benchmark.scripts import BenchmarkFake, ScriptBook
from platform_core.datasets.loader import resolve_task, validate_manifest
from platform_core.datasets.models import DatasetManifest
from platform_core.evaluation.errors import EvaluationError
from platform_core.evaluation.evaluation_config import EvaluationConfig
from platform_core.evaluation.evaluation_context import EvaluationContext
from platform_core.evaluation.orchestration import EvaluationOrchestrator
from platform_core.evaluation.run_records import BenchmarkIdentity
from platform_core.evaluation.run_session import utc_now
from platform_core.framework.registry import FrameworkSnapshot
from platform_core.llm.fake import FakeClient
from platform_core.llm.port import LLMClient
from platform_core.task.errors import TaskError
from platform_core.task.prepare import digest


def plan_digest(manifest: ExperimentManifest) -> str:
    return digest(manifest.model_dump(mode="json", exclude={"seal"}))


def experiment_path(store: RunWorkspace, experiment_id: str, *, create: bool = False) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", experiment_id):
        raise EvaluationError("INPUT_INVALID", "Invalid experiment ID.")
    folder = _safe_path(store.root / "experiments")
    if create:
        folder.mkdir(mode=0o700, exist_ok=True)
    return _safe_path(folder / f"{experiment_id}.json")


def _persist(store: RunWorkspace, manifest: ExperimentManifest, *, create: bool = False) -> None:
    try:
        with store.lock:
            path = experiment_path(store, manifest.experiment_id, create=create)
            if create:
                if path.exists():
                    raise EvaluationError("PERSIST_FAILED", "Experiment already exists.")
            elif _read(path, ExperimentManifest).status != "RUNNING":
                raise EvaluationError("PERSIST_FAILED", "A sealed experiment cannot be changed.")
            _write(path, manifest)
    except (TaskError, OSError):
        raise EvaluationError("PERSIST_FAILED", "Cannot persist experiment ledger.") from None


def _seal(
    store: RunWorkspace,
    manifest: ExperimentManifest,
    status: Literal["FINISHED", "CANCELLED"],
) -> ExperimentManifest:
    final = manifest.model_copy(update={"status": status, "ended_at": utc_now()})
    final = final.model_copy(update={"seal": plan_digest(final)})
    _persist(store, final)
    return final


def _case_factory(
    scripts: ScriptBook,
    contexts: dict[str, EvaluationContext],
    framework: FrameworkSnapshot,
) -> Callable[[EvaluationContext, int], LLMClient]:
    tasks = {context.task.content.task.task_id: context for context in contexts.values()}
    cases = {case.task_id: case for case in scripts.cases}
    if len(cases) != len(scripts.cases) or tasks.keys() < cases.keys():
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
    _persist(store, manifest, create=True)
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
                    dataset_hash=dataset.dataset_hash,
                    replicate=slot.replicate,
                    script_hash=manifest.script_hash,
                ),
            )
            slots[index] = slot.model_copy(
                update={"status": result.status, "error_code": result.error_code}
            )
        except asyncio.CancelledError:
            slots[index] = slot.model_copy(
                update={"status": "CANCELLED", "error_code": "CANCELLED"}
            )
            with suppress(EvaluationError):
                _seal(store, manifest.model_copy(update={"slots": tuple(slots)}), "CANCELLED")
            raise
        except (TaskError, EvaluationError) as error:
            slots[index] = slot.model_copy(update={"status": "FAILED", "error_code": error.code})
        manifest = manifest.model_copy(update={"slots": tuple(slots)})
        _persist(store, manifest)
    return _seal(store, manifest, "FINISHED")
