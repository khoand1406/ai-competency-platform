"""Per-run provider transport, attempt ledger and resource limits."""

import asyncio
import random
import re
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from math import isfinite
from time import monotonic
from typing import Any

from pydantic import ValidationError

from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evaluation.evaluation_config import EvaluationConfig
from platform_core.modules.evaluation.evaluation_context import ProviderStage, Stage
from platform_core.modules.evaluation.prompts import instructions
from platform_core.modules.evaluation.run_records import Attempt, RunManifest, RunStore
from platform_core.modules.evidence.validation import check_safe_text
from platform_core.modules.llm.port import LLMClient, ProviderFailure, StageRequest, StageResponse
from platform_core.modules.task.models import TaskModel
from platform_core.modules.task.prepare import canonical_bytes, digest
from platform_core.strict_json import StrictJsonError, parse_json

_TRANSIENT = frozenset({"TIMEOUT", "PROVIDER_RATE_LIMIT", "TRANSIENT_NETWORK"})
_REPAIR = frozenset(
    {
        "OUTPUT_SCHEMA_INVALID",
        "INVALID_REFERENCE",
        "INVALID_QUOTE",
        "ATTRIBUTION_MISMATCH",
        "RATING_CONTRACT_INVALID",
        "RISK_CONTRACT_INVALID",
    }
)
_PROVIDER_CODES = _TRANSIENT | {
    "PROVIDER_AUTH",
    "PROVIDER_POLICY",
    "BUDGET_EXCEEDED",
    "CONTEXT_LIMIT",
}
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")


def utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


@dataclass(slots=True)
class ExperimentBudget:
    max_tokens: int
    reserved_tokens: int = 0
    usage_overage_tokens: int = 0

    def require_room(self, tokens: int) -> None:
        if self.reserved_tokens + self.usage_overage_tokens + tokens > self.max_tokens:
            raise EvaluationError("EXPERIMENT_BUDGET_EXCEEDED", "Experiment token limit exceeded.")


