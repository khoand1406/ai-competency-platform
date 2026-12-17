"""Local run ledger, atomic commit, explicit selection, and deletion."""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from filelock import FileLock, Timeout
from pydantic import Field, ValidationError

from platform_core.adapters.task_workspace import (
    MAX_REVISIONS,
    TaskWorkspace,
    _read,
    _safe_path,
    _write,
)
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evaluation.evaluation_context import Stage, VerificationOutput
from platform_core.modules.evaluation.prompts import PIPELINE_VERSION
from platform_core.modules.evaluation.run_records import (
    Attempt,
    FinalArtifact,
    RunManifest,
    terminal_manifest,
)
from platform_core.modules.task.errors import TaskError
from platform_core.modules.task.models import Digest, TaskModel, TaskSnapshot
from platform_core.modules.task.prepare import digest

_RUN_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,79}")
_MANIFEST_FILE_NAME = "manifest.json"
_STAGE_OUTPUTS_FILE_NAME = "stage-outputs.json"
_RESULT_FILE_NAME = "result.json"
_PROVIDER_OUTPUT_FIELDS = {
    "S01": "context",
    "S02": "applicability",
    "S03": "extraction",
    "S05": "semantic",
    "S06": "judge",
    "S08": "risk",
}
_MANDATORY_BEFORE_COMMIT = frozenset(f"S{i:02}" for i in range(10))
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


def _mandatory_stages_succeeded(latest: dict[str, Attempt]) -> bool:
    if not latest.keys() >= _MANDATORY_BEFORE_COMMIT:
        return False
    return all(latest[stage].status == "SUCCEEDED" for stage in _MANDATORY_BEFORE_COMMIT)


def _verify_rating_verification(
    manifest: RunManifest,
    artifact: FinalArtifact,
    result: dict[str, Any],
) -> None:
    verification = artifact.verification
    positions = {row.stage: i for i, row in enumerate(manifest.attempts)}
    invalid_verification = (
        verification is None
        or verification.judge_hash != digest(result["judge"])
        or len(verification.decisions) != len(artifact.judge.ratings)
        or {row.criterion_id for row in verification.decisions}
        != {row.criterion_id for row in artifact.judge.ratings}
        or any(row.decision != "PASS" for row in verification.decisions)
        or not positions["S06"] < positions["S07"] < positions["S08"]
    )
    if invalid_verification:
        raise EvaluationError("PERSIST_FAILED", "Rating lacks a matching passing verification.")


def _verify_integrity_binding(
    artifact: FinalArtifact,
    latest: dict[str, Attempt],
) -> None:
    if latest["S04"].output_hash != digest(artifact.resolved_evidence):
        raise EvaluationError(
            "PERSIST_FAILED", "Resolved evidence does not match integrity output."
        )
    if (latest["S04"].index, latest["S04"].input_hash) != (
        latest["S03"].index,
        latest["S03"].input_hash,
    ):
        raise EvaluationError("PERSIST_FAILED", "Integrity is not bound to the latest extraction.")


def _verify_coaching(
    artifact: FinalArtifact,
    latest: dict[str, Attempt],
    result: dict[str, Any],
) -> None:
    coach_stage = latest.get("S10")
    invalid_coaching = (
        coach_stage is None
        or (
            coach_stage.status == "SUCCEEDED"
            and coach_stage.output_hash != digest(result["coaching"])
        )
        or (coach_stage.status != "SUCCEEDED" and artifact.coaching)
    )
    if invalid_coaching:
        raise EvaluationError("PERSIST_FAILED", "Coaching does not match its recorded output.")


def _verify_hardened_result(
    manifest: RunManifest,
    artifact: FinalArtifact,
    latest: dict[str, Attempt],
    result: dict[str, Any],
) -> None:
    _verify_rating_verification(manifest, artifact, result)
    _verify_integrity_binding(artifact, latest)
    _verify_coaching(artifact, latest, result)


def _verify_saved_stage_outputs(
    directory: Path,
    manifest: RunManifest,
    fields: dict[str, str],
) -> None:
    saved = _read(directory / _STAGE_OUTPUTS_FILE_NAME, _SafeOutputs)
    for row in manifest.attempts:
        if row.stage not in fields or row.status != "SUCCEEDED":
            continue
        output = saved.attempts.get(f"{row.stage}-{row.index}")
        if output is None or digest(output) != row.output_hash:
            raise EvaluationError(
                "PERSIST_FAILED", "A validated stage output checksum does not match."
            )


