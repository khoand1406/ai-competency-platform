"""Atomic local storage for task preparation and human review."""

import os
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

from filelock import FileLock
from pydantic import Field, ValidationError

from platform_core.modules.privacy.sanitize import sanitize_text
from platform_core.modules.task.errors import TaskError
from platform_core.modules.task.models import AliasMap, Approval, Digest, TaskModel, TaskSnapshot
from platform_core.modules.task.prepare import canonical_bytes, digest, snapshot_digest
from platform_core.strict_json import StrictJsonError, parse_json

MAX_ARTIFACT_BYTES = 16 * 1024 * 1024
MAX_REVISIONS = 10_000


class PreparedRevision(TaskModel):
    snapshot: TaskSnapshot
    alias_map: AliasMap


class _Reviews(TaskModel):
    approvals: dict[Digest, Approval] = Field(default_factory=dict)
    selected: dict[Digest, Digest] = Field(default_factory=dict)


def _storage_error() -> TaskError:
    return TaskError(
        "PERSIST_FAILED", "Local task workspace is unavailable or inconsistent.", exit_code=4
    )


def _safe_path(path: Path) -> Path:
    if path.resolve() != path:
        raise _storage_error()
    return path


def _read[Model: TaskModel](path: Path, model: type[Model]) -> Model:
    try:
        with _safe_path(path).open("rb") as stream:
            raw = stream.read(MAX_ARTIFACT_BYTES + 1)
        return model.model_validate(
            parse_json(raw, max_bytes=MAX_ARTIFACT_BYTES, max_nodes=250_000)
        )
    except (OSError, ValidationError, StrictJsonError):
        raise _storage_error() from None


def _write(path: Path, data: TaskModel) -> None:
    raw = canonical_bytes(data.model_dump(mode="json"))
    if len(raw) > MAX_ARTIFACT_BYTES:
        raise _storage_error()
    temp_path = None
    try:
        _safe_path(path)
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temp_path = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
    except OSError:
        raise _storage_error() from None
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _validate_revision(revision: PreparedRevision, revision_id: str) -> None:
    snapshot = revision.snapshot
    task = snapshot.content.task
    key = digest([snapshot.content.source_platform, task.conversation_id, task.task_id])
    checksum = snapshot_digest(snapshot.content)
    if (
        snapshot.task_key != key
        or snapshot.snapshot_hash != checksum
        or snapshot.task_revision_id != revision_id
        or digest([key, checksum]) != revision_id
        or revision.alias_map.task_revision_id != revision_id
    ):
        raise _storage_error()
    active = snapshot.content.messages
    context = snapshot.content.context_messages
    expected = [
        (f"{prefix}{i:03}", message.message_id, message.sequence, scope)
        for prefix, scope, messages in (("M", "ACTIVE_TASK", active), ("C", "CONTEXT", context))
        for i, message in enumerate(messages, 1)
    ]
    aliases = [
        (alias.alias, alias.original_message_id, alias.sequence, alias.scope)
        for alias in revision.alias_map.aliases
    ]
    if expected != aliases:
        raise _storage_error()


def _same_source(a: TaskSnapshot, b: TaskSnapshot) -> bool:
    return (
        a.content.source_platform == b.content.source_platform
        and a.content.task.conversation_id == b.content.task.conversation_id
    )


def _active_text(snapshot: TaskSnapshot) -> tuple[tuple[str, str], ...]:
    return tuple((message.role, message.content_sanitized) for message in snapshot.content.messages)


