"""Compare committed artifacts with a separate, pinned assertion set."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from itertools import combinations
from typing import Any

from platform_core.adapters.run_workspace import RunWorkspace
from platform_core.modules.benchmark.ledger import matches_run, read_experiment
from platform_core.modules.benchmark.metrics import (
    METRICS_VERSION,
    ComparisonPair,
    agreement_metrics,
    percentiles,
    ratio,
    replicate_means,
)
from platform_core.modules.benchmark.models import BenchmarkSlot, ExperimentManifest
from platform_core.modules.benchmark.protocol_lock import baseline_digest, validate_metrics_version
from platform_core.modules.datasets.freeze import validate_assertions
from platform_core.modules.datasets.loader import validate_manifest
from platform_core.modules.datasets.models import (
    AssertionSet,
    CriterionAssertion,
    FrozenTaskRef,
    RiskAssertion,
    TaskAssertions,
)
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evaluation.evaluation_context import ProposedRating
from platform_core.modules.evaluation.run_records import Attempt, FinalArtifact, RunManifest
from platform_core.modules.framework.registry import FrameworkSnapshot


def load_experiment(store: RunWorkspace, experiment_id: str) -> ExperimentManifest:
    manifest = read_experiment(store, experiment_id)
    if manifest.status == "RUNNING":
        raise EvaluationError("DATASET_MISMATCH", "Experiment is unfinished.")
    return manifest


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
    if run.status != slot.status or not matches_run(run, slot, ref, experiment):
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


@dataclass(slots=True)
class _UsageSamples:
    stage_latency: dict[str, list[int]] = field(default_factory=dict)
    input_tokens: list[int] = field(default_factory=list)
    output_tokens: list[int] = field(default_factory=list)
    attempt_errors: Counter[str] = field(default_factory=Counter)
    provider_attempts: int = 0
    additional_attempts: int = 0


def _record_attempt(attempt: Attempt, samples: _UsageSamples) -> None:
    if attempt.error_code:
        samples.attempt_errors[attempt.error_code] += 1
    if not attempt.reserved_tokens:
        return
    samples.provider_attempts += 1
    samples.additional_attempts += attempt.index > 1
    if attempt.latency_ms is not None:
        samples.stage_latency.setdefault(attempt.stage, []).append(attempt.latency_ms)
    if attempt.input_tokens is not None:
        samples.input_tokens.append(attempt.input_tokens)
    if attempt.output_tokens is not None:
        samples.output_tokens.append(attempt.output_tokens)


def _collect_attempt_usage(runs: list[RunManifest]) -> _UsageSamples:
    samples = _UsageSamples()
    for run in runs:
        for attempt in run.attempts:
            _record_attempt(attempt, samples)
    return samples


def _usage(runs: list[RunManifest]) -> dict[str, Any]:
    elapsed = [ms for run in runs if (ms := _elapsed(run)) is not None]
    samples = _collect_attempt_usage(runs)
    return {
        "run_latency_ms": percentiles(elapsed),
        "stage_latency_ms": {
            stage: percentiles(values) for stage, values in samples.stage_latency.items()
        },
        "provider_attempts": samples.provider_attempts,
        "additional_attempts": samples.additional_attempts,
        "attempt_errors": samples.attempt_errors,
        "input_tokens": {
            "known_attempts": len(samples.input_tokens),
            "unknown_attempts": samples.provider_attempts - len(samples.input_tokens),
            "total_known": sum(samples.input_tokens) if samples.input_tokens else None,
        },
        "output_tokens": {
            "known_attempts": len(samples.output_tokens),
            "unknown_attempts": samples.provider_attempts - len(samples.output_tokens),
            "total_known": sum(samples.output_tokens) if samples.output_tokens else None,
        },
        "cost": None,
    }


def _compare_criteria(
    expected: TaskAssertions,
    artifact: FinalArtifact,
    replicate: int,
    by_replicate: dict[int, list[ComparisonPair]],
    criterion_counts: Counter[str],
    detail: dict[str, Any],
) -> None:
    ratings = {row.criterion_id: row for row in artifact.judge.ratings}
    sources = {
        item["evidence_id"]: item["original_message_id"] for item in artifact.resolved_evidence
    }
    for row in expected.criteria:
        actual = ratings.get(row.criterion_id)
        if actual is None:
            criterion_counts["missing"] += 1
            detail["criterion_checks"].append({"id": row.criterion_id, "status": "MISSING"})
            continue
        by_replicate[replicate].append(ComparisonPair(row, actual))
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


def _compare_risks(
    expected: TaskAssertions,
    artifact: FinalArtifact,
    risk_counts: Counter[str],
    detail: dict[str, Any],
) -> None:
    for assertion in expected.risks:
        outcome = _risk_assertion(assertion, artifact)
        risk_counts[outcome.lower()] += 1
        detail["risk_checks"].append({"id": assertion.anti_pattern_id, "status": outcome})


def _compare_slot(
    slot: BenchmarkSlot,
    ref: FrozenTaskRef,
    experiment: ExperimentManifest,
    store: RunWorkspace,
    expected: TaskAssertions | None,
    runs: list[RunManifest],
    artifacts: dict[str, list[FinalArtifact]],
    execution: Counter[str],
    criterion_counts: Counter[str],
    risk_counts: Counter[str],
    by_replicate: dict[int, list[ComparisonPair]],
    details: list[dict[str, Any]],
) -> int:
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
    if artifact is None:
        if expected is not None:
            criterion_counts["missing"] += len(expected.criteria)
            risk_counts["missing"] += len(expected.risks)
        return 0
    artifacts.setdefault(slot.task_revision_id, []).append(artifact)
    accepted_references = sum(
        len(row.evidence_ids) + len(row.counter_evidence_ids) for row in artifact.judge.ratings
    )
    if expected is not None:
        _compare_criteria(
            expected,
            artifact,
            slot.replicate,
            by_replicate,
            criterion_counts,
            detail,
        )
        _compare_risks(expected, artifact, risk_counts, detail)
    return accepted_references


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
    baseline_hash = baseline_digest(baseline)
    if experiment.protocol is not None:
        validate_metrics_version(experiment.protocol)
        if experiment.protocol.baseline_hash != baseline_hash:
            raise EvaluationError("PROTOCOL_MISMATCH", "Baseline differs from the locked protocol.")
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
    details: list[dict[str, Any]] = []
    accepted_references = 0
    for slot in experiment.slots:
        ref = refs[slot.task_revision_id]
        expected = assertions.get(slot.task_revision_id)
        accepted_references += _compare_slot(
            slot,
            ref,
            experiment,
            store,
            expected,
            runs,
            artifacts,
            execution,
            criterion_counts,
            risk_counts,
            by_replicate,
            details,
        )
    per_replicate = {str(i): agreement_metrics(pairs) for i, pairs in by_replicate.items()}
    return {
        "schema_version": "1.0.0",
        "experiment_id": experiment_id,
        "dataset_hash": dataset.dataset_hash,
        "config_fingerprint": experiment.config_fingerprint,
        "baseline_hash": baseline_hash,
        "protocol_hash": experiment.protocol_hash,
        "metrics_version": METRICS_VERSION,
        "max_experiment_tokens": experiment.max_experiment_tokens,
        "reserved_tokens": experiment.reserved_tokens,
        "usage_overage_tokens": experiment.usage_overage_tokens,
        "accounted_tokens": experiment.accounted_tokens,
        "expected_model_revision": experiment.expected_model_revision,
        "stop_reason": experiment.stop_reason,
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
            *(
                ["Legacy experiment with an unlocked baseline."]
                if experiment.protocol is None
                else []
            ),
            "Synthetic assertions are partial checks, not independent human gold labels.",
            "Pooled repeats are descriptive and are not independent task samples.",
            "Raw references, human evidence/risk adjudication and cost are unavailable.",
        ],
        "runs": details,
    }
