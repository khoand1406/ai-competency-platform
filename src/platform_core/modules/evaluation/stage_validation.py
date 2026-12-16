"""Validate stage-specific claims and prepare publishable output."""

from dataclasses import asdict
from fractions import Fraction
from typing import Any

from pydantic import ValidationError

from platform_core.domain.models.rating import CriterionRating
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evaluation.evaluation_context import (
    CoachingItem,
    EvaluationContext,
    JudgeOutput,
    TaskContext,
    VerificationOutput,
)
from platform_core.modules.evaluation.result import AcceptedResult
from platform_core.modules.evidence.scoring import ScoreSummary, display_one_decimal
from platform_core.modules.evidence.validation import EvidenceBatch, aliases_for, check_safe_text
from platform_core.modules.task.prepare import digest


def validate_context(context: EvaluationContext, output: TaskContext) -> TaskContext:
    task = context.task.content.task
    if (
        output.primary_type != task.primary_type
        or output.secondary_types != task.secondary_types
        or output.completeness != task.context_completeness
    ):
        raise EvaluationError(
            "OUTPUT_SCHEMA_INVALID", "Context cannot change reviewed task metadata."
        )
    active = {
        name: message
        for name, (alias, message) in aliases_for(context.task, context.alias_map).items()
        if alias.scope == "ACTIVE_TASK"
    }
    check_safe_text(output.rationale, output.requested.rationale, output.observed.rationale)
    for claim in (output.requested, output.observed):
        if bool(claim.evidence_aliases) != (claim.level is not None) or not active.keys() >= set(
            claim.evidence_aliases
        ):
            raise EvaluationError(
                "INVALID_REFERENCE", "Delegation requires references to active turns."
            )
        if claim.level == 0 and not any(
            active[ref].role == "user" and active[ref].origin == "USER_AUTHORED"
            for ref in claim.evidence_aliases
        ):
            raise EvaluationError(
                "ATTRIBUTION_MISMATCH", "Independent action requires an authored turn."
            )
    if (
        output.completion == "ARTIFACT_VERIFIED_COMPLETE"
        or not active.keys() >= set(output.completion_refs)
        or (
            output.completion == "USER_REPORTED_COMPLETE"
            and not any(
                active[ref].role == "user" and active[ref].origin == "USER_AUTHORED"
                for ref in output.completion_refs
            )
        )
    ):
        raise EvaluationError(
            "ATTRIBUTION_MISMATCH", "Completion is not supported by an offline source."
        )
    return output


def stamp_ratings(context: EvaluationContext, output: JudgeOutput) -> tuple[CriterionRating, ...]:
    try:
        return tuple(
            CriterionRating.model_validate(
                {
                    **row.model_dump(mode="json"),
                    "task_id": context.task.content.task.task_id,
                    "framework_version": context.framework.framework_version,
                    "rubric_version": context.framework.rubric_version,
                }
            )
            for row in output.ratings
        )
    except ValidationError:
        raise EvaluationError(
            "RATING_CONTRACT_INVALID", "Judge returned an invalid rating."
        ) from None


def validate_verification(
    judge: JudgeOutput,
    batch: EvidenceBatch,
    output: VerificationOutput,
) -> VerificationOutput:
    if output.judge_hash != digest(judge.model_dump(mode="json")):
        raise EvaluationError("INVALID_REFERENCE", "Verifier referred to a stale rating proposal.")
    ratings = {row.criterion_id: row for row in judge.ratings}
    decisions = {row.criterion_id: row for row in output.decisions}
    if len(decisions) != len(output.decisions) or decisions.keys() != ratings.keys():
        raise EvaluationError(
            "RATING_CONTRACT_INVALID", "Verifier must review every criterion once."
        )
    targets = {item.evidence_id: item.proposal.criterion_id for item in batch.items}
    for row in output.decisions:
        check_safe_text(row.rationale)
        rating = ratings[row.criterion_id]
        if len(set(row.evidence_ids)) != len(row.evidence_ids) or any(
            targets.get(eid) != row.criterion_id for eid in row.evidence_ids
        ):
            raise EvaluationError(
                "INVALID_REFERENCE", "Verifier cited evidence from another criterion."
            )
        if row.decision == "PASS" and not (
            set(rating.evidence_ids) | set(rating.counter_evidence_ids)
        ) <= set(row.evidence_ids):
            raise EvaluationError("RATING_CONTRACT_INVALID", "Verifier omitted cited evidence.")
        if row.decision == "REVIEW" and rating.applicability == "NOT_APPLICABLE":
            raise EvaluationError(
                "RATING_CONTRACT_INVALID", "Review requires a possible opportunity."
            )
    return output


def resolved_evidence_data(batch: EvidenceBatch) -> tuple[dict[str, Any], ...]:
    return tuple(
        {
            "evidence_id": item.evidence_id,
            "original_message_id": item.source.original_message_id,
            "start_byte": item.start_byte,
            "end_byte": item.end_byte,
            "scope": item.source.scope,
            "source_representation": item.source_representation,
        }
        for item in batch.items
    )


def evidence_projection(batch: EvidenceBatch) -> list[dict[str, Any]]:
    return [
        {"evidence_id": item.evidence_id, **item.proposal.model_dump(mode="json")}
        for item in batch.items
    ]


def coach(result: AcceptedResult) -> tuple[CoachingItem, ...]:
    items = []
    for row in result.ratings:
        if row.rating is not None and row.rating <= 1:
            items.append(
                CoachingItem(
                    criterion_id=row.criterion_id,
                    evidence_ids=row.evidence_ids,
                    action="Revisit the cited behavior and add a concrete verification step.",
                    success_condition="Record the check and compare actual and expected outcomes.",
                )
            )
        elif row.status in {"INSUFFICIENT_EVIDENCE", "APPLICABILITY_UNDETERMINED"}:
            items.append(
                CoachingItem(
                    criterion_id=row.criterion_id,
                    evidence_ids=(),
                    action="Record an observable example of this criterion on a future task.",
                    success_condition="Keep the context, action and observed result together.",
                )
            )
        if len(items) == 3:
            break
    return tuple(items)


def _ratio(value: Fraction | None) -> dict[str, int] | None:
    return (
        {"numerator": value.numerator, "denominator": value.denominator}
        if value is not None
        else None
    )


def score_data(scores: ScoreSummary) -> dict[str, Any]:
    coverage = scores.coverage
    return {
        "observed_total": _ratio(scores.observed_total),
        "display": display_one_decimal(scores.observed_total),
        "dimension_scores": {dim: _ratio(value) for dim, value in scores.dimension_scores.items()},
        "coverage": {
            "dimension": _ratio(coverage.dimension),
            "framework": _ratio(coverage.framework),
            "opportunity": _ratio(coverage.opportunity),
            "unknown_rate": _ratio(coverage.unknown_rate),
            "assessed_pairs": coverage.assessed_pairs,
            "opportunity_pairs": coverage.opportunity_pairs,
            "total_pairs": coverage.total_pairs,
        },
        "criterion_support": dict(scores.criterion_support),
        "dimension_task_support": dict(scores.dimension_task_support),
        "gate_labels": sorted(scores.gate_labels),
    }


def risk_data(result: AcceptedResult) -> dict[str, Any]:
    return {
        "screens": [asdict(item) for item in result.risk.screens],
        "findings": [
            {**asdict(item), "history": [review.model_dump(mode="json") for review in item.history]}
            for item in result.risk.findings
        ],
    }
