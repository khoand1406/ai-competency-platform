"""Small, explicit provider scripts for synthetic pipeline exercises."""

import json
from typing import Annotated, Any, Literal

from pydantic import Field

from platform_core.modules.llm.fake import FakeClient
from platform_core.modules.llm.port import StageRequest, StageResponse
from platform_core.modules.task.models import Array, NonBlank, OpaqueId, TaskModel
from platform_core.modules.task.prepare import canonical_bytes


class ScriptClaim(TaskModel):
    criterion_id: OpaqueId
    message_alias: OpaqueId
    quote: NonBlank
    level: Annotated[int, Field(ge=1, le=4)]
    claim: NonBlank


class ScriptNotApplicable(TaskModel):
    criterion_id: OpaqueId
    reason: NonBlank


class ScriptCase(TaskModel):
    task_id: OpaqueId
    claims: Array[ScriptClaim]
    not_applicable: Array[ScriptNotApplicable] = ()


class ScriptBook(TaskModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    cases: Array[ScriptCase] = ()


class BenchmarkFake(FakeClient):
    """Emit independently supplied proposals, never load expected assertions."""

    def __init__(self, case: ScriptCase) -> None:
        super().__init__()
        self.claims = {claim.criterion_id: claim for claim in case.claims}
        self.not_applicable = {item.criterion_id: item.reason for item in case.not_applicable}

    def _extract(self) -> dict[str, Any]:
        return {
            "evidence": [
                {
                    "criterion_id": claim.criterion_id,
                    "message_alias": claim.message_alias,
                    "quote": claim.quote,
                    "claim": claim.claim,
                    "message_role": "user",
                    "actor": "USER",
                    "origin": "USER_AUTHORED",
                    "evidence_type": "DIRECT_OBSERVATION",
                    "polarity": "POSITIVE",
                    "strength": "MODERATE",
                    "limitations": "Synthetic script.",
                }
                for claim in self.claims.values()
            ]
        }

    def _update_s02(self, output: dict[str, Any]) -> None:
        for row in output["decisions"]:
            criterion = row["criterion_id"]
            if criterion in self.not_applicable:
                reason = self.not_applicable[criterion]
                row.update(
                    applicability="NOT_APPLICABLE",
                    applicability_reason=reason,
                    override_reason=reason,
                )
            elif criterion in self.claims:
                row.update(
                    applicability="APPLICABLE",
                    applicability_reason="Observed scripted opportunity.",
                    override_reason="Synthetic script supplies the opportunity judgment.",
                )

    def _update_s05(self, data: dict[str, Any], output: dict[str, Any]) -> None:
        evidence = {row["evidence_id"]: row["criterion_id"] for row in data["evidence"]}
        for row in output["verdicts"]:
            cid = evidence[row["evidence_id"]]
            row.update(
                claim_support="SUPPORTED",
                attribution="USER_BEHAVIOR",
                correctness_basis="CANONICAL_CONTEXT",
                allowed_anchor_ids=[f"{cid}-L{self.claims[cid].level}"],
                rationale="Scripted semantic support for the quoted synthetic turn.",
            )

    def _update_s06(self, data: dict[str, Any], output: dict[str, Any]) -> None:
        references = {item["criterion_id"]: item["evidence_id"] for item in data["evidence"]}
        for row in output["ratings"]:
            cid = row["criterion_id"]
            if (
                cid not in self.claims
                or cid not in references
                or cid in data["review_criteria"]
            ):
                continue
            level = self.claims[cid].level
            row.update(
                status="ASSESSED",
                rating=level,
                matched_anchor=f"{cid}-L{level}",
                evidence_ids=[references[cid]],
                rationale=self.claims[cid].claim,
            )

    def _update_s07(self, data: dict[str, Any], output: dict[str, Any]) -> None:
        ratings = {item["criterion_id"]: item for item in data["ratings"]}
        for row in output["decisions"]:
            cid = row["criterion_id"]
            rating = ratings[cid]
            if (
                cid in self.claims
                and rating["rating"] == self.claims[cid].level
                and rating["matched_anchor"] == f"{cid}-L{self.claims[cid].level}"
            ):
                row.update(
                    decision="PASS", rationale="Script checked the fixture anchor and citation."
                )

    def _update(self, stage: str, data: dict[str, Any], output: dict[str, Any]) -> dict[str, Any]:
        if stage == "S02":
            self._update_s02(output)
        elif stage == "S03":
            return self._extract()
        elif stage == "S05":
            self._update_s05(data, output)
        elif stage == "S06":
            self._update_s06(data, output)
        elif stage == "S07":
            self._update_s07(data, output)
        return output

    async def generate(self, request: StageRequest) -> StageResponse:
        base = await super().generate(request)
        payload = canonical_bytes(
            self._update(
                request.stage,
                json.loads(request.input_json),
                json.loads(base.output),
            )
        )
        return StageResponse(
            payload,
            model_revision=base.model_revision,
            request_id=base.request_id,
            output_tokens=len(payload),
        )
