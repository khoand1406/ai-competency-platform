"""Local run ledger, atomic commit, explicit selection, and deletion."""

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from filelock import FileLock
from pydantic import Field

from platform_core.adapters.task_workspace import (
    MAX_REVISIONS,
    TaskWorkspace,
    _read,
    _safe_path,
    _write,
)
from platform_core.evaluation.errors import EvaluationError
from platform_core.evaluation.evaluation_context import Stage
from platform_core.evaluation.run_records import FinalArtifact, RunManifest
from platform_core.task.errors import TaskError
from platform_core.task.models import Digest, TaskModel, TaskSnapshot
from platform_core.task.prepare import digest

_RUN_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,79}")
_MANIFEST_FILE_NAME= "manifest.json"
_STAGE_OUTPUTS_FILE_NAME = "stage-outputs.json"
_RESULT_FILE_NAME = "result.json"
_RESERVED_NAMES = {
    "con",
    "prn",
    "aux",
    "nul",
    *(f"{p}{n}" for p in ("com", "lpt") for n in range(10)),
}


class _Selection(TaskModel):
    task_key: Digest
    config_fingerprint: Digest
    run_id: str


class _Selections(TaskModel):
    records: dict[Digest, _Selection] = Field(default_factory=dict)


class _SafeOutputs(TaskModel):
    attempts: dict[str, dict[str, Any]] = Field(default_factory=dict)


class _Tombstone(TaskModel):
    event: Literal["TASK_DELETED"] = "TASK_DELETED"
    task_key: Digest
    deleted_at: str


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _blocked(error: TaskError | OSError) -> EvaluationError:
    if isinstance(error, TaskError) and error.code != "PERSIST_FAILED":
        return EvaluationError(error.code, str(error))
    return EvaluationError("PERSIST_FAILED", "Run workspace is unavailable or inconsistent.")


