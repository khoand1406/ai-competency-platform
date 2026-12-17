"""Persist and recover experiment checkpoints independently of provider execution."""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from filelock import FileLock, Timeout

from platform_core.adapters.run_workspace import RunWorkspace
from platform_core.adapters.task_workspace import _read, _safe_path, _write
from platform_core.modules.benchmark.models import (
    BenchmarkSlot,
    ExperimentManifest,
    experiment_stop_reason,
)
from platform_core.modules.benchmark.protocol_lock import validate_protocol
from platform_core.modules.datasets.loader import dataset_digest
from platform_core.modules.datasets.models import FrozenTaskRef
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evaluation.run_records import RunManifest
from platform_core.modules.evaluation.run_session import utc_now
from platform_core.modules.task.errors import TaskError
from platform_core.modules.task.prepare import digest

_EXPERIMENT_ID = re.compile(r"[0-9a-f]{32}")


def plan_digest(manifest: ExperimentManifest) -> str:
    payload = manifest.model_dump(mode="json", exclude={"seal"})
    # Previous schemas were sealed before the budget fields existed.
    if manifest.schema_version != "1.3.0":
        payload.pop("usage_overage_tokens")
    if manifest.schema_version in {"1.0.0", "1.1.0"}:
        payload.pop("reserved_tokens")
        payload.pop("stop_reason")
        if manifest.protocol is None:
            payload.pop("protocol")
        else:
            payload["protocol"].pop("max_experiment_tokens")
    return digest(payload)


def experiment_path(store: RunWorkspace, experiment_id: str, *, create: bool = False) -> Path:
    if not _EXPERIMENT_ID.fullmatch(experiment_id):
        raise EvaluationError("INPUT_INVALID", "Invalid experiment ID.")
    path = _safe_path(store.root / "experiments" / f"{experiment_id}.json")
    if create:
        path.parent.mkdir(mode=0o700, exist_ok=True)
    return path


@contextmanager
def experiment_writer(
    store: RunWorkspace, experiment_id: str, *, create: bool = False
) -> Iterator[None]:
    """Hold the per-experiment lock across execution or recovery."""
    try:
        path = experiment_path(store, experiment_id, create=create)
        if not create and not path.is_file():
            raise EvaluationError("SOURCE_MISMATCH", " Experiment ledger was not found.")
        lock = FileLock(_safe_path(path.with_suffix(".lock")), timeout=0)
        lock.acquire()
    except Timeout:
        raise EvaluationError("EXPERIMENT_ACTIVE", "Another writer owns the experiment.") from None
    except (TaskError, OSError):
        raise EvaluationError("PERSIST_FAILED", "Cannot acquire experiment writer lock.") from None
    try:
        yield
    finally:
        lock.release()


def persist_experiment(
    store: RunWorkspace, manifest: ExperimentManifest, *, create: bool = False
) -> None:
    try:
        with store.lock:
            path = experiment_path(store, manifest.experiment_id, create=create)
            if create:
                if path.exists():
                    raise EvaluationError("PERSIST_FAILED", "Experiment already exists.")
            else:
                current = _read(path, ExperimentManifest)
                if current.status != "RUNNING":
                    raise EvaluationError(
                        "PERSIST_FAILED", "A sealed experiment cannot be changed."
                    )
                if current.protocol != manifest.protocol:
                    raise EvaluationError("PROTOCOL_MISMATCH", "Checkpoint protocol cannot change.")
            _write(path, manifest)
    except (TaskError, OSError):
        raise EvaluationError("PERSIST_FAILED", "Cannot persist experiment ledger.") from None


def seal_experiment(
    store: RunWorkspace,
    manifest: ExperimentManifest,
    status: Literal["FINISHED", "CANCELLED", "STOPPED"],
) -> ExperimentManifest:
    final = manifest.model_copy(update={"status": status, "ended_at": utc_now()})
    final = final.model_copy(update={"seal": plan_digest(final)})
    persist_experiment(store, final)
    return final


