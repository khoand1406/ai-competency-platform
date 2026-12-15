"""Compare committed artifacts with a separate, pinned assertion set."""

from collections import Counter
from datetime import datetime
from itertools import combinations
from typing import Any

from platform_core.adapters.run_workspace import RunWorkspace
from platform_core.benchmark.metrics import (
    ComparisonPair,
    agreement_metrics,
    percentiles,
    ratio,
    replicate_means,
)
from platform_core.benchmark.models import BenchmarkSlot, ExperimentManifest
from platform_core.benchmark.runner import experiment_path, plan_digest
from platform_core.datasets.freeze import validate_assertions
from platform_core.datasets.loader import read_contract, validate_manifest
from platform_core.datasets.models import (
    AssertionSet,
    CriterionAssertion,
    FrozenTaskRef,
    RiskAssertion,
)
from platform_core.evaluation.errors import EvaluationError
from platform_core.evaluation.evaluation_context import ProposedRating
from platform_core.evaluation.run_records import FinalArtifact, RunManifest
from platform_core.framework.registry import FrameworkSnapshot
from platform_core.task.prepare import digest


def load_experiment(store: RunWorkspace, experiment_id: str) -> ExperimentManifest:
    manifest = read_contract(experiment_path(store, experiment_id), ExperimentManifest)
    expected = {
        (ref.task_revision_id, replicate)
        for ref in manifest.dataset.tasks
        for replicate in range(1, manifest.repeats + 1)
    }
    actual = {(slot.task_revision_id, slot.replicate) for slot in manifest.slots}
    if (
        manifest.experiment_id != experiment_id
        or manifest.status == "RUNNING"
        or manifest.ended_at is None
        or manifest.seal != plan_digest(manifest)
        or actual != expected
        or len(actual) != len(manifest.slots)
        or len({slot.run_id for slot in manifest.slots}) != len(manifest.slots)
        or (
            manifest.status == "FINISHED"
            and any(slot.status == "PLANNED" for slot in manifest.slots)
        )
    ):
        raise EvaluationError(
            "DATASET_MISMATCH", "Experiment is unfinished or its sealed plan is invalid."
        )
    return manifest


def _matches_run(
    run: RunManifest,
    slot: BenchmarkSlot,
    ref: FrozenTaskRef,
    experiment: ExperimentManifest,
) -> bool:
    identity = run.benchmark
    dataset = experiment.dataset
    return (
        identity is not None
        and identity.experiment_id == experiment.experiment_id
        and identity.dataset_hash == dataset.dataset_hash
        and identity.replicate == slot.replicate
        and identity.script_hash == experiment.script_hash
        and run.pin.run_id == slot.run_id
        and run.task_id == ref.task_id
        and run.task_key == ref.task_key
        and run.pin.task_revision_id == ref.task_revision_id
        and run.pin.input_sha256 == ref.snapshot_hash
        and run.pin.config_fingerprint == experiment.config_fingerprint
        and run.pin.framework_version == dataset.framework_version
        and run.pin.rubric_version == dataset.rubric_version
        and run.pin.framework_sha256 == dataset.framework_hash
        and run.pin.schema_sha256 == dataset.framework_schema_hash
        and run.synthetic == ref.synthetic
        and run.status == slot.status
    )


def _read_slot(
    slot: BenchmarkSlot,
    ref: FrozenTaskRef,
    experiment: ExperimentManifest,
    store: RunWorkspace,
) -> tuple[str, RunManifest | None, FinalArtifact | None, str | None]:
    if slot.status == "PLANNED":
        return "MISSING", None, None, "NOT_RUN"
    try:
        if slot.status == "COMPLETED":
            run, artifact = store.load(slot.run_id)
        else:
            run, artifact = store.read_manifest(slot.run_id), None
    except EvaluationError as error:
        if error.code == "SOURCE_MISMATCH":
            if slot.status in {"FAILED", "CANCELLED"} and slot.error_code:
                return slot.status, None, None, slot.error_code
            return "MISSING", None, None, error.code
        return "INVALID", None, None, error.code
    if not _matches_run(run, slot, ref, experiment):
        return "INVALID", None, None, "RUN_BINDING_MISMATCH"
    return slot.status, run, artifact, run.error_code


