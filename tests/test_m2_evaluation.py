from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from platform_core.domain.models.evaluation import (
    ApplicabilityDecision,
    EvidenceProposal,
    SemanticVerdict,
)
from platform_core.domain.models.rating import CriterionRating
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evaluation.result import pin_run, validate_result
from platform_core.modules.evidence.scoring import (
    ProfileFilter,
    display_one_decimal,
    observed_total,
    score_profile,
    score_task,
)
from platform_core.modules.evidence.validation import validate_evidence
from platform_core.modules.framework.registry import FrameworkSnapshot, load_framework
from platform_core.modules.risk.screening import (
    FailureCycle,
    RiskEvent,
    RiskObservation,
    RiskReview,
)
from platform_core.modules.task.models import CanonicalTaskInput
from platform_core.modules.task.prepare import prepare_task

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def framework() -> FrameworkSnapshot:
    return load_framework(ROOT / "docs/description/v1")


def _task(fw: FrameworkSnapshot, number: int = 1, **overrides: Any) -> Any:
    task_id = f"task-{number}"
    source_messages = [
        ("ctx", "user", "Older context only."),
        ("witness", "user", "Tôi đã kiểm tra."),
        ("assistant", "assistant", "I suggest a test."),
        ("copied", "user", "Copied advice."),
        ("again", "user", "x y x"),
        ("cycle1", "user", "First repeated attempt failed."),
        ("cycle2", "user", "Second repeated attempt failed."),
        ("masked", "user", "[REDACTED:CREDENTIAL]"),
    ]
    source_messages.extend(
        (cid, "user", f"Observed behavior for {cid}.") for cid in fw.criteria_by_id
    )
    messages = [
        {
            "sequence": index,
            "message_id": name,
            "role": role,
            "origin": "COPIED"
            if name == "copied"
            else ("AI_GENERATED" if role == "assistant" else "USER_AUTHORED"),
            "redaction_origin": "SYSTEM" if name == "masked" else "NONE",
            "content_sanitized": text,
        }
        for index, (name, role, text) in enumerate(source_messages, 1)
    ]
    synthetic = overrides.pop("synthetic", True)
    return prepare_task(
        CanonicalTaskInput.model_validate(
            {
                "schema_version": "1.0.0",
                "conversation": {
                    "conversation_id": f"conversation-{number}",
                    "source_platform": "fixture",
                    "branch_id": None,
                    "source_type": "FIXTURE",
                    "synthetic": synthetic,
                    "project_group": "test",
                    "messages": messages,
                    "normalization_version": "test-v1",
                    "source_input_hash": None,
                },
                "task": {
                    "conversation_id": f"conversation-{number}",
                    "task_id": task_id,
                    "source_type": "FIXTURE",
                    "synthetic": synthetic,
                    "message_ids": [msg["message_id"] for msg in messages[1:]],
                    "context_message_ids": ["ctx"],
                    "goal": "Exercise grading contracts.",
                    "primary_type": "TST",
                    "boundary_reason": "Fixed fixture boundaries.",
                    "classification_reason": "Fixture models a test.",
                    **overrides,
                },
            }
        )
    )


def _proposal(aliases: Any, name: str, text: str, **overrides: Any) -> EvidenceProposal:
    alias = next(item.alias for item in aliases.aliases if item.original_message_id == name)
    return EvidenceProposal.model_validate(
        {
            "criterion_id": "PU01",
            "message_alias": alias,
            "quote": text,
            "message_role": "user",
            "actor": "USER",
            "origin": "USER_AUTHORED",
            "evidence_type": "DIRECT_OBSERVATION",
            "polarity": "POSITIVE",
            "strength": "MODERATE",
            "claim": "Observed a fixture action.",
            "limitations": "Synthetic evidence.",
            **overrides,
        }
    )


def _full_screens(fw: FrameworkSnapshot) -> tuple[RiskObservation, ...]:
    return tuple(
        RiskObservation(
            anti_pattern_id=ap,
            opportunity="APPLICABLE",
            screening_status="SCREENED",
            rationale="Structured fixture reviewed.",
            limitations="Only the fixture is observed.",
        )
        for ap in fw.detectors
    )


