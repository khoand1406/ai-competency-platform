"""Local run lifecycle, audit ledger, and accepted artifact contracts."""

from typing import Any, Literal, Protocol

from platform_core.domain.models.evaluation import RunPin
from platform_core.evaluation.evaluation_config import EvaluationConfig
from platform_core.evaluation.evaluation_context import (
    ApplicabilityOutput,
    CoachingItem,
    ExtractOutput,
    JudgeOutput,
    RiskOutput,
    SemanticOutput,
    Stage,
    TaskContext,
)
from platform_core.task.models import Array, Digest, NonBlank, OpaqueId, TaskModel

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
    reserved_tokens: int = 0
    latency_ms: int | None = None
    provider_request_id: OpaqueId | None = None
    model_reported: OpaqueId | None = None
    model_revision: OpaqueId | None = None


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
    risk: RiskOutput
    resolved_evidence: Array[dict[str, Any]]
    risk_report: dict[str, Any]
    score: dict[str, Any]
    coaching: Array[CoachingItem]


class RunStore(Protocol):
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
