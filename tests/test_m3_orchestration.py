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
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evaluation.evaluation_config import EvaluationConfig
from platform_core.modules.evaluation.evaluation_context import EvaluationContext
from platform_core.modules.evaluation.orchestration import EvaluationOrchestrator
from platform_core.modules.evaluation.run_records import FinalArtifact, RunManifest
from platform_core.modules.framework.registry import load_framework
from platform_core.modules.ingest.task_input import load_input
from platform_core.modules.llm.fake import FakeClient, Script
from platform_core.modules.llm.port import ProviderFailure, StageRequest, StageResponse
from platform_core.modules.task.models import Approval, CanonicalTaskInput, TaskSnapshot
from platform_core.modules.task.prepare import canonical_bytes, digest, prepare_task

ROOT = Path(__file__).resolve().parents[1]
FRAMEWORK = ROOT / "docs/description/v1"
FIXTURE = FRAMEWORK / "synthetic_regression_cases.jsonl"
POSITIVE_FIXTURE = Path(__file__).parent / "fixtures/m3_positive.json"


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


def _pass_verification(body: dict[str, Any], _: dict[str, Any]) -> None:
    for row in body["decisions"]:
        row.update(decision="PASS", rationale="Scripted verifier confirmed the staged evidence.")


def _positive_scripts(context: EvaluationContext) -> dict[str, list[Script]]:
    levels = {"PU01": 3, "AD01": 4, "CE01": 3}
    evidence = [
        {
            "criterion_id": cid,
            "message_alias": f"M{i:03}",
            "quote": message.content_sanitized,
            "message_role": "user",
            "actor": "USER",
            "origin": "USER_AUTHORED",
            "evidence_type": "DIRECT_OBSERVATION",
            "polarity": "POSITIVE",
            "strength": "STRONG",
            "claim": "The user supplied a criterion-specific instruction.",
            "limitations": "Scripted fixture.",
        }
        for i, (cid, message) in enumerate(
            zip(levels, context.task.content.messages, strict=True), 1
        )
    ]

    def applicability(body: dict[str, Any], _: dict[str, Any]) -> None:
        for row in body["decisions"]:
            if row["criterion_id"] in levels:
                row.update(
                    applicability="APPLICABLE",
                    applicability_reason="The task shows an opportunity.",
                )

    def semantic(body: dict[str, Any], data: dict[str, Any]) -> None:
        by_id = {item["evidence_id"]: item for item in data["evidence"]}
        for row in body["verdicts"]:
            criterion = by_id[row["evidence_id"]]["criterion_id"]
            row.update(
                claim_support="SUPPORTED",
                attribution="USER_BEHAVIOR",
                correctness_basis="CANONICAL_CONTEXT",
                allowed_anchor_ids=[f"{criterion}-L{levels[criterion]}"],
            )

    def judge(body: dict[str, Any], data: dict[str, Any]) -> None:
        approved = {item["criterion_id"]: item["evidence_id"] for item in data["evidence"]}
        for row in body["ratings"]:
            cid = row["criterion_id"]
            if cid in levels and cid not in data["review_criteria"]:
                row.update(
                    status="ASSESSED",
                    rating=levels[cid],
                    matched_anchor=f"{cid}-L{levels[cid]}",
                    evidence_ids=[approved[cid]],
                    rationale="The cited turn meets the scripted anchor.",
                )

    return {
        "S02": [_modify(applicability)],
        "S03": [StageResponse(canonical_bytes({"evidence": evidence}))],
        "S05": [_modify(semantic)],
        "S06": [_modify(judge)],
        "S07": [_modify(_pass_verification)],
    }


@pytest.fixture()
def positive(tmp_path: Path) -> tuple[RunWorkspace, EvaluationContext]:
    store = RunWorkspace(tmp_path)
    task, aliases = prepare_task(load_input(POSITIVE_FIXTURE, "m3-positive"))
    store.tasks.save(task, aliases)
    return store, EvaluationContext(task, aliases, load_framework(FRAMEWORK))


