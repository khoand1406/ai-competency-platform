"""Sequential S00–S11 orchestration with bounded and auditable provider attempts."""

import asyncio
import random
import re
from collections.abc import Callable
from datetime import UTC, datetime
from math import isfinite
from time import monotonic
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from platform_core.domain.models.evaluation import RunPin, SemanticVerdict
from platform_core.domain.models.rating import CriterionRating
from platform_core.evaluation.errors import EvaluationError
from platform_core.evaluation.evaluation_config import EvaluationConfig
from platform_core.evaluation.evaluation_context import (
    ApplicabilityOutput,
    CoachingItem,
    EvaluationContext,
    ExtractOutput,
    JudgeOutput,
    ProviderStage,
    RiskOutput,
    SemanticOutput,
    Stage,
    TaskContext,
)
from platform_core.evaluation.prompts import (
    CONTRACT_VERSION,
    PIPELINE_VERSION,
    PROMPT_VERSION,
    instructions,
    json_projection,
    prompt_hashes,
    rubric_projection,
    task_projection,
)
from platform_core.evaluation.result import AcceptedResult, pin_run, validate_result
from platform_core.evaluation.run_records import Attempt, FinalArtifact, RunManifest, RunStore
from platform_core.evaluation.stage_validation import (
    coach,
    evidence_projection,
    risk_data,
    score_data,
    stamp_ratings,
    validate_context,
)
from platform_core.evidence.scoring import score_task
from platform_core.evidence.validation import (
    EvidenceBatch,
    aliases_for,
    check_run_pin,
    check_safe_text,
    validate_evidence,
    validate_semantics,
)
from platform_core.judge.validation import validate_applicability, validate_ratings
from platform_core.llm.port import LLMClient, ProviderFailure, StageRequest, StageResponse
from platform_core.strict_json import StrictJsonError, parse_json
from platform_core.task.models import TaskModel
from platform_core.task.prepare import canonical_bytes, digest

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
_OUTPUTS: dict[ProviderStage, type[TaskModel]] = {
    "S01": TaskContext,
    "S02": ApplicabilityOutput,
    "S03": ExtractOutput,
    "S05": SemanticOutput,
    "S06": JudgeOutput,
    "S08": RiskOutput,
}


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