def _verify_result_stage_hashes(
    artifact: FinalArtifact,
    latest: dict[str, Attempt],
    fields: dict[str, str],
) -> None:
    result = artifact.payload()
    for stage, field in fields.items():
        row = latest[stage]
        if digest(result[field]) != row.output_hash:
            raise EvaluationError("PERSIST_FAILED", "Result does not match validated stage output.")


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
            self._writers = _safe_path(self.root / ".run-locks")
            self._writers.mkdir(mode=0o700, exist_ok=True)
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

    @contextmanager
    def writer(self, run_id: str) -> Iterator[None]:
        """Hold a per-run OS lock while its evaluator can write."""
        self._directory(run_id)
        try:
            lock = FileLock(_safe_path(self._writers / f"{run_id}.lock"), timeout=0)
            lock.acquire()
        except Timeout:
            raise EvaluationError("RUN_ACTIVE", "Another evaluator owns the run.") from None
        except (OSError, TaskError) as error:
            raise _blocked(error) from None
        try:
            yield
        finally:
            lock.release()

    def recover(self, run_id: str, *, expected: RunManifest | None = None) -> RunManifest:
        """Close an interrupted run without resuming or publishing its artifacts."""
        try:
            with self.writer(run_id), self.lock:
                directory = self._directory(run_id)
                manifest = self._manifest(directory)
                if expected is not None and (
                    manifest.pin != expected.pin
                    or manifest.benchmark != expected.benchmark
                    or manifest.task_key != expected.task_key
                    or manifest.task_id != expected.task_id
                    or manifest.synthetic != expected.synthetic
                ):
                    raise EvaluationError(
                        "RUN_BINDING_MISMATCH", "Run identity changed before recovery."
                    )
                self.tasks._ensure_live(manifest.task_key)
                if manifest.status == "COMPLETED":
                    return self._load(run_id)[0]
                if manifest.status != "RUNNING":
                    return manifest
                if manifest.pipeline_version != PIPELINE_VERSION:
                    raise EvaluationError("VERSION_MISMATCH", "This run predates the writer lock.")
                partial = any(
                    row.stage != "S00" and row.status == "SUCCEEDED" for row in manifest.attempts
                )
                end = terminal_manifest(
                    manifest, "INCOMPLETE" if partial else "FAILED", "RUN_INTERRUPTED"
                )
                _write(directory / _MANIFEST_FILE_NAME, end)
                return end
        except (TaskError, OSError) as error:
            raise _blocked(error) from None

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
            or current.benchmark != manifest.benchmark
            or current.privacy_approval_id != manifest.privacy_approval_id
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
                directory = self._running(manifest)
                last = manifest.attempts[-1] if manifest.attempts else None
                if (
                    not manifest.synthetic
                    and last is not None
                    and last.status == "STARTED"
                    and last.reserved_tokens > 0
                ):
                    self._check_approval(manifest)
                _write(directory / _MANIFEST_FILE_NAME, manifest)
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
                if self._manifest(directory) != manifest or not any(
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
                    or any(row.status in {"STARTED", "CANCELLED"} for row in manifest.attempts[:-1])
                ):
                    raise EvaluationError(
                        "PERSIST_FAILED", "Mandatory stages have not all succeeded."
                    )
                checksum = digest(artifact.payload())
                if self._manifest(directory) != manifest or last.input_hash != checksum:
                    raise EvaluationError(
                        "PERSIST_FAILED", "Commit does not match the durable ledger."
                    )
                self._verify_stages(directory, manifest, artifact, require_hardening=True)
                _write(directory / _RESULT_FILE_NAME, artifact)
                reread = _read(directory / _RESULT_FILE_NAME, FinalArtifact)
                if digest(reread.payload()) != checksum:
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

    @staticmethod
    def _verify_stages(
        directory: Path,
        manifest: RunManifest,
        artifact: FinalArtifact,
        *,
        require_hardening: bool = False,
    ) -> None:
        latest: dict[str, Attempt] = {row.stage: row for row in manifest.attempts}
        if not _mandatory_stages_succeeded(latest):
            raise EvaluationError("PERSIST_FAILED", "Mandatory stages have not all succeeded.")

        score_hash = latest["S09"].output_hash
        hardened = (
            require_hardening
            or manifest.pipeline_version == PIPELINE_VERSION
            or artifact.verification is not None
        )
        score_output = (
            {"score": artifact.score, "risk_report": artifact.risk_report}
            if hardened
            else artifact.score
        )
        if (
            require_hardening or manifest.pipeline_version != "1.0.0" or score_hash is not None
        ) and score_hash != digest(score_output):
            raise EvaluationError("PERSIST_FAILED", "Result score does not match recorded scoring.")

        result = artifact.payload()
        fields = dict(_PROVIDER_OUTPUT_FIELDS)
        if hardened:
            _verify_hardened_result(manifest, artifact, latest, result)
            fields["S07"] = "verification"

        _verify_saved_stage_outputs(directory, manifest, fields)
        _verify_result_stage_hashes(artifact, latest, fields)
        identity = manifest.benchmark
        if (
            identity is not None
            and identity.expected_model_revision is not None
            and any(
                latest[stage].model_revision != identity.expected_model_revision for stage in fields
            )
        ):
            raise EvaluationError(
                "MODEL_REVISION_MISMATCH", "Stored stage model revision differs from the protocol."
            )

    def _load(self, run_id: str) -> tuple[RunManifest, FinalArtifact]:
        directory = self._directory(run_id)
        manifest = self._manifest(directory)
        self.tasks._ensure_live(manifest.task_key)
        if manifest.status != "COMPLETED" or manifest.result_hash is None:
            raise EvaluationError("PERSIST_FAILED", "Run has no committed result.")
        last = manifest.attempts[-1] if manifest.attempts else None
        if (
            last is None
            or last.stage != "S11"
            or last.status != "SUCCEEDED"
            or last.output_hash != manifest.result_hash
            or any(row.status in {"STARTED", "CANCELLED"} for row in manifest.attempts)
        ):
            raise EvaluationError("PERSIST_FAILED", "Run has no valid commit attempt.")
        artifact = _read(directory / _RESULT_FILE_NAME, FinalArtifact)
        if (
            artifact.pin != manifest.pin
            or digest(artifact.payload()) != manifest.result_hash
            or last.input_hash != manifest.result_hash
        ):
            raise EvaluationError("PERSIST_FAILED", "Committed result checksum does not match.")
        self._verify_stages(directory, manifest, artifact)
        return manifest, artifact

    def load(self, run_id: str) -> tuple[RunManifest, FinalArtifact]:
        try:
            with self.lock:
                return self._load(run_id)
        except (TaskError, OSError) as error:
            raise _blocked(error) from None

    def read_manifest(self, run_id: str) -> RunManifest:
        """Read a run's status and audit metadata without publishing its output."""
        try:
            with self.lock:
                manifest = self._manifest(self._directory(run_id))
                self.tasks._ensure_live(manifest.task_key)
                return manifest
        except (TaskError, OSError) as error:
            raise _blocked(error) from None

    def load_rating_audit(
        self,
        run_id: str,
    ) -> tuple[RunManifest, FinalArtifact, tuple[tuple[int, VerificationOutput], ...]]:
        try:
            with self.lock:
                manifest, artifact = self._load(run_id)
                if artifact.verification is None:
                    return manifest, artifact, ()
                path = self._directory(run_id) / _STAGE_OUTPUTS_FILE_NAME
                saved = _read(path, _SafeOutputs)
                verification = []
                for row in manifest.attempts:
                    if row.stage != "S07" or row.status != "SUCCEEDED":
                        continue
                    output = saved.attempts.get(f"S07-{row.index}")
                    if output is None or digest(output) != row.output_hash:
                        raise EvaluationError(
                            "PERSIST_FAILED", "Stored verification history changed."
                        )
                    verification.append((row.index, VerificationOutput.model_validate(output)))
                return manifest, artifact, tuple(verification)
        except ValidationError:
            raise EvaluationError(
                "PERSIST_FAILED", "Stored verification history is invalid."
            ) from None
        except (TaskError, OSError) as error:
            raise _blocked(error) from None

    def _selection_index(self) -> _Selections:
        path = _safe_path(self.selections)
        return _read(path, _Selections) if path.is_file() else _Selections()

    def select(self, run_id: str) -> None:
        try:
            with self.lock:
                manifest, _ = self._load(run_id)
                if manifest.benchmark is not None:
                    raise EvaluationError(
                        "INPUT_INVALID", "Benchmark runs cannot enter the personal profile."
                    )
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
                results = []
                for key, row in self._selection_index().records.items():
                    if (
                        row.config_fingerprint != config_fingerprint
                        or self._tombstone_path(row.task_key).is_file()
                    ):
                        continue
                    manifest, artifact = self._load(row.run_id)
                    if (
                        key != digest([row.task_key, row.config_fingerprint])
                        or manifest.task_key != row.task_key
                        or manifest.pin.config_fingerprint != row.config_fingerprint
                        or manifest.benchmark is not None
                    ):
                        raise EvaluationError("PERSIST_FAILED", "Selection does not match its run.")
                    results.append((manifest, artifact))
                return tuple(results)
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
        remaining = {ident: row for ident, row in index.records.items() if row.task_key != key}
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