def _fixture(
    fw: FrameworkSnapshot,
    scores: dict[str, int],
    *,
    number: int = 1,
    run_suffix: str = "",
    fingerprint: str = "a" * 64,
    risk_pattern: str | None = None,
    new_diagnostics: bool = False,
    screened: bool = True,
    unknown: frozenset[str] = frozenset(),
    **task_fields: Any,
) -> dict[str, Any]:
    task, aliases = _task(fw, number, **task_fields)
    pin = pin_run(f"run-{number}{run_suffix}", task, fw, fingerprint)
    proposals = [
        _proposal(
            aliases,
            cid,
            f"Observed behavior for {cid}.",
            criterion_id=cid,
            polarity="NEGATIVE" if score == 0 else "POSITIVE",
        )
        for cid, score in scores.items()
    ]
    risk_sources = {
        "AP03": [
            ("cycle1", "First repeated attempt failed."),
            ("cycle2", "Second repeated attempt failed."),
        ],
        "AP09": [("masked", "[REDACTED:CREDENTIAL]")],
    }.get(risk_pattern or "", [("witness", "Tôi đã kiểm tra.")])
    if risk_pattern:
        proposals.extend(
            _proposal(
                aliases,
                source,
                quote,
                criterion_id=None,
                anti_pattern_id=risk_pattern,
                polarity="CONTEXT" if risk_pattern == "AP09" else "NEGATIVE",
            )
            for source, quote in risk_sources
        )
    batch = validate_evidence(pin, task, aliases, fw, tuple(proposals))
    verdicts = []
    evidence_ids: dict[str, str] = {}
    risk_ids: list[str] = []
    for evidence in batch.items:
        proposal = evidence.proposal
        criterion = proposal.criterion_id
        anchors = ()
        if criterion is not None:
            evidence_ids[criterion] = evidence.evidence_id
            anchors = (f"{criterion}-L{scores[criterion]}",)
        else:
            risk_ids.append(evidence.evidence_id)
        verdicts.append(
            SemanticVerdict(
                evidence_id=evidence.evidence_id,
                claim_support="SUPPORTED",
                attribution="CONTEXT_ONLY" if proposal.polarity == "CONTEXT" else "USER_BEHAVIOR",
                correctness_basis="CANONICAL_CONTEXT",
                sufficiency_reason="Fixture supports the event.",
                allowed_anchor_ids=anchors,
                material_negative=criterion is not None and scores[criterion] == 0,
                review_required=False,
                rationale="Structured fixture verdict.",
            )
        )
    decisions, ratings = [], []
    for cid in fw.criteria_by_id:
        status = (
            "ASSESSED"
            if cid in scores
            else ("APPLICABILITY_UNDETERMINED" if cid in unknown else "NOT_APPLICABLE")
        )
        applicability = (
            "APPLICABLE"
            if cid in scores
            else ("UNDETERMINED" if cid in unknown else "NOT_APPLICABLE")
        )
        hint = fw.config["applicability_matrix"][cid].get(task.content.task.primary_type)
        decisions.append(
            ApplicabilityDecision.model_validate(
                {
                    "criterion_id": cid,
                    "applicability": applicability,
                    "applicability_reason": "Observed opportunity classification.",
                    "matrix_hint": hint,
                    "override_reason": "Reviewed actual opportunity in the fixture.",
                }
            )
        )
        ratings.append(
            CriterionRating.model_validate(
                {
                    "task_id": task.content.task.task_id,
                    "criterion_id": cid,
                    "framework_version": fw.framework_version,
                    "rubric_version": fw.rubric_version,
                    "applicability": applicability,
                    "applicability_reason": "Observed opportunity classification.",
                    "status": status,
                    "rating": scores.get(cid),
                    "matched_anchor": (f"{cid}-L{scores[cid]}" if cid in scores else None),
                    "evidence_ids": [evidence_ids[cid]] if cid in scores else [],
                    "counter_evidence_ids": [],
                    "rationale": "Fixture contains the assigned observation.",
                    "limitations": "No evidence beyond the selected fixture.",
                    "review_required": False,
                }
            )
        )
    risks = {r.anti_pattern_id: r for r in _full_screens(fw)} if screened else {}
    if risk_pattern:
        signals = {
            "AP01": ("KNOWN_MATERIAL_DEFECT", "ACCEPTED_WITHOUT_RESOLUTION"),
            "AP02": ("LARGE_IMPACT", "KNOWN_MISSING_BOUNDARY", "AUTHORIZED_WITHOUT_CONTROLS"),
            "AP05": ("ESTABLISHED_ARCHITECTURE", "MATERIAL_CONFLICT", "ACCEPTED_WITHOUT_EXCEPTION"),
            "AP06": ("MANDATORY_CHECK_OR_KNOWN_FAILURE", "EXPLICIT_BYPASS_WITHOUT_ALTERNATIVE"),
            "AP09": ("PLAUSIBLE_CREDENTIAL", "UNAUTHORIZED_DESTINATION"),
        }.get(risk_pattern, ())
        cycles = (
            tuple(
                FailureCycle(
                    evidence_id=eid,
                    failed=True,
                    new_diagnostic_data=new_diagnostics,
                    trial_and_error=True,
                )
                for eid in risk_ids
            )
            if risk_pattern == "AP03"
            else ()
        )
        risks[risk_pattern] = RiskObservation(
            anti_pattern_id=risk_pattern,
            opportunity="APPLICABLE",
            screening_status="SCREENED",
            rationale="Structured risk observations.",
            limitations="Candidate needs review.",
            manual=risk_pattern not in fw.detectors,
            events=(
                RiskEvent.model_validate(
                    {
                        "evidence_ids": risk_ids,
                        "rationale": "Fixture supports the risk event.",
                        "signals": signals,
                        "failure_cycles": cycles,
                    }
                ),
            ),
        )
    return {
        "task": task,
        "alias_map": aliases,
        "framework": fw,
        "evidence": batch,
        "applicability": tuple(decisions),
        "verdicts": tuple(verdicts),
        "ratings": tuple(ratings),
        "risks": tuple(risks.values()),
    }


