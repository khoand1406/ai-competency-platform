"""Sequential S00–S11 orchestration with bounded and auditable provider attempts."""

import asyncio
from contextlib import suppress
from typing import Any
from uuid import uuid4

from platform_core.domain.models.evaluation import RunPin, SemanticVerdict
from platform_core.domain.models.rating import CriterionRating
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evaluation.evaluation_config import EvaluationConfig
from platform_core.modules.evaluation.evaluation_context import (
    ApplicabilityOutput,
    CoachingItem,
    EvaluationContext,
    ExtractOutput,
    JudgeOutput,
    ProposedRating,
    ProviderStage,
    RiskOutput,
    SemanticOutput,
    TaskContext,
    VerificationOutput,
)
from platform_core.modules.evaluation.prompts import (
    CONTRACT_VERSION,
    PIPELINE_VERSION,
    PROMPT_VERSION,
    json_projection,
    prompt_hashes,
    rubric_projection,
    stage_rules,
    task_projection,
)
from platform_core.modules.evaluation.result import AcceptedResult, pin_run, validate_result
from platform_core.modules.evaluation.run_records import (
    BenchmarkIdentity,
    FinalArtifact,
    RunManifest,
    RunStore,
    terminal_manifest,
)
from platform_core.modules.evaluation.run_session import ExperimentBudget, RunSession, utc_now
from platform_core.modules.evaluation.stage_validation import (
    coach,
    evidence_projection,
    resolved_evidence_data,
    risk_data,
    score_data,
    stamp_ratings,
    validate_context,
    validate_verification,
)
from platform_core.modules.evidence.scoring import score_task
from platform_core.modules.evidence.validation import (
    EvidenceBatch,
    aliases_for,
    check_run_pin,
    check_safe_text,
    validate_evidence,
    validate_semantics,
)
from platform_core.modules.judge.validation import validate_applicability, validate_ratings
from platform_core.modules.llm.port import LLMClient
from platform_core.modules.task.models import TaskModel
from platform_core.modules.task.prepare import digest

_OUTPUTS: dict[ProviderStage, type[TaskModel]] = {
    "S01": TaskContext,
    "S02": ApplicabilityOutput,
    "S03": ExtractOutput,
    "S05": SemanticOutput,
    "S06": JudgeOutput,
    "S07": VerificationOutput,
    "S08": RiskOutput,
}


