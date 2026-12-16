"""Exact task and profile scoring from accepted evidence-backed results."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction
from types import MappingProxyType
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evaluation.result import AcceptedResult
from platform_core.modules.evidence.validation import check_run_pin
from platform_core.modules.framework.registry import FrameworkSnapshot
from platform_core.modules.judge.validation import AcceptedRating
from platform_core.modules.risk.screening import risk_gates
from platform_core.modules.task.prepare import digest

type ProfileLabel = Literal["INSUFFICIENT_EVIDENCE", "PROVISIONAL", "PROFILE_READY"]


@dataclass(frozen=True, slots=True)
class Coverage:
    dimension: Fraction
    framework: Fraction
    opportunity: Fraction | None
    unknown_rate: Fraction | None
    assessed_pairs: int
    opportunity_pairs: int
    total_pairs: int


@dataclass(frozen=True, slots=True)
class ScoreSummary:
    dimension_scores: Mapping[str, Fraction | None]
    observed_total: Fraction | None
    coverage: Coverage
    criterion_support: Mapping[str, int]
    dimension_task_support: Mapping[str, int]
    gate_labels: frozenset[str]


@dataclass(frozen=True, slots=True)
class TaskScore:
    task_key: str
    run_id: str
    label: str
    scores: ScoreSummary


@dataclass(frozen=True, slots=True)
class ProfileFilter:
    month: str | None = None
    timezone: str | None = None


@dataclass(frozen=True, slots=True)
class ProfileSummary:
    label: ProfileLabel
    advanced_candidate: bool
    scores: ScoreSummary
    task_count: int
    technical_types: frozenset[str]
    month: str | None
    timezone: str
    selected_runs: tuple[tuple[str, str], ...]
    aggregate_sha256: str


def observed_total(
    dimensions: Mapping[str, Fraction | None], weights: Mapping[str, int]
) -> Fraction | None:
    """Weight observed dimensions only, including a valid zero."""
    observed = [(value, weights[key]) for key, value in dimensions.items() if value is not None]
    weight = sum(w for _, w in observed)
    return sum((value * w for value, w in observed), Fraction()) / weight if weight else None


def display_one_decimal(value: Fraction | None) -> str | None:
    """Round half-up exactly at the display boundary."""
    if value is None:
        return None
    units = (abs(value) * 10 + Fraction(1, 2)) // 1
    sign = "-" if value < 0 and units else ""
    return f"{sign}{units // 10}.{units % 10}"


def _ratio(numerator: int, denominator: int) -> Fraction | None:
    return Fraction(numerator, denominator) if denominator else None


def _collect_rating(
    row: AcceptedRating,
    framework: FrameworkSnapshot,
    observations: dict[str, list[int]],
    observed_dimensions: set[str],
    gates: set[str],
) -> tuple[int, int]:
    opportunity = 1 if row.applicability in {"APPLICABLE", "UNDETERMINED"} else 0
    unknown = 1 if row.applicability == "UNDETERMINED" else 0
    if row.status == "NEEDS_REVIEW":
        gates.add("ASSESSMENT_NEEDS_REVIEW")
    if row.status == "ASSESSED" and row.rating is not None:
        observations[row.criterion_id].append(row.rating)
        observed_dimensions.add(framework.dimension_by_criterion[row.criterion_id])
    return opportunity, unknown


def _collect_result_observations(
    result: AcceptedResult,
    framework: FrameworkSnapshot,
    observations: dict[str, list[int]],
    dimension_tasks: dict[str, int],
    gates: set[str],
) -> tuple[int, int]:
    observed_dimensions: set[str] = set()
    opportunity_count = 0
    unknown_count = 0
    for row in result.ratings:
        opportunity, unknown = _collect_rating(
            row, framework, observations, observed_dimensions, gates
        )
        opportunity_count += opportunity
        unknown_count += unknown
    for dim in observed_dimensions:
        dimension_tasks[dim] += 1
    gates.update(risk_gates(result.risk))
    return opportunity_count, unknown_count


def _collect_observations(
    results: tuple[AcceptedResult, ...], framework: FrameworkSnapshot
) -> tuple[
    dict[str, list[int]],
    dict[str, int],
    int,
    int,
    set[str],
]:
    observations: dict[str, list[int]] = {criterion: [] for criterion in framework.criteria_by_id}
    dimension_tasks = dict.fromkeys(
        (dim["id"] for dim in framework.config["dimensions"]),
        0,
    )
    opportunity_count = 0
    unknown_count = 0
    gates: set[str] = set()
    for result in results:
        opportunity, unknown = _collect_result_observations(
            result, framework, observations, dimension_tasks, gates
        )
        opportunity_count += opportunity
        unknown_count += unknown
    return observations, dimension_tasks, opportunity_count, unknown_count, gates


def _dimension_scores(
    grouped: Mapping[str, list[str]],
    means: Mapping[str, Fraction],
    weights: Mapping[str, int],
    framework: FrameworkSnapshot,
) -> tuple[dict[str, Fraction | None], int, Fraction]:
    dimension_scores: dict[str, Fraction | None] = {}
    framework_coverage = Fraction()
    dimension_weight = 0
    for dim, criteria in grouped.items():
        present = [means[criterion] for criterion in criteria if criterion in means]
        if present:
            dimension_scores[dim] = (
                framework.config["scoring"]["dimension_multiplier"]
                * sum(present, Fraction())
                / len(present)
            )
            dimension_weight += weights[dim]
        else:
            dimension_scores[dim] = None
        framework_coverage += Fraction(weights[dim] * len(present), 100 * len(criteria))
    return dimension_scores, dimension_weight, framework_coverage


def _summarize(results: tuple[AcceptedResult, ...], framework: FrameworkSnapshot) -> ScoreSummary:
    weights = {dim["id"]: dim["weight"] for dim in framework.config["dimensions"]}
    grouped = {dim["id"]: dim["active_criteria"] for dim in framework.config["dimensions"]}
    observations, dimension_tasks, opportunity_count, unknown_count, gates = _collect_observations(
        results, framework
    )
    if not results:
        gates.add("RISK_SCREENING_INCOMPLETE")
    if gates & {
        "RISK_SCREENING_INCOMPLETE",
        "SECURITY_REVIEW_REQUIRED",
        "ENGINEERING_REVIEW_REQUIRED",
    }:
        gates.discard("NO_OBSERVED_CRITICAL_RISK")

    means = {
        criterion: Fraction(sum(points), len(points))
        for criterion, points in observations.items()
        if points
    }
    dimension_scores, dimension_weight, framework_coverage = _dimension_scores(
        grouped, means, weights, framework
    )
    assessed = sum(map(len, observations.values()))
    total_pairs = sum(len(result.ratings) for result in results)
    total = observed_total(dimension_scores, weights)
    if total is None:
        gates.add("INSUFFICIENT_EVIDENCE")
    return ScoreSummary(
        MappingProxyType(dimension_scores),
        total,
        Coverage(
            Fraction(dimension_weight, 100),
            framework_coverage,
            _ratio(assessed, opportunity_count),
            _ratio(unknown_count, total_pairs),
            assessed,
            opportunity_count,
            total_pairs,
        ),
        MappingProxyType({criterion: len(values) for criterion, values in observations.items()}),
        MappingProxyType(dimension_tasks),
        frozenset(gates),
    )


def _verify(result: AcceptedResult, framework: FrameworkSnapshot) -> None:
    if not isinstance(result, AcceptedResult):
        raise EvaluationError("RATING_CONTRACT_INVALID", "Scoring requires an accepted result.")
    check_run_pin(result.run, result.task, framework)


def score_task(result: AcceptedResult, framework: FrameworkSnapshot) -> TaskScore:
    _verify(result, framework)
    return TaskScore(
        result.task.task_key,
        result.run.run_id,
        framework.config["scoring"]["task_label"],
        _summarize((result,), framework),
    )


def _select_results(
    results: Iterable[AcceptedResult], framework: FrameworkSnapshot
) -> tuple[AcceptedResult, ...]:
    by_task: dict[str, AcceptedResult] = {}
    by_run: dict[str, AcceptedResult] = {}
    configs = set()
    for result in results:
        _verify(result, framework)
        configs.add((result.run.config_fingerprint, result.task.content.task.synthetic))
        existing = by_run.get(result.run.run_id)
        if existing is not None:
            if existing != result:
                raise EvaluationError(
                    "INVALID_REFERENCE", "Different results share the same run ID."
                )
            continue
        if result.task.task_key in by_task:
            raise EvaluationError("INVALID_REFERENCE", "Select only one run per logical task.")
        by_run[result.run.run_id] = result
        by_task[result.task.task_key] = result
    if len(configs) > 1:
        raise EvaluationError(
            "VERSION_MISMATCH", "Profile inputs mix configuration or dataset scope."
        )
    return tuple(result for _, result in sorted(by_task.items()))


def _profile_zone(filters: ProfileFilter, framework: FrameworkSnapshot) -> ZoneInfo:
    name = filters.timezone or framework.config["scoring"]["time"]["timezone_default"]
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise EvaluationError("INPUT_INVALID", "Invalid profile time zone.") from None


def _in_month(result: AcceptedResult, month: str, zone: ZoneInfo) -> bool:
    value = result.task.content.task.event_time
    if value is None:
        return False
    time = datetime.fromisoformat(value).astimezone(zone)
    return f"{time.year:04d}-{time.month:02d}" == month


def _profile_label(
    scores: ScoreSummary, task_count: int, types: frozenset[str], framework: FrameworkSnapshot
) -> ProfileLabel:
    if scores.observed_total is None:
        return "INSUFFICIENT_EVIDENCE"
    ready = framework.config["scoring"]["profile_ready"]
    core = set(ready["core_dimensions"])
    if (
        scores.coverage.framework >= Fraction(str(ready["framework_coverage_min"]))
        and scores.coverage.opportunity is not None
        and scores.coverage.opportunity >= Fraction(str(ready["opportunity_coverage_min"]))
        and task_count >= ready["distinct_tasks_min"]
        and len(types) >= ready["distinct_technical_task_types_min"]
        and all(
            scores.dimension_task_support[dim] >= ready["min_tasks_per_core_dimension"]
            for dim in core
        )
        and all(
            scores.criterion_support[c] > 0
            for c, dim in framework.dimension_by_criterion.items()
            if dim in core
        )
    ):
        return "PROFILE_READY"
    return "PROVISIONAL"


def _advanced(
    label: ProfileLabel,
    scores: ScoreSummary,
    picked: tuple[AcceptedResult, ...],
    framework: FrameworkSnapshot,
) -> bool:
    thresholds = framework.config["scoring"]["advanced_candidate"]
    return (
        label == "PROFILE_READY"
        and scores.observed_total is not None
        and scores.observed_total >= thresholds["score_min"]
        and all(
            (value := scores.dimension_scores[dim]) is not None and value >= minimum
            for dim, minimum in thresholds["dimension_min"].items()
        )
        and all(result.risk.complete and not result.risk.unresolved_high for result in picked)
    )


def _profile_digest(
    picked: tuple[AcceptedResult, ...], framework: FrameworkSnapshot, month: str | None, zone: str
) -> str:
    return digest(
        [
            framework.config_sha256,
            month,
            zone,
            [
                [
                    result.task.task_key,
                    result.run.model_dump(mode="json"),
                    [
                        [row.criterion_id, row.applicability, row.status, row.rating]
                        for row in result.ratings
                    ],
                    [
                        [screen.anti_pattern_id, screen.opportunity, screen.screening_status]
                        for screen in result.risk.screens
                    ],
                    [
                        [
                            finding.finding_id,
                            finding.status,
                            [review.model_dump(mode="json") for review in finding.history],
                        ]
                        for finding in result.risk.findings
                    ],
                ]
                for result in picked
            ],
        ]
    )


def score_profile(
    selected: Iterable[AcceptedResult],
    framework: FrameworkSnapshot,
    filters: ProfileFilter = ProfileFilter(),
) -> ProfileSummary:
    """Aggregate criterion means over distinct selected tasks, then calculate dimensions."""
    picked = _select_results(selected, framework)
    zone = _profile_zone(filters, framework)
    month = filters.month
    if month is not None:
        if re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", month) is None or month.startswith("0000"):
            raise EvaluationError("INPUT_INVALID", "Profile month must be YYYY-MM.")
        picked = tuple(result for result in picked if _in_month(result, month, zone))
    scores = _summarize(picked, framework)
    technical = frozenset(
        result.task.content.task.primary_type
        for result in picked
        if result.task.content.task.primary_type not in {"UNKNOWN", "OTHER"}
        and any(row.rating is not None for row in result.ratings)
    )
    label = _profile_label(scores, len(picked), technical, framework)
    return ProfileSummary(
        label,
        _advanced(label, scores, picked, framework),
        scores,
        len(picked),
        technical,
        month,
        zone.key,
        tuple((result.task.task_key, result.run.run_id) for result in picked),
        _profile_digest(picked, framework, month, zone.key),
    )