def read_experiment(store: RunWorkspace, experiment_id: str) -> ExperimentManifest:
    """Read and validate a running checkpoint or a sealed experiment."""
    try:
        with store.lock:
            path = experiment_path(store, experiment_id)
            if not path.is_file():
                raise EvaluationError("SOURCE_MISMATCH", "Experiment ledger was not found.")
            manifest = _read(path, ExperimentManifest)
    except (TaskError, OSError):
        raise EvaluationError("PERSIST_FAILED", "Cannot read experiment ledger.") from None

    refs = {ref.task_revision_id for ref in manifest.dataset.tasks}
    expected = {(revision, i) for revision in refs for i in range(1, manifest.repeats + 1)}
    actual = {(slot.task_revision_id, slot.replicate) for slot in manifest.slots}
    if manifest.status == "RUNNING":
        valid_seal = manifest.ended_at is None and manifest.seal is None
    else:
        valid_seal = manifest.ended_at is not None and manifest.seal == plan_digest(manifest)
    if (
        manifest.experiment_id != experiment_id
        or manifest.dataset.dataset_hash != dataset_digest(manifest.dataset)
        or any(not ref.synthetic for ref in manifest.dataset.tasks)
        or len(refs) != len(manifest.dataset.tasks)
        or actual != expected
        or len(actual) != len(manifest.slots)
        or len({slot.run_id for slot in manifest.slots}) != len(manifest.slots)
        or any(not _EXPERIMENT_ID.fullmatch(slot.run_id) for slot in manifest.slots)
        or not valid_seal
        or (
            manifest.status == "FINISHED"
            and any(slot.status == "PLANNED" for slot in manifest.slots)
        )
    ):
        raise EvaluationError(
            "DATASET_MISMATCH", "Experiment checkpoint or sealed plan is invalid."
        )
    if manifest.protocol is not None:
        validate_protocol(manifest.protocol)
        execution = manifest.protocol.execution
        if (
            execution.dataset_hash != manifest.dataset.dataset_hash
            or execution.config_fingerprint != manifest.config_fingerprint
            or execution.script_hash != manifest.script_hash
            or execution.repeats != manifest.repeats
        ):
            raise EvaluationError(
                "PROTOCOL_MISMATCH", "Experiment differs from its locked protocol."
            )
    return manifest


def matches_run(
    run: RunManifest, slot: BenchmarkSlot, ref: FrozenTaskRef, experiment: ExperimentManifest
) -> bool:
    identity = run.benchmark
    dataset = experiment.dataset
    return (
        identity is not None
        and identity.experiment_id == experiment.experiment_id
        and identity.dataset_hash == dataset.dataset_hash
        and identity.replicate == slot.replicate
        and identity.script_hash == experiment.script_hash
        and identity.protocol_hash == experiment.protocol_hash
        and identity.expected_model_revision == experiment.expected_model_revision
        and run.pin.run_id == slot.run_id
        and run.task_id == ref.task_id
        and run.task_key == ref.task_key
        and run.pin.task_revision_id == ref.task_revision_id
        and run.pin.input_sha256 == ref.snapshot_hash
        and run.pin.config_fingerprint == experiment.config_fingerprint
        and run.pin.framework_version == dataset.framework_version
        and run.pin.rubric_version == dataset.rubric_version
        and run.pin.framework_sha256 == dataset.framework_hash
        and run.pin.schema_sha256 == dataset.framework_schema_hash
        and run.synthetic == ref.synthetic
    )


def _recovery_run(
    store: RunWorkspace, experiment: ExperimentManifest, slot: BenchmarkSlot, ref: FrozenTaskRef
) -> RunManifest | None:
    try:
        run = store.read_manifest(slot.run_id)
    except EvaluationError as error:
        if error.code == "SOURCE_MISMATCH" and slot.status != "COMPLETED":
            return None
        raise
    if not matches_run(run, slot, ref, experiment):
        raise EvaluationError(
            "RUN_BINDING_MISMATCH", f"Run {slot.run_id} does not match its experiment slot."
        )
    if run.status == "COMPLETED":
        try:
            committed, _ = store.load(slot.run_id)
        except EvaluationError as error:
            raise EvaluationError(
                error.code, f"Run {slot.run_id} failed commit verification. {error}"
            ) from None
        if committed != run:
            raise EvaluationError("PERSIST_FAILED", f"Run {slot.run_id} changed during recovery.")
    elif slot.status == "COMPLETED":
        raise EvaluationError("PERSIST_FAILED", f"Run {slot.run_id} lost its commit marker.")
    return run

