"""Resolve source membership and build immutable, sanitized task artifacts."""

import json
from collections.abc import Iterable
from hashlib import sha256

from platform_core.modules.privacy.sanitize import sanitize_text
from platform_core.modules.task.errors import TaskError
from platform_core.modules.task.models import (
    Alias,
    AliasMap,
    CanonicalTaskInput,
    Message,
    Redaction,
    Scope,
    SnapshotContent,
    TaskSnapshot,
)


def canonical_bytes(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def digest(value: object) -> str:
    return sha256(canonical_bytes(value)).hexdigest()


def snapshot_digest(content: SnapshotContent) -> str:
    data = content.model_dump(mode="json")
    # A caller-supplied task ID does not make the same work a distinct snapshot.
    del data["task"]["task_id"]
    return digest(data)


def _require_safe_metadata(values: Iterable[str | None]) -> None:
    if any(value and sanitize_text(value)[1] for value in values):
        raise TaskError("PRIVACY_BLOCKED", "Sensitive value found in an identifier.", exit_code=3)


def _mask(text: str, field: str, redactions: list[Redaction]) -> str:
    masked, categories = sanitize_text(text)
    redactions.extend(Redaction(field=field, category=category) for category in categories)
    return masked


def _sanitize_message(message: Message, alias: str, redactions: list[Redaction]) -> Message:
    _require_safe_metadata((message.message_id, message.branch_id, message.timestamp_provenance))
    before = len(redactions)
    text = _mask(message.content_sanitized, f"{alias}.content_sanitized", redactions)
    attachments = []
    for index, attachment in enumerate(message.attachment_refs):
        _require_safe_metadata((attachment.attachment_id, attachment.kind))
        label = attachment.label
        if label is not None:
            label = _mask(label, f"{alias}.attachment_refs[{index}].label", redactions)
        attachments.append(attachment.model_copy(update={"label": label}))
    redaction_origin = "SYSTEM" if len(redactions) != before else message.redaction_origin
    return message.model_copy(
        update={
            "content_sanitized": text,
            "attachment_refs": tuple(attachments),
            "redaction_origin": redaction_origin,
        }
    )


def _scoped_messages(
    messages: tuple[Message, ...], scope: Scope, redactions: list[Redaction]
) -> tuple[tuple[Message, ...], tuple[Alias, ...]]:
    prefix = "M" if scope == "ACTIVE_TASK" else "C"
    result = []
    aliases = []
    for index, message in enumerate(messages, 1):
        alias = f"{prefix}{index:03}"
        result.append(_sanitize_message(message, alias, redactions))
        aliases.append(
            Alias(
                alias=alias,
                original_message_id=message.message_id,
                sequence=message.sequence,
                scope=scope,
            )
        )
    return tuple(result), tuple(aliases)


def prepare_task(data: CanonicalTaskInput) -> tuple[TaskSnapshot, AliasMap]:
    """Preserve order and provenance, then mask selected content before writing."""
    source, task = data.conversation, data.task
    if (
        task.conversation_id != source.conversation_id
        or task.branch_id != source.branch_id
        or task.source_type != source.source_type
        or task.synthetic != source.synthetic
        or (
            task.source_input_hash is not None
            and task.source_input_hash != source.source_input_hash
        )
    ):
        raise TaskError("SOURCE_MISMATCH", "Task identity or input hash does not match the source.")

    index = {message.message_id: i for i, message in enumerate(source.messages)}
    try:
        active = [index[mid] for mid in task.message_ids]
        context = [index[mid] for mid in task.context_message_ids]
    except KeyError:
        raise TaskError(
            "SOURCE_MISMATCH", "Task references a message missing from its branch."
        ) from None
    if active != list(range(active[0], active[0] + len(active))) or context != sorted(context):
        raise TaskError(
            "INPUT_INVALID", "Active range must be contiguous and context in source order."
        )

    _require_safe_metadata(
        (
            task.task_id,
            task.conversation_id,
            task.branch_id,
            task.source_type,
            task.timestamp_provenance,
            source.source_platform,
            source.project_group,
            source.normalization_version,
        )
    )
    redactions: list[Redaction] = []
    selected, active_aliases = _scoped_messages(
        tuple(source.messages[i] for i in active), "ACTIVE_TASK", redactions
    )
    supporting, context_aliases = _scoped_messages(
        tuple(source.messages[i] for i in context), "CONTEXT", redactions
    )
    source_hold = next(
        (
            status
            for status in (task.source_privacy_status, source.privacy_status)
            if status in {"QUARANTINED", "REJECTED"}
        ),
        "PENDING",
    )
    task = task.model_copy(
        update={
            "goal": _mask(task.goal, "task.goal", redactions),
            "boundary_reason": _mask(task.boundary_reason, "task.boundary_reason", redactions),
            "classification_reason": _mask(
                task.classification_reason, "task.classification_reason", redactions
            ),
            "source_input_hash": source.source_input_hash,
            "source_privacy_status": source_hold,
        }
    )
    content = SnapshotContent(
        task=task,
        source_platform=source.source_platform,
        project_group=source.project_group,
        normalization_version=source.normalization_version,
        messages=selected,
        context_messages=supporting,
        redactions=tuple(redactions),
        privacy_status=(
            "QUARANTINED"
            if task.source_privacy_status != "PENDING"
            or any(redaction.category == "CREDENTIAL" for redaction in redactions)
            else "PENDING"
        ),
    )
    task_key = digest([source.source_platform, task.conversation_id, task.task_id])
    snapshot_hash = snapshot_digest(content)
    revision_id = digest([task_key, snapshot_hash])
    snapshot = TaskSnapshot(
        task_key=task_key,
        task_revision_id=revision_id,
        snapshot_hash=snapshot_hash,
        content=content,
    )
    return snapshot, AliasMap(
        task_revision_id=revision_id, aliases=active_aliases + context_aliases
    )
