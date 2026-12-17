import asyncio
import json
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest
from typer.testing import CliRunner

from platform_core.adapters import run_workspace
from platform_core.adapters.run_workspace import RunWorkspace
from platform_core.adapters.task_workspace import _read
from platform_core.cli import _config, app
from platform_core.modules.benchmark import ledger
from platform_core.modules.benchmark import runner as benchmark_runner
from platform_core.modules.benchmark.comparator import compare_experiment
from platform_core.modules.benchmark.ledger import (
    experiment_path,
    read_experiment,
    recover_experiment,
)
from platform_core.modules.benchmark.metrics import (
    applicability_metrics,
    ordinal_metrics,
    percentiles,
)
from platform_core.modules.benchmark.models import (
    BenchmarkProtocol,
    BenchmarkSlot,
    ExperimentManifest,
)
from platform_core.modules.benchmark.protocol_lock import lock_protocol
from platform_core.modules.benchmark.runner import run_benchmark
from platform_core.modules.benchmark.scripts import BenchmarkFake, ScriptBook
from platform_core.modules.datasets.freeze import freeze_regression
from platform_core.modules.datasets.loader import dataset_digest, read_contract, validate_manifest
from platform_core.modules.datasets.models import AssertionSet, CriterionAssertion, DatasetManifest
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evaluation.evaluation_config import EvaluationConfig
from platform_core.modules.evaluation.evaluation_context import EvaluationContext
from platform_core.modules.evaluation.run_records import RunManifest
from platform_core.modules.framework.registry import FrameworkSnapshot, load_framework
from platform_core.modules.ingest.task_input import load_input
from platform_core.modules.llm.fake import FakeClient
from platform_core.modules.llm.port import LLMClient, ProviderFailure, StageRequest, StageResponse
from platform_core.modules.task.models import CanonicalTaskInput, TaskModel
from platform_core.modules.task.prepare import canonical_bytes, digest, prepare_task

ROOT = Path(__file__).resolve().parents[1]
FRAMEWORK = ROOT / "docs/description/v1"
FIXTURE = FRAMEWORK / "synthetic_regression_cases.jsonl"
SCRIPTS = ROOT / "tests/fixtures/m4_scripted_responses.json"


@pytest.fixture(scope="module")
def framework() -> FrameworkSnapshot:
    return load_framework(FRAMEWORK)


@pytest.fixture()
def subset(tmp_path: Path) -> Path:
    source = tmp_path / "two-fixtures.jsonl"
    source.write_bytes(b"\n".join(FIXTURE.read_bytes().splitlines()[:2]) + b"\n")
    return source


def _freeze(
    path: Path,
    root: Path,
    framework: FrameworkSnapshot,
) -> tuple[RunWorkspace, DatasetManifest, AssertionSet]:
    store = RunWorkspace(root)
    dataset, baseline = freeze_regression(path, "test-data", "1.0.0", store.tasks, framework)
    return store, dataset, baseline


def test_dataset_digest_stable_and_labels_separate(
    subset: Path,
    tmp_path: Path,
    framework: FrameworkSnapshot,
) -> None:
    store, dataset, baseline = _freeze(subset, tmp_path / "workspace", framework)
    reverse = subset.with_name("reverse.jsonl")
    reverse.write_bytes(b"\n".join(reversed(subset.read_bytes().splitlines())) + b"\n")
    again, _ = freeze_regression(reverse, "test-data", "1.0.0", store.tasks, framework)
    assert again.dataset_hash == dataset.dataset_hash
    assert baseline.tasks and "expected_assertions" not in dataset.model_dump_json()
    assert "SELECT" not in dataset.model_dump_json()
    ref, *others = dataset.tasks
    edited = dataset.model_copy(
        update={
            "tasks": (ref.model_copy(update={"task_revision_id": "a" * 64}), *others),
        }
    )
    assert dataset_digest(edited) != dataset.dataset_hash
    with pytest.raises(EvaluationError, match="checksum"):
        validate_manifest(edited, framework)


@pytest.mark.parametrize("identity", ["project", "conversation"])
def test_cannot_cross_splits(
    subset: Path,
    tmp_path: Path,
    framework: FrameworkSnapshot,
    identity: str,
) -> None:
    _, dataset, _ = _freeze(subset, tmp_path / "workspace", framework)
    left, right = dataset.tasks
    a = left.model_copy(update={"split": "CALIBRATION", "synthetic": False})
    b = right.model_copy(
        update={
            "split": "HELD_OUT",
            "synthetic": False,
            "project_group": a.project_group if identity == "project" else "another-project",
            "conversation_key": a.conversation_key
            if identity == "conversation"
            else right.conversation_key,
        }
    )
    mixed = dataset.model_copy(update={"tasks": (a, b)})
    mixed = mixed.model_copy(update={"dataset_hash": dataset_digest(mixed)})
    with pytest.raises(EvaluationError, match="crosses"):
        validate_manifest(mixed, framework)