class TaskWorkspace:
    """A single-writer workspace with immutable revisions and atomic review selection."""

    def __init__(self, path: Path) -> None:
        try:
            self._root = path.resolve()
            self._root.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._tasks = _safe_path(self._root / "tasks")
            self._tasks.mkdir(mode=0o700, exist_ok=True)
            self._journal = self._root / "task-reviews.json"
            lock_path = _safe_path(self._root / ".task.lock")
            self._lock = FileLock(lock_path, timeout=5)
        except OSError:
            raise _storage_error() from None

    def _find(self, revision_id: str) -> PreparedRevision:
        if len(revision_id) != 64 or set(revision_id) - set("0123456789abcdef"):
            raise TaskError("INPUT_INVALID", "Expected a generated task revision ID.")
        path = _safe_path(self._tasks / f"{revision_id}.json")
        if not path.is_file():
            raise TaskError("SOURCE_MISMATCH", "Task revision was not found in this workspace.")
        record = _read(path, PreparedRevision)
        _validate_revision(record, revision_id)
        return record

    def _reviews(self) -> _Reviews:
        path = _safe_path(self._journal)
        return _read(path, _Reviews) if path.exists() else _Reviews()

    def _ensure_live(self, task_key: str) -> None:
        marker = _safe_path(self._root / "deleted-tasks" / f"{task_key}.json")
        if marker.is_file():
            raise TaskError("SOURCE_MISMATCH", "Task was deleted from this workspace.")

    def _revisions_for_task(
        self,
        task_id: str,
        revision_id: str | None,
    ) -> list[PreparedRevision]:
        if revision_id is not None:
            return [self._find(revision_id)]

        matches: list[PreparedRevision] = []
        for index, path in enumerate(self._tasks.glob("*.json")):
            if index >= MAX_REVISIONS:
                raise _storage_error()
            record = self._find(path.stem)
            if record.snapshot.content.task.task_id == task_id:
                matches.append(record)
        return matches

    def load_for_evaluation(
        self,
        task_id: str,
        revision_id: str | None = None,
    ) -> tuple[PreparedRevision, Approval | None]:
        """Resolve one eligible revision, with its current approval for personal data."""
        matches = self._revisions_for_task(task_id, revision_id)
        reviews = self._reviews()
        matches = [record for record in matches if record.snapshot.content.task.task_id == task_id]
        if not matches:
            raise TaskError("SOURCE_MISMATCH", "Prepared task was not found.")
        selected = [
            record
            for record in matches
            if reviews.selected.get(record.snapshot.task_key) == record.snapshot.task_revision_id
        ]
        if revision_id is None and selected:
            matches = selected
        if len(matches) != 1:
            raise TaskError("INPUT_INVALID", "Task has several revisions; provide --revision.")
        record = matches[0]
        snapshot = record.snapshot
        self._ensure_live(snapshot.task_key)
        if snapshot.content.task.synthetic:
            return record, None
        if not selected:
            raise TaskError(
                "APPROVAL_REQUIRED", "Current task revision requires approval.", exit_code=3
            )
        return self._selected(
            snapshot.task_key, snapshot.task_revision_id, reviews
        ), reviews.approvals[snapshot.task_revision_id]

    def save(self, snapshot: TaskSnapshot, alias_map: AliasMap) -> tuple[PreparedRevision, bool]:
        """Deduplicate an exact snapshot, including imports with a different source task ID."""
        proposed = PreparedRevision(snapshot=snapshot, alias_map=alias_map)
        _validate_revision(proposed, snapshot.task_revision_id)
        try:
            with self._lock:
                self._ensure_live(snapshot.task_key)
                for index, path in enumerate(self._tasks.glob("*.json")):
                    if index >= MAX_REVISIONS:
                        raise _storage_error()
                    current = self._find(path.stem)
                    if current.snapshot.snapshot_hash == snapshot.snapshot_hash:
                        return current, True
                _write(self._tasks / f"{snapshot.task_revision_id}.json", proposed)
        except OSError:
            raise _storage_error() from None
        return proposed, False

    def _selected(self, key: str, revision_id: str, reviews: _Reviews) -> PreparedRevision:
        revision = self._find(revision_id)
        approval = reviews.approvals.get(revision_id)
        if (
            revision.snapshot.task_key != key
            or approval is None
            or not approval.allows(revision.snapshot)
        ):
            raise _storage_error()
        return revision

    def require_approved(self, revision_id: str) -> PreparedRevision:
        """Return only the currently selected, hash-bound human-approved revision."""
        revision = self._find(revision_id)
        self._ensure_live(revision.snapshot.task_key)
        reviews = self._reviews()
        if reviews.selected.get(revision.snapshot.task_key) != revision_id:
            raise TaskError(
                "APPROVAL_REQUIRED", "Current task revision requires approval.", exit_code=3
            )
        return self._selected(revision.snapshot.task_key, revision_id, reviews)

    def review(
        self,
        *,
        task_id: str,
        revision_id: str,
        snapshot_hash: str,
        reviewer_id: str,
        reason: str,
        approve: bool,
        confirm_scope: bool,
    ) -> Approval:
        """Record a review against the exact preview hash and atomically select approval."""
        safe_reason, _ = sanitize_text(reason)
        if not safe_reason.strip() or len(safe_reason) > 2048 or sanitize_text(reviewer_id)[1]:
            raise TaskError("INPUT_INVALID", "Invalid reviewer ID or review reason.")
        try:
            with self._lock:
                revision = self._find(revision_id)
                snapshot = revision.snapshot
                self._ensure_live(snapshot.task_key)
                if (
                    snapshot.content.task.task_id != task_id
                    or snapshot.snapshot_hash != snapshot_hash
                ):
                    raise TaskError(
                        "SOURCE_MISMATCH", "Review does not match the prepared preview."
                    )
                if approve and (not confirm_scope or snapshot.content.privacy_status != "PENDING"):
                    raise TaskError(
                        "PRIVACY_BLOCKED",
                        "Approval requires personal scope confirmation and a cleared privacy scan.",
                        exit_code=3,
                    )
                reviews = self._reviews()
                previous = reviews.approvals.get(revision_id)
                decision: Literal["APPROVED", "REJECTED"] = "APPROVED" if approve else "REJECTED"
                if previous is not None:
                    if (
                        previous.privacy_status,
                        previous.reviewer_id,
                        previous.reason,
                        previous.personal_scope_confirmed,
                    ) == (decision, reviewer_id, safe_reason, confirm_scope):
                        return previous
                    raise TaskError(
                        "INPUT_INVALID", "This immutable revision already has a review."
                    )
                if approve:
                    self._check_overlap(snapshot, reviews)
                    reviews.selected[snapshot.task_key] = revision_id
                try:
                    now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
                    review = Approval(
                        approval_id=digest([revision_id, reviewer_id, now]),
                        task_revision_id=revision_id,
                        snapshot_hash=snapshot_hash,
                        personal_scope_confirmed=confirm_scope,
                        privacy_status=decision,
                        boundary_status=decision,
                        reviewer_id=reviewer_id,
                        reviewed_at=now,
                        reason=safe_reason,
                    )
                except ValidationError:
                    raise TaskError(
                        "INPUT_INVALID", "Invalid reviewer ID or review reason."
                    ) from None
                reviews.approvals[revision_id] = review
                _write(self._journal, reviews)
                return review
        except OSError:
            raise _storage_error() from None

    def _check_overlap(self, proposed: TaskSnapshot, reviews: _Reviews) -> None:
        ids = set(proposed.content.task.message_ids)
        for key, revision_id in reviews.selected.items():
            if key == proposed.task_key:
                continue
            current = self._selected(key, revision_id, reviews).snapshot
            if not _same_source(proposed, current):
                continue
            if not ids.isdisjoint(current.content.task.message_ids):
                raise TaskError("INPUT_INVALID", "Active messages overlap another approved task.")
            if proposed.content.task.branch_id != current.content.task.branch_id and _active_text(
                proposed
            ) == _active_text(current):
                raise TaskError(
                    "INPUT_INVALID", "Duplicate active content exists on another branch."
                )
