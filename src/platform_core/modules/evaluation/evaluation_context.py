"""Pinned input and structured stage outputs for evaluation."""

from dataclasses import dataclass
from typing import Literal

from platform_core.domain.models.evaluation import (
    ApplicabilityDecision,
    EvidenceProposal,
    SemanticVerdict,
)
from platform_core.domain.models.rating import Applicability, Rating, RatingStatus
from platform_core.modules.framework.registry import FrameworkSnapshot
from platform_core.modules.risk.screening import RiskObservation
from platform_core.modules.task.models import (
    AliasMap,
    Approval,
    Array,
    Completeness,
    Completion,
    Digest,
    NonBlank,
    OpaqueId,
    TaskModel,
    TaskSnapshot,
    TaskType,
)

type ProviderStage = Literal["S01", "S02", "S03", "S05", "S06", "S07", "S08"]
type Stage = Literal[
    "S00", "S01", "S02", "S03", "S04", "S05", "S06", "S07", "S08", "S09", "S10", "S11"
]


@dataclass(frozen=True, slots=True)
class EvaluationContext:
    task: TaskSnapshot
    alias_map: AliasMap
    framework: FrameworkSnapshot
    approval: Approval | None = None


class DelegationObservation(TaskModel):
    level: Rating | None
    evidence_aliases: Array[OpaqueId] = ()
    rationale: NonBlank


class TaskContext(TaskModel):
    primary_type: TaskType
    secondary_types: Array[TaskType] = ()
    completeness: Completeness
    completion: Completion
    completion_refs: Array[OpaqueId] = ()
    interaction_mode: Literal[
        "CONSULTATION", "CODE_GENERATION", "DEBUGGING", "AGENTIC_EXECUTION", "UNKNOWN"
    ]
    requested: DelegationObservation
    observed: DelegationObservation
    rationale: NonBlank


class ApplicabilityOutput(TaskModel):
    decisions: Array[ApplicabilityDecision]


class ExtractOutput(TaskModel):
    evidence: Array[EvidenceProposal]


class SemanticOutput(TaskModel):
    verdicts: Array[SemanticVerdict]


class ProposedRating(TaskModel):
    criterion_id: OpaqueId
    applicability: Applicability
    applicability_reason: NonBlank
    status: RatingStatus
    rating: Rating | None
    matched_anchor: str | None
    evidence_ids: Array[OpaqueId]
    counter_evidence_ids: Array[OpaqueId]
    rationale: NonBlank
    limitations: str
    review_required: bool


class JudgeOutput(TaskModel):
    ratings: Array[ProposedRating]


class RatingVerification(TaskModel):
    criterion_id: OpaqueId
    decision: Literal["PASS", "REVISE", "REVIEW"]
    rationale: NonBlank
    evidence_ids: Array[OpaqueId] = ()


class VerificationOutput(TaskModel):
    judge_hash: Digest
    decisions: Array[RatingVerification]


class RiskOutput(TaskModel):
    screens: Array[RiskObservation]


class CoachingItem(TaskModel):
    criterion_id: OpaqueId
    evidence_ids: Array[OpaqueId]
    action: NonBlank
    success_condition: NonBlank
