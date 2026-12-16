"""Deterministic offline provider with scripted responses and fault injection."""

import json
from collections import deque
from collections.abc import Awaitable, Callable, Iterable, Mapping
from typing import Any

from platform_core.modules.evaluation.evaluation_context import ProviderStage
from platform_core.modules.llm.port import ProviderFailure, StageRequest, StageResponse
from platform_core.modules.task.prepare import canonical_bytes

type Script = StageResponse | ProviderFailure | Callable[[StageRequest], Awaitable[StageResponse]]
MODEL_REVISION = "fake-offline-1"


class FakeClient:
    def __init__(self, scripts: Mapping[ProviderStage, Iterable[Script]] | None = None) -> None:
        self._scripts = {stage: deque(steps) for stage, steps in (scripts or {}).items()}

    async def generate(self, request: StageRequest) -> StageResponse:
        steps = self._scripts.get(request.stage)
        if steps:
            step = steps.popleft()
            if isinstance(step, ProviderFailure):
                raise step
            if isinstance(step, StageResponse):
                return step
            return await step(request)

        data = json.loads(request.input_json)
        payload = canonical_bytes(_default(request.stage, data))
        return StageResponse(
            payload,
            model_revision=MODEL_REVISION,
            request_id=request.request_id,
            output_tokens=len(payload),
        )

    async def aclose(self) -> None:
        """The fake provider owns no external resources."""


def _default(stage: ProviderStage, data: dict[str, Any]) -> dict[str, Any]:
    # The default exercises the pipeline without interpreting chat or copying labels.
    if stage == "S01":
        task = data["task"]
        unknown = {"level": None, "rationale": "The offline default supplies no delegation claim."}
        return {
            "primary_type": task["primary_type"],
            "secondary_types": task["secondary_types"],
            "completeness": task["completeness"],
            "completion": "UNKNOWN",
            "interaction_mode": "UNKNOWN",
            "requested": unknown,
            "observed": unknown,
            "rationale": "Approved metadata carried forward by the offline fake.",
        }
    if stage == "S02":
        return {
            "decisions": [
                {
                    "criterion_id": cid,
                    "matrix_hint": hint,
                    "applicability": "UNDETERMINED",
                    "applicability_reason": "No applicability judgment supplied by the fake.",
                    "override_reason": "The matrix alone does not establish an opportunity."
                    if hint == "R"
                    else None,
                }
                for cid, hint in data["matrix_hints"].items()
            ]
        }
    if stage == "S03":
        return {"evidence": []}
    if stage == "S05":
        return {
            "verdicts": [
                {
                    "evidence_id": item["evidence_id"],
                    "claim_support": "UNCERTAIN",
                    "attribution": "UNCERTAIN",
                    "correctness_basis": "UNKNOWN",
                    "review_required": False,
                    "sufficiency_reason": "No semantic fixture supplied.",
                    "rationale": "No independent verification.",
                }
                for item in data["evidence"]
            ]
        }
    if stage == "S06":
        by_opportunity = {
            "UNDETERMINED": "APPLICABILITY_UNDETERMINED",
            "NOT_APPLICABLE": "NOT_APPLICABLE",
            "APPLICABLE": "INSUFFICIENT_EVIDENCE",
        }
        return {
            "ratings": [
                {
                    "criterion_id": row["criterion_id"],
                    "applicability": row["applicability"],
                    "applicability_reason": row["applicability_reason"],
                    "status": (
                        "NEEDS_REVIEW"
                        if row["criterion_id"] in data["review_criteria"]
                        and row["applicability"] != "NOT_APPLICABLE"
                        else by_opportunity[row["applicability"]]
                    ),
                    "rating": None,
                    "matched_anchor": None,
                    "evidence_ids": [],
                    "counter_evidence_ids": data.get("review_requirements", {}).get(
                        row["criterion_id"], []
                    ),
                    "rationale": "No supported rating was supplied by the fake.",
                    "limitations": "For pipeline testing only.",
                    "review_required": row["criterion_id"] in data["review_criteria"]
                    and row["applicability"] != "NOT_APPLICABLE",
                }
                for row in data["decisions"]
            ]
        }
    if stage == "S07":
        return {
            "judge_hash": data["judge_hash"],
            "decisions": [
                {
                    "criterion_id": row["criterion_id"],
                    "decision": "REVIEW" if row["status"] == "ASSESSED" else "PASS",
                    "rationale": (
                        "A scored claim needs a scripted verification decision."
                        if row["status"] == "ASSESSED"
                        else "The offline default accepts abstention."
                    ),
                    "evidence_ids": row["evidence_ids"] + row["counter_evidence_ids"],
                }
                for row in data["ratings"]
            ],
        }
    return {
        "screens": [
            {
                "anti_pattern_id": row["id"],
                "opportunity": "UNDETERMINED",
                "screening_status": "UNKNOWN",
                "rationale": "No risk judgment supplied by the fake.",
                "limitations": "For pipeline testing only.",
            }
            for row in data["patterns"]
        ]
    }
