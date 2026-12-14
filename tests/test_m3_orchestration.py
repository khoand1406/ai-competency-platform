import asyncio
import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from platform_core.adapters.run_workspace import RunWorkspace
from platform_core.cli import app
from platform_core.evaluation.errors import EvaluationError
from platform_core.evaluation.evaluation_config import EvaluationConfig
from platform_core.evaluation.evaluation_context import EvaluationContext
from platform_core.evaluation.orchestration import EvaluationOrchestrator
from platform_core.evaluation.run_records import FinalArtifact, RunManifest
from platform_core.framework.registry import load_framework
from platform_core.ingest.task_input import load_input
from platform_core.llm.fake import FakeClient
from platform_core.llm.port import ProviderFailure, StageRequest, StageResponse
from platform_core.task.models import CanonicalTaskInput
from platform_core.task.prepare import canonical_bytes, prepare_task

ROOT = Path(__file__).resolve().parents[1]
FRAMEWORK = ROOT / "docs/description/v1"
FIXTURE = FRAMEWORK / "synthetic_regression_cases.jsonl"


@pytest.fixture()
def offline(tmp_path: Path) -> tuple[RunWorkspace, EvaluationContext]:
    store = RunWorkspace(tmp_path)
    task, aliases = prepare_task(load_input(FIXTURE, "reg-001"))
    store.tasks.save(task, aliases)
    return store, EvaluationContext(task, aliases, load_framework(FRAMEWORK))


def _evaluate(
    offline: tuple[RunWorkspace, EvaluationContext], client: FakeClient, **config: Any
) -> RunManifest:
    store, context = offline
    evaluator = EvaluationOrchestrator(
        EvaluationConfig.model_validate({"retry_base_seconds": 0, **config}), client, store
    )
    return asyncio.run(evaluator.evaluate(context))


def _modify(change: Callable[[dict[str, Any], dict[str, Any]], None]) -> Any:
    async def response(request: StageRequest) -> StageResponse:
        base = await FakeClient().generate(request)
        body = json.loads(base.output)
        change(body, json.loads(request.input_json))
        return replace(base, output=canonical_bytes(body), output_tokens=None)

    return response


def _extract(quote: str) -> StageResponse:
    return StageResponse(
        canonical_bytes(
            {
                "evidence": [
                    {
                        "criterion_id": "PU01",
                        "message_alias": "M001",
                        "quote": quote,
                        "message_role": "user",
                        "actor": "USER",
                        "origin": "USER_AUTHORED",
                        "evidence_type": "DIRECT_OBSERVATION",
                        "polarity": "POSITIVE",
                        "strength": "MODERATE",
                        "claim": "Fixture describes the requested query.",
                        "limitations": "Scripted test.",
                    }
                ]
            }
        )
    )


def test_run_completes_all_stages_and_default_fake_abstains(
    offline: tuple[RunWorkspace, EvaluationContext],
) -> None:
    run = _evaluate(offline, FakeClient())
    store, _ = offline
    assert run.status == "COMPLETED" and run.result_hash is not None
    assert {row.stage for row in run.attempts} == {f"S{i:02}" for i in range(12)}
    assert run.attempts[-1].status == "SUCCEEDED"
    _, result = store.load(run.pin.run_id)
    assert len(result.judge.ratings) == 16
    assert result.score["observed_total"] is None
    assert len(result.risk.screens) == 6
    assert "RISK_SCREENING_INCOMPLETE" in result.score["gate_labels"]
    assert result.coaching and result.context.requested.level is None
    assert store.selected(run.pin.config_fingerprint) == ()
    safe_outputs = store.runs / run.pin.run_id / "stage-outputs.json"
    assert set(json.loads(safe_outputs.read_bytes())["attempts"]) == {
        "S01-1",
        "S02-1",
        "S03-1",
        "S05-1",
        "S06-1",
        "S08-1",
    }