def _process_recovery_slot(
    store: RunWorkspace,
    experiment: ExperimentManifest,
    slot: BenchmarkSlot,
    ref: FrozenTaskRef,
    reserved_tokens: int | None,
    usage_overage_tokens: int | None,
    reason: str | None,
) -> tuple[BenchmarkSlot, RunManifest | None, int | None, int | None, str | None]:
    run = _recovery_run(store, experiment, slot, ref)
    if run is None:
        return slot, None, reserved_tokens, usage_overage_tokens, reason
    if reserved_tokens is not None and slot.status == "PLANNED":
        reserved_tokens += sum(attempt.reserved_tokens for attempt in run.attempts)
        if usage_overage_tokens is not None:
            usage_overage_tokens += sum(
                attempt.usage_overage_tokens for attempt in run.attempts
            )
        last_error = run.attempts[-1].error_code if run.attempts else None
        reason = (
            experiment_stop_reason(run.error_code)
            or experiment_stop_reason(last_error)
            or reason
        )
    if run.status == "RUNNING":
        return slot, run, reserved_tokens, usage_overage_tokens, reason
    updated = slot.model_copy(update={"status": run.status, "error_code": run.error_code})
    return updated, None, reserved_tokens, usage_overage_tokens, reason


def _recover_slots(
    store: RunWorkspace, manifest: ExperimentManifest
) -> tuple[list[BenchmarkSlot], list[tuple[int, RunManifest]], int | None, int | None, str | None]:
    refs = {ref.task_revision_id: ref for ref in manifest.dataset.tasks}
    slots = list(manifest.slots)
    interrupted: list[tuple[int, RunManifest]] = []
    reserved_tokens = manifest.reserved_tokens
    usage_overage_tokens = manifest.usage_overage_tokens
    reason = None
    for index, slot in enumerate(manifest.slots):
        updated, run, reserved_tokens, usage_overage_tokens, reason = _process_recovery_slot(
            store,
            manifest,
            slot,
            refs[slot.task_revision_id],
            reserved_tokens,
            usage_overage_tokens,
            reason,
        )
        slots[index] = updated
        if run is not None:
            interrupted.append((index, run))
    return slots, interrupted, reserved_tokens, usage_overage_tokens, reason


def _validate_recovered_budget(
    manifest: ExperimentManifest,
    reserved_tokens: int | None,
    usage_overage_tokens: int | None,
    reason: str | None,
) -> str | None:
    limit = manifest.max_experiment_tokens
    if reserved_tokens is not None and limit is not None:
        if reserved_tokens > limit:
            raise EvaluationError("PERSIST_FAILED", "Recovered reservations exceed the locked cap.")
        if reserved_tokens + (usage_overage_tokens or 0) > limit:
            return "EXPERIMENT_BUDGET_EXCEEDED"
    return reason


def _recover_interrupted_runs(
    store: RunWorkspace,
    slots: list[BenchmarkSlot],
    interrupted: list[tuple[int, RunManifest]],
) -> None:
    for index, expected in interrupted:
        run = store.recover(expected.pin.run_id, expected=expected)
        slots[index] = slots[index].model_copy(
            update={"status": run.status, "error_code": run.error_code}
        )


def _seal_recovered_experiment(
    store: RunWorkspace,
    manifest: ExperimentManifest,
    slots: list[BenchmarkSlot],
    reserved_tokens: int | None,
    usage_overage_tokens: int | None,
    reason: str | None,
) -> ExperimentManifest:
    final = manifest.model_copy(
        update={
            "slots": tuple(slots),
            "reserved_tokens": reserved_tokens,
            "usage_overage_tokens": usage_overage_tokens,
            "stop_reason": reason,
        }
    )
    if reason is not None:
        return seal_experiment(store, final, "STOPPED")
    if any(slot.status == "PLANNED" for slot in slots):
        return seal_experiment(store, final, "CANCELLED")
    return seal_experiment(store, final, "FINISHED")


def recover_experiment(store: RunWorkspace, experiment_id: str) -> ExperimentManifest:
    """Reconcile a stopped experiment with its durable M3 runs and seal the ledger."""
    with experiment_writer(store, experiment_id):
        manifest = read_experiment(store, experiment_id)
        if manifest.status != "RUNNING":
            return manifest

        slots, interrupted, reserved_tokens, usage_overage_tokens, reason = _recover_slots(
            store, manifest
        )
        reason = _validate_recovered_budget(
            manifest, reserved_tokens, usage_overage_tokens, reason
        )
        _recover_interrupted_runs(store, slots, interrupted)
        return _seal_recovered_experiment(
            store,
            manifest,
            slots,
            reserved_tokens,
            usage_overage_tokens,
            reason,
        )
