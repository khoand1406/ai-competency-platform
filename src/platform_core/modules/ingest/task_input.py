"""Adapters for canonical task JSON/JSONL, synthetic fixtures, and task manifests."""

from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any, BinaryIO

from pydantic import ValidationError

from platform_core.modules.task.errors import TaskError
from platform_core.modules.task.models import CanonicalTaskInput, Conversation, Message, TaskDraft
from platform_core.strict_json import StrictJsonError, parse_json

MAX_RECORD_BYTES = 5 * 1024 * 1024
MAX_BATCH_BYTES = 256 * 1024 * 1024
MAX_RECORDS = 10_000
LEGACY_NORMALIZED_SCHEMA = "collection-draft-1"


def _read_raw(stream: BinaryIO, *, jsonl: bool) -> bytes:
    return stream.readline(MAX_RECORD_BYTES + 1) if jsonl else stream.read(MAX_RECORD_BYTES + 1)


def _parse_record(raw: bytes, total: int) -> tuple[dict[str, Any], int]:
    total += len(raw)
    if total > MAX_BATCH_BYTES or len(raw) > MAX_RECORD_BYTES:
        raise TaskError("INPUT_INVALID", "Input exceeds the file or record size limit.")
    record = parse_json(raw, max_bytes=MAX_RECORD_BYTES)
    if not isinstance(record, dict):
        raise TaskError("INPUT_INVALID", "Expected a JSON object for each record.")
    return record, total


def _records(path: Path, *, jsonl: bool) -> Iterator[dict[str, Any]]:
    try:
        if not path.is_file():
            raise TaskError("INPUT_INVALID", "Input path must name a regular file.")
        with path.open("rb") as stream:
            total = 0
            for _ in range(MAX_RECORDS):
                raw = _read_raw(stream, jsonl=jsonl)
                if not raw:
                    return
                if jsonl and not raw.strip():
                    continue
                record, total = _parse_record(raw, total)
                yield record
                if not jsonl:
                    return
            if stream.read(1):
                raise TaskError("INPUT_INVALID", "Input exceeds the JSONL line limit.")
    except (OSError, StrictJsonError):
        raise TaskError("INPUT_INVALID", "Input is unreadable or contains invalid JSON.") from None


def _select(
    records: Iterator[dict[str, Any]],
    matches: Callable[[dict[str, Any]], bool],
) -> dict[str, Any]:
    selected = None
    for record in records:
        if matches(record):
            if selected is not None:
                raise TaskError("INPUT_INVALID", "Input selection is ambiguous.")
            selected = record
    if selected is None:
        raise TaskError("SOURCE_MISMATCH", "Requested task or source was not found.")
    return selected


def _task_id(record: dict[str, Any]) -> object:
    task = record.get("task")
    if isinstance(task, dict):
        return task.get("task_id")
    return record.get("task_id")


def _project(row: dict[str, Any], fields: Mapping[str, object]) -> dict[str, Any]:
    return {key: row[key] for key in fields.keys() & row.keys()}