def test_scripted_fixture_produces_expected_scores_and_safe_stage_projections(
    positive: tuple[RunWorkspace, EvaluationContext],
) -> None:
    store, context = positive
    recorded = {}

    class InspectClient(FakeClient):
        async def generate(self, request: StageRequest) -> StageResponse:
            data = json.loads(request.input_json)
            recorded[request.stage] = data
            for forbidden in (
                "expected_assertions",
                "expected_risk_assertions",
                "calibration_basis",
                "source_input_hash",
                "original_message_id",
                "task_id",
                "fixture-requirements",
            ):
                assert forbidden not in request.input_json.decode()
            return await super().generate(request)

    run = _evaluate(positive, InspectClient(_positive_scripts(context)))
    assert run.status == "COMPLETED", run.error_code
    _, result = store.load(run.pin.run_id)
    assert {
        row.criterion_id: row.rating for row in result.judge.ratings if row.rating is not None
    } == {
        "PU01": 3,
        "AD01": 4,
        "CE01": 3,
    }
    assert result.score["display"] == "82.1"
    assert result.score["coverage"]["framework"] == {"numerator": 7, "denominator": 40}
    assert result.verification and all(
        row.decision == "PASS" for row in result.verification.decisions
    )
    assert "task_taxonomy" in recorded["S01"]["rules"]
    assert "global_rules" in recorded["S02"]["rules"]
    assert {"negative_signals", "positive_signals", "anchors", "adjudication_rules"} <= (
        recorded["S06"]["rubric"][0].keys()
    )
    assert "evidence_policy" in recorded["S07"]["rules"]
    assert "safety_gates" in recorded["S08"]["rules"]


def test_verifier_review_changes_only_the_disputed_rating_to_null(
    positive: tuple[RunWorkspace, EvaluationContext],
) -> None:
    store, context = positive
    scripts = _positive_scripts(context)

    def request_review(body: dict[str, Any], data: dict[str, Any]) -> None:
        _pass_verification(body, data)
        row = next(row for row in body["decisions"] if row["criterion_id"] == "PU01")
        row.update(decision="REVIEW", rationale="Fixture requests human review.")
        row["evidence_ids"] = next(
            rating["evidence_ids"] for rating in data["ratings"] if rating["criterion_id"] == "PU01"
        )

    scripts["S06"] *= 2
    scripts["S07"].insert(0, _modify(request_review))
    run = _evaluate(positive, FakeClient(scripts))
    assert run.status == "COMPLETED", run.error_code
    _, artifact = store.load(run.pin.run_id)
    graded = {row.criterion_id: row for row in artifact.judge.ratings}
    assert graded["PU01"].status == "NEEDS_REVIEW" and graded["PU01"].rating is None
    assert graded["PU01"].counter_evidence_ids
    assert graded["AD01"].rating == 4 and graded["CE01"].rating == 3
    assert "ASSESSMENT_NEEDS_REVIEW" in artifact.score["gate_labels"]
    assert [row.index for row in run.attempts if row.stage == "S07"] == [1, 2]
    trace = CliRunner().invoke(
        app,
        [
            "trace",
            "--run",
            run.pin.run_id,
            "--criterion",
            "PU01",
            "--framework-path",
            str(FRAMEWORK),
            "--workspace",
            str(store.root),
        ],
    )
    assert trace.exit_code == 0, trace.exception
    history = json.loads(trace.stdout)["verification_history"]
    assert [row["decision"] for row in history] == ["REVIEW", "PASS"]
    assert history[0]["rationale"] == "Fixture requests human review."


@pytest.mark.parametrize("problem", ["stale_hash", "unresolved_revision", "missing_citations"])
def test_unverified_ratings_never_publish(
    positive: tuple[RunWorkspace, EvaluationContext],
    problem: str,
) -> None:
    store, context = positive
    scripts = _positive_scripts(context)

    def reject(body: dict[str, Any], data: dict[str, Any]) -> None:
        _pass_verification(body, data)
        if problem == "stale_hash":
            body["judge_hash"] = "0" * 64
        else:
            row = next(row for row in body["decisions"] if row["criterion_id"] == "PU01")
            if problem == "missing_citations":
                row["evidence_ids"] = []
            else:
                row.update(decision="REVISE", rationale="Anchor interpretation needs a revision.")

    scripts["S07"] = [_modify(reject)] * 2
    run = _evaluate(positive, FakeClient(scripts), max_attempts=2)
    assert run.status == "INCOMPLETE"
    assert run.error_code in {
        "INVALID_REFERENCE",
        "VERIFICATION_UNRESOLVED",
        "RATING_CONTRACT_INVALID",
    }
    assert [row.index for row in run.attempts if row.stage == "S07"] == [1, 2]
    assert not (store.runs / run.pin.run_id / "result.json").exists()
    with pytest.raises(EvaluationError, match="no committed"):
        store.select(run.pin.run_id)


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
        "S07-1",
        "S08-1",
    }


