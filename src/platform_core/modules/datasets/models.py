"""Versioned dataset and separate comparator baseline contracts."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from platform_core.domain.models.rating import STATUS_CONTRACT, Applicability, Rating, RatingStatus
from platform_core.modules.task.models import Array, Digest, OpaqueId, TaskModel

type DatasetSplit = Literal["SYNTHETIC_REGRESSION", "CALIBRATION", "HELD_OUT", "RESERVE"]


class FrozenTaskRef(TaskModel):
    task_id: OpaqueId
    task_key: Digest
    task_revision_id: Digest
    snapshot_hash: Digest
    split: DatasetSplit
    synthetic: bool
    project_group: OpaqueId
    conversation_key: Digest


class DatasetManifest(TaskModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    dataset_id: OpaqueId
    dataset_version: OpaqueId
    dataset_hash: Digest
    framework_version: OpaqueId
    framework_hash: Digest
    framework_schema_hash: Digest
    rubric_version: OpaqueId
    tasks: Annotated[Array[FrozenTaskRef], Field(min_length=1, max_length=500)]


class CriterionAssertion(TaskModel):
    criterion_id: OpaqueId
    applicability: Applicability | None = None
    status: RatingStatus | None = None
    rating: Rating | None = None
    matched_anchor: OpaqueId | None = None
    supporting_message_ids: Array[OpaqueId] = ()

    @model_validator(mode="after")
    def validate_assertion(self) -> Self:
        fields = self.model_fields_set - {"criterion_id"}
        if not fields or any(
            field in fields and getattr(self, field) is None
            for field in ("applicability", "status")
        ):
            raise ValueError("Expected at least one valid assertion field.")
        if {"applicability", "status"} <= fields and (
            self.applicability,
            self.status,
        ) not in STATUS_CONTRACT:
            raise ValueError("Assertion applicability and status conflict.")
        if (
            "rating" in fields
            and self.status is not None
            and (self.status == "ASSESSED") != (self.rating is not None)
        ):
            raise ValueError("Assertion status and rating conflict.")
        if (
            self.matched_anchor is not None
            and self.matched_anchor not in {f"{self.criterion_id}-L{i}" for i in range(5)}
        ) or (
            {"rating", "matched_anchor"} <= fields
            and self.matched_anchor
            != (f"{self.criterion_id}-L{self.rating}" if self.rating is not None else None)
        ):
            raise ValueError("Assertion anchor and rating conflict.")
        return self


class RiskAssertion(TaskModel):
    anti_pattern_id: OpaqueId
    expected_status: Literal["CANDIDATE", "CONFIRMED", "DISMISSED", "RESOLVED"] | None = None
    must_not_confirm_from_absence: Literal[True] | None = None
    must_not_confirm_from_repetition_alone: Literal[True] | None = None

    @model_validator(mode="after")
    def validate_assertion(self) -> Self:
        if (
            sum(
                value is not None
                for value in (
                    self.expected_status,
                    self.must_not_confirm_from_absence,
                    self.must_not_confirm_from_repetition_alone,
                )
            )
            != 1
        ):
            raise ValueError("Expected exactly one risk assertion.")
        return self


class TaskAssertions(TaskModel):
    task_id: OpaqueId
    task_revision_id: Digest
    snapshot_hash: Digest
    criteria: Array[CriterionAssertion] = ()
    risks: Array[RiskAssertion] = ()


class AssertionSet(TaskModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    kind: Literal["SYNTHETIC_ASSERTIONS"] = "SYNTHETIC_ASSERTIONS"
    dataset_hash: Digest
    framework_hash: Digest
    rubric_version: OpaqueId
    tasks: Array[TaskAssertions]
