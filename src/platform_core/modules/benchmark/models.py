"""Experiment plan and outcomes with metadata for the preregistered protocol."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from platform_core.modules.datasets.models import DatasetManifest
from platform_core.modules.task.models import Array, Digest, OpaqueId, TaskModel

type SlotStatus = Literal["PLANNED", "COMPLETED", "FAILED", "INCOMPLETE", "CANCELLED"]
type ExperimentStopReason = Literal[
    "EXPERIMENT_BUDGET_EXCEEDED", "APPROVAL_REQUIRED", "PRIVACY_BLOCKED", "MODEL_REVISION_MISMATCH"
]
DEFAULT_MAX_EXPERIMENT_TOKENS = 50_000_000


def experiment_stop_reason(code: str | None) -> ExperimentStopReason | None:
    match code:
        case (
            "EXPERIMENT_BUDGET_EXCEEDED"
            | "APPROVAL_REQUIRED"
            | "PRIVACY_BLOCKED"
            | "MODEL_REVISION_MISMATCH" as reason
        ):
            return reason
        case _:
            return None


class ProtocolInputs(TaskModel):
    dataset_hash: Digest
    config_fingerprint: Digest
    model_revision: OpaqueId
    script_hash: Digest | None
    repeats: Annotated[int, Field(ge=1, le=50)]


class BenchmarkProtocol(TaskModel):
    schema_version: Literal["1.0.0", "1.1.0", "1.2.0"] = "1.0.0"
    execution: ProtocolInputs
    baseline_hash: Digest
    metrics_version: OpaqueId
    max_experiment_tokens: Annotated[int, Field(ge=1)] | None = None
    protocol_hash: Digest

    @model_validator(mode="after")
    def validate_budget_version(self) -> Self:
        if (self.schema_version != "1.0.0") != (self.max_experiment_tokens is not None):
            raise ValueError("Protocol schema and token limit are inconsistent.")
        return self


class BenchmarkSlot(TaskModel):
    task_revision_id: Digest
    replicate: Annotated[int, Field(ge=1, le=50)]
    run_id: OpaqueId
    status: SlotStatus = "PLANNED"
    error_code: OpaqueId | None = None


class ExperimentManifest(TaskModel):
    schema_version: Literal["1.0.0", "1.1.0", "1.2.0", "1.3.0"] = "1.0.0"
    experiment_id: OpaqueId
    dataset: DatasetManifest
    config_fingerprint: Digest
    script_hash: Digest | None = None
    repeats: Annotated[int, Field(ge=1, le=50)]
    started_at: str
    ended_at: str | None = None
    status: Literal["RUNNING", "FINISHED", "CANCELLED", "STOPPED"] = "RUNNING"
    slots: Array[BenchmarkSlot]
    protocol: BenchmarkProtocol | None = None
    reserved_tokens: Annotated[int, Field(ge=0)] | None = None
    usage_overage_tokens: Annotated[int, Field(ge=0)] | None = None
    stop_reason: ExperimentStopReason | None = None
    seal: Digest | None = None

    @model_validator(mode="after")
    def validate_protocol_version(self) -> Self:
        if (self.schema_version != "1.0.0") != (self.protocol is not None):
            raise ValueError("Experiment schema and protocol are inconsistent.")
        limit = self.protocol.max_experiment_tokens if self.protocol is not None else None
        has_budget = self.schema_version in {"1.2.0", "1.3.0"}
        if has_budget != (limit is not None) or has_budget != (self.reserved_tokens is not None):
            raise ValueError("Experiment schema and budget are inconsistent.")
        if (self.status == "STOPPED") != (self.stop_reason is not None) or (
            self.status == "STOPPED" and not has_budget
        ):
            raise ValueError("A stopped experiment requires a stop reason.")
        if self.reserved_tokens is not None and limit is not None and self.reserved_tokens > limit:
            raise ValueError("Experiment reservations exceed the locked token cap.")
        reconciles_usage = self.schema_version == "1.3.0"
        if self.protocol is not None and reconciles_usage != (
            self.protocol.schema_version == "1.2.0"
        ):
            raise ValueError("Experiment schema and protocol policy are inconsistent.")
        if reconciles_usage != (self.usage_overage_tokens is not None):
            raise ValueError("Experiment schema and usage accounting are inconsistent.")
        if (
            self.accounted_tokens is not None
            and limit is not None
            and self.accounted_tokens > limit
            and self.stop_reason != "EXPERIMENT_BUDGET_EXCEEDED"
        ):
            raise ValueError("Usage above the cap requires a budget stop.")
        return self

    @property
    def protocol_hash(self) -> str | None:
        return self.protocol.protocol_hash if self.protocol is not None else None

    @property
    def max_experiment_tokens(self) -> int | None:
        return self.protocol.max_experiment_tokens if self.protocol is not None else None

    @property
    def accounted_tokens(self) -> int | None:
        if self.reserved_tokens is None or self.usage_overage_tokens is None:
            return None
        return self.reserved_tokens + self.usage_overage_tokens

    @property
    def expected_model_revision(self) -> str | None:
        if self.schema_version == "1.3.0" and self.protocol is not None:
            return self.protocol.execution.model_revision
        return None
