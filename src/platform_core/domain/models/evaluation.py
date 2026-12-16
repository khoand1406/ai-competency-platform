"""Typed proposals and provenance for deterministic evaluation validation."""

from typing import Annotated, Literal

from pydantic import Field

from platform_core.domain.models.rating import Applicability
from platform_core.modules.task.models import (
    Array,
    Digest,
    NonBlank,
    OpaqueId,
    Origin,
    Role,
    TaskModel,
)

type MatrixHint = Literal["R", "C", "—"]
type Actor = Literal["USER", "ASSISTANT", "TOOL", "SYSTEM", "UNKNOWN"]
type Polarity = Literal["POSITIVE", "NEGATIVE", "CONTEXT"]
type EvidenceType = Literal[
    "DIRECT_OBSERVATION", "USER_REPORTED", "ARTIFACT_SUPPORTED", "EXTERNALLY_VERIFIED"
]
type Strength = Literal["WEAK", "MODERATE", "STRONG"]


class RunPin(TaskModel):
    run_id: OpaqueId
    task_revision_id: Digest
    input_sha256: Digest
    framework_sha256: Digest
    schema_sha256: Digest
    framework_version: NonBlank
    rubric_version: NonBlank
    config_fingerprint: Digest


class ApplicabilityDecision(TaskModel):
    criterion_id: OpaqueId
    applicability: Applicability
    applicability_reason: NonBlank
    matrix_hint: MatrixHint | None = None
    override_reason: NonBlank | None = None
    context_refs: Array[OpaqueId] = ()


class EvidenceProposal(TaskModel):
    criterion_id: OpaqueId | None = None
    anti_pattern_id: OpaqueId | None = None
    message_alias: OpaqueId
    quote: Annotated[str, Field(pattern=r"\S", max_length=8192)]
    occurrence: Annotated[int, Field(ge=1, le=10_000)] | None = None
    message_role: Role
    actor: Actor
    origin: Origin
    evidence_type: EvidenceType
    polarity: Polarity
    strength: Strength
    related_aliases: Array[OpaqueId] = ()
    claim: NonBlank
    limitations: str


class SemanticVerdict(TaskModel):
    evidence_id: OpaqueId
    claim_support: Literal["SUPPORTED", "UNSUPPORTED", "UNCERTAIN"]
    attribution: Literal["USER_BEHAVIOR", "CONTEXT_ONLY", "UNCERTAIN"]
    correctness_basis: Literal["CANONICAL_CONTEXT", "USER_REPORT", "ARTIFACT", "UNKNOWN"]
    counter_evidence_ids: Array[OpaqueId] = ()
    sufficiency_reason: NonBlank
    allowed_anchor_ids: Array[OpaqueId] = ()
    material_negative: bool = False
    review_required: bool
    rationale: NonBlank
