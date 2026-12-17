"""Local run lifecycle, audit ledger, and accepted artifact contracts."""

from contextlib import AbstractContextManager
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, Protocol

from pydantic import Field

from platform_core.domain.models.evaluation import RunPin
from platform_core.modules.evaluation.evaluation_config import EvaluationConfig
from platform_core.modules.evaluation.evaluation_context import (
    ApplicabilityOutput,
    CoachingItem,
    ExtractOutput,
    JudgeOutput,
    RiskOutput,
    SemanticOutput,
    Stage,
    TaskContext,
    VerificationOutput,
)
from platform_core.modules.task.models import Array, Digest, NonBlank, OpaqueId, TaskModel

type RunStatus = Literal["RUNNING", "COMPLETED", "FAILED", "INCOMPLETE", "CANCELLED"]
type AttemptStatus = Literal["STARTED", "SUCCEEDED", "FAILED", "CANCELLED", "SKIPPED_OPTIONAL"]


class Attempt(TaskModel):
    stage: Stage
    index: int
    status: AttemptStatus
    input_hash: Digest
    output_hash: Digest | None = None
    started_at: NonBlank
    ended_at: str | None = None
    error_code: str | None = None
    retryable: bool = False
    input_tokens: int | None = None
    output_tokens: int | None = None
    reserved_tokens: Annotated[int, Field(ge=0)] = 0
    usage_overage_tokens: Annotated[int, Field(ge=0)] = 0
    latency_ms: int | None = None
    provider_request_id: OpaqueId | None = None
    model_reported: OpaqueId | None = None
    model_revision: OpaqueId | None = None


class BenchmarkIdentity(TaskModel):
    experiment_id: OpaqueId
    dataset_hash: Digest
    script_hash: Digest | None = None
    protocol_hash: Digest | None = None
    expected_model_revision: OpaqueId | None = None
    replicate: Annotated[int, Field(ge=1, le=50)]


class RunManifest(TaskModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    pin: RunPin
    task_key: Digest
    task_id: OpaqueId
    synthetic: bool
    purpose: Literal["SYNTHETIC_REGRESSION", "PERSONAL"]
    pipeline_version: OpaqueId
    prompt_version: OpaqueId
    contract_version: OpaqueId
    normalization_version: OpaqueId
    prompt_hashes: dict[str, Digest]
    framework_projections: dict[str, Digest]
    config: EvaluationConfig
    privacy_approval_id: Digest | None
    benchmark: BenchmarkIdentity | None = None
    approved_payload_hash: Digest | None = None
    started_at: NonBlank
    ended_at: str | None = None
    status: RunStatus = "RUNNING"
    attempts: Array[Attempt] = ()
    error_code: str | None = None
    result_hash: Digest | None = None
    warnings: Array[str] = ()
    token_estimator: Literal["UTF8_BYTES_WITH_OUTPUT_RESERVATION"] = (
        "UTF8_BYTES_WITH_OUTPUT_RESERVATION"
    )
    cost: None = None


class FinalArtifact(TaskModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    pin: RunPin
    context: TaskContext
    applicability: ApplicabilityOutput
    extraction: ExtractOutput
    semantic: SemanticOutput
    judge: JudgeOutput
    verification: VerificationOutput | None = None
    risk: RiskOutput
    resolved_evidence: Array[dict[str, Any]]
    risk_report: dict[str, Any]
    score: dict[str, Any]
    coaching: Array[CoachingItem]

    def payload(self) -> dict[str, Any]:
        """Preserve the checksum representation of earlier artifacts without S07 output."""
        return self.model_dump(
            mode="json", exclude={"verification"} if self.verification is None else None
        )


class RunStore(Protocol):
    def writer(self, run_id: str) -> AbstractContextManager[None]: ...
    def begin(self, manifest: RunManifest) -> None: ...
    def update(self, manifest: RunManifest) -> None: ...
    def save_stage_output(
        self,
        manifest: RunManifest,
        stage: Stage,
        index: int,
        output: TaskModel,
    ) -> None: ...
    def commit(self, manifest: RunManifest, artifact: FinalArtifact) -> RunManifest: ...


def terminal_manifest(
    manifest: RunManifest,
    status: Literal["FAILED", "INCOMPLETE", "CANCELLED"],
    code: str,
) -> RunManifest:
    stamp = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    attempts = tuple(
        row.model_copy(
            update={
                "status": "CANCELLED" if status == "CANCELLED" else "FAILED",
                "error_code": code,
                "ended_at": stamp,
            }
        )
        if row.status == "STARTED"
        else row
        for row in manifest.attempts
    )
    return manifest.model_copy(
        update={
            "status": status,
            "ended_at": stamp,
            "error_code": code,
            "attempts": attempts,
            "result_hash": None,
        }
    )