def test_optional_coaching_failure_carries_warning(
    offline: tuple[RunWorkspace, EvaluationContext],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from platform_core.modules.evaluation import orchestration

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
            "S07": [_modify(_pass_verification)],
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
    store, _ = offline
    result = CliRunner().invoke(
        app,
        [
            "trace",
            "--run",
            run.pin.run_id,
            "--criterion",
            "PU01",
            "--framework-path",
            str(FRAMEWORK),
            "--workspace",
            str(store.root),
        ],
    )
    assert result.exit_code == 0, result.exception
    trace = json.loads(result.stdout)
    assert trace["rating"]["rating"] == 1 and trace["rating"]["rationale"]
    assert trace["anchor"]["id"] == "PU01-L1" and trace["anchor"]["condition"]
    (cited,) = trace["evidence"]
    assert cited["relationship"] == "SUPPORT"
    assert cited["proposal"]["quote"] == "PostgreSQL"
    assert cited["source"]["original_message_id"] == "M001"
    assert cited["source"]["end_byte"] - cited["source"]["start_byte"] == len(b"PostgreSQL")
    assert cited["semantic_verdict"]["claim_support"] == "SUPPORTED"
    assert any(row["error_code"] == "INVALID_QUOTE" for row in trace["attempts"])
    assert trace["run"]["result_hash"] == run.result_hash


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


def test_response_returned_after_request_deadline_is_rejected(
    offline: tuple[RunWorkspace, EvaluationContext],
) -> None:
    async def late_response(request: StageRequest) -> StageResponse:
        try:
            await asyncio.sleep(1)
        except asyncio.CancelledError:
            return await FakeClient().generate(request)
        raise AssertionError("The short timeout should have fired.")

    failed = _evaluate(
        offline,
        FakeClient({"S01": [late_response]}),
        request_timeout=0.02,
        max_attempts=1,
    )
    assert failed.status == "FAILED" and failed.error_code == "TIMEOUT"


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


def test_replacing_approval_between_provider_calls_blocks_following_stage(
    offline: tuple[RunWorkspace, EvaluationContext],
) -> None:
    store, sample = offline
    data = load_input(FIXTURE, "reg-001").model_dump(mode="json")
    data["conversation"].update(synthetic=False, conversation_id="personal-fixture")
    data["task"].update(
        synthetic=False, conversation_id="personal-fixture", task_id="fake-personal"
    )
    original, original_aliases = prepare_task(CanonicalTaskInput.model_validate(data))
    store.tasks.save(original, original_aliases)
    data["task"]["goal"] = "Review the revised requirements."
    revised, revised_aliases = prepare_task(CanonicalTaskInput.model_validate(data))
    store.tasks.save(revised, revised_aliases)

    def approve(snapshot: TaskSnapshot) -> Approval:
        return store.tasks.review(
            task_id="fake-personal",
            revision_id=snapshot.task_revision_id,
            snapshot_hash=snapshot.snapshot_hash,
            reviewer_id="reviewer",
            reason="Reviewed the preview.",
            approve=True,
            confirm_scope=True,
        )

    approval = approve(original)

    async def replace_approval(request: StageRequest) -> StageResponse:
        approve(revised)
        return await FakeClient().generate(request)

    async def unexpected(_request: StageRequest) -> StageResponse:
        pytest.fail("Provider must not receive a task with a superseded approval.")

    run = _evaluate(
        (store, EvaluationContext(original, original_aliases, sample.framework, approval)),
        FakeClient({"S01": [replace_approval], "S02": [unexpected]}),
    )
    assert run.status == "INCOMPLETE" and run.error_code == "APPROVAL_REQUIRED"
    assert [attempt.stage for attempt in run.attempts if attempt.reserved_tokens] == ["S01"]
    assert not (store.runs / run.pin.run_id / "result.json").exists()


@pytest.mark.parametrize("stage", ["S01", "S07"])
def test_cancellation_closes_client_and_never_commits(
    offline: tuple[RunWorkspace, EvaluationContext],
    stage: str,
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

        evaluator = EvaluationOrchestrator(EvaluationConfig(), Client({stage: [pause]}), store)
        job = asyncio.create_task(evaluator.evaluate(context, run_id="cancelled-run"))
        await started.wait()
        with pytest.raises(EvaluationError) as error:
            store.recover("cancelled-run")
        assert error.value.code == "RUN_ACTIVE"
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job
        assert closed.is_set()

    asyncio.run(run())
    directory = store.runs / "cancelled-run"
    assert json.loads((directory / "manifest.json").read_bytes())["status"] == "CANCELLED"
    assert not (directory / "result.json").exists()
    assert store.recover("cancelled-run").status == "CANCELLED"


def test_recover_closes_orphaned_commit_without_publishing(
    offline: tuple[RunWorkspace, EvaluationContext],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store, context = offline

    class SimulatedExit(BaseException):
        pass

    def interrupted(manifest: RunManifest, artifact: FinalArtifact) -> RunManifest:
        (store.runs / manifest.pin.run_id / "result.json").write_bytes(
            canonical_bytes(artifact.payload())
        )
        raise SimulatedExit

    monkeypatch.setattr(store, "commit", interrupted)
    evaluator = EvaluationOrchestrator(EvaluationConfig(), FakeClient(), store)
    with pytest.raises(SimulatedExit):
        asyncio.run(evaluator.evaluate(context, run_id="interrupted-run"))
    with pytest.raises(EvaluationError, match="no committed"):
        store.load("interrupted-run")
    recovered = store.recover("interrupted-run")
    assert recovered.status == "INCOMPLETE" and recovered.error_code == "RUN_INTERRUPTED"
    assert recovered.attempts[-1].stage == "S11" and recovered.attempts[-1].status == "FAILED"
    assert store.recover("interrupted-run") == recovered
    with pytest.raises(EvaluationError, match="no committed"):
        store.select("interrupted-run")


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


@pytest.mark.parametrize(
    "kind",
    ["score", "risk_report", "coaching", "rating", "verification", "resolved_evidence"],
)
def test_commit_rejects_result_that_differs_from_validated_stages(
    offline: tuple[RunWorkspace, EvaluationContext],
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    store, _ = offline
    original = store.commit

    def substitute(manifest: RunManifest, artifact: FinalArtifact) -> RunManifest:
        if kind == "score":
            artifact = artifact.model_copy(update={"score": {**artifact.score, "display": "100.0"}})
        elif kind == "risk_report":
            artifact = artifact.model_copy(update={"risk_report": {"screens": [], "findings": []}})
        elif kind == "coaching":
            artifact = artifact.model_copy(update={"coaching": ()})
        elif kind == "rating":
            row, *others = artifact.judge.ratings
            judge = artifact.judge.model_copy(
                update={
                    "ratings": (
                        row.model_copy(update={"rationale": "A substituted rationale."}),
                        *others,
                    ),
                }
            )
            artifact = artifact.model_copy(update={"judge": judge})
        elif kind == "verification":
            assert artifact.verification is not None
            artifact = artifact.model_copy(
                update={
                    "verification": artifact.verification.model_copy(
                        update={"judge_hash": "0" * 64}
                    ),
                }
            )
        else:
            artifact = artifact.model_copy(
                update={"resolved_evidence": ({"evidence_id": "tampered"},)}
            )
        # Simulate corruption before S11 starts. Its own hash is still consistent.
        last = manifest.attempts[-1].model_copy(update={"input_hash": digest(artifact.payload())})
        manifest = manifest.model_copy(update={"attempts": (*manifest.attempts[:-1], last)})
        store.update(manifest)
        return original(manifest, artifact)

    monkeypatch.setattr(store, "commit", substitute)
    run = _evaluate(offline, FakeClient())
    assert run.status == "INCOMPLETE" and run.error_code == "PERSIST_FAILED"
    assert not (store.runs / run.pin.run_id / "result.json").exists()
    with pytest.raises(EvaluationError, match="no committed"):
        store.select(run.pin.run_id)


@pytest.mark.parametrize("tamper", ["stage_output", "unrecovered_stage"])
def test_corrupted_stage_ledger_blocks_export_and_trace(
    offline: tuple[RunWorkspace, EvaluationContext],
    tamper: str,
) -> None:
    store, _ = offline
    run = _evaluate(offline, FakeClient())
    assert run.status == "COMPLETED"
    directory = store.runs / run.pin.run_id
    if tamper == "stage_output":
        ledger = directory / "stage-outputs.json"
        payload = json.loads(ledger.read_bytes())
        payload["attempts"]["S06-1"]["ratings"][0]["rationale"] = "Tampered rationale."
    else:
        ledger = directory / "manifest.json"
        payload = json.loads(ledger.read_bytes())
        prior = next(row for row in payload["attempts"] if row["stage"] == "S07")
        failure = {**prior, "index": 2, "status": "FAILED", "error_code": "RATING_CONTRACT_INVALID"}
        payload["attempts"].insert(-1, failure)
    ledger.write_bytes(canonical_bytes(payload))
    common = ["--run", run.pin.run_id, "--workspace", str(store.root)]
    for command in (
        ["export", *common],
        ["trace", *common, "--criterion", "PU01", "--framework-path", str(FRAMEWORK)],
    ):
        result = CliRunner().invoke(app, command)
        assert result.exit_code == 4 and not result.stdout
        assert json.loads(result.stderr)["code"] == "PERSIST_FAILED"


def test_unexpected_scoring_failure_is_terminal_and_safe(
    offline: tuple[RunWorkspace, EvaluationContext],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from platform_core.modules.evaluation import orchestration

    def fail(*_args: object) -> None:
        raise RuntimeError("private error details")

    monkeypatch.setattr(orchestration, "score_task", fail)
    run = _evaluate(offline, FakeClient())
    assert run.status == "INCOMPLETE" and run.error_code == "INTERNAL_ERROR"
    assert run.attempts[-1].stage == "S09" and run.attempts[-1].status == "FAILED"
    directory = offline[0].runs / run.pin.run_id
    assert not (directory / "result.json").exists()
    assert "private error details" not in (directory / "manifest.json").read_text(encoding="utf-8")


def test_profile_selection_cannot_point_at_another_configuration(
    offline: tuple[RunWorkspace, EvaluationContext],
) -> None:
    store, _ = offline
    first = _evaluate(offline, FakeClient())
    second = _evaluate(offline, FakeClient(), max_attempts=2)
    store.select(first.pin.run_id)
    selection = json.loads(store.selections.read_bytes())
    next(iter(selection["records"].values()))["run_id"] = second.pin.run_id
    store.selections.write_bytes(canonical_bytes(selection))
    with pytest.raises(EvaluationError, match="does not match its run"):
        store.selected(first.pin.config_fingerprint)


def test_previous_artifact_without_verification_remains_readable(
    offline: tuple[RunWorkspace, EvaluationContext],
) -> None:
    store, _ = offline
    run = _evaluate(offline, FakeClient())
    directory = store.runs / run.pin.run_id
    result = directory / "result.json"
    payload = json.loads(result.read_bytes())
    del payload["verification"]
    result.write_bytes(canonical_bytes(payload))
    manifest = directory / "manifest.json"
    saved = json.loads(manifest.read_bytes())
    saved["pipeline_version"] = "1.0.1"
    for attempt in saved["attempts"]:
        if attempt["stage"] == "S09":
            attempt["output_hash"] = digest(payload["score"])
    saved["result_hash"] = digest(payload)
    saved["attempts"][-1].update(input_hash=saved["result_hash"], output_hash=saved["result_hash"])
    manifest.write_bytes(canonical_bytes(saved))
    assert store.load(run.pin.run_id)[1].verification is None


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