class _Run:
    def __init__(
        self, config: EvaluationConfig, client: LLMClient, store: RunStore, manifest: RunManifest
    ):
        self.config = config
        self.client = client
        self.store = store
        self.manifest = manifest
        self.deadline = monotonic() + config.run_timeout
        self.reserved = 0
        self.closed = False

    def _remaining(self) -> float:
        remaining = self.deadline - monotonic()
        if remaining <= 0:
            raise EvaluationError("TIMEOUT", "Offline run deadline exceeded.")
        return remaining

    def _start(self, stage: Stage, index: int, input_hash: str) -> int:
        row = Attempt(
            stage=stage, index=index, status="STARTED", input_hash=input_hash, started_at=_now()
        )
        self.manifest = self.manifest.model_copy(
            update={"attempts": (*self.manifest.attempts, row)}
        )
        self.store.update(self.manifest)
        return len(self.manifest.attempts) - 1

    def _finish(self, position: int, **values: Any) -> None:
        attempts = list(self.manifest.attempts)
        attempts[position] = attempts[position].model_copy(update={"ended_at": _now(), **values})
        self.manifest = self.manifest.model_copy(update={"attempts": tuple(attempts)})
        self.store.update(self.manifest)

    def local[T](self, stage: Stage, action: Callable[[], T], input_hash: str, index: int = 1) -> T:
        self._remaining()
        position = self._start(stage, index, input_hash)
        try:
            result = action()
        except EvaluationError as error:
            self._finish(position, status="FAILED", error_code=error.code)
            raise
        self._finish(position, status="SUCCEEDED")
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
        cls._validate_output_limit(response, request)
        return {
            **values,
            "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens,
        }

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
        self.reserved += reserved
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
        if response.input_tokens is not None and response.input_tokens > estimated:
            self.reserved += response.input_tokens - estimated
            if self.reserved > self.config.max_run_tokens:
                raise EvaluationError(
                    "BUDGET_EXCEEDED", "Actual provider usage exceeds the run limit."
                )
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
        if delay >= self._remaining():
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
        self._finish(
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
        repairs = 0
        for index in range(1, self.config.max_attempts + 1):
            remaining = self._remaining()
            inputs = {**data, "repair_code": repair_code} if repair_code is not None else data
            request, reserved, estimated, input_hash = self._prepare_request(
                stage, system, schema, inputs, index, remaining
            )
            position = self._start(stage, index, input_hash)
            started = monotonic()
            retry_after: float | None = None
            meta: dict[str, Any] = {"reserved_tokens": reserved}
            try:
                response = await self._generate(request)
                self._remaining()
                proposal, accepted, meta = self._process_response(
                    model, response, request, estimated, validate, index, input_hash, meta
                )
            except asyncio.CancelledError:
                self._finish(position, status="CANCELLED", error_code="CANCELLED", **meta)
                raise
            except ProviderFailure as failure:
                code = self._provider_code(failure)
                retry_after = failure.retry_after
            except EvaluationError as failure:
                code = failure.code
            else:
                self.store.save_stage_output(self.manifest, stage, index, proposal)
                self._finish(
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
        raise AssertionError("Configured attempt limit must be positive.")

    async def _generate(self, request: StageRequest) -> StageResponse:
        try:
            async with asyncio.timeout_at(request.deadline_monotonic):
                return await self.client.generate(request)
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

    def terminal(self, status: str, code: str) -> RunManifest:
        stamp = _now()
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
            for row in self.manifest.attempts
        )
        return self.manifest.model_copy(
            update={
                "status": status,
                "ended_at": stamp,
                "error_code": code,
                "attempts": attempts,
            }
        )


class EvaluationOrchestrator:
    def __init__(
        self, evaluation_config: EvaluationConfig, client: LLMClient, store: RunStore
    ) -> None:
        self.config = evaluation_config
        self.client = client
        self.store = store

    @staticmethod
    def _precheck(run: _Run, pin: RunPin, context: EvaluationContext) -> dict[str, Any]:
        def precheck() -> dict[str, Any]:
            check_run_pin(pin, context.task, context.framework)
            if context.task.content.privacy_status != "PENDING" or (
                not context.task.content.task.synthetic
                and (context.approval is None or not context.approval.allows(context.task))
            ):
                raise EvaluationError(
                    "APPROVAL_REQUIRED", "A cleared task and matching approval are required."
                )
            projected = task_projection(context)
            check_safe_text(
                projected["goal"],
                *(row["content_sanitized"] for row in projected["messages"]),
            )
            return projected

        return run.local("S00", precheck, pin.input_sha256)

    @staticmethod
    def _partition_claims(
        claims: list[dict[str, Any]],
        verdicts: dict[str, SemanticVerdict],
    ) -> tuple[list[dict[str, Any]], list[str]]:
        vetted = [
            {**item, "verdict": verdicts[item["evidence_id"]].model_dump(mode="json")}
            for item in claims
            if verdicts[item["evidence_id"]].claim_support == "SUPPORTED"
        ]
        review_criteria = sorted(
            {
                item["criterion_id"]
                for item in claims
                if item["criterion_id"] is not None
                and verdicts[item["evidence_id"]].review_required
            }
        )
        return vetted, review_criteria

    @staticmethod
    def _judge_check(
        run: _Run,
        context: EvaluationContext,
        applicability: ApplicabilityOutput,
        aliases: frozenset[str],
        evidence: EvidenceBatch,
        verdicts: dict[str, SemanticVerdict],
        out: JudgeOutput,
        index: int,
        request_hash: str,
    ) -> tuple[CriterionRating, ...]:
        def validate() -> tuple[CriterionRating, ...]:
            ratings = stamp_ratings(context, out)
            validate_ratings(
                context.task,
                context.framework,
                applicability.decisions,
                ratings,
                aliases,
                evidence,
                verdicts,
            )
            return ratings

        return run.local("S07", validate, request_hash, index)

    @staticmethod
    def _risk_check(
        context: EvaluationContext,
        evidence: EvidenceBatch,
        applicability: ApplicabilityOutput,
        semantic: SemanticOutput,
        ratings: tuple[CriterionRating, ...],
        out: RiskOutput,
        *_: object,
    ) -> AcceptedResult:
        ids = [row.anti_pattern_id for row in out.screens]
        if (
            len(ids) != len(context.framework.detectors)
            or set(ids) != context.framework.detectors.keys()
            or any(row.manual for row in out.screens)
        ):
            raise EvaluationError(
                "RISK_CONTRACT_INVALID", "Risk stage must return all six automatic screens."
            )
        return validate_result(
            context.task,
            context.alias_map,
            context.framework,
            evidence,
            applicability=applicability.decisions,
            verdicts=semantic.verdicts,
            ratings=ratings,
            risks=out.screens,
            approval=context.approval,
        )

    def _prepare_coaching(self, run: _Run, accepted: AcceptedResult) -> tuple[CoachingItem, ...]:
        if not self.config.coaching:
            position = run._start("S10", 1, run.manifest.pin.input_sha256)
            run._finish(position, status="SKIPPED_OPTIONAL")
            return ()

        def suggest() -> tuple[CoachingItem, ...]:
            try:
                return coach(accepted)
            except Exception:
                raise EvaluationError("COACHING_FAILED", "Optional coaching failed.") from None

        try:
            return run.local("S10", suggest, run.manifest.pin.input_sha256)
        except EvaluationError as error:
            if error.code in {"PERSIST_FAILED", "TIMEOUT"}:
                raise
            run.manifest = run.manifest.model_copy(
                update={"warnings": (*run.manifest.warnings, "COACHING_FAILED")}
            )
            return ()

    async def evaluate(
        self, context: EvaluationContext, *, run_id: str | None = None
    ) -> RunManifest:
        task, framework = context.task, context.framework
        prompts = prompt_hashes()
        fingerprint = digest(
            [
                self.config.model_dump(mode="json"),
                framework.config_sha256,
                framework.schema_sha256,
                PIPELINE_VERSION,
                PROMPT_VERSION,
                CONTRACT_VERSION,
                prompts,
                {stage: digest(model.model_json_schema()) for stage, model in _OUTPUTS.items()},
                task.content.normalization_version,
            ]
        )
        pin = pin_run(run_id or uuid4().hex, task, framework, fingerprint)
        manifest = RunManifest(
            pin=pin,
            task_key=task.task_key,
            task_id=task.content.task.task_id,
            synthetic=task.content.task.synthetic,
            purpose="SYNTHETIC_REGRESSION" if task.content.task.synthetic else "PERSONAL",
            pipeline_version=PIPELINE_VERSION,
            prompt_version=PROMPT_VERSION,
            contract_version=CONTRACT_VERSION,
            normalization_version=task.content.normalization_version,
            prompt_hashes=prompts,
            framework_projections={
                key: digest(json_projection(framework.config[key]))
                for key in ("task_taxonomy", "applicability_matrix", "scoring")
            },
            config=self.config,
            privacy_approval_id=context.approval.approval_id if context.approval else None,
            started_at=_now(),
        )
        run = _Run(self.config, self.client, self.store, manifest)
        try:
            self.store.begin(manifest)
        except EvaluationError:
            await run.close()
            raise
        try:
            return await self._evaluate(run, context)
        except asyncio.CancelledError:
            await run.close()
            self.store.update(run.terminal("CANCELLED", "CANCELLED"))
            raise
        except EvaluationError as error:
            await run.close()
            partial = any(
                item.stage != "S00" and item.status == "SUCCEEDED" for item in run.manifest.attempts
            )
            end = run.terminal("INCOMPLETE" if partial else "FAILED", error.code)
            self.store.update(end)
            return end
        finally:
            await run.close()

    async def orchestrate_evaluation(self, evaluation_context: EvaluationContext) -> RunManifest:
        return await self.evaluate(evaluation_context)

    async def _evaluate(self, run: _Run, context: EvaluationContext) -> RunManifest:
        pin = run.manifest.pin
        task, framework = context.task, context.framework
        task_data = self._precheck(run, pin, context)
        aliases = frozenset(aliases_for(task, context.alias_map))
        run.manifest = run.manifest.model_copy(update={"approved_payload_hash": digest(task_data)})
        task_context, _ = await run.ask(
            "S01", TaskContext, {"task": task_data}, lambda out, *_: validate_context(context, out)
        )
        matrix = {
            cid: row.get(task_context.primary_type)
            for cid, row in framework.config["applicability_matrix"].items()
        }
        rubric = rubric_projection(context)
        patterns = json_projection(tuple(framework.detectors.values()))
        core = {
            "task": task_data,
            "context": task_context.model_dump(mode="json"),
            "rubric": rubric,
        }
        applicability, _ = await run.ask(
            "S02",
            ApplicabilityOutput,
            {**core, "matrix_hints": matrix},
            lambda out, *_: validate_applicability(task, framework, out.decisions, aliases),
        )
        decisions = applicability.model_dump(mode="json")["decisions"]
        extract, evidence = await run.ask(
            "S03",
            ExtractOutput,
            {**core, "decisions": decisions, "patterns": patterns},
            lambda out, index, request_hash: run.local(
                "S04",
                lambda: validate_evidence(pin, task, context.alias_map, framework, out.evidence),
                request_hash,
                index,
            ),
        )
        claims = evidence_projection(evidence)
        semantic, verdicts = await run.ask(
            "S05",
            SemanticOutput,
            {**core, "evidence": claims},
            lambda out, *_: validate_semantics(evidence, out.verdicts, framework),
        )
        local_verdicts: dict[str, SemanticVerdict] = verdicts
        vetted, review_criteria = self._partition_claims(claims, local_verdicts)
        judge, ratings = await run.ask(
            "S06",
            JudgeOutput,
            {
                **core,
                "decisions": decisions,
                "evidence": vetted,
                "review_criteria": review_criteria,
            },
            lambda out, index, request_hash: self._judge_check(
                run,
                context,
                applicability,
                aliases,
                evidence,
                verdicts,
                out,
                index,
                request_hash,
            ),
        )
        risk, accepted = await run.ask(
            "S08",
            RiskOutput,
            {
                "task": task_data,
                "patterns": patterns,
                "evidence": [item for item in vetted if item["anti_pattern_id"] is not None],
            },
            lambda out, *_: self._risk_check(
                context, evidence, applicability, semantic, ratings, out
            ),
        )
        scored = run.local("S09", lambda: score_task(accepted, framework), pin.input_sha256)
        coaching = self._prepare_coaching(run, accepted)
        artifact = FinalArtifact(
            pin=pin,
            context=task_context,
            applicability=applicability,
            extraction=extract,
            semantic=semantic,
            judge=judge,
            risk=risk,
            coaching=coaching,
            score={"label": scored.label, **score_data(scored.scores)},
            resolved_evidence=tuple(
                {
                    "evidence_id": item.evidence_id,
                    "original_message_id": item.source.original_message_id,
                    "start_byte": item.start_byte,
                    "end_byte": item.end_byte,
                    "scope": item.source.scope,
                    "source_representation": item.source_representation,
                }
                for item in evidence.items
            ),
            risk_report=risk_data(accepted),
        )
        await run.close()
        await asyncio.sleep(
            0
        )  # Acknowledge cancellation before crossing the atomic commit boundary.
        run._remaining()
        run._start("S11", 1, digest(artifact.model_dump(mode="json")))
        return self.store.commit(run.manifest, artifact)
