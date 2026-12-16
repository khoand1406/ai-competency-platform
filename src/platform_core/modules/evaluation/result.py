"""The in-memory acceptance boundary used by offline scoring."""

from __future__ import annotations

from dataclasses import InitVar, dataclass, replace

from platform_core.domain.models.evaluation import ApplicabilityDecision, RunPin, SemanticVerdict
from platform_core.domain.models.rating import CriterionRating
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evidence.validation import (
    EvidenceBatch,
    aliases_for,
    check_run_pin,
    validate_evidence,
    validate_semantics,
)
from platform_core.modules.framework.registry import FrameworkSnapshot
from platform_core.modules.judge.validation import AcceptedRating, validate_ratings
from platform_core.modules.risk.screening import (
    RiskObservation,
    RiskReport,
    RiskReview,
    review_finding,
    screen_risks,
)
from platform_core.modules.task.models import AliasMap, Approval, TaskSnapshot

_VALIDATED = object()


@dataclass(frozen=True, slots=True)
class AcceptedResult:
    """An immutable result issued by the offline final validator."""

    run: RunPin
    task: TaskSnapshot
    evidence: EvidenceBatch
    semantic_verdicts: tuple[SemanticVerdict, ...]
    applicability: tuple[ApplicabilityDecision, ...]
    ratings: tuple[AcceptedRating, ...]
    risk: RiskReport
    _validation: InitVar[object]

    def __post_init__(self, _validation: object) -> None:
        if _validation is not _VALIDATED:
            raise TypeError("AcceptedResult must be issued by the final validator.")

    def with_risk_review(
        self, finding_id: str, review: RiskReview, framework: FrameworkSnapshot
    ) -> AcceptedResult:
        check_run_pin(self.run, self.task, framework)
        return replace(
            self,
            risk=review_finding(self.risk, finding_id, review, framework),
            _validation=_VALIDATED,
        )


def pin_run(
    run_id: str, task: TaskSnapshot, framework: FrameworkSnapshot, config_fingerprint: str
) -> RunPin:
    return RunPin(
        run_id=run_id,
        task_revision_id=task.task_revision_id,
        input_sha256=task.snapshot_hash,
        framework_sha256=framework.config_sha256,
        schema_sha256=framework.schema_sha256,
        framework_version=framework.framework_version,
        rubric_version=framework.rubric_version,
        config_fingerprint=config_fingerprint,
    )


def validate_result(
    task: TaskSnapshot,
    alias_map: AliasMap,
    framework: FrameworkSnapshot,
    evidence: EvidenceBatch,
    *,
    applicability: tuple[ApplicabilityDecision, ...],
    verdicts: tuple[SemanticVerdict, ...],
    ratings: tuple[CriterionRating, ...],
    risks: tuple[RiskObservation, ...] = (),
    approval: Approval | None = None,
) -> AcceptedResult:
    """Accept only consistent outputs. No model, storage or publication occurs here."""
    if task.content.privacy_status != "PENDING" or (
        not task.content.task.synthetic and (approval is None or not approval.allows(task))
    ):
        raise EvaluationError("APPROVAL_REQUIRED", "A cleared, approved task revision is required.")
    verified = validate_evidence(
        evidence.run, task, alias_map, framework, tuple(item.proposal for item in evidence.items)
    )
    if verified != evidence:
        raise EvaluationError(
            "INVALID_REFERENCE", "Evidence batch does not match its pinned source."
        )
    decided = validate_semantics(verified, verdicts, framework)
    rated = validate_ratings(
        task,
        framework,
        applicability,
        ratings,
        frozenset(aliases_for(task, alias_map)),
        verified,
        decided,
    )
    risk = screen_risks(
        task.content.task.task_id, task.task_key, framework, verified, decided, risks
    )
    return AcceptedResult(
        verified.run, task, verified, verdicts, applicability, rated, risk, _VALIDATED
    )