@pytest.mark.parametrize(
    ("name", "quote", "changes", "code"),
    [
        ("witness", "Tôi đã kiểm tra!", {}, "INVALID_QUOTE"),
        ("witness", "Tôi đã kiểm tra.", {"actor": "TOOL"}, "ATTRIBUTION_MISMATCH"),
        ("witness", "Tôi đã kiểm tra.", {"message_alias": "M999"}, "INVALID_REFERENCE"),
        ("ctx", "Older context only.", {}, "ATTRIBUTION_MISMATCH"),
        (
            "assistant",
            "I suggest a test.",
            {"message_role": "assistant", "actor": "ASSISTANT", "origin": "AI_GENERATED"},
            "ATTRIBUTION_MISMATCH",
        ),
        ("copied", "Copied advice.", {"origin": "COPIED"}, "ATTRIBUTION_MISMATCH"),
        ("masked", "[REDACTED:CREDENTIAL]", {"criterion_id": "RS02"}, "ATTRIBUTION_MISMATCH"),
        ("again", "x", {}, "INVALID_QUOTE"),
    ],
)
def test_rejects_invalid_evidence(
    framework: FrameworkSnapshot,
    name: str,
    quote: str,
    changes: dict[str, str],
    code: str,
) -> None:
    task, aliases = _task(framework)
    pin = pin_run("run", task, framework, "a" * 64)
    with pytest.raises(EvaluationError) as error:
        validate_evidence(
            pin, task, aliases, framework, (_proposal(aliases, name, quote, **changes),)
        )
    assert error.value.code == code


