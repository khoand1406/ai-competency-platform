"""Experiment plan and outcomes with metadata for the preregistered protocol."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from platform_core.modules.datasets.models import DatasetManifest
from platform_core.modules.task.models import Array, Digest, OpaqueId, TaskModel

type SlotStatus = Literal["PLANNED", "COMPLETED", "FAILED", "INCOMPLETE", "CANCELLED"]


class ProtocolInputs(TaskModel):
    dataset_hash: Digest
    config_fingerprint: Digest
    model_revision: OpaqueId
    script_hash: Digest | None
    repeats: Annotated[int, Field(ge=1, le=50)]


class BenchmarkProtocol(TaskModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    execution: ProtocolInputs
    baseline_hash: Digest
    metrics_version: OpaqueId
    protocol_hash: Digest


class BenchmarkSlot(TaskModel):
    task_revision_id: Digest
    replicate: Annotated[int, Field(ge=1, le=50)]
    run_id: OpaqueId
    status: SlotStatus = "PLANNED"
    error_code: OpaqueId | None = None


class ExperimentManifest(TaskModel):
    schema_version: Literal["1.0.0", "1.1.0"] = "1.0.0"
    experiment_id: OpaqueId
    dataset: DatasetManifest
    config_fingerprint: Digest
    script_hash: Digest | None = None
    repeats: Annotated[int, Field(ge=1, le=50)]
    started_at: str
    ended_at: str | None = None
    status: Literal["RUNNING", "FINISHED", "CANCELLED"] = "RUNNING"
    slots: Array[BenchmarkSlot]
    protocol: BenchmarkProtocol | None = None
    seal: Digest | None = None

    @model_validator(mode="after")
    def validate_protocol_version(self) -> Self:
        if (self.schema_version == "1.1.0") != (self.protocol is not None):
            raise ValueError("Experiment schema and protocol are inconsistent.")
        return self

    @property
    def protocol_hash(self) -> str | None:
        return self.protocol.protocol_hash if self.protocol is not None else None