class EvaluationOrchestrator:
    def __init__(
        self, evaluation_config: EvaluationConfig, client: LLMClient, store: RunStore
    ) -> None:
        self.config = evaluation_config
        self.client = client
        self.store = store

    @staticmethod
    def _precheck(run: RunSession, pin: RunPin, context: EvaluationContext) -> dict[str, Any]:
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
        context: EvaluationContext,
        applicability: ApplicabilityOutput,
        aliases: frozenset[str],
        evidence: EvidenceBatch,
        verdicts: dict[str, SemanticVerdict],
        out: JudgeOutput,
        review_requirements: dict[str, tuple[str, ...]],
        revisions: dict[str, ProposedRating],
    ) -> tuple[CriterionRating, ...]:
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
        for row in out.ratings:
            required = review_requirements.get(row.criterion_id)
            if required is not None and (
                row.status != "NEEDS_REVIEW"
                or not set(required) <= set(row.evidence_ids) | set(row.counter_evidence_ids)
            ):
                raise EvaluationError(
                    "RATING_CONTRACT_INVALID", "Judge did not retain requested review."
                )
            if revisions.get(row.criterion_id) == row:
                raise EvaluationError(
                    "RATING_CONTRACT_INVALID", "Requested rating revision was not made."
                )
        return ratings

    async def _judge_and_verify(
        self,
        run: RunSession,
        context: EvaluationContext,
        applicability: ApplicabilityOutput,
        aliases: frozenset[str],
        evidence: EvidenceBatch,
        verdicts: dict[str, SemanticVerdict],
        core: dict[str, Any],
        vetted: list[dict[str, Any]],
        review_criteria: list[str],
    ) -> tuple[JudgeOutput, tuple[CriterionRating, ...], VerificationOutput]:
        review_requirements: dict[str, tuple[str, ...]] = {}
        revisions: dict[str, ProposedRating] = {}
        decisions = applicability.model_dump(mode="json")["decisions"]
        verifier_claims = [
            {**item, "verdict": verdicts[item["evidence_id"]].model_dump(mode="json")}
            for item in evidence_projection(evidence)
            if item["criterion_id"] is not None
        ]
        for _ in range(2):
            judge, ratings = await run.ask(
                "S06",
                JudgeOutput,
                {
                    **core,
                    "rules": stage_rules(context, "S06"),
                    "decisions": decisions,
                    "evidence": vetted,
                    "review_criteria": sorted(set(review_criteria) | review_requirements.keys()),
                    "review_requirements": review_requirements,
                    "revise_criteria": sorted(revisions),
                },
                lambda out, *_: self._judge_check(
                    context,
                    applicability,
                    aliases,
                    evidence,
                    verdicts,
                    out,
                    review_requirements,
                    revisions,
                ),
            )
            wire = judge.model_dump(mode="json")
            verified, _ = await run.ask(
                "S07",
                VerificationOutput,
                {
                    **core,
                    "rules": stage_rules(context, "S07"),
                    "decisions": decisions,
                    "evidence": verifier_claims,
                    "ratings": wire["ratings"],
                    "judge_hash": digest(wire),
                },
                lambda out, *_, current=judge: validate_verification(current, evidence, out),
            )
            if all(row.decision == "PASS" for row in verified.decisions):
                return judge, ratings, verified
            by_id = {row.criterion_id: row for row in judge.ratings}
            for row in verified.decisions:
                if row.decision == "REVIEW":
                    review_requirements[row.criterion_id] = row.evidence_ids
                elif row.decision == "REVISE":
                    revisions[row.criterion_id] = by_id[row.criterion_id]
        raise EvaluationError("VERIFICATION_UNRESOLVED", "Final rating verification did not pass.")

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

    def _prepare_coaching(
        self, run: RunSession, accepted: AcceptedResult
    ) -> tuple[CoachingItem, ...]:
        if not self.config.coaching:
            position = run.start_attempt("S10", 1, run.manifest.pin.input_sha256)
            run.finish_attempt(position, status="SKIPPED_OPTIONAL")
            return ()

        def suggest() -> tuple[CoachingItem, ...]:
            try:
                return coach(accepted)
            except Exception:
                raise EvaluationError("COACHING_FAILED", "Optional coaching failed.") from None

        try:
            return run.local(
                "S10",
                suggest,
                run.manifest.pin.input_sha256,
                output_digest=lambda items: digest(
                    [item.model_dump(mode="json") for item in items]
                ),
            )
        except EvaluationError as error:
            if error.code in {"PERSIST_FAILED", "TIMEOUT"}:
                raise
            run.manifest = run.manifest.model_copy(
                update={"warnings": (*run.manifest.warnings, "COACHING_FAILED")}
            )
            return ()

    def config_fingerprint(self, context: EvaluationContext) -> str:
        task, framework = context.task, context.framework
        return digest(
            [
                self.config.model_dump(mode="json"),
                framework.config_sha256,
                framework.schema_sha256,
                PIPELINE_VERSION,
                PROMPT_VERSION,
                CONTRACT_VERSION,
                prompt_hashes(),
                {stage: digest(model.model_json_schema()) for stage, model in _OUTPUTS.items()},
                task.content.normalization_version,
            ]
        )

    async def evaluate(
        self,
        context: EvaluationContext,
        *,
        run_id: str | None = None,
        benchmark: BenchmarkIdentity | None = None,
        experiment_budget: ExperimentBudget | None = None,
    ) -> RunManifest:
        task, framework = context.task, context.framework
        pin = pin_run(run_id or uuid4().hex, task, framework, self.config_fingerprint(context))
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
            prompt_hashes=prompt_hashes(),
            framework_projections={
                key: digest(json_projection(framework.config[key]))
                for key in (
                    "task_taxonomy",
                    "applicability_matrix",
                    "scoring",
                    "global_rules",
                    "evidence_policy",
                    "safety_gates",
                )
            },
            config=self.config,
            privacy_approval_id=context.approval.approval_id if context.approval else None,
            benchmark=benchmark,
            started_at=utc_now(),
        )
        run = RunSession(self.config, self.client, self.store, manifest, experiment_budget)
        try:
            with self.store.writer(pin.run_id):
                return await self._execute_run(run, context)
        finally:
            await run.close()

    async def _execute_run(self, run: RunSession, context: EvaluationContext) -> RunManifest:
        self.store.begin(run.manifest)
        try:
            return await self._evaluate(run, context)
        except asyncio.CancelledError:
            # Preserve cancellation even when the workspace cannot record it.
            with suppress(EvaluationError):
                self.store.update(terminal_manifest(run.manifest, "CANCELLED", "CANCELLED"))
            await run.close()
            raise
        except Exception as error:
            await run.close()
            partial = any(
                item.stage != "S00" and item.status == "SUCCEEDED" for item in run.manifest.attempts
            )
            code = error.code if isinstance(error, EvaluationError) else "INTERNAL_ERROR"
            end = terminal_manifest(run.manifest, "INCOMPLETE" if partial else "FAILED", code)
            self.store.update(end)
            return end

    async def orchestrate_evaluation(self, evaluation_context: EvaluationContext) -> RunManifest:
        return await self.evaluate(evaluation_context)

    async def _evaluate(self, run: RunSession, context: EvaluationContext) -> RunManifest:
        pin = run.manifest.pin
        task, framework = context.task, context.framework
        task_data = self._precheck(run, pin, context)
        aliases = frozenset(aliases_for(task, context.alias_map))
        run.manifest = run.manifest.model_copy(update={"approved_payload_hash": digest(task_data)})
        task_context, _ = await run.ask(
            "S01",
            TaskContext,
            {"task": task_data, "rules": stage_rules(context, "S01")},
            lambda out, *_: validate_context(context, out),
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
            {**core, "matrix_hints": matrix, "rules": stage_rules(context, "S02")},
            lambda out, *_: validate_applicability(task, framework, out.decisions, aliases),
        )
        decisions = applicability.model_dump(mode="json")["decisions"]
        extract, evidence = await run.ask(
            "S03",
            ExtractOutput,
            {
                **core,
                "decisions": decisions,
                "patterns": patterns,
                "rules": stage_rules(context, "S03"),
            },
            lambda out, index, request_hash: run.local(
                "S04",
                lambda: validate_evidence(pin, task, context.alias_map, framework, out.evidence),
                request_hash,
                index,
                output_digest=lambda batch: digest(resolved_evidence_data(batch)),
            ),
        )
        claims = evidence_projection(evidence)
        semantic, verdicts = await run.ask(
            "S05",
            SemanticOutput,
            {**core, "evidence": claims, "rules": stage_rules(context, "S05")},
            lambda out, *_: validate_semantics(evidence, out.verdicts, framework),
        )
        local_verdicts: dict[str, SemanticVerdict] = verdicts
        vetted, review_criteria = self._partition_claims(claims, local_verdicts)
        judge, ratings, verification = await self._judge_and_verify(
            run,
            context,
            applicability,
            aliases,
            evidence,
            verdicts,
            core,
            vetted,
            review_criteria,
        )
        risk, accepted = await run.ask(
            "S08",
            RiskOutput,
            {
                "task": task_data,
                "patterns": patterns,
                "rules": stage_rules(context, "S08"),
                "evidence": [item for item in vetted if item["anti_pattern_id"] is not None],
            },
            lambda out, *_: self._risk_check(
                context, evidence, applicability, semantic, ratings, out
            ),
        )

        def summarize() -> dict[str, Any]:
            scored = score_task(accepted, framework)
            return {
                "score": {"label": scored.label, **score_data(scored.scores)},
                "risk_report": risk_data(accepted),
            }

        summary = run.local("S09", summarize, pin.input_sha256, output_digest=digest)
        coaching = self._prepare_coaching(run, accepted)
        artifact = FinalArtifact(
            pin=pin,
            context=task_context,
            applicability=applicability,
            extraction=extract,
            semantic=semantic,
            judge=judge,
            verification=verification,
            risk=risk,
            coaching=coaching,
            score=summary["score"],
            resolved_evidence=resolved_evidence_data(evidence),
            risk_report=summary["risk_report"],
        )
        await run.close()
        await asyncio.sleep(
            0
        )  # Acknowledge cancellation before crossing the atomic commit boundary.
        run.remaining()
        run.start_attempt("S11", 1, digest(artifact.payload()))
        return self.store.commit(run.manifest, artifact)