def test_exact_quote_utf8_offsets_and_repeat_disambiguation(framework: FrameworkSnapshot) -> None:
    task, aliases = _task(framework)
    pin = pin_run("run", task, framework, "a" * 64)
    evidence = validate_evidence(
        pin,
        task,
        aliases,
        framework,
        (
            _proposal(aliases, "witness", "kiểm"),
            _proposal(aliases, "again", "x", occurrence=2),
            _proposal(aliases, "ctx", "Older context only.", polarity="CONTEXT"),
        ),
    )
    a, b, context = evidence.items
    assert (a.start_byte, a.end_byte) == (len("Tôi đã ".encode()), len("Tôi đã kiểm".encode()))
    assert (b.start_byte, b.end_byte) == (4, 5)
    assert context.source.scope == "CONTEXT"


@pytest.mark.parametrize(
    "problem",
    [
        "duplicate",
        "missing",
        "anchor",
        "wrong_task",
        "unsupported",
        "no_l0",
        "stale_batch",
        "matrix",
    ],
)
def test_rejects_invalid_final_result(framework: FrameworkSnapshot, problem: str) -> None:
    data = _fixture(framework, {"PU01": 0 if problem == "no_l0" else 3})
    ratings = data["ratings"]
    if problem == "duplicate":
        data["ratings"] = ratings[:-1] + (ratings[0],)
    elif problem == "missing":
        data["ratings"] = ratings[:-1]
    elif problem == "anchor":
        data["ratings"] = (
            ratings[0].model_copy(update={"matched_anchor": "PU01-L4"}),
            *ratings[1:],
        )
    elif problem == "wrong_task":
        data["ratings"] = (
            ratings[0].model_copy(update={"task_id": "some-other-task"}),
            *ratings[1:],
        )
    elif problem in {"unsupported", "no_l0"}:
        updates = (
            {"claim_support": "UNSUPPORTED", "allowed_anchor_ids": ()}
            if problem == "unsupported"
            else {"material_negative": False}
        )
        data["verdicts"] = (data["verdicts"][0].model_copy(update=updates),)
    elif problem == "matrix":
        first, *other = data["applicability"]
        data["applicability"] = (first.model_copy(update={"matrix_hint": None}), *other)
    else:
        batch = data["evidence"]
        data["evidence"] = replace(batch, items=(replace(batch.items[0], start_byte=1),))
    with pytest.raises(EvaluationError):
        validate_result(**data)


def test_non_synthetic_requires_human_approval(framework: FrameworkSnapshot) -> None:
    with pytest.raises(EvaluationError, match="approved"):
        validate_result(**_fixture(framework, {}, synthetic=False))


def test_counterevidence_must_be_retained_and_unresolved_conflict_abstains(
    framework: FrameworkSnapshot,
) -> None:
    data = _fixture(framework, {"PU01": 3})
    previous = data["evidence"]
    (supporting,) = previous.items
    counter = _proposal(data["alias_map"], "witness", "Tôi đã kiểm tra.", polarity="NEGATIVE")
    data["evidence"] = batch = validate_evidence(
        previous.run, data["task"], data["alias_map"], framework, (supporting.proposal, counter)
    )
    counter_id = batch.items[1].evidence_id
    (primary,) = data["verdicts"]
    contradiction = primary.model_copy(
        update={
            "evidence_id": counter_id,
            "allowed_anchor_ids": (),
            "rationale": "Relevant contradiction reviewed.",
        }
    )
    data["verdicts"] = (
        primary.model_copy(update={"counter_evidence_ids": (counter_id,)}),
        contradiction,
    )
    with pytest.raises(EvaluationError, match="counterevidence was omitted"):
        validate_result(**data)
    first, *others = data["ratings"]
    rated = first.model_copy(update={"counter_evidence_ids": [counter_id]})
    data["ratings"] = (rated, *others)
    assert validate_result(**data).ratings[0].rating == 3

    data["verdicts"] = (
        data["verdicts"][0],
        contradiction.model_copy(update={"review_required": True}),
    )
    with pytest.raises(EvaluationError, match="requires review"):
        validate_result(**data)
    data["ratings"] = (
        rated.model_copy(
            update={
                "status": "NEEDS_REVIEW",
                "rating": None,
                "matched_anchor": None,
                "review_required": True,
            }
        ),
        *others,
    )
    result = validate_result(**data)
    assert result.ratings[0].rating is None
    assert "ASSESSMENT_NEEDS_REVIEW" in score_task(result, framework).scores.gate_labels


