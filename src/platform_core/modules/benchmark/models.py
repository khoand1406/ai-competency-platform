"""Experiment plan and outcomes, deliberately free of baselines and task text."""

from typing import Annotated, Literal

from pydantic import Field

from platform_core.modules.datasets.models import DatasetManifest
from platform_core.modules.task.models import Array, Digest, OpaqueId, TaskModel

type SlotStatus = Literal["PLANNED", "COMPLETED", "FAILED", "INCOMPLETE", "CANCELLED"]


class BenchmarkSlot(TaskModel):
    task_revision_id: Digest
    replicate: Annotated[int, Field(ge=1, le=50)]
    run_id: OpaqueId
    status: SlotStatus = "PLANNED"
    error_code: OpaqueId | None = None


class ExperimentManifest(TaskModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    experiment_id: OpaqueId
    dataset: DatasetManifest
    config_fingerprint: Digest
    script_hash: Digest | None = None
    repeats: Annotated[int, Field(ge=1, le=50)]
    started_at: str
    ended_at: str | None = None
    status: Literal["RUNNING", "FINISHED", "CANCELLED"] = "RUNNING"
    slots: Array[BenchmarkSlot]
    seal: Digest | None = None