def _adapt_messages(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
        raise TaskError("INPUT_INVALID", "Expected a list of message objects.")
    messages = [_project(row, Message.model_fields) for row in value]
    for message in messages:
        if message.get("origin") == "TOOL":
            message["origin"] = "TOOL_GENERATED"
    return messages


def _privacy_status(value: object) -> object:
    if value in (
        None,
        "AUTOMATED_SCREEN_ONLY_PENDING_MANUAL",
        "AUTOMATED_ONLY_PENDING_MANUAL",
        "APPROVED",
    ):
        return "PENDING"
    return value


def _source_digest(value: object) -> object:
    return value.removeprefix("sha256:") if isinstance(value, str) else value


def _branch(row: dict[str, Any]) -> object:
    if row.get("schema_version") == LEGACY_NORMALIZED_SCHEMA:
        return row.get("selected_branch_id")
    return row.get("branch_id")


def _normalized_schema_version(source: dict[str, Any]) -> str:
    version = source.get("schema_version", "1.0.0")
    if not isinstance(version, str) or version not in ("1.0.0", LEGACY_NORMALIZED_SCHEMA):
        raise TaskError("INPUT_INVALID", "Unsupported normalized conversation schema version.")
    return version


def _normalize_message_metadata(
    source: dict[str, Any],
    messages: list[dict[str, Any]],
    version: str,
) -> None:
    for raw, message in zip(source["messages"], messages, strict=True):
        if "conversation_id" in raw and raw["conversation_id"] != source["conversation_id"]:
            raise TaskError("SOURCE_MISMATCH", "A message belongs to a different conversation.")
        if (
            version == LEGACY_NORMALIZED_SCHEMA
            and message.get("timestamp") is not None
            and "timestamp_provenance" not in message
            and "timestamp_provenance" in source
        ):
            message["timestamp_provenance"] = source["timestamp_provenance"]


def _adapt_legacy_metadata(
    source: dict[str, Any],
    fields: dict[str, Any],
) -> dict[str, Any]:
    if "selected_branch_id" not in source or "input_hash" not in source:
        raise TaskError("INPUT_INVALID", "Legacy source is missing its branch or input hash.")
    legacy_digest = _source_digest(source["input_hash"])
    if ("branch_id" in source and source["branch_id"] != fields["branch_id"]) or (
        "source_input_hash" in source and fields["source_input_hash"] != legacy_digest
    ):
        raise TaskError("SOURCE_MISMATCH", "Legacy and canonical source metadata disagree.")
    if legacy_digest is None:
        raise TaskError("INPUT_INVALID", "Legacy source is missing its input hash.")

    fields["schema_version"] = "1.0.0"
    fields["source_input_hash"] = legacy_digest
    collection_status = source.get("collection_status")
    redaction_review = source.get("redaction_review")
    quarantined = ("HOLD_PRIVACY", "QUARANTINED", "REJECTED")
    if collection_status in quarantined or redaction_review in quarantined:
        fields["privacy_status"] = "QUARANTINED"
    elif collection_status not in (None, "STAGED_PENDING_CONFIRMATION"):
        raise TaskError("INPUT_INVALID", "Unsupported legacy collection status.")
    elif fields["privacy_status"] == "PENDING":
        fields["privacy_status"] = _privacy_status(redaction_review)
    return fields


def _normalized_conversation(source: dict[str, Any]) -> Conversation:
    version = _normalized_schema_version(source)
    fields = _project(source, Conversation.model_fields)
    messages = _adapt_messages(source.get("messages"))
    _normalize_message_metadata(source, messages, version)
    fields["messages"] = messages
    fields["branch_id"] = _branch(source)
    fields["source_input_hash"] = _source_digest(source.get("source_input_hash"))
    fields["privacy_status"] = _privacy_status(source.get("privacy_status"))
    if version == LEGACY_NORMALIZED_SCHEMA:
        fields = _adapt_legacy_metadata(source, fields)
    return Conversation.model_validate(fields)


def adapt_synthetic_fixture(record: dict[str, Any]) -> CanonicalTaskInput:
    """Project synthetic input fields without passing annotations to preparation."""
    if record.get("synthetic") is not True:
        raise TaskError("INPUT_INVALID", "Only synthetic records can use the fixture adapter.")
    task_row = record.get("task", record)
    if not isinstance(task_row, dict):
        raise TaskError("INPUT_INVALID", "Invalid synthetic task metadata.")
    messages = _adapt_messages(record.get("messages"))
    task = _project(task_row, TaskDraft.model_fields)
    task.setdefault("conversation_id", task.get("task_id"))
    task.setdefault("message_ids", [message.get("message_id") for message in messages])
    task.setdefault("boundary_reason", "Active range declared by the synthetic fixture.")
    task.setdefault("classification_reason", "Task type supplied by the synthetic fixture.")
    task.update(source_type="SYNTHETIC_FIXTURE", synthetic=True, source_privacy_status="PENDING")
    conversation = Conversation.model_validate(
        {
            "conversation_id": task["conversation_id"],
            "source_platform": "fixture",
            "branch_id": task.get("branch_id"),
            "source_type": task["source_type"],
            "synthetic": True,
            "project_group": "synthetic",
            "messages": messages,
            "normalization_version": "fixture-v1",
            "source_input_hash": None,
        }
    )
    return CanonicalTaskInput(
        schema_version="1.0.0", conversation=conversation, task=TaskDraft.model_validate(task)
    )


def load_input(path: Path, task_id: str | None) -> CanonicalTaskInput:
    record = _select(
        _records(path, jsonl=path.suffix.lower() == ".jsonl"),
        lambda row: task_id is None or _task_id(row) == task_id,
    )
    try:
        if "conversation" in record:
            return CanonicalTaskInput.model_validate(record)
        return adapt_synthetic_fixture(record)
    except ValidationError:
        raise TaskError("INPUT_INVALID", "Invalid canonical task or fixture fields.") from None


def _manifest_task(record: dict[str, Any], conversation: Conversation) -> TaskDraft:
    fields = _project(record, TaskDraft.model_fields)
    fields.setdefault("branch_id", conversation.branch_id)
    fields["source_input_hash"] = _source_digest(fields.get("source_input_hash"))
    fields.setdefault("boundary_reason", record.get("segmentation_reason"))
    fields.setdefault("classification_reason", "Task type proposed by the source manifest.")
    source_privacy = fields.get("source_privacy_status")
    if source_privacy not in ("QUARANTINED", "REJECTED"):
        source_privacy = record.get("privacy_status", source_privacy)
    fields["source_privacy_status"] = _privacy_status(source_privacy)
    return TaskDraft.model_validate(fields)


def _validate_manifest_ranges(
    record: dict[str, Any],
    conversation: Conversation,
    task: TaskDraft,
) -> None:
    if "project_group" in record and record["project_group"] != conversation.project_group:
        raise TaskError("SOURCE_MISMATCH", "Manifest project group does not match the source.")
    by_id = {message.message_id: message for message in conversation.messages}
    for key, actual in (
        ("start_sequence", task.message_ids[0]),
        ("end_sequence", task.message_ids[-1]),
    ):
        if key in record:
            message = by_id.get(actual)
            if message is None or type(record[key]) is not int or record[key] != message.sequence:
                raise TaskError("SOURCE_MISMATCH", "Manifest range does not match the source.")
    counts = (
        ("message_count", len(task.message_ids)),
        (
            "user_message_count",
            sum(mid in by_id and by_id[mid].role == "user" for mid in task.message_ids),
        ),
    )
    for key, actual_count in counts:
        if key in record and (type(record[key]) is not int or record[key] != actual_count):
            raise TaskError("SOURCE_MISMATCH", "Manifest range metadata does not match the source.")


def load_manifest_task(normalized: Path, manifest: Path, task_id: str) -> CanonicalTaskInput:
    record = _select(_records(manifest, jsonl=True), lambda row: row.get("task_id") == task_id)
    conversation_id = record.get("conversation_id")
    if not isinstance(conversation_id, str):
        raise TaskError("INPUT_INVALID", "Manifest is missing the source conversation ID.")
    source = _select(
        _records(normalized, jsonl=True),
        lambda row: (
            row.get("conversation_id") == conversation_id
            and ("branch_id" not in record or _branch(row) == record["branch_id"])
        ),
    )
    try:
        conversation = _normalized_conversation(source)
        task = _manifest_task(record, conversation)
    except ValidationError:
        raise TaskError(
            "INPUT_INVALID", "Invalid normalized conversation or manifest fields."
        ) from None
    _validate_manifest_ranges(record, conversation, task)
    return CanonicalTaskInput(schema_version="1.0.0", conversation=conversation, task=task)