def test_assertion_omission_and_explicit_null_are_distinct() -> None:
    absent = CriterionAssertion(criterion_id="PU01", status="NOT_APPLICABLE")
    null = CriterionAssertion(criterion_id="PU01", rating=None)
    assert "rating" not in absent.model_dump(exclude_unset=True)
    assert null.model_dump(exclude_unset=True)["rating"] is None


def test_golden_metrics() -> None:
    result = ordinal_metrics([(0, 1), (4, 4)])
    assert result == {
        "n": 2,
        "exact": 0.5,
        "within_one": 1,
        "mae": 0.5,
        "qwk": pytest.approx(12 / 13),
    }
    assert ordinal_metrics([(3, 3)] * 2)["qwk"] is None
    assert ordinal_metrics([])["exact"] is None
    f1 = applicability_metrics([("APPLICABLE", "APPLICABLE")])
    assert f1["macro_f1"] is None and f1["macro_f1_present"] == 1
    assert percentiles([9, 2, 5, 3]) == {"n": 4, "p50": 3, "p95": 9}


def test_three_independent_replicates_and_comparison_isolation(
    subset: Path,
    tmp_path: Path,
    framework: FrameworkSnapshot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, dataset, labels = _freeze(subset, tmp_path / "bench", framework)
    scripts = read_contract(SCRIPTS, ScriptBook)
    (scripted,) = scripts.cases
    config = EvaluationConfig(retry_base_seconds=0)
    protocol = lock_protocol(dataset, labels, framework, config, store, scripts=scripts)
    request_ids: list[str] = []

    class InspectClient(BenchmarkFake):
        async def generate(self, request: StageRequest) -> StageResponse:
            request_ids.append(request.request_id)
            wire = json.loads(request.input_json)
            assert "expected_assertions" not in wire
            assert b"supporting_message_ids" not in request.input_json
            assert b"dataset_hash" not in request.input_json
            assert b"protocol_hash" not in request.input_json
            assert b"baseline_hash" not in request.input_json
            assert b"reg-001" not in request.input_json
            return await super().generate(request)

    def create(context: EvaluationContext, replicate: int) -> LLMClient:
        if context.task.content.task.task_id == scripted.task_id:
            return InspectClient(scripted)
        if replicate == 2:
            return FakeClient({"S01": [ProviderFailure("PROVIDER_AUTH")]})
        return FakeClient()

    monkeypatch.setattr(benchmark_runner, "_case_factory", lambda _cases: create)
    experiment = asyncio.run(
        run_benchmark(dataset, framework, config, store, protocol=protocol, scripts=scripts)
    )
    assert len(experiment.slots) == 6 == len({slot.run_id for slot in experiment.slots})
    assert len(request_ids) == len(set(request_ids)) == 21
    assert not store.selected(experiment.config_fingerprint)
    completed = next(slot for slot in experiment.slots if slot.status == "COMPLETED")
    with pytest.raises(EvaluationError, match="personal profile"):
        store.select(completed.run_id)
    comparison = compare_experiment(store, experiment.experiment_id, labels, framework)
    assert comparison["protocol_hash"] == protocol.protocol_hash
    identity = store.read_manifest(completed.run_id).benchmark
    assert identity is not None and identity.protocol_hash == protocol.protocol_hash
    assert comparison["execution"]["completed"] == 5
    assert comparison["execution"]["failed"] == 1
    assert comparison["planned_rating_slots"] == 96
    assert comparison["criterion_assertions"]["pass"] >= 6
    assert comparison["criterion_assertions"]["missing"] >= 1
    assert comparison["pooled_descriptive"]["ordinal"]["n"] == 6
    assert comparison["replicate_means"]["exact"] == {"replicates": 3, "mean": 1.0}
    assert comparison["test_retest"]["planned_run_pairs"] == 6
    assert comparison["test_retest"]["observed_run_pairs"] == 4
    assert comparison["evidence"]["semantic_precision"] is None

    # A valid experiment cannot turn a substituted or corrupt artifact into a paired rating.
    path = store.runs / completed.run_id / "result.json"
    artifact = json.loads(path.read_bytes())
    artifact["score"]["display"] = "invented"
    path.write_bytes(canonical_bytes(artifact))
    report = compare_experiment(store, experiment.experiment_id, labels, framework)
    assert report["execution"]["invalid"] == 1
    assert report["execution"]["completed"] == 4

    ledger = experiment_path(store, experiment.experiment_id)
    data = json.loads(ledger.read_bytes())
    data["slots"][0]["replicate"] = 40
    ledger.write_bytes(canonical_bytes(data))
    with pytest.raises(EvaluationError, match="sealed plan"):
        compare_experiment(store, experiment.experiment_id, labels, framework)


def test_cli_scripted_benchmark_passes_strict_gate(tmp_path: Path) -> None:
    runner = CliRunner()
    source = tmp_path / "one.jsonl"
    source.write_bytes(FIXTURE.read_bytes().splitlines()[0] + b"\n")
    manifest, labels = tmp_path / "dataset.json", tmp_path / "baseline.json"
    options = ["--workspace", str(tmp_path / "workspace"), "--framework-path", str(FRAMEWORK)]
    frozen = runner.invoke(
        app,
        [
            "dataset",
            "freeze",
            "--input",
            str(source),
            "--manifest",
            str(manifest),
            "--baseline",
            str(labels),
            *options,
        ],
    )
    assert frozen.exit_code == 0, frozen.exception
    protocol = tmp_path / "protocol.json"
    planned = ["--dataset", str(manifest), "--repeats", "3", "--scripts", str(SCRIPTS), *options]
    locked = runner.invoke(
        app, ["benchmark", "lock", "--baseline", str(labels), "--output", str(protocol), *planned]
    )
    assert locked.exit_code == 0, locked.output
    protocol_hash = json.loads(locked.stdout)["protocol_hash"]
    assert b"supporting_message_ids" not in protocol.read_bytes()
    assert b"reg-001" not in protocol.read_bytes()
    hold = labels.with_name("comparator-only.json")
    labels.rename(hold)
    run = runner.invoke(app, ["benchmark", "run", "--protocol", str(protocol), *planned])
    assert run.exit_code == 0, run.exception
    run_info = json.loads(run.stdout)
    assert run_info["completed"] == 3
    assert run_info["protocol_hash"] == protocol_hash
    args = [
        "benchmark",
        "compare",
        "--experiment",
        run_info["experiment_id"],
        "--baseline",
        str(hold),
    ]
    csv_file = tmp_path / "report.csv"
    compared = runner.invoke(app, [*args, "--format", "csv", "--output", str(csv_file), *options])
    assert compared.exit_code == 0, compared.exception
    csv_report = csv_file.read_text()
    assert "reg-001" in csv_report and protocol_hash in csv_report
    strict = runner.invoke(app, [*args, "--require-pass", *options])
    assert strict.exit_code == 0, strict.output
    report = json.loads(strict.stdout)
    assert report["execution"]["completed"] == 3
    assert report["criterion_assertions"] == {"pass": 9, "fail": 0, "missing": 0}
    assert report["protocol_hash"] == protocol_hash

    edited = json.loads(hold.read_bytes())
    edited["tasks"] = []
    hold.write_bytes(canonical_bytes(edited))
    refused = runner.invoke(app, [*args, *options])
    assert refused.exit_code == 2 and not refused.stdout
    assert json.loads(refused.stderr)["code"] == "PROTOCOL_MISMATCH"


def test_protocol_drift_is_rejected_before_experiment_creation(
    subset: Path, tmp_path: Path, framework: FrameworkSnapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, dataset, labels = _freeze(subset, tmp_path / "workspace", framework)
    config = EvaluationConfig()
    protocol = lock_protocol(dataset, labels, framework, config, store, repeats=1)
    revised = dataset.model_copy(update={"dataset_version": "2.0.0"})
    revised = revised.model_copy(update={"dataset_hash": dataset_digest(revised)})

    def unexpected_factory(_cases: object) -> None:
        pytest.fail("Provider factory must never be used for a mismatched protocol.")

    monkeypatch.setattr(benchmark_runner, "_case_factory", unexpected_factory)
    for changed_dataset, limits, repeats, scripts, field in (
        (revised, config, 1, None, "dataset_hash"),
        (dataset, EvaluationConfig(max_attempts=1), 1, None, "config_fingerprint"),
        (dataset, config, 2, None, "repeats"),
        (dataset, config, 1, ScriptBook(), "script_hash"),
    ):
        with pytest.raises(EvaluationError, match=field) as mismatch:
            asyncio.run(
                run_benchmark(
                    changed_dataset,
                    framework,
                    limits,
                    store,
                    protocol=protocol,
                    repeats=repeats,
                    scripts=scripts,
                )
            )
        assert mismatch.value.code == "PROTOCOL_MISMATCH"

    altered = protocol.model_copy(update={"baseline_hash": "0" * 64})
    with pytest.raises(EvaluationError, match="protocol checksum") as mismatch:
        asyncio.run(run_benchmark(dataset, framework, config, store, protocol=altered, repeats=1))
    assert mismatch.value.code == "PROTOCOL_MISMATCH"
    assert not (store.root / "experiments").exists()
    assert not list(store.runs.iterdir())


@pytest.mark.parametrize("schema_version", ["1.0.0", "1.1.0", "1.2.0"])
def test_compare_legacy_experiment(
    subset: Path, tmp_path: Path, framework: FrameworkSnapshot, schema_version: str
) -> None:
    store, dataset, baseline = _freeze(subset, tmp_path / "workspace", framework)
    historical = None
    fingerprint = "a" * 64
    if schema_version != "1.0.0":
        locked = lock_protocol(dataset, baseline, framework, EvaluationConfig(), store, repeats=1)
        old_lock = locked.model_dump(mode="json", exclude={"protocol_hash"})
        old_lock["schema_version"] = "1.1.0" if schema_version == "1.2.0" else "1.0.0"
        if schema_version == "1.1.0":
            old_lock.pop("max_experiment_tokens")
        historical = BenchmarkProtocol.model_validate(
            {**old_lock, "protocol_hash": digest(old_lock)}
        )
        fingerprint = historical.execution.config_fingerprint
    experiment = ExperimentManifest(
        schema_version=schema_version,
        experiment_id=uuid4().hex,
        dataset=dataset,
        config_fingerprint=fingerprint,
        protocol=historical,
        reserved_tokens=0 if schema_version == "1.2.0" else None,
        repeats=1,
        started_at="2026-01-01T00:00:00Z",
        ended_at="2026-01-01T00:00:01Z",
        status="CANCELLED",
        slots=tuple(
            BenchmarkSlot(task_revision_id=task.task_revision_id, replicate=1, run_id=uuid4().hex)
            for task in dataset.tasks
        ),
    )
    payload = experiment.model_dump(mode="json", exclude={"seal", "usage_overage_tokens"})
    if schema_version != "1.2.0":
        payload.pop("reserved_tokens")
        payload.pop("stop_reason")
    if schema_version == "1.1.0":
        payload["protocol"].pop("max_experiment_tokens")
    elif schema_version == "1.0.0":
        payload.pop("protocol")
    path = experiment_path(store, experiment.experiment_id, create=True)
    path.write_bytes(canonical_bytes({**payload, "seal": digest(payload)}))
    report = compare_experiment(store, experiment.experiment_id, baseline, framework)
    assert report["protocol_hash"] == experiment.protocol_hash
    assert report["max_experiment_tokens"] == experiment.max_experiment_tokens
    assert report["usage_overage_tokens"] is None
    assert report["accounted_tokens"] is None
    assert report["execution"]["planned"] == report["execution"]["missing"] == 2


def test_experiment_budget_counts_retries_and_stops_remaining_replicates(
    subset: Path, tmp_path: Path, framework: FrameworkSnapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, dataset, baseline = _freeze(subset, tmp_path / "workspace", framework)
    config = EvaluationConfig(retry_base_seconds=0)

    def create(_context: EvaluationContext, _replicate: int) -> LLMClient:
        return FakeClient({"S01": [ProviderFailure("PROVIDER_RATE_LIMIT")]})

    monkeypatch.setattr(benchmark_runner, "_case_factory", lambda _cases: create)
    initial = lock_protocol(dataset, baseline, framework, config, store, repeats=1)
    measured = asyncio.run(
        run_benchmark(dataset, framework, config, store, protocol=initial, repeats=1)
    )
    first_run = store.read_manifest(measured.slots[0].run_id)
    first_reservation = sum(attempt.reserved_tokens for attempt in first_run.attempts)
    assert (
        sum(
            attempt.stage == "S01" and attempt.reserved_tokens > 0 for attempt in first_run.attempts
        )
        == 2
    )

    capped = lock_protocol(
        dataset,
        baseline,
        framework,
        config,
        store,
        repeats=2,
        max_experiment_tokens=first_reservation,
    )
    result = asyncio.run(
        run_benchmark(dataset, framework, config, store, protocol=capped, repeats=2)
    )
    assert result.status == "STOPPED"
    assert result.reserved_tokens == first_reservation
    assert result.stop_reason == "EXPERIMENT_BUDGET_EXCEEDED"
    assert [slot.status for slot in result.slots] == ["COMPLETED", "FAILED", "PLANNED", "PLANNED"]
    blocked = store.read_manifest(result.slots[1].run_id)
    assert all(not attempt.reserved_tokens for attempt in blocked.attempts)
    report = compare_experiment(store, result.experiment_id, baseline, framework)
    assert report["reserved_tokens"] == report["max_experiment_tokens"] == first_reservation
    assert report["execution"]["planned"] == 4 and report["execution"]["completed"] == 1
    assert report["usage"]["output_tokens"]["unknown_attempts"] == 1


@pytest.mark.parametrize("revision", [None, "different-fixture-revision"])
def test_locked_model_revision_blocks_commit(
    subset: Path,
    tmp_path: Path,
    framework: FrameworkSnapshot,
    monkeypatch: pytest.MonkeyPatch,
    revision: str | None,
) -> None:
    store, dataset, baseline = _freeze(subset, tmp_path / "workspace", framework)
    config = EvaluationConfig()
    protocol = lock_protocol(dataset, baseline, framework, config, store, repeats=1)

    async def drifted(request: StageRequest) -> StageResponse:
        return replace(await FakeClient().generate(request), model_revision=revision)

    monkeypatch.setattr(
        benchmark_runner, "_case_factory", lambda _cases: lambda *_: FakeClient({"S01": [drifted]})
    )
    experiment = asyncio.run(
        run_benchmark(dataset, framework, config, store, protocol=protocol, repeats=1)
    )
    assert experiment.status == "STOPPED" and experiment.stop_reason == "MODEL_REVISION_MISMATCH"
    first, later = experiment.slots
    assert first.status == "FAILED" and later.status == "PLANNED"
    run = store.read_manifest(first.run_id)
    assert run.attempts[-1].model_revision == revision and not run.attempts[-1].retryable
    assert not (store.runs / first.run_id / "result.json").exists()


def test_recovery_accounts_for_reported_usage_above_reservation(
    subset: Path, tmp_path: Path, framework: FrameworkSnapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, dataset, baseline = _freeze(subset, tmp_path / "workspace", framework)
    config = EvaluationConfig()
    protocol = lock_protocol(
        dataset,
        baseline,
        framework,
        config,
        store,
        repeats=1,
        max_experiment_tokens=1_000_000,
    )

    async def overage(request: StageRequest) -> StageResponse:
        return replace(await FakeClient().generate(request), input_tokens=1_300_000)

    def fail_seal(*_args: object) -> ExperimentManifest:
        raise SimulatedProcessExit

    monkeypatch.setattr(
        benchmark_runner, "_case_factory", lambda _cases: lambda *_: FakeClient({"S01": [overage]})
    )
    monkeypatch.setattr(benchmark_runner, "seal_experiment", fail_seal)
    with pytest.raises(SimulatedProcessExit):
        asyncio.run(run_benchmark(dataset, framework, config, store, protocol=protocol, repeats=1))
    (path,) = (store.root / "experiments").glob("*.json")
    recovered = recover_experiment(store, path.stem)
    assert recovered.status == "STOPPED" and recovered.stop_reason == "EXPERIMENT_BUDGET_EXCEEDED"
    assert recovered.accounted_tokens == 1_300_000 + config.max_output_tokens
    assert recovered.slots[1].status == "PLANNED"
    report = compare_experiment(store, path.stem, baseline, framework)
    assert report["usage"]["input_tokens"]["total_known"] == 1_300_000
    assert report["accounted_tokens"] == recovered.accounted_tokens


def test_cli_calibration_checks_human_labels_and_current_approval(
    tmp_path: Path, framework: FrameworkSnapshot
) -> None:
    workspace = RunWorkspace(tmp_path / "workspace").tasks
    data = load_input(FIXTURE, "reg-001").model_dump(mode="json")
    data["conversation"].update(synthetic=False, conversation_id="offline-calibration")
    data["task"].update(
        synthetic=False, conversation_id="offline-calibration", task_id="fixture-personal"
    )
    snapshot, aliases = prepare_task(CanonicalTaskInput.model_validate(data))
    workspace.save(snapshot, aliases)
    workspace.review(
        task_id="fixture-personal",
        revision_id=snapshot.task_revision_id,
        snapshot_hash=snapshot.snapshot_hash,
        reviewer_id="fixture-reviewer",
        reason="Offline preflight fixture.",
        approve=True,
        confirm_scope=True,
    )
    cli = CliRunner()
    options = ["--workspace", str(tmp_path / "workspace"), "--framework-path", str(FRAMEWORK)]
    dataset_path, labels_path = tmp_path / "calibration.json", tmp_path / "labels.json"
    frozen = cli.invoke(
        app,
        [
            "dataset",
            "freeze-calibration",
            "--revision",
            snapshot.task_revision_id,
            "--dataset-id",
            "fixture-calibration",
            "--output",
            str(dataset_path),
            *options,
        ],
    )
    assert frozen.exit_code == 0, frozen.output
    dataset = read_contract(dataset_path, DatasetManifest)
    labels = {
        "dataset_hash": dataset.dataset_hash,
        "framework_hash": dataset.framework_hash,
        "rubric_version": dataset.rubric_version,
        "tasks": [
            {
                "task_id": "fixture-personal",
                "task_revision_id": snapshot.task_revision_id,
                "snapshot_hash": snapshot.snapshot_hash,
                "reviewer_id": "fixture-reviewer",
                "reviewer_kind": "SELF",
                "adjudication_status": "ADJUDICATED",
                "criteria": [
                    {
                        "criterion_id": key,
                        "applicability": "UNDETERMINED",
                        "status": "APPLICABILITY_UNDETERMINED",
                        "rating": None,
                        "matched_anchor": None,
                        "rationale": "Offline label.",
                        "limitations": "Fixture only.",
                    }
                    for key in framework.criteria_by_id
                ],
            }
        ],
    }
    labels_path.write_bytes(canonical_bytes(labels))
    args = [
        "dataset",
        "validate-calibration",
        "--dataset",
        str(dataset_path),
        "--baseline",
        str(labels_path),
        *options,
    ]
    checked = cli.invoke(app, args)
    assert checked.exit_code == 0, checked.output
    assert json.loads(checked.stdout)["independent_tasks"] == 0
    labels["tasks"][0]["criteria"][0]["supporting_message_ids"] = ["outside-task"]
    labels_path.write_bytes(canonical_bytes(labels))
    rejected = cli.invoke(app, args)
    assert rejected.exit_code != 0 and json.loads(rejected.stderr)["code"] == "INVALID_REFERENCE"


def test_cli_uses_env_defaults_and_explicit_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        "SEACF_WORKSPACE=dotenv-workspace\n"
        f"SEACF_FRAMEWORK_PATH={FRAMEWORK.as_posix()}\n"
        "SEACF_DATASET_ID=dotenv-dataset\n"
        "SEACF_BENCHMARK_REPEATS=2\n"
        "SEACF_BENCHMARK_MAX_EXPERIMENT_TOKENS=30000000\n"
        "SEACF_EVALUATION_MAX_ATTEMPTS=2\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("SEACF_WORKSPACE", "process-workspace")
    monkeypatch.setenv("SEACF_DATASET_ID", "process-dataset")
    cli = CliRunner()
    checked = cli.invoke(app, ["framework", "validate"])
    assert checked.exit_code == 0, checked.output
    source = tmp_path / "one.jsonl"
    source.write_bytes(FIXTURE.read_bytes().splitlines()[0] + b"\n")
    frozen = cli.invoke(
        app,
        [
            "dataset",
            "freeze",
            "--input",
            str(source),
            "--manifest",
            "data.json",
            "--baseline",
            "labels.json",
        ],
    )
    assert frozen.exit_code == 0, frozen.output
    manifest = read_contract(tmp_path / "data.json", DatasetManifest)
    assert manifest.dataset_id == "process-dataset"
    assert not (tmp_path / "dotenv-workspace").exists()

    plan = ["--dataset", "data.json"]
    lock = ["benchmark", "lock", "--baseline", "labels.json", *plan]
    start = ["benchmark", "run", *plan]
    locked = cli.invoke(app, [*lock, "--output", "protocol.json"])
    assert locked.exit_code == 0, locked.output
    run = cli.invoke(app, [*start, "--protocol", "protocol.json"])
    assert run.exit_code == 0, run.output
    info = json.loads(run.stdout)
    assert info["completed"] == 2
    assert info["max_experiment_tokens"] == 30_000_000
    store = RunWorkspace(tmp_path / "process-workspace")
    experiment = read_experiment(store, info["experiment_id"])
    assert store.read_manifest(experiment.slots[0].run_id).config.max_attempts == 2

    (tmp_path / "limits.json").write_text('{"max_attempts": 1}', encoding="utf-8")
    overrides = ["--repeats", "1", "--config", "limits.json"]
    locked = cli.invoke(app, [*lock, "--output", "override.json", *overrides])
    assert locked.exit_code == 0, locked.output
    override = cli.invoke(app, [*start, "--protocol", "override.json", *overrides])
    assert override.exit_code == 0, override.output
    info = json.loads(override.stdout)
    assert info["completed"] == 1
    experiment = read_experiment(store, info["experiment_id"])
    assert store.read_manifest(experiment.slots[0].run_id).config.max_attempts == 1


def test_example_env_preserves_default_evaluation_fingerprint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    default = canonical_bytes(EvaluationConfig().model_dump(mode="json"))
    assert canonical_bytes(_config(None, None).model_dump(mode="json")) == default
    (tmp_path / ".env").write_bytes((ROOT / ".env.example").read_bytes())
    assert canonical_bytes(_config(None, None).model_dump(mode="json")) == default


@pytest.mark.parametrize("cancel_write_fails", [False, True])
def test_cancelled_benchmark_preserves_unstarted_slots(
    subset: Path,
    tmp_path: Path,
    framework: FrameworkSnapshot,
    monkeypatch: pytest.MonkeyPatch,
    cancel_write_fails: bool,
) -> None:
    store, dataset, labels = _freeze(subset, tmp_path / "workspace", framework)
    config = EvaluationConfig()
    protocol = lock_protocol(dataset, labels, framework, config, store)
    update = store.update

    def fail_cancellation_write(manifest: RunManifest) -> None:
        if manifest.status == "CANCELLED":
            raise EvaluationError("PERSIST_FAILED", "Cannot persist cancellation.")
        update(manifest)

    if cancel_write_fails:
        monkeypatch.setattr(store, "update", fail_cancellation_write)

    async def cancel_first() -> None:
        entered = asyncio.Event()

        async def pause(_request: StageRequest) -> StageResponse:
            entered.set()
            await asyncio.Future()
            raise AssertionError("Cancelled provider must not return.")

        def create(_context: EvaluationContext, _replicate: int) -> LLMClient:
            return FakeClient({"S01": [pause]})

        monkeypatch.setattr(benchmark_runner, "_case_factory", lambda _cases: create)
        task = asyncio.create_task(
            run_benchmark(dataset, framework, config, store, protocol=protocol)
        )
        await entered.wait()
        try:
            (path,) = (store.root / "experiments").glob("*.json")
            observer = RunWorkspace(store.root)
            checkpoint = read_experiment(observer, path.stem)
            assert checkpoint.status == "RUNNING"
            assert checkpoint.protocol_hash == protocol.protocol_hash
            attempt = observer.read_manifest(checkpoint.slots[0].run_id).attempts[-1]
            assert attempt.status == "STARTED" and attempt.reserved_tokens > 0
            with pytest.raises(EvaluationError) as active:
                recover_experiment(observer, path.stem)
            assert active.value.code == "EXPERIMENT_ACTIVE"
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(cancel_first())
    experiment_files = list((store.root / "experiments").glob("*.json"))
    assert len(experiment_files) == 1
    experiment = _read(experiment_files[0], ExperimentManifest)
    if cancel_write_fails:
        assert experiment.status == "RUNNING"
        experiment = recover_experiment(store, experiment.experiment_id)
        assert experiment.slots[0].error_code == "RUN_INTERRUPTED"
    assert experiment.status == "CANCELLED"
    active_run = store.read_manifest(experiment.slots[0].run_id)
    assert experiment.reserved_tokens == sum(
        attempt.reserved_tokens for attempt in active_run.attempts
    )
    report = compare_experiment(store, experiment.experiment_id, labels, framework)
    assert report["execution"]["cancelled"] == (0 if cancel_write_fails else 1)
    assert report["execution"]["failed"] == (1 if cancel_write_fails else 0)
    assert report["execution"]["missing"] == 5
    assert report["execution"]["completed"] == 0


class SimulatedProcessExit(BaseException):
    """Leave durable checkpoints without running the normal error handler."""


def test_recover_experiment_with_uncommitted_result(
    subset: Path, tmp_path: Path, framework: FrameworkSnapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, dataset, labels = _freeze(subset, tmp_path / "workspace", framework)
    config = EvaluationConfig()
    protocol = lock_protocol(dataset, labels, framework, config, store, repeats=1)
    write = run_workspace._write

    def stop_before_commit_marker(path: Path, data: TaskModel) -> None:
        if isinstance(data, RunManifest) and data.status == "COMPLETED":
            raise SimulatedProcessExit
        write(path, data)

    monkeypatch.setattr(run_workspace, "_write", stop_before_commit_marker)
    with pytest.raises(SimulatedProcessExit):
        asyncio.run(run_benchmark(dataset, framework, config, store, protocol=protocol, repeats=1))

    (path,) = (store.root / "experiments").glob("*.json")
    checkpoint = read_experiment(store, path.stem)
    first, second = checkpoint.slots
    assert (store.runs / first.run_id / "result.json").is_file()
    interrupted = store.read_manifest(first.run_id)
    assert interrupted.status == "RUNNING"
    with pytest.raises(EvaluationError, match="unfinished"):
        compare_experiment(store, path.stem, labels, framework)

    original = path.read_bytes()
    missing_protocol = json.loads(original)
    del missing_protocol["protocol"]
    path.write_bytes(canonical_bytes(missing_protocol))
    with pytest.raises(EvaluationError, match="Cannot read experiment ledger"):
        recover_experiment(store, path.stem)

    changed = json.loads(original)
    changed["slots"][0]["run_id"], changed["slots"][1]["run_id"] = second.run_id, first.run_id
    path.write_bytes(canonical_bytes(changed))
    with pytest.raises(EvaluationError) as binding:
        recover_experiment(store, path.stem)
    assert binding.value.code == "RUN_BINDING_MISMATCH"
    assert store.read_manifest(first.run_id) == interrupted
    path.write_bytes(original)

    cli = CliRunner()
    options = ["--experiment", path.stem, "--workspace", str(store.root)]
    status = cli.invoke(app, ["benchmark", "status", *options])
    assert status.exit_code == 0, status.exception
    assert json.loads(status.stdout)["pending"] == 2

    def fail_seal(*_args: object) -> ExperimentManifest:
        raise EvaluationError("PERSIST_FAILED", "Cannot seal the experiment.")

    with monkeypatch.context() as patch:
        patch.setattr(ledger, "seal_experiment", fail_seal)
        failed = cli.invoke(app, ["benchmark", "recover", *options])
        assert failed.exit_code == 4
        assert json.loads(failed.stderr)["code"] == "PERSIST_FAILED"
        assert read_experiment(store, path.stem) == checkpoint
        assert store.read_manifest(first.run_id).error_code == "RUN_INTERRUPTED"

    recovered = cli.invoke(app, ["benchmark", "recover", *options])
    assert recovered.exit_code == 0, recovered.exception
    summary = json.loads(recovered.stdout)
    assert summary["status"] == "CANCELLED"
    assert summary["protocol_hash"] == protocol.protocol_hash
    assert summary["completed"] == 0
    assert summary["incomplete"] == summary["not_started"] == 1
    assert store.read_manifest(first.run_id).error_code == "RUN_INTERRUPTED"
    with pytest.raises(EvaluationError, match="no committed result"):
        store.load(first.run_id)
    assert not (store.runs / second.run_id).exists()
    report = compare_experiment(store, path.stem, labels, framework)
    assert report["execution"]["completed"] == 0
    assert report["execution"]["incomplete"] == report["execution"]["missing"] == 1


def test_recover_experiment_after_commit_before_checkpoint(
    subset: Path, tmp_path: Path, framework: FrameworkSnapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, dataset, labels = _freeze(subset, tmp_path / "workspace", framework)
    config = EvaluationConfig()
    protocol = lock_protocol(dataset, labels, framework, config, store, repeats=1)
    persist = benchmark_runner.persist_experiment

    def stop_before_last_checkpoint(
        workspace: RunWorkspace, manifest: ExperimentManifest, *, create: bool = False
    ) -> None:
        if all(slot.status == "COMPLETED" for slot in manifest.slots):
            raise SimulatedProcessExit
        persist(workspace, manifest, create=create)

    monkeypatch.setattr(benchmark_runner, "persist_experiment", stop_before_last_checkpoint)
    with pytest.raises(SimulatedProcessExit):
        asyncio.run(run_benchmark(dataset, framework, config, store, protocol=protocol, repeats=1))

    (path,) = (store.root / "experiments").glob("*.json")
    checkpoint = read_experiment(store, path.stem)
    first, second = checkpoint.slots
    assert (first.status, second.status) == ("COMPLETED", "PLANNED")
    committed = store.load(second.run_id)
    artifact = store.runs / second.run_id / "result.json"
    original = artifact.read_bytes()
    changed = json.loads(original)
    changed["score"]["display"] = "invented"
    artifact.write_bytes(canonical_bytes(changed))
    with pytest.raises(EvaluationError, match="failed commit verification"):
        recover_experiment(store, path.stem)
    assert read_experiment(store, path.stem) == checkpoint
    artifact.write_bytes(original)

    recovered = recover_experiment(store, path.stem)
    assert recovered.status == "FINISHED"
    assert [slot.run_id for slot in recovered.slots] == [first.run_id, second.run_id]
    assert store.load(second.run_id) == committed
    assert recover_experiment(store, path.stem) == recovered
    report = compare_experiment(store, path.stem, labels, framework)
    assert report["execution"]["planned"] == report["execution"]["completed"] == 2
    assert recovered.reserved_tokens == sum(
        attempt.reserved_tokens
        for slot in recovered.slots
        for attempt in store.read_manifest(slot.run_id).attempts
    )