def test_optional_coaching_failure_carries_warning(
    offline: tuple[RunWorkspace, EvaluationContext],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from platform_core.evaluation import orchestration

    def fails(_result: Any) -> None:
        raise RuntimeError("private inner exception")

    monkeypatch.setattr(orchestration, "coach", fails)
    run = _evaluate(offline, FakeClient())
    assert run.status == "COMPLETED"
    assert run.warnings == ("COACHING_FAILED",)
    assert not offline[0].load(run.pin.run_id)[1].coaching


def test_grounded_script_recovers_integrity_and_distinguishes_delegation(
    offline: tuple[RunWorkspace, EvaluationContext],
) -> None:
    def context(body: dict[str, Any], _: dict[str, Any]) -> None:
        body["requested"] = {
            "level": 1,
            "evidence_aliases": ["M001"],
            "rationale": "Request for help.",
        }
        body["observed"] = {
            "level": 2,
            "evidence_aliases": ["M002"],
            "rationale": "A reply was observed.",
        }

    def decide(body: dict[str, Any], _: dict[str, Any]) -> None:
        row = next(row for row in body["decisions"] if row["criterion_id"] == "PU01")
        row["applicability"] = "APPLICABLE"

    def semantic(body: dict[str, Any], data: dict[str, Any]) -> None:
        assert "expected_assertions" not in json.dumps(data)
        assert data["evidence"][0]["quote"] == "PostgreSQL"
        body["verdicts"][0].update(
            claim_support="SUPPORTED",
            attribution="USER_BEHAVIOR",
            correctness_basis="CANONICAL_CONTEXT",
            allowed_anchor_ids=["PU01-L1"],
        )

    def judge(body: dict[str, Any], data: dict[str, Any]) -> None:
        row = next(row for row in body["ratings"] if row["criterion_id"] == "PU01")
        row.update(
            status="ASSESSED",
            rating=1,
            matched_anchor="PU01-L1",
            evidence_ids=[data["evidence"][0]["evidence_id"]],
        )

    client = FakeClient(
        {
            "S01": [_modify(context)],
            "S02": [_modify(decide)],
            "S03": [_extract("Fabricated quote"), _extract("PostgreSQL")],
            "S05": [_modify(semantic)],
            "S06": [_modify(judge)],
        }
    )
    run = _evaluate(offline, client)
    assert run.status == "COMPLETED"
    assert [(row.status, row.error_code) for row in run.attempts if row.stage == "S04"] == [
        ("FAILED", "INVALID_QUOTE"),
        ("SUCCEEDED", None),
    ]
    _, artifact = offline[0].load(run.pin.run_id)
    assert artifact.context.requested.level == 1 and artifact.context.observed.level == 2
    assert artifact.score["display"] == "25.0"
    tip = next(item for item in artifact.coaching if item.criterion_id == "PU01")
    assert tip.evidence_ids == next(
        row.evidence_ids for row in artifact.judge.ratings if row.criterion_id == "PU01"
    )


def test_unresolved_semantics_reach_review_without_score(
    offline: tuple[RunWorkspace, EvaluationContext],
) -> None:
    def semantic(body: dict[str, Any], _: dict[str, Any]) -> None:
        body["verdicts"][0].update(claim_support="UNSUPPORTED", review_required=True)

    client = FakeClient({"S03": [_extract("PostgreSQL")], "S05": [_modify(semantic)]})
    run = _evaluate(offline, client)
    assert run.status == "COMPLETED"
    _, artifact = offline[0].load(run.pin.run_id)
    row = next(row for row in artifact.judge.ratings if row.criterion_id == "PU01")
    assert row.status == "NEEDS_REVIEW"
    assert row.rating is None
    assert "ASSESSMENT_NEEDS_REVIEW" in artifact.score["gate_labels"]


@pytest.mark.parametrize("failed_stage", ["S01", "S06", "S08"])
def test_bad_output_has_bounded_repair_and_is_never_published(
    offline: tuple[RunWorkspace, EvaluationContext],
    failed_stage: str,
) -> None:
    def partial(body: dict[str, Any], _: dict[str, Any]) -> None:
        body["ratings" if failed_stage == "S06" else "screens"].pop()

    payload = StageResponse(b'{"literal":"synthetic-private-canary" invalid}')
    script = payload if failed_stage == "S01" else _modify(partial)
    run = _evaluate(offline, FakeClient({failed_stage: [script, script, script]}))
    assert run.status == ("FAILED" if failed_stage == "S01" else "INCOMPLETE")
    relevant = [row for row in run.attempts if row.stage == failed_stage]
    assert len(relevant) == 2
    assert [row.retryable for row in relevant] == [True, False]
    directory = offline[0].runs / run.pin.run_id
    assert not (directory / "result.json").exists()
    assert "synthetic-private-canary" not in (directory / "manifest.json").read_text(
        encoding="utf-8"
    )
    with pytest.raises(EvaluationError, match="no committed"):
        offline[0].select(run.pin.run_id)


def test_rate_limit_recovers_and_request_timeout_stops_at_cap(
    offline: tuple[RunWorkspace, EvaluationContext],
) -> None:
    run = _evaluate(
        offline, FakeClient({"S01": [ProviderFailure("PROVIDER_RATE_LIMIT", retry_after=0)]})
    )
    assert run.status == "COMPLETED"
    assert [row.error_code for row in run.attempts if row.stage == "S01"] == [
        "PROVIDER_RATE_LIMIT",
        None,
    ]

    async def slow(_request: StageRequest) -> StageResponse:
        await asyncio.sleep(1)
        raise AssertionError("Timed-out request should have been cancelled.")

    failed = _evaluate(
        offline,
        FakeClient({"S01": [slow, slow, slow]}),
        request_timeout=0.01,
        max_attempts=2,
    )
    assert failed.status == "FAILED" and failed.error_code == "TIMEOUT"
    assert sum(row.stage == "S01" for row in failed.attempts) == 2


def test_budget_and_approval_block_before_provider_call(
    offline: tuple[RunWorkspace, EvaluationContext],
) -> None:
    async def unexpected(_request: StageRequest) -> StageResponse:
        pytest.fail("Preflight must end before a provider call.")

    failed = _evaluate(offline, FakeClient({"S01": [unexpected]}), max_run_tokens=1)
    assert failed.status == "FAILED" and failed.error_code == "BUDGET_EXCEEDED"
    store, sample = offline
    data = load_input(FIXTURE, "reg-001").model_dump(mode="json")
    data["conversation"].update(synthetic=False, conversation_id="personal-fixture")
    data["task"].update(
        synthetic=False, conversation_id="personal-fixture", task_id="fake-personal"
    )
    task, aliases = prepare_task(CanonicalTaskInput.model_validate(data))
    store.tasks.save(task, aliases)
    blocked = _evaluate(
        (store, EvaluationContext(task, aliases, sample.framework)),
        FakeClient({"S01": [unexpected]}),
    )
    assert blocked.status == "FAILED" and blocked.error_code == "APPROVAL_REQUIRED"


def test_cancellation_closes_client_and_never_commits(
    offline: tuple[RunWorkspace, EvaluationContext],
) -> None:
    store, context = offline

    async def run() -> None:
        started = asyncio.Event()
        closed = asyncio.Event()

        async def pause(_request: StageRequest) -> StageResponse:
            started.set()
            await asyncio.Future()
            raise AssertionError("Cancellation should prevent return.")

        class Client(FakeClient):
            async def aclose(self) -> None:
                closed.set()

        evaluator = EvaluationOrchestrator(EvaluationConfig(), Client({"S01": [pause]}), store)
        job = asyncio.create_task(evaluator.evaluate(context, run_id="cancelled-run"))
        await started.wait()
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job
        assert closed.is_set()

    asyncio.run(run())
    directory = store.runs / "cancelled-run"
    assert json.loads((directory / "manifest.json").read_bytes())["status"] == "CANCELLED"
    assert not (directory / "result.json").exists()


def test_commit_failure_cannot_publish_even_if_result_file_exists(
    offline: tuple[RunWorkspace, EvaluationContext],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, _ = offline
    original = store.commit

    def failure(manifest: RunManifest, artifact: FinalArtifact) -> RunManifest:
        from platform_core.adapters import run_workspace

        write = run_workspace._write

        def fail_completed(path: Path, value: Any) -> None:
            if isinstance(value, RunManifest) and value.status == "COMPLETED":
                raise OSError("simulated")
            write(path, value)

        with monkeypatch.context() as patch:
            patch.setattr(run_workspace, "_write", fail_completed)
            return original(manifest, artifact)

    monkeypatch.setattr(store, "commit", failure)
    run = _evaluate(offline, FakeClient())
    assert run.status == "INCOMPLETE" and run.error_code == "PERSIST_FAILED"
    assert (store.runs / run.pin.run_id / "result.json").is_file()
    with pytest.raises(EvaluationError, match="no committed"):
        store.load(run.pin.run_id)


def test_cli_evaluate_select_export_profile_delete_and_tombstone(
    offline: tuple[RunWorkspace, EvaluationContext],
) -> None:
    store, context = offline
    runner = CliRunner()
    options = ["--workspace", str(store.root)]
    fw = ["--framework-path", str(FRAMEWORK)]
    result = runner.invoke(app, ["evaluate", "--task", "reg-001", "--select", *fw, *options])
    assert result.exit_code == 0, result.exception
    info = json.loads(result.stdout)
    run_id = info["run_id"]
    run_dir = store.runs / run_id
    fingerprint = info["config_fingerprint"]
    result = runner.invoke(app, ["export", "--run", run_id, "--format", "jsonl", *options])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["pin"]["run_id"] == run_id
    result = runner.invoke(app, ["profile", "--config-fingerprint", fingerprint, *fw, *options])
    assert result.exit_code == 0, result.exception
    assert json.loads(result.stdout)["task_count"] == 1
    record_path = store.root / "tasks" / f"{context.task.task_revision_id}.json"
    backup = record_path.read_bytes()
    refused = runner.invoke(app, ["delete", "--task", "reg-001", *options])
    assert refused.exit_code == 2 and record_path.exists()
    deleted = runner.invoke(app, ["delete", "--task", "reg-001", "--confirm", *options])
    assert deleted.exit_code == 0, deleted.exception
    assert json.loads(deleted.stdout) == {"task_revisions_deleted": 1, "runs_deleted": 1}
    assert not record_path.exists() and not run_dir.exists()
    record_path.write_bytes(backup)
    result = runner.invoke(app, ["evaluate", "--task", "reg-001", *fw, *options])
    assert result.exit_code == 2 and "deleted" in result.stderr
    result = runner.invoke(app, ["profile", "--config-fingerprint", fingerprint, *fw, *options])
    assert json.loads(result.stdout)["task_count"] == 0
