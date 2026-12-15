import asyncio
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from platform_core.adapters.run_workspace import RunWorkspace
from platform_core.adapters.task_workspace import _read
from platform_core.benchmark.comparator import compare_experiment
from platform_core.benchmark.metrics import applicability_metrics, ordinal_metrics, percentiles
from platform_core.benchmark.models import ExperimentManifest
from platform_core.benchmark.runner import experiment_path, run_benchmark
from platform_core.benchmark.scripts import BenchmarkFake, ScriptBook
from platform_core.cli import app
from platform_core.datasets.freeze import freeze_regression
from platform_core.datasets.loader import dataset_digest, read_contract, validate_manifest
from platform_core.datasets.models import AssertionSet, CriterionAssertion, DatasetManifest
from platform_core.evaluation.errors import EvaluationError
from platform_core.evaluation.evaluation_config import EvaluationConfig
from platform_core.evaluation.evaluation_context import EvaluationContext
from platform_core.framework.registry import FrameworkSnapshot, load_framework
from platform_core.llm.fake import FakeClient
from platform_core.llm.port import LLMClient, ProviderFailure, StageRequest, StageResponse
from platform_core.task.prepare import canonical_bytes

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
) -> None:
    store, dataset, labels = _freeze(subset, tmp_path / "bench", framework)
    (scripted,) = read_contract(SCRIPTS, ScriptBook).cases
    request_ids: list[str] = []

    class InspectClient(BenchmarkFake):
        async def generate(self, request: StageRequest) -> StageResponse:
            request_ids.append(request.request_id)
            wire = json.loads(request.input_json)
            assert "expected_assertions" not in wire
            assert b"supporting_message_ids" not in request.input_json
            assert b"dataset_hash" not in request.input_json
            assert b"reg-001" not in request.input_json
            return await super().generate(request)

    def create(context: EvaluationContext, replicate: int) -> LLMClient:
        if context.task.content.task.task_id == scripted.task_id:
            return InspectClient(scripted)
        if replicate == 2:
            return FakeClient({"S01": [ProviderFailure("PROVIDER_AUTH")]})
        return FakeClient()

    experiment = asyncio.run(
        run_benchmark(
            dataset,
            framework,
            EvaluationConfig(retry_base_seconds=0),
            store,
            client_factory=create,
        )
    )
    assert len(experiment.slots) == 6 == len({slot.run_id for slot in experiment.slots})
    assert len(request_ids) == len(set(request_ids)) == 21
    assert not store.selected(experiment.config_fingerprint)
    completed = next(slot for slot in experiment.slots if slot.status == "COMPLETED")
    with pytest.raises(EvaluationError, match="personal profile"):
        store.select(completed.run_id)
    comparison = compare_experiment(store, experiment.experiment_id, labels, framework)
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


def test_cli_freeze_run_without_baseline_and_export(tmp_path: Path) -> None:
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
    hold = labels.with_name("comparator-only.json")
    labels.rename(hold)
    run = runner.invoke(
        app,
        [
            "benchmark",
            "run",
            "--dataset",
            str(manifest),
            "--repeats",
            "1",
            "--scripts",
            str(SCRIPTS),
            *options,
        ],
    )
    assert run.exit_code == 0, run.exception
    run_info = json.loads(run.stdout)
    assert run_info["completed"] == 1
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
    assert "reg-001" in csv_file.read_text()
    strict = runner.invoke(app, [*args, "--require-pass", *options])
    assert strict.exit_code == 6
    assert json.loads(strict.stdout)["execution"]["completed"] == 1


def test_cancelled_benchmark_preserves_unstarted_slots(
    subset: Path,
    tmp_path: Path,
    framework: FrameworkSnapshot,
) -> None:
    store, dataset, labels = _freeze(subset, tmp_path / "workspace", framework)

    async def cancel_first() -> ExperimentManifest:
        entered = asyncio.Event()

        async def pause(_request: StageRequest) -> StageResponse:
            entered.set()
            await asyncio.Future()
            raise AssertionError("Cancelled provider must not return.")

        task = asyncio.create_task(
            run_benchmark(
                dataset,
                framework,
                EvaluationConfig(),
                store,
                client_factory=lambda _context, _replicate: FakeClient({"S01": [pause]}),
            )
        )
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel_first())
    experiment_files = list((store.root / "experiments").glob("*.json"))
    assert len(experiment_files) == 1
    experiment = _read(experiment_files[0], ExperimentManifest)
    assert experiment.status == "CANCELLED"
    report = compare_experiment(store, experiment.experiment_id, labels, framework)
    assert report["execution"]["cancelled"] == 1 and report["execution"]["missing"] == 5
    assert report["execution"]["completed"] == 0