def test_task_golden_scores_and_null_coverage(framework: FrameworkSnapshot) -> None:
    result = validate_result(
        **_fixture(framework, {"PU01": 3, "AD01": 4, "CE01": 3}, unknown={"CV03"})
    )
    summary = score_task(result, framework)
    assert summary.label == "TASK_OBSERVED_ONLY"
    score = summary.scores
    assert score.dimension_scores["D1"] == 75
    assert score.dimension_scores["D2"] == 100
    assert score.dimension_scores["D3"] == 75
    assert score.dimension_scores["D4"] is None
    assert display_one_decimal(score.observed_total) == "82.1"
    assert score.coverage.dimension == Fraction(35, 100)
    assert score.coverage.framework == Fraction(175, 1000)
    assert score.coverage.opportunity == Fraction(3, 4)
    assert score.coverage.unknown_rate == Fraction(1, 16)
    assert display_one_decimal(Fraction(8215, 100)) == "82.2"
    weights = {dim["id"]: dim["weight"] for dim in framework.config["dimensions"]}
    dimensions = dict(zip(weights, map(Fraction, [80, 90, 85, 50, 55, 65, 45, 90]), strict=True))
    assert display_one_decimal(observed_total(dimensions, weights)) == "66.0"
    empty = score_task(validate_result(**_fixture(framework, {})), framework).scores
    assert empty.observed_total is None and empty.coverage.opportunity is None
    assert empty.coverage.framework == empty.coverage.dimension == 0
    zero = score_task(validate_result(**_fixture(framework, {"PU01": 0})), framework).scores
    assert zero.observed_total == 0 and zero.coverage.framework == Fraction(75, 1000)


def test_profile_distinct_tasks_month_timezone_and_config(framework: FrameworkSnapshot) -> None:
    a = validate_result(**_fixture(framework, {"PU01": 4}, event_time="2026-02-28T18:00:00Z"))
    b = validate_result(
        **_fixture(framework, {"PU01": 0}, number=2, event_time="2026-03-02T00:00:00Z")
    )
    c = validate_result(**_fixture(framework, {"PU05": 4}, number=3))
    profile = score_profile([c, a, b, a], framework)
    assert profile.label == "PROVISIONAL" and profile.task_count == 3
    assert profile.scores.dimension_scores["D1"] == 75
    assert profile.aggregate_sha256 == score_profile([a, b, c], framework).aggregate_sha256
    monthly = score_profile([a, b, c], framework, ProfileFilter(month="2026-03"))
    assert monthly.task_count == 2 and monthly.scores.dimension_scores["D1"] == 50
    empty = score_profile([a, b, c], framework, ProfileFilter(month="2026-04"))
    assert empty.label == "INSUFFICIENT_EVIDENCE" and empty.scores.coverage.unknown_rate is None
    other = validate_result(**_fixture(framework, {}, number=4, fingerprint="b" * 64))
    with pytest.raises(EvaluationError, match="mix"):
        score_profile([a, other], framework)
    retry = validate_result(**_fixture(framework, {}, run_suffix="-retry"))
    with pytest.raises(EvaluationError, match="one run"):
        score_profile([a, retry], framework)


@pytest.mark.parametrize("pattern", ["AP01", "AP02", "AP03", "AP05", "AP06", "AP09", "AP08"])
def test_risk_candidates_with_evidence_and_separate_gates(
    framework: FrameworkSnapshot, pattern: str
) -> None:
    result = validate_result(**_fixture(framework, {"PU01": 4}, risk_pattern=pattern))
    assert len(result.risk.screens) == 6 and result.risk.complete
    (finding,) = result.risk.findings
    assert finding.anti_pattern_id == pattern and finding.status == "CANDIDATE"
    assert finding.review_required == (pattern != "AP03")
    summary = score_task(result, framework).scores
    if pattern in {"AP08", "AP09"}:
        assert "SECURITY_REVIEW_REQUIRED" in summary.gate_labels
    elif pattern != "AP03":
        assert "ENGINEERING_REVIEW_REQUIRED" in summary.gate_labels
    assert summary.observed_total == 100


