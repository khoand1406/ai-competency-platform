"""Read a criterion's audit trail from a checksum-verified result."""

from collections.abc import Mapping
from typing import Any

from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evaluation.evaluation_context import VerificationOutput
from platform_core.modules.evaluation.prompts import json_projection
from platform_core.modules.evaluation.run_records import FinalArtifact, RunManifest
from platform_core.modules.framework.registry import FrameworkSnapshot


def _validate_trace_pin(pin: Any, framework: FrameworkSnapshot) -> None:
    if (
        pin.framework_sha256 != framework.config_sha256
        or pin.schema_sha256 != framework.schema_sha256
        or pin.framework_version != framework.framework_version
        or pin.rubric_version != framework.rubric_version
    ):
        raise EvaluationError("VERSION_MISMATCH", "Trace requires the framework pinned by the run.")


def _active_criterion(framework: FrameworkSnapshot, criterion_id: str) -> Mapping[str, Any]:
    criterion = framework.criteria_by_id.get(criterion_id)
    if criterion is None:
        raise EvaluationError("INPUT_INVALID", "Criterion is not active in the run framework.")
    return criterion


def _criterion_records(artifact: FinalArtifact, criterion_id: str) -> tuple[Any, Any]:
    rating = next((row for row in artifact.judge.ratings if row.criterion_id == criterion_id), None)
    decision = next(
        (row for row in artifact.applicability.decisions if row.criterion_id == criterion_id),
        None,
    )
    if rating is None or decision is None:
        raise EvaluationError(
            "PERSIST_FAILED", "Committed result is missing its criterion decision."
        )
    return rating, decision


def _evidence_relationship(rating: Any, evidence_id: str) -> str:
    if evidence_id in rating.evidence_ids:
        return "SUPPORT"
    if evidence_id in rating.counter_evidence_ids:
        return "COUNTEREVIDENCE"
    return "NOT_CITED"


def _build_evidence_trace(
    artifact: FinalArtifact, criterion_id: str, rating: Any
) -> list[dict[str, Any]]:
    if len(artifact.extraction.evidence) != len(artifact.resolved_evidence):
        raise EvaluationError(
            "PERSIST_FAILED", "Committed result has an incomplete evidence trace."
        )

    verdicts = {row.evidence_id: row for row in artifact.semantic.verdicts}
    linked = set(rating.evidence_ids) | set(rating.counter_evidence_ids)
    resolved_ids: set[str] = set()
    trace_rows: list[dict[str, Any]] = []

    for proposal, source in zip(
        artifact.extraction.evidence, artifact.resolved_evidence, strict=True
    ):
        if proposal.criterion_id != criterion_id:
            continue

        evidence_id = source.get("evidence_id")
        if not isinstance(evidence_id, str):
            raise EvaluationError(
                "PERSIST_FAILED", "Committed result has ambiguous evidence provenance."
            )
        verdict = verdicts.get(evidence_id)
        if verdict is None or evidence_id in resolved_ids:
            raise EvaluationError(
                "PERSIST_FAILED", "Committed result has ambiguous evidence provenance."
            )

        resolved_ids.add(evidence_id)
        trace_rows.append(
            {
                "relationship": _evidence_relationship(rating, evidence_id),
                "proposal": proposal.model_dump(mode="json"),
                "source": source,
                "semantic_verdict": verdict.model_dump(mode="json"),
            }
        )

    if not linked <= resolved_ids:
        raise EvaluationError("PERSIST_FAILED", "Committed rating refers to missing evidence.")
    return trace_rows


def _resolve_anchor(framework: FrameworkSnapshot, rating: Any) -> Any:
    if rating.matched_anchor is None:
        return None

    anchor = framework.anchors_by_id.get(rating.matched_anchor)
    if anchor is None:
        raise EvaluationError(
            "PERSIST_FAILED", "Committed rating refers to a missing rubric anchor."
        )
    return anchor


def criterion_trace(
    manifest: RunManifest,
    artifact: FinalArtifact,
    framework: FrameworkSnapshot,
    criterion_id: str,
    verification_history: tuple[tuple[int, VerificationOutput], ...] = (),
) -> dict[str, Any]:
    pin = artifact.pin
    _validate_trace_pin(pin, framework)
    criterion = _active_criterion(framework, criterion_id)
    rating, decision = _criterion_records(artifact, criterion_id)
    trace_rows = _build_evidence_trace(artifact, criterion_id, rating)
    anchor = _resolve_anchor(framework, rating)
    dimension_id = framework.dimension_by_criterion[criterion_id]
    return {
        "run": {
            "pin": pin.model_dump(mode="json"),
            "status": manifest.status,
            "purpose": manifest.purpose,
            "provider": manifest.config.provider,
            "pipeline_version": manifest.pipeline_version,
            "prompt_version": manifest.prompt_version,
            "prompt_hashes": manifest.prompt_hashes,
            "result_hash": manifest.result_hash,
        },
        "criterion": {
            "id": criterion_id,
            "dimension_id": dimension_id,
            "name": criterion["name_vi"],
        },
        "applicability": decision.model_dump(mode="json"),
        "rating": rating.model_dump(mode="json"),
        "verification": next(
            (
                row.model_dump(mode="json")
                for row in artifact.verification.decisions
                if row.criterion_id == criterion_id
            ),
            None,
        )
        if artifact.verification is not None
        else None,
        "verification_history": [
            {"attempt": index, **row.model_dump(mode="json")}
            for index, output in verification_history
            for row in output.decisions
            if row.criterion_id == criterion_id
        ],
        "anchor": json_projection(anchor),
        "evidence": trace_rows,
        "score": {
            "dimension": artifact.score["dimension_scores"][dimension_id],
            "observed_total": artifact.score["observed_total"],
            "display": artifact.score["display"],
            "gate_labels": artifact.score["gate_labels"],
        },
        "attempts": [row.model_dump(mode="json") for row in manifest.attempts],
    }