class RunSession:
    def __init__(
        self,
        config: EvaluationConfig,
        client: LLMClient,
        store: RunStore,
        manifest: RunManifest,
        experiment_budget: ExperimentBudget | None = None,
    ):
        self.config = config
        self.client = client
        self.store = store
        self.manifest = manifest
        self.experiment_budget = experiment_budget
        self.deadline = monotonic() + config.run_timeout
        self.reserved = 0
        self.closed = False
        self.repair_counts: dict[ProviderStage, int] = {}

    def remaining(self) -> float:
        remaining = self.deadline - monotonic()
        if remaining <= 0:
            raise EvaluationError("TIMEOUT", "Offline run deadline exceeded.")
        return remaining

    def start_attempt(
        self, stage: Stage, index: int, input_hash: str, *, reserved_tokens: int = 0
    ) -> int:
        row = Attempt(
            stage=stage,
            index=index,
            status="STARTED",
            input_hash=input_hash,
            started_at=utc_now(),
            reserved_tokens=reserved_tokens,
        )
        manifest = self.manifest.model_copy(update={"attempts": (*self.manifest.attempts, row)})
        self.store.update(manifest)
        self.manifest = manifest
        return len(self.manifest.attempts) - 1

    def finish_attempt(self, position: int, **values: Any) -> None:
        attempts = list(self.manifest.attempts)
        attempts[position] = attempts[position].model_copy(update={"ended_at": utc_now(), **values})
        self.manifest = self.manifest.model_copy(update={"attempts": tuple(attempts)})
        self.store.update(self.manifest)

    def local[T](
        self,
        stage: Stage,
        action: Callable[[], T],
        input_hash: str,
        index: int = 1,
        *,
        output_digest: Callable[[T], str] | None = None,
    ) -> T:
        self.remaining()
        position = self.start_attempt(stage, index, input_hash)
        try:
            result = action()
        except EvaluationError as error:
            self.finish_attempt(position, status="FAILED", error_code=error.code)
            raise
        self.finish_attempt(
            position,
            status="SUCCEEDED",
            output_hash=output_digest(result) if output_digest is not None else None,
        )
        return result

    @staticmethod
    def _validate_metadata_values(values: dict[str, Any]) -> None:
        for value in values.values():
            if value is None:
                continue
            if not isinstance(value, str) or not _SAFE_ID.fullmatch(value):
                raise EvaluationError("OUTPUT_SCHEMA_INVALID", "Invalid provider metadata.")
            check_safe_text(value)

    @staticmethod
    def _validate_provider_identity(response: StageResponse) -> None:
        if response.provider != "fake" or response.model_reported != "seacf-fake-v1":
            raise EvaluationError(
                "PROVIDER_POLICY", "Provider identity differs from the pinned fake."
            )

    @staticmethod
    def _validate_request_id(response: StageResponse, request: StageRequest) -> None:
        if response.request_id is not None and response.request_id != request.request_id:
            raise EvaluationError(
                "OUTPUT_SCHEMA_INVALID", "Provider request identifier does not match."
            )

    @staticmethod
    def _validate_usage(response: StageResponse) -> None:
        for token_count in (response.input_tokens, response.output_tokens):
            if token_count is None:
                continue
            if type(token_count) is not int or token_count < 0:
                raise EvaluationError("OUTPUT_SCHEMA_INVALID", "Invalid provider usage metadata.")

    @staticmethod
    def _validate_output_limit(response: StageResponse, request: StageRequest) -> None:
        output_tokens = response.output_tokens
        if len(response.output) > request.max_output_tokens or (
            output_tokens is not None and output_tokens > request.max_output_tokens
        ):
            raise EvaluationError(
                "BUDGET_EXCEEDED", "Provider output exceeds the configured limit."
            )

    @classmethod
    def _metadata(cls, response: StageResponse, request: StageRequest) -> dict[str, Any]:
        values = {
            "model_reported": response.model_reported,
            "model_revision": response.model_revision,
            "provider_request_id": response.request_id,
        }
        cls._validate_metadata_values(values)
        cls._validate_provider_identity(response)
        cls._validate_request_id(response, request)
        cls._validate_usage(response)
        return {
            **values,
            "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens,
        }

    def _account_usage(
        self, response: StageResponse, request: StageRequest, estimated: int, meta: dict[str, Any]
    ) -> None:
        overage = max(0, (response.input_tokens or 0) - estimated) + max(
            0, (response.output_tokens or 0) - request.max_output_tokens
        )
        meta["usage_overage_tokens"] = overage
        self.reserved += overage
        if self.experiment_budget is not None:
            self.experiment_budget.usage_overage_tokens += overage
            self.experiment_budget.require_room(0)
        if self.reserved > self.config.max_run_tokens:
            raise EvaluationError("BUDGET_EXCEEDED", "Actual provider usage exceeds the run limit.")

    def _prepare_request(
        self,
        stage: ProviderStage,
        system: str,
        schema: dict[str, Any],
        inputs: dict[str, Any],
        index: int,
        remaining: float,
    ) -> tuple[StageRequest, int, int, str]:
        payload = {
            "instructions": system,
            "input": inputs,
            "schema": schema,
            "max_output_tokens": self.config.max_output_tokens,
        }
        estimated = len(canonical_bytes(payload))
        reserved = estimated + self.config.max_output_tokens
        if estimated > self.config.max_input_tokens:
            raise EvaluationError("CONTEXT_LIMIT", "Stage input exceeds its configured limit.")
        if self.reserved + reserved > self.config.max_run_tokens:
            raise EvaluationError("BUDGET_EXCEEDED", "Run token reservation limit exceeded.")
        input_hash = digest(payload)
        request_timeout = min(remaining, self.config.request_timeout)
        request = StageRequest(
            stage,
            f"{self.manifest.pin.run_id}-{stage}-{index}",
            system,
            canonical_bytes(inputs),
            canonical_bytes(schema),
            input_hash,
            self.config.max_output_tokens,
            monotonic() + request_timeout,
            self.manifest.pin.config_fingerprint,
        )
        return request, reserved, estimated, input_hash

    def _process_response[Wire: TaskModel, T](
        self,
        model: type[Wire],
        response: StageResponse,
        request: StageRequest,
        estimated: int,
        validate: Callable[[Wire, int, str], T],
        index: int,
        input_hash: str,
        meta: dict[str, Any],
    ) -> tuple[Wire, T, dict[str, Any]]:
        meta.update(self._metadata(response, request))
        self._account_usage(response, request, estimated, meta)
        benchmark = self.manifest.benchmark
        if (
            benchmark is not None
            and benchmark.expected_model_revision is not None
            and response.model_revision != benchmark.expected_model_revision
        ):
            raise EvaluationError(
                "MODEL_REVISION_MISMATCH", "Response model revision differs from the protocol."
            )
        self._validate_output_limit(response, request)
        if response.finish_reason != "stop":
            raise EvaluationError("OUTPUT_SCHEMA_INVALID", "Provider output was not complete.")
        try:
            proposal = model.model_validate(
                parse_json(response.output, max_bytes=self.config.max_output_tokens)
            )
        except (ValidationError, StrictJsonError):
            raise EvaluationError(
                "OUTPUT_SCHEMA_INVALID", "Provider returned invalid structured data."
            ) from None
        accepted = validate(proposal, index, input_hash)
        return proposal, accepted, meta

    def _can_retry(self, code: str, index: int, repairs: int) -> bool:
        return index < self.config.max_attempts and (
            code in _TRANSIENT or (code in _REPAIR and repairs == 0)
        )

    @staticmethod
    def _provider_code(failure: ProviderFailure) -> str:
        return failure.code if failure.code in _PROVIDER_CODES else "PROVIDER_FAILED"

    async def _wait_before_retry(self, index: int, retry_after: float | None) -> None:
        delay = self.config.retry_base_seconds * (2 ** (index - 1)) * random.uniform(0.8, 1.2)
        if retry_after is not None and isfinite(retry_after):
            delay = max(delay, retry_after)
        if delay >= self.remaining():
            raise EvaluationError("TIMEOUT", "Retry delay exceeds the run deadline.")
        await asyncio.sleep(delay)

    async def _handle_failed_attempt(
        self,
        position: int,
        started: float,
        code: str,
        index: int,
        repairs: int,
        retry_after: float | None,
        meta: dict[str, Any],
    ) -> tuple[str | None, int]:
        can_retry = self._can_retry(code, index, repairs)
        self.finish_attempt(
            position,
            status="FAILED",
            error_code=code,
            retryable=can_retry,
            latency_ms=int((monotonic() - started) * 1000),
            **meta,
        )
        if not can_retry:
            raise EvaluationError(code, "A mandatory evaluation stage failed.")

        repair_code = None
        if code in _REPAIR:
            repair_code = code
            repairs += 1
        await self._wait_before_retry(index, retry_after)
        return repair_code, repairs

    async def ask[Wire: TaskModel, T](
        self,
        stage: ProviderStage,
        model: type[Wire],
        data: dict[str, Any],
        validate: Callable[[Wire, int, str], T],
    ) -> tuple[Wire, T]:
        schema = model.model_json_schema()
        system = instructions(stage)
        repair_code = None
        repairs = self.repair_counts.get(stage, 0)
        used = sum(row.stage == stage for row in self.manifest.attempts)
        for index in range(used + 1, self.config.max_attempts + 1):
            remaining = self.remaining()
            inputs = {**data, "repair_code": repair_code} if repair_code is not None else data
            request, reserved, estimated, input_hash = self._prepare_request(
                stage, system, schema, inputs, index, remaining
            )
            if self.experiment_budget is not None:
                self.experiment_budget.require_room(reserved)
            position = self.start_attempt(stage, index, input_hash, reserved_tokens=reserved)
            self.reserved += reserved
            if self.experiment_budget is not None:
                self.experiment_budget.reserved_tokens += reserved
            started = monotonic()
            retry_after: float | None = None
            meta: dict[str, Any] = {}
            try:
                response = await self._generate(request)
                self.remaining()
                proposal, accepted, meta = self._process_response(
                    model, response, request, estimated, validate, index, input_hash, meta
                )
            except asyncio.CancelledError:
                # The durable interruption can be closed by workspace recovery.
                with suppress(EvaluationError):
                    self.finish_attempt(
                        position, status="CANCELLED", error_code="CANCELLED", **meta
                    )
                raise
            except ProviderFailure as failure:
                code = self._provider_code(failure)
                retry_after = failure.retry_after
            except EvaluationError as failure:
                code = failure.code
            else:
                self.store.save_stage_output(self.manifest, stage, index, proposal)
                self.finish_attempt(
                    position,
                    status="SUCCEEDED",
                    output_hash=digest(proposal.model_dump(mode="json")),
                    latency_ms=int((monotonic() - started) * 1000),
                    **meta,
                )
                return proposal, accepted

            repair_code, repairs = await self._handle_failed_attempt(
                position,
                started,
                code,
                index,
                repairs,
                retry_after,
                meta,
            )
            self.repair_counts[stage] = repairs
        raise EvaluationError("ATTEMPT_LIMIT", "Stage attempt budget exhausted.")

    async def _generate(self, request: StageRequest) -> StageResponse:
        try:
            async with asyncio.timeout_at(request.deadline_monotonic):
                response = await self.client.generate(request)
            if monotonic() >= request.deadline_monotonic:
                raise TimeoutError
            return response
        except TimeoutError:
            raise ProviderFailure("TIMEOUT") from None
        except ProviderFailure:
            raise
        except Exception:
            raise ProviderFailure("PROVIDER_FAILED") from None

    async def close(self) -> None:
        if not self.closed:
            self.closed = True
            try:
                async with asyncio.timeout(min(2, self.config.request_timeout)):
                    await self.client.aclose()
            except Exception:
                self.manifest = self.manifest.model_copy(
                    update={
                        "warnings": (*self.manifest.warnings, "PROVIDER_CLOSE_FAILED"),
                    }
                )
