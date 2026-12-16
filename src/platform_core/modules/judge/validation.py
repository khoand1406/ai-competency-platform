"""Check full applicability and rating sets against resolved stage evidence."""

from dataclasses import dataclass

from pydantic import ValidationError

from platform_core.domain.models.evaluation import ApplicabilityDecision, SemanticVerdict
from platform_core.domain.models.rating import Applicability, CriterionRating, RatingStatus
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evidence.validation import (
    EvidenceBatch,
    ResolvedEvidence,
    check_safe_text,
)
from platform_core.modules.framework.registry import FrameworkSnapshot
from platform_core.modules.task.models import TaskSnapshot


@dataclass(frozen=True, slots=True)
class AcceptedRating:
    criterion_id: str
    applicability: Applicability
    applicability_reason: str
    status: RatingStatus
    rating: int | None
    matched_anchor: str | None
    evidence_ids: tuple[str, ...]
    counter_evidence_ids: tuple[str, ...]
    rationale: str
    limitations: str
    review_required: bool


def validate_applicability(
    task: TaskSnapshot,
    framework: FrameworkSnapshot,
    decisions: tuple[ApplicabilityDecision, ...],
    aliases: frozenset[str],
) -> dict[str, ApplicabilityDecision]:
    by_id = {row.criterion_id: row for row in decisions}
    if len(by_id) != len(decisions) or by_id.keys() != framework.criteria_by_id.keys():
        raise EvaluationError(
            "RATING_CONTRACT_INVALID", "Expected one applicability per active criterion."
        )
    matrix = framework.config["applicability_matrix"]
    for criterion, decision in by_id.items():
        check_safe_text(decision.applicability_reason, decision.override_reason or "")
        if not aliases >= set(decision.context_refs):
            raise EvaluationError("INVALID_REFERENCE", "Applicability refers to an unknown alias.")
        hint = matrix[criterion].get(task.content.task.primary_type)
        differs = (hint == "R" and decision.applicability != "APPLICABLE") or (
            hint == "—" and decision.applicability == "APPLICABLE"
        )
        if decision.matrix_hint != hint or (differs and not decision.override_reason):
            raise EvaluationError(
                "RATING_CONTRACT_INVALID", "Matrix hint or override reason is missing."
            )
    return by_id


def _rating_evidence(
    row: CriterionRating,
    evidence: dict[str, ResolvedEvidence],
    verdicts: dict[str, SemanticVerdict],
) -> None:
    references = row.evidence_ids + row.counter_evidence_ids
    if len(set(references)) != len(references) or any(
        ref not in evidence or evidence[ref].proposal.criterion_id != row.criterion_id
        for ref in references
    ):
        raise EvaluationError(
            "INVALID_REFERENCE", "Rating evidence must belong to its criterion and run."
        )
    if row.status != "ASSESSED":
        return
    polarity = "NEGATIVE" if row.rating == 0 else "POSITIVE"
    if any(
        evidence[ref].proposal.polarity != polarity
        or verdicts[ref].claim_support != "SUPPORTED"
        or verdicts[ref].attribution != "USER_BEHAVIOR"
        or verdicts[ref].review_required
        for ref in row.evidence_ids
    ):
        raise EvaluationError(
            "RATING_CONTRACT_INVALID", "Rating support is insufficient or unresolved."
        )
    if any(evidence[ref].proposal.polarity == polarity for ref in row.counter_evidence_ids):
        raise EvaluationError(
            "INVALID_REFERENCE", "Counterevidence polarity does not oppose the rating."
        )
    if not all(
        set(verdicts[ref].counter_evidence_ids) <= set(row.counter_evidence_ids)
        for ref in row.evidence_ids
    ):
        raise EvaluationError(
            "RATING_CONTRACT_INVALID", "Known counterevidence was omitted from the rating."
        )
    if not any(row.matched_anchor in verdicts[ref].allowed_anchor_ids for ref in row.evidence_ids):
        raise EvaluationError(
            "RATING_CONTRACT_INVALID", "No supported evidence meets the matched anchor."
        )
    if row.rating == 0 and not any(
        verdicts[ref].material_negative and row.matched_anchor in verdicts[ref].allowed_anchor_ids
        for ref in row.evidence_ids
    ):
        raise EvaluationError(
            "RATING_CONTRACT_INVALID", "Level zero requires material negative evidence."
        )
    if any(verdicts[ref].review_required for ref in row.counter_evidence_ids):
        raise EvaluationError(
            "RATING_CONTRACT_INVALID", "Unresolved counterevidence requires review."
        )


def validate_ratings(
    task: TaskSnapshot,
    framework: FrameworkSnapshot,
    decisions: tuple[ApplicabilityDecision, ...],
    ratings: tuple[CriterionRating, ...],
    aliases: frozenset[str],
    batch: EvidenceBatch,
    verdicts: dict[str, SemanticVerdict],
) -> tuple[AcceptedRating, ...]:
    by_decision = validate_applicability(task, framework, decisions, aliases)
    by_id = {row.criterion_id: row for row in ratings}
    if len(by_id) != len(ratings) or by_id.keys() != by_decision.keys():
        raise EvaluationError(
            "RATING_CONTRACT_INVALID", "Expected one rating per active criterion."
        )
    by_evidence = {item.evidence_id: item for item in batch.items}
    needing_review = {
        item.proposal.criterion_id
        for item in batch.items
        if verdicts[item.evidence_id].review_required
    }
    result = []
    for criterion in framework.criteria_by_id:
        try:
            row = CriterionRating.model_validate(by_id[criterion].model_dump())
        except ValidationError:
            raise EvaluationError(
                "RATING_CONTRACT_INVALID", "Invalid criterion rating fields."
            ) from None
        decision = by_decision[criterion]
        check_safe_text(row.rationale, row.limitations, row.applicability_reason)
        if (
            row.task_id != task.content.task.task_id
            or row.framework_version != framework.framework_version
            or row.rubric_version != framework.rubric_version
            or row.applicability != decision.applicability
            or row.applicability_reason != decision.applicability_reason
            or (
                row.matched_anchor is not None and row.matched_anchor not in framework.anchors_by_id
            )
        ):
            raise EvaluationError(
                "RATING_CONTRACT_INVALID", "Rating conflicts with the task, framework or decision."
            )
        if (
            criterion in needing_review
            and row.applicability != "NOT_APPLICABLE"
            and row.status != "NEEDS_REVIEW"
        ):
            raise EvaluationError(
                "RATING_CONTRACT_INVALID", "Unresolved semantic evidence requires review."
            )
        _rating_evidence(row, by_evidence, verdicts)
        result.append(
            AcceptedRating(
                criterion,
                row.applicability,
                row.applicability_reason,
                row.status,
                row.rating,
                row.matched_anchor,
                tuple(row.evidence_ids),
                tuple(row.counter_evidence_ids),
                row.rationale,
                row.limitations,
                row.review_required,
            )
        )
    return tuple(result)
