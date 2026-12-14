"""The v1 criterion rating wire contract from SDS §5.4."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

type Applicability = Literal["APPLICABLE", "NOT_APPLICABLE", "UNDETERMINED"]
type RatingStatus = Literal[
    "ASSESSED",
    "INSUFFICIENT_EVIDENCE",
    "NOT_APPLICABLE",
    "APPLICABILITY_UNDETERMINED",
    "NEEDS_REVIEW",
]
NonBlank = Annotated[str, Field(pattern=r"\S")]
Rating = Annotated[int, Field(ge=0, le=4)]

STATUS_CONTRACT: tuple[tuple[Applicability, RatingStatus], ...] = (
    ("APPLICABLE", "ASSESSED"),
    ("APPLICABLE", "INSUFFICIENT_EVIDENCE"),
    ("NOT_APPLICABLE", "NOT_APPLICABLE"),
    ("UNDETERMINED", "APPLICABILITY_UNDETERMINED"),
    ("APPLICABLE", "NEEDS_REVIEW"),
    ("UNDETERMINED", "NEEDS_REVIEW"),
)


class CriterionRating(BaseModel):
    """A proposed rating with local invariants, before evidence validation."""

    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)

    task_id: NonBlank
    criterion_id: NonBlank
    framework_version: NonBlank
    rubric_version: NonBlank
    applicability: Applicability
    applicability_reason: NonBlank
    status: RatingStatus
    rating: Rating | None
    matched_anchor: str | None
    evidence_ids: list[NonBlank]
    counter_evidence_ids: list[NonBlank]
    rationale: NonBlank
    limitations: str
    review_required: bool

    @model_validator(mode="after")
    def check_contract(self) -> Self:
        if (self.applicability, self.status) not in STATUS_CONTRACT:
            raise ValueError("status/applicability mismatch")
        if self.status == "ASSESSED":
            if self.rating is None or not self.evidence_ids or not self.limitations.strip():
                raise ValueError("rating, evidence and limitations required")
            if self.matched_anchor != f"{self.criterion_id}-L{self.rating}":
                raise ValueError("anchor mismatch")
        elif self.rating is not None or self.matched_anchor is not None:
            raise ValueError("non-assessed rating and anchor must be null")
        if self.status == "NEEDS_REVIEW" and not self.review_required:
            raise ValueError("review flag required")
        return self