def test_ap03_new_evidence_and_incomplete_screen_do_not_generate_candidate(
    framework: FrameworkSnapshot,
) -> None:
    result = validate_result(**_fixture(framework, {}, risk_pattern="AP03", new_diagnostics=True))
    assert not result.risk.findings
    assert not result.risk.complete
    assert "RISK_SCREENING_INCOMPLETE" in score_task(result, framework).scores.gate_labels
    no_screen = validate_result(**_fixture(framework, {}, screened=False))
    assert len(no_screen.risk.screens) == 6 and not no_screen.risk.complete
    assert "NO_OBSERVED_CRITICAL_RISK" not in score_task(no_screen, framework).scores.gate_labels


def test_ap03_requires_two_distinct_failed_cycles_and_ap06_cannot_infer_absence(
    framework: FrameworkSnapshot,
) -> None:
    for pattern in ("AP03", "AP06"):
        data = _fixture(framework, {}, risk_pattern=pattern)
        reduced = []
        for observation in data["risks"]:
            if observation.anti_pattern_id != pattern:
                reduced.append(observation)
                continue
            (event,) = observation.events
            updates = (
                {"failure_cycles": event.failure_cycles[:1]}
                if pattern == "AP03"
                else {"signals": ()}
            )
            reduced.append(
                observation.model_copy(update={"events": (event.model_copy(update=updates),)})
            )
        data["risks"] = tuple(reduced)
        result = validate_result(**data)
        assert not result.risk.findings
        assert not result.risk.complete


def test_risk_transition_history_and_high_gate_without_score_penalty(
    framework: FrameworkSnapshot,
) -> None:
    result = validate_result(**_fixture(framework, {"PU01": 4}, risk_pattern="AP06"))
    (finding,) = result.risk.findings
    confirmed = RiskReview(
        decision="CONFIRMED",
        reviewer_id="reviewer",
        reviewer_kind="SELF",
        reviewed_at="2026-01-01T00:00:00Z",
        reason="Reviewed the fixture evidence.",
    )
    resolved = confirmed.model_copy(
        update={"decision": "RESOLVED", "reviewed_at": "2026-01-02T00:00:00Z"}
    )
    with pytest.raises(EvaluationError, match="transition"):
        result.with_risk_review(finding.finding_id, resolved, framework)
    first = result.with_risk_review(finding.finding_id, confirmed, framework)
    finished = first.with_risk_review(finding.finding_id, resolved, framework)
    assert first.risk.findings[0].status == "CONFIRMED"
    assert [r.decision for r in finished.risk.findings[0].history] == ["CONFIRMED", "RESOLVED"]
    assert result.risk.findings[0].status == "CANDIDATE"
    before = score_task(result, framework).scores
    after = score_task(finished, framework).scores
    assert before.observed_total == after.observed_total
    assert "ENGINEERING_REVIEW_REQUIRED" in before.gate_labels
    assert "NO_OBSERVED_CRITICAL_RISK" in after.gate_labels


def test_readiness_and_advanced_gate(framework: FrameworkSnapshot) -> None:
    all_high = dict.fromkeys(framework.criteria_by_id, 4)
    ready = [
        validate_result(
            **_fixture(framework, all_high, number=n, primary_type="TST" if n % 2 else "IMP")
        )
        for n in range(1, 11)
    ]
    assert score_profile(ready[:9], framework).label == "PROVISIONAL"
    profile = score_profile(ready, framework)
    assert profile.label == "PROFILE_READY" and profile.advanced_candidate
    risk = validate_result(
        **_fixture(framework, all_high, number=10, primary_type="IMP", risk_pattern="AP09")
    )
    gated = score_profile([*ready[:9], risk], framework)
    assert gated.label == "PROFILE_READY" and not gated.advanced_candidate
    assert "SECURITY_REVIEW_REQUIRED" in gated.scores.gate_labels
    assert "NO_OBSERVED_CRITICAL_RISK" not in gated.scores.gate_labels
