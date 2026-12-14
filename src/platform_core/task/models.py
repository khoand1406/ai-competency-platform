"""Wire contracts and immutable artifacts for task preparation."""

import re
from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

OpaqueId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
NonBlank = Annotated[str, Field(pattern=r"\S")]
type Role = Literal["user", "assistant", "tool", "system", "unknown"]
type Origin = Literal["USER_AUTHORED", "AI_GENERATED", "TOOL_GENERATED", "COPIED", "UNKNOWN"]
type TaskType = Literal["REQ", "DES", "IMP", "DBG", "TST", "REV", "OPS", "LRN", "OTHER", "UNKNOWN"]
type Complexity = Literal["LOW", "MEDIUM", "HIGH", "UNKNOWN"]
type RiskLevel = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL", "UNKNOWN"]
type Completion = Literal[
    "IN_PROGRESS", "USER_REPORTED_COMPLETE", "ARTIFACT_VERIFIED_COMPLETE", "ABANDONED", "UNKNOWN"
]
type Completeness = Literal["COMPLETE", "PARTIAL", "UNKNOWN"]
type PrivacyStatus = Literal["PENDING", "QUARANTINED", "APPROVED", "REJECTED"]
type BoundaryStatus = Literal["PROPOSED", "APPROVED", "REJECTED"]
type Scope = Literal["ACTIVE_TASK", "CONTEXT"]

RFC3339 = re.compile(
    r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)"
)


def _to_tuple(value: object) -> object:
    return tuple(value) if isinstance(value, list) else value


type Array[T] = Annotated[tuple[T, ...], BeforeValidator(_to_tuple)]


def utc_timestamp(value: str | None) -> str | None:
    if value is None:
        return None
    if not RFC3339.fullmatch(value):
        raise ValueError("Expected an RFC3339 timestamp with a timezone.")
    try:
        return datetime.fromisoformat(value).astimezone(UTC).isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError):
        raise ValueError("Invalid timestamp.") from None


class TaskModel(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid", hide_input_in_errors=True)


class AttachmentRef(TaskModel):
    attachment_id: OpaqueId
    kind: OpaqueId
    available: bool
    label: str | None = None


class Message(TaskModel):
    message_id: OpaqueId
    sequence: Annotated[int, Field(ge=0)]
    role: Role
    content_sanitized: str
    origin: Origin = "UNKNOWN"
    timestamp: str | None = None
    timestamp_provenance: OpaqueId = "UNKNOWN"
    attachment_refs: Array[AttachmentRef] = ()
    redaction_origin: Literal["USER", "SYSTEM", "UNKNOWN", "NONE"] = "UNKNOWN"
    branch_id: OpaqueId | None = None

    _utc = field_validator("timestamp")(utc_timestamp)

    @model_validator(mode="after")
    def check_attachments(self) -> Self:
        if len({ref.attachment_id for ref in self.attachment_refs}) != len(self.attachment_refs):
            raise ValueError("Duplicate attachment reference.")
        return self


class Conversation(TaskModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    conversation_id: OpaqueId
    source_platform: OpaqueId
    branch_id: OpaqueId | None
    source_type: OpaqueId
    synthetic: bool
    project_group: OpaqueId
    messages: Annotated[Array[Message], Field(min_length=1)]
    normalization_version: OpaqueId
    source_input_hash: Digest | None
    privacy_status: PrivacyStatus = "PENDING"

    @model_validator(mode="after")
    def check_branch(self) -> Self:
        ids = {message.message_id for message in self.messages}
        if len(ids) != len(self.messages) or any(
            a.sequence >= b.sequence for a, b in zip(self.messages, self.messages[1:], strict=False)
        ):
            raise ValueError("Conversation IDs must be unique and sequence strictly increasing.")
        if any(
            message.branch_id is not None and message.branch_id != self.branch_id
            for message in self.messages
        ):
            raise ValueError("Conversation mixes messages from different branches.")
        return self


class TaskDraft(TaskModel):
    task_id: OpaqueId
    conversation_id: OpaqueId
    branch_id: OpaqueId | None = None
    message_ids: Annotated[Array[OpaqueId], Field(min_length=1, max_length=500)]
    context_message_ids: Annotated[Array[OpaqueId], Field(max_length=500)] = ()
    goal: NonBlank
    primary_type: TaskType
    secondary_types: Array[TaskType] = ()
    complexity: Complexity = "UNKNOWN"
    risk_level: RiskLevel = "UNKNOWN"
    completion_status: Completion = "UNKNOWN"
    context_completeness: Completeness = "UNKNOWN"
    source_type: OpaqueId
    synthetic: bool
    event_time: str | None = None
    timestamp_provenance: OpaqueId = "UNKNOWN"
    boundary_reason: NonBlank
    classification_reason: NonBlank
    source_input_hash: Digest | None = None
    source_privacy_status: PrivacyStatus = "PENDING"

    _utc = field_validator("event_time")(utc_timestamp)

    @model_validator(mode="after")
    def check_membership(self) -> Self:
        all_ids = self.message_ids + self.context_message_ids
        if len(all_ids) > 500 or len(set(all_ids)) != len(all_ids):
            raise ValueError("Duplicate task/context membership or message limit exceeded.")
        if self.primary_type in self.secondary_types or (
            len(set(self.secondary_types)) != len(self.secondary_types)
        ):
            raise ValueError("Task types must be unique.")
        return self


class CanonicalTaskInput(TaskModel):
    schema_version: Literal["1.0.0"]
    conversation: Conversation
    task: TaskDraft


class Alias(TaskModel):
    alias: OpaqueId
    original_message_id: OpaqueId
    sequence: int
    scope: Scope


class Redaction(TaskModel):
    field: str
    category: Literal["CREDENTIAL", "PERSONAL"]


class SnapshotContent(TaskModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    canonicalization_version: Literal[1] = 1
    privacy_scan_version: Literal[1] = 1
    task: TaskDraft
    source_platform: OpaqueId
    project_group: OpaqueId
    normalization_version: OpaqueId
    messages: Array[Message]
    context_messages: Array[Message]
    redactions: Array[Redaction]
    privacy_status: Literal["PENDING", "QUARANTINED"]


class TaskSnapshot(TaskModel):
    task_key: Digest
    task_revision_id: Digest
    snapshot_hash: Digest
    content: SnapshotContent


class AliasMap(TaskModel):
    task_revision_id: Digest
    aliases: Array[Alias]


class Approval(TaskModel):
    approval_id: Digest
    task_revision_id: Digest
    snapshot_hash: Digest
    personal_scope_confirmed: bool
    privacy_status: Literal["APPROVED", "REJECTED"]
    boundary_status: Literal["APPROVED", "REJECTED"]
    reviewer_id: OpaqueId
    reviewed_at: NonBlank
    reason: NonBlank

    @model_validator(mode="after")
    def check_time(self) -> Self:
        if utc_timestamp(self.reviewed_at) != self.reviewed_at:
            raise ValueError("Approval time must be expressed in UTC.")
        return self

    def allows(self, snapshot: TaskSnapshot) -> bool:
        return (
            self.personal_scope_confirmed
            and self.privacy_status == self.boundary_status == "APPROVED"
            and snapshot.content.privacy_status == "PENDING"
            and self.task_revision_id == snapshot.task_revision_id
            and self.snapshot_hash == snapshot.snapshot_hash
        )