class RunWorkspace:
    def __init__(self, path: Path) -> None:
        try:
            self.root = path.resolve()
            self.tasks = TaskWorkspace(self.root)
            self.runs = _safe_path(self.root / "runs")
            self.runs.mkdir(mode=0o700, exist_ok=True)
            self.lock = FileLock(_safe_path(self.root / ".task.lock"), timeout=5)
            self.selections = self.root / "run-selections.json"
        except (TaskError, OSError) as error:
            raise _blocked(error) from None

    def _directory(self, run_id: str) -> Path:
        if not _RUN_ID.fullmatch(run_id) or run_id in _RESERVED_NAMES:
            raise EvaluationError("INPUT_INVALID", "Invalid run ID.")
        return _safe_path(self.runs / run_id)

    def _manifest(self, directory: Path) -> RunManifest:
        if not (directory / _MANIFEST_FILE_NAME).is_file():
            raise EvaluationError("SOURCE_MISMATCH", "Run manifest was not found.")
        manifest = _read(directory / _MANIFEST_FILE_NAME, RunManifest)
        if manifest.pin.run_id != directory.name:
            raise EvaluationError("PERSIST_FAILED", "Run manifest identity mismatch.")
        return manifest

    def begin(self, manifest: RunManifest) -> None:
        try:
            with self.lock:
                self.tasks._ensure_live(manifest.task_key)
                record = self.tasks._find(manifest.pin.task_revision_id)
                if (
                    record.snapshot.task_key != manifest.task_key
                    or record.snapshot.snapshot_hash != manifest.pin.input_sha256
                    or record.snapshot.content.task.task_id != manifest.task_id
                    or record.snapshot.content.task.synthetic != manifest.synthetic
                    or manifest.status != "RUNNING"
                ):
                    raise EvaluationError(
                        "SOURCE_MISMATCH", "Run does not belong to its prepared task."
                    )
                if not manifest.synthetic and manifest.privacy_approval_id is not None:
                    self._check_approval(manifest)
                directory = self._directory(manifest.pin.run_id)
                directory.mkdir(mode=0o700, exist_ok=False)
                _write(directory / _MANIFEST_FILE_NAME, manifest)
        except (TaskError, OSError) as error:
            raise _blocked(error) from None

    def _running(self, manifest: RunManifest) -> Path:
        self.tasks._ensure_live(manifest.task_key)
        directory = self._directory(manifest.pin.run_id)
        current = self._manifest(directory)
        if (
            current.status != "RUNNING"
            or current.pin != manifest.pin
            or current.task_key != manifest.task_key
        ):
            raise EvaluationError(
                "PERSIST_FAILED", "Run cannot be modified after its terminal state."
            )
        return directory

    def _check_approval(self, manifest: RunManifest) -> None:
        _, approval = self.tasks.load_for_evaluation(
            manifest.task_id, manifest.pin.task_revision_id
        )
        if approval is None or approval.approval_id != manifest.privacy_approval_id:
            raise EvaluationError(
                "APPROVAL_REQUIRED", "Run approval no longer matches the current revision."
            )

    def update(self, manifest: RunManifest) -> None:
        try:
            with self.lock:
                if manifest.status == "COMPLETED" or manifest.result_hash is not None:
                    raise EvaluationError(
                        "PERSIST_FAILED", "Completed runs must cross the commit boundary."
                    )
                _write(self._running(manifest) / _MANIFEST_FILE_NAME, manifest)
        except (TaskError, OSError) as error:
            raise _blocked(error) from None

    def save_stage_output(
        self,
        manifest: RunManifest,
        stage: Stage,
        index: int,
        output: TaskModel,
    ) -> None:
        try:
            with self.lock:
                directory = self._running(manifest)
                path = _safe_path(directory / _STAGE_OUTPUTS_FILE_NAME)
                if not any(
                    row.stage == stage and row.index == index and row.status == "STARTED"
                    for row in manifest.attempts
                ):
                    raise EvaluationError(
                        "PERSIST_FAILED", "Stage output does not match an active attempt."
                    )
                ledger = _read(path, _SafeOutputs) if path.is_file() else _SafeOutputs()
                key = f"{stage}-{index}"
                if key in ledger.attempts:
                    raise EvaluationError("PERSIST_FAILED", "Stage output is immutable.")
                ledger.attempts[key] = output.model_dump(mode="json")
                _write(path, ledger)
        except (TaskError, OSError) as error:
            raise _blocked(error) from None

    def commit(self, manifest: RunManifest, artifact: FinalArtifact) -> RunManifest:
        try:
            with self.lock:
                directory = self._running(manifest)
                if not manifest.synthetic:
                    self._check_approval(manifest)
                if not manifest.attempts:
                    raise EvaluationError("PERSIST_FAILED", "Run has no mandatory stage ledger.")
                last = manifest.attempts[-1]
                if (
                    artifact.pin != manifest.pin
                    or last.stage != "S11"
                    or last.status != "STARTED"
                    or not {f"S{i:02}" for i in range(10)}
                    <= {row.stage for row in manifest.attempts if row.status == "SUCCEEDED"}
                ):
                    raise EvaluationError(
                        "PERSIST_FAILED", "Mandatory stages have not all succeeded."
                    )
                saved = _read(directory / _STAGE_OUTPUTS_FILE_NAME, _SafeOutputs)
                if any(
                    row.status == "SUCCEEDED"
                    and row.output_hash is not None
                    and digest(saved.attempts.get(f"{row.stage}-{row.index}")) != row.output_hash
                    for row in manifest.attempts
                ):
                    raise EvaluationError(
                        "PERSIST_FAILED", "Validated stage output checksum does not match."
                    )
                checksum = digest(artifact.model_dump(mode="json"))
                _write(directory / _RESULT_FILE_NAME, artifact)
                reread = _read(directory / _RESULT_FILE_NAME, FinalArtifact)
                if digest(reread.model_dump(mode="json")) != checksum:
                    raise EvaluationError("PERSIST_FAILED", "Result checksum verification failed.")
                stamp = _now()
                commit_attempt = last.model_copy(
                    update={"status": "SUCCEEDED", "ended_at": stamp, "output_hash": checksum}
                )
                completed = manifest.model_copy(
                    update={
                        "status": "COMPLETED",
                        "ended_at": stamp,
                        "result_hash": checksum,
                        "attempts": (*manifest.attempts[:-1], commit_attempt),
                    }
                )
                _write(directory / _MANIFEST_FILE_NAME, completed)
                return completed
        except (TaskError, OSError) as error:
            raise _blocked(error) from None

    def _load(self, run_id: str) -> tuple[RunManifest, FinalArtifact]:
        directory = self._directory(run_id)
        manifest = self._manifest(directory)
        self.tasks._ensure_live(manifest.task_key)
        if manifest.status != "COMPLETED" or manifest.result_hash is None:
            raise EvaluationError("PERSIST_FAILED", "Run has no committed result.")
        artifact = _read(directory / _RESULT_FILE_NAME, FinalArtifact)
        if (
            artifact.pin != manifest.pin
            or digest(artifact.model_dump(mode="json")) != manifest.result_hash
        ):
            raise EvaluationError("PERSIST_FAILED", "Committed result checksum does not match.")
        return manifest, artifact

    def load(self, run_id: str) -> tuple[RunManifest, FinalArtifact]:
        try:
            with self.lock:
                return self._load(run_id)
        except (TaskError, OSError) as error:
            raise _blocked(error) from None

    def _selection_index(self) -> _Selections:
        path = _safe_path(self.selections)
        return _read(path, _Selections) if path.is_file() else _Selections()

    def select(self, run_id: str) -> None:
        try:
            with self.lock:
                manifest, _ = self._load(run_id)
                index = self._selection_index()
                key = digest([manifest.task_key, manifest.pin.config_fingerprint])
                index.records[key] = _Selection(
                    run_id=run_id,
                    task_key=manifest.task_key,
                    config_fingerprint=manifest.pin.config_fingerprint,
                )
                _write(self.selections, index)
        except (TaskError, OSError) as error:
            raise _blocked(error) from None

    def selected(self, config_fingerprint: str) -> tuple[tuple[RunManifest, FinalArtifact], ...]:
        if not re.fullmatch(r"[a-f0-9]{64}", config_fingerprint):
            raise EvaluationError("INPUT_INVALID", "Invalid configuration fingerprint.")
        try:
            with self.lock:
                return tuple(
                    self._load(row.run_id)
                    for row in self._selection_index().records.values()
                    if row.config_fingerprint == config_fingerprint
                    and not self._tombstone_path(row.task_key).is_file()
                )
        except (TaskError, OSError) as error:
            raise _blocked(error) from None

    def _tombstone_path(self, key: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{64}", key):
            raise EvaluationError("PERSIST_FAILED", "Invalid workspace task identity.")
        return _safe_path(self.root / "deleted-tasks" / f"{key}.json")

    def _snapshots_for_task(self, task_id: str) -> tuple[list[TaskSnapshot], str]:
        snapshots = []
        for revision_index, path in enumerate(self.tasks._tasks.glob("*.json")):
            if revision_index >= MAX_REVISIONS:
                raise EvaluationError("PERSIST_FAILED", "Workspace exceeds the task limit.")
            record = self.tasks._find(path.stem)
            if record.snapshot.content.task.task_id == task_id:
                snapshots.append(record.snapshot)
        keys = {row.task_key for row in snapshots}
        if len(keys) != 1:
            raise EvaluationError("SOURCE_MISMATCH", "Task ID is missing or ambiguous.")
        return snapshots, next(iter(keys))

    def _write_tombstone(self, key: str) -> None:
        marker = self._tombstone_path(key)
        marker.parent.mkdir(mode=0o700, exist_ok=True)
        if not marker.is_file():
            _write(marker, _Tombstone(task_key=key, deleted_at=_now()))

    def _delete_runs(self, key: str) -> int:
        count = 0
        for directory in self.runs.iterdir():
            if not directory.is_dir() or not (directory / _MANIFEST_FILE_NAME).is_file():
                continue
            directory = self._directory(directory.name)
            if self._manifest(directory).task_key != key:
                continue
            for filename in (_RESULT_FILE_NAME, _STAGE_OUTPUTS_FILE_NAME, _MANIFEST_FILE_NAME):
                _safe_path(directory / filename).unlink(missing_ok=True)
            if not any(directory.iterdir()):
                directory.rmdir()
            count += 1
        return count

    def _delete_selection_references(self, key: str) -> None:
        index = self._selection_index()
        remaining = {
            ident: row for ident, row in index.records.items() if row.task_key != key
        }
        _write(self.selections, _Selections(records=remaining))

    def _delete_reviews(self, key: str, snapshots: list[TaskSnapshot]) -> None:
        reviews = self.tasks._reviews()
        reviews.selected.pop(key, None)
        for snapshot in snapshots:
            reviews.approvals.pop(snapshot.task_revision_id, None)
        _write(self.tasks._journal, reviews)

    def _delete_revisions(self, snapshots: list[TaskSnapshot]) -> None:
        for snapshot in snapshots:
            _safe_path(self.tasks._tasks / f"{snapshot.task_revision_id}.json").unlink()

    def delete_task(self, task_id: str) -> tuple[int, int]:
        """Tombstone first, then remove known task artifacts and selection references."""
        try:
            with self.lock:
                snapshots, key = self._snapshots_for_task(task_id)
                self._write_tombstone(key)
                count = self._delete_runs(key)
                self._delete_selection_references(key)
                self._delete_reviews(key, snapshots)
                self._delete_revisions(snapshots)
                return len(snapshots), count
        except (TaskError, OSError) as error:
            raise _blocked(error) from None
