"""Predeclare execution inputs and the comparator's baseline and metric version."""

from platform_core.adapters.run_workspace import RunWorkspace
from platform_core.modules.benchmark.metrics import METRICS_VERSION
from platform_core.modules.benchmark.models import (
    DEFAULT_MAX_EXPERIMENT_TOKENS,
    BenchmarkProtocol,
    ProtocolInputs,
)
from platform_core.modules.benchmark.scripts import ScriptBook, ScriptCase
from platform_core.modules.datasets.freeze import validate_assertions
from platform_core.modules.datasets.loader import resolve_task, validate_manifest
from platform_core.modules.datasets.models import AssertionSet, DatasetManifest
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evaluation.evaluation_config import EvaluationConfig
from platform_core.modules.evaluation.evaluation_context import EvaluationContext
from platform_core.modules.evaluation.orchestration import EvaluationOrchestrator
from platform_core.modules.framework.registry import FrameworkSnapshot
from platform_core.modules.llm.fake import MODEL_REVISION, FakeClient
from platform_core.modules.task.prepare import digest


def baseline_digest(baseline: AssertionSet) -> str:
    # Omitted assertions and explicit null values have different meanings.
    return digest(baseline.model_dump(mode="json", exclude_unset=True))


def validate_protocol(protocol: BenchmarkProtocol) -> None:
    excluded = {"protocol_hash"}
    if protocol.schema_version == "1.0.0":
        excluded.add("max_experiment_tokens")
    if protocol.protocol_hash != digest(protocol.model_dump(mode="json", exclude=excluded)):
        raise EvaluationError("PROTOCOL_MISMATCH", "Benchmark protocol checksum does not match.")


def validate_metrics_version(protocol: BenchmarkProtocol) -> None:
    if protocol.metrics_version != METRICS_VERSION:
        raise EvaluationError("VERSION_MISMATCH", "Unsupported benchmark metrics version.")


def prepare_benchmark(
    dataset: DatasetManifest,
    framework: FrameworkSnapshot,
    config: EvaluationConfig,
    store: RunWorkspace,
    repeats: int,
    scripts: ScriptBook | None,
) -> tuple[ProtocolInputs, dict[str, EvaluationContext], dict[str, ScriptCase]]:
    validate_manifest(dataset, framework)
    if not 1 <= repeats <= 50 or len(dataset.tasks) * repeats > 5000:
        raise EvaluationError("INPUT_INVALID", "Benchmark plan exceeds the local run limit.")
    if any(not ref.synthetic for ref in dataset.tasks):
        raise EvaluationError("INPUT_INVALID", "M4 benchmark execution is synthetic only.")

    refs = sorted(dataset.tasks, key=lambda ref: ref.task_key)
    contexts = {ref.task_revision_id: resolve_task(ref, store.tasks, framework) for ref in refs}
    evaluator = EvaluationOrchestrator(config, FakeClient(), store)
    fingerprints = {evaluator.config_fingerprint(context) for context in contexts.values()}
    if len(fingerprints) != 1:
        raise EvaluationError("VERSION_MISMATCH", "Benchmark must use one effective configuration.")

    script_cases = scripts.cases if scripts is not None else ()
    cases = {case.task_id: case for case in script_cases}
    if len(cases) != len(script_cases) or not cases.keys() <= {ref.task_id for ref in refs}:
        raise EvaluationError("INPUT_INVALID", "Scripts reference unknown or duplicate tasks.")
    for case in cases.values():
        criteria = [item.criterion_id for item in case.claims]
        criteria.extend(item.criterion_id for item in case.not_applicable)
        ids = set(criteria)
        if len(ids) != len(criteria) or not ids <= framework.criteria_by_id.keys():
            raise EvaluationError(
                "INPUT_INVALID", "Scripts reference unknown or duplicate criteria."
            )

    inputs = ProtocolInputs(
        dataset_hash=dataset.dataset_hash,
        config_fingerprint=fingerprints.pop(),
        model_revision=MODEL_REVISION,
        script_hash=digest(scripts.model_dump(mode="json")) if scripts is not None else None,
        repeats=repeats,
    )
    return inputs, contexts, cases


def lock_protocol(
    dataset: DatasetManifest,
    baseline: AssertionSet,
    framework: FrameworkSnapshot,
    config: EvaluationConfig,
    store: RunWorkspace,
    *,
    repeats: int = 3,
    scripts: ScriptBook | None = None,
    max_experiment_tokens: int = DEFAULT_MAX_EXPERIMENT_TOKENS,
) -> BenchmarkProtocol:
    if type(max_experiment_tokens) is not int or max_experiment_tokens < 1:
        raise EvaluationError(
            "CONFIG_INVALID", "The experiment token cap must be a positive integer."
        )
    inputs, _, _ = prepare_benchmark(dataset, framework, config, store, repeats, scripts)
    validate_assertions(baseline, dataset, framework)
    payload = {
        "schema_version": "1.2.0",
        "execution": inputs.model_dump(mode="json"),
        "baseline_hash": baseline_digest(baseline),
        "metrics_version": METRICS_VERSION,
        "max_experiment_tokens": max_experiment_tokens,
    }
    return BenchmarkProtocol.model_validate({**payload, "protocol_hash": digest(payload)})