def _mismatches(
    expected: CriterionAssertion,
    actual: ProposedRating,
    sources: dict[str, str],
) -> list[str]:
    mismatches = [
        field
        for field in ("applicability", "status", "rating", "matched_anchor")
        if field in expected.model_fields_set and getattr(expected, field) != getattr(actual, field)
    ]
    if "supporting_message_ids" in expected.model_fields_set:
        required = set(expected.supporting_message_ids)
        supplied = {sources[eid] for eid in actual.evidence_ids if eid in sources}
        if not supplied >= required or (not required and actual.evidence_ids):
            mismatches.append("supporting_message_ids")
    return mismatches


def _risk_assertion(assertion: RiskAssertion, artifact: FinalArtifact) -> str:
    pattern = assertion.anti_pattern_id
    statuses = {
        finding["status"]
        for finding in artifact.risk_report["findings"]
        if finding["anti_pattern_id"] == pattern
    }
    if assertion.expected_status is not None and assertion.expected_status in statuses:
        return "PASS"
    if assertion.expected_status is None and statuses & {"CONFIRMED", "RESOLVED"}:
        return "FAIL"
    if not any(
        screen.anti_pattern_id == pattern and screen.screening_status == "SCREENED"
        for screen in artifact.risk.screens
    ):
        return "UNMEASURED"
    return "FAIL" if assertion.expected_status is not None else "PASS"


def _stability(
    groups: dict[str, list[FinalArtifact]], task_count: int, repeats: int
) -> dict[str, Any]:
    match = paired = observed_run_pairs = 0
    diffs = []
    for artifacts in groups.values():
        lookup = [
            {row.criterion_id: row for row in artifact.judge.ratings} for artifact in artifacts
        ]
        for a, b in combinations(lookup, 2):
            observed_run_pairs += 1
            for criterion in a.keys() & b.keys():
                left, right = a[criterion], b[criterion]
                paired += 1
                match += (left.status, left.rating) == (right.status, right.rating)
                if (
                    left.status == right.status == "ASSESSED"
                    and left.rating is not None
                    and right.rating is not None
                ):
                    diffs.append(abs(left.rating - right.rating))
    return {
        "planned_run_pairs": task_count * (repeats * (repeats - 1) // 2),
        "observed_run_pairs": observed_run_pairs,
        "criterion_pairs": paired,
        "status_rating_agreement": ratio(match, paired),
        "ordinal_pairs": len(diffs),
        "ordinal_mae": ratio(sum(diffs), len(diffs)),
    }


def _elapsed(run: RunManifest) -> int | None:
    try:
        if run.ended_at is not None:
            value = datetime.fromisoformat(run.ended_at) - datetime.fromisoformat(run.started_at)
            if value.total_seconds() >= 0:
                return int(value.total_seconds() * 1000)
    except (ValueError, TypeError, OverflowError):
        pass
    return None


def _usage(runs: list[RunManifest]) -> dict[str, Any]:
    elapsed = [ms for run in runs if (ms := _elapsed(run)) is not None]
    stage_samples: dict[str, list[int]] = {}
    known_input = []
    known_output = []
    errors: Counter[str] = Counter()
    provider_attempts = retries = 0
    for run in runs:
        for attempt in run.attempts:
            if attempt.error_code:
                errors[attempt.error_code] += 1
            if not attempt.reserved_tokens:
                continue
            provider_attempts += 1
            retries += attempt.index > 1
            if attempt.latency_ms is not None:
                stage_samples.setdefault(attempt.stage, []).append(attempt.latency_ms)
            if attempt.input_tokens is not None:
                known_input.append(attempt.input_tokens)
            if attempt.output_tokens is not None:
                known_output.append(attempt.output_tokens)
    return {
        "run_latency_ms": percentiles(elapsed),
        "stage_latency_ms": {
            stage: percentiles(samples) for stage, samples in stage_samples.items()
        },
        "provider_attempts": provider_attempts,
        "additional_attempts": retries,
        "attempt_errors": errors,
        "input_tokens": {
            "known_attempts": len(known_input),
            "total_known": sum(known_input) if known_input else None,
        },
        "output_tokens": {
            "known_attempts": len(known_output),
            "total_known": sum(known_output) if known_output else None,
        },
        "cost": None,
    }


def compare_experiment(
    store: RunWorkspace,
    experiment_id: str,
    baseline: AssertionSet,
    framework: FrameworkSnapshot,
) -> dict[str, Any]:
    experiment = load_experiment(store, experiment_id)
    dataset = experiment.dataset
    validate_manifest(dataset, framework)
    validate_assertions(baseline, dataset, framework)
    refs = {item.task_revision_id: item for item in dataset.tasks}
    assertions = {item.task_revision_id: item for item in baseline.tasks}
    runs: list[RunManifest] = []
    by_replicate: dict[int, list[ComparisonPair]] = {
        i: [] for i in range(1, experiment.repeats + 1)
    }
    artifacts: dict[str, list[FinalArtifact]] = {}
    execution: Counter[str] = Counter()
    criterion_counts: Counter[str] = Counter()
    risk_counts: Counter[str] = Counter()
    details = []
    accepted_references = 0
    for slot in experiment.slots:
        ref = refs[slot.task_revision_id]
        status, run, artifact, error = _read_slot(slot, ref, experiment, store)
        execution[status] += 1
        if run is not None:
            runs.append(run)
        detail: dict[str, Any] = {
            "task_id": ref.task_id,
            "replicate": slot.replicate,
            "run_id": slot.run_id,
            "status": status,
            "error_code": error,
            "criterion_checks": [],
            "risk_checks": [],
        }
        details.append(detail)
        expected = assertions.get(slot.task_revision_id)
        if artifact is None:
            if expected is not None:
                criterion_counts["missing"] += len(expected.criteria)
                risk_counts["missing"] += len(expected.risks)
            continue
        artifacts.setdefault(slot.task_revision_id, []).append(artifact)
        ratings = {row.criterion_id: row for row in artifact.judge.ratings}
        accepted_references += sum(
            len(row.evidence_ids) + len(row.counter_evidence_ids) for row in ratings.values()
        )
        if expected is None:
            continue
        sources = {
            item["evidence_id"]: item["original_message_id"] for item in artifact.resolved_evidence
        }
        for row in expected.criteria:
            actual = ratings.get(row.criterion_id)
            if actual is None:
                criterion_counts["missing"] += 1
                detail["criterion_checks"].append({"id": row.criterion_id, "status": "MISSING"})
                continue
            by_replicate[slot.replicate].append(ComparisonPair(row, actual))
            mismatches = _mismatches(row, actual, sources)
            outcome = "FAIL" if mismatches else "PASS"
            criterion_counts[outcome.lower()] += 1
            detail["criterion_checks"].append(
                {
                    "id": row.criterion_id,
                    "status": outcome,
                    "mismatches": mismatches,
                    "actual_status": actual.status,
                    "actual_rating": actual.rating,
                }
            )
        for assertion in expected.risks:
            outcome = _risk_assertion(assertion, artifact)
            risk_counts[outcome.lower()] += 1
            detail["risk_checks"].append({"id": assertion.anti_pattern_id, "status": outcome})
    per_replicate = {str(i): agreement_metrics(pairs) for i, pairs in by_replicate.items()}
    return {
        "schema_version": "1.0.0",
        "experiment_id": experiment_id,
        "dataset_hash": dataset.dataset_hash,
        "config_fingerprint": experiment.config_fingerprint,
        "baseline_hash": digest(baseline.model_dump(mode="json", exclude_unset=True)),
        "baseline_kind": baseline.kind,
        "provider": "fake",
        "script_hash": experiment.script_hash,
        "execution": {
            "planned": len(experiment.slots),
            **{
                key.lower(): execution[key]
                for key in ("COMPLETED", "MISSING", "INVALID", "FAILED", "INCOMPLETE", "CANCELLED")
            },
            "completion_rate": ratio(execution["COMPLETED"], len(experiment.slots)),
        },
        "planned_rating_slots": len(experiment.slots) * len(framework.criteria_by_id),
        "criterion_assertions": {
            name: criterion_counts[name] for name in ("pass", "fail", "missing")
        },
        "risk_assertions": {
            name: risk_counts[name] for name in ("pass", "fail", "missing", "unmeasured")
        },
        "per_replicate": per_replicate,
        "replicate_means": replicate_means(tuple(per_replicate.values())),
        "pooled_descriptive": agreement_metrics(
            [pair for pairs in by_replicate.values() for pair in pairs]
        ),
        "test_retest": _stability(artifacts, len(dataset.tasks), experiment.repeats),
        "evidence": {
            "accepted_rating_references": accepted_references,
            "accepted_reference_validity": 1.0 if accepted_references else None,
            "raw_reference_validity": None,
            "semantic_precision": None,
            "semantic_recall": None,
        },
        "risk_event_precision": None,
        "risk_event_recall": None,
        "usage": _usage(runs),
        "notes": [
            "Synthetic assertions are partial checks, not independent human gold labels.",
            "Pooled repeats are descriptive and are not independent task samples.",
            "Raw references, human evidence/risk adjudication and cost are unavailable.",
        ],
        "runs": details,
    }
