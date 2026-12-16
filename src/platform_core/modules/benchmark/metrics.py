"""Pure metric computations with explicit populations and undefined denominators."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from math import ceil
from typing import Any

from platform_core.modules.datasets.models import CriterionAssertion
from platform_core.modules.evaluation.evaluation_context import ProposedRating

METRICS_VERSION = "1.0.0"
_APPLICABILITY = ("APPLICABLE", "NOT_APPLICABLE", "UNDETERMINED")


def ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def ordinal_metrics(pairs: Sequence[tuple[int, int]]) -> dict[str, Any]:
    n = len(pairs)
    distances = [abs(expected - actual) for expected, actual in pairs]
    expected_counts = Counter(expected for expected, _ in pairs)
    actual_counts = Counter(actual for _, actual in pairs)
    # The common 1/16 weight factor cancels in observed / expected disagreement.
    expected_weight = sum(
        ((expected - actual) ** 2) * left * right
        for expected, left in expected_counts.items()
        for actual, right in actual_counts.items()
    )
    observed_weight = sum(distance**2 for distance in distances)
    return {
        "n": n,
        "exact": ratio(distances.count(0), n),
        "within_one": ratio(sum(distance <= 1 for distance in distances), n),
        "mae": ratio(sum(distances), n),
        "qwk": 1 - observed_weight * n / expected_weight if expected_weight else None,
    }


def applicability_metrics(pairs: Sequence[tuple[str, str]]) -> dict[str, Any]:
    pairs_by_label = Counter(pairs)
    expected_count = Counter(expected for expected, _ in pairs)
    actual_count = Counter(actual for _, actual in pairs)
    scores = {
        label: ratio(2 * pairs_by_label[label, label], expected_count[label] + actual_count[label])
        for label in _APPLICABILITY
    }
    measured = [value for value in scores.values() if value is not None]
    return {
        "n": len(pairs),
        "per_class_f1": scores,
        "support": {label: expected_count[label] for label in _APPLICABILITY},
        "confusion": {a: {b: pairs_by_label[a, b] for b in _APPLICABILITY} for a in _APPLICABILITY},
        "macro_f1": sum(measured) / len(_APPLICABILITY)
        if len(measured) == len(_APPLICABILITY)
        else None,
        "macro_f1_present": sum(measured) / len(measured) if measured else None,
    }


@dataclass(frozen=True, slots=True)
class ComparisonPair:
    expected: CriterionAssertion
    actual: ProposedRating


def agreement_metrics(pairs: Sequence[ComparisonPair]) -> dict[str, Any]:
    applicability = []
    ordinal = []
    confusion: dict[str, Counter[str]] = {}
    status_matches = status_n = overall_matches = overall_n = null_mismatch = numeric_n = 0
    for expected, actual in ((pair.expected, pair.actual) for pair in pairs):
        if expected.applicability is not None:
            applicability.append((expected.applicability, actual.applicability))
        status = expected.status
        if status is not None:
            status_n += 1
            status_matches += status == actual.status
            confusion.setdefault(status, Counter())[actual.status] += 1
        if "rating" not in expected.model_fields_set:
            continue
        numeric_n += 1
        null_mismatch += (expected.rating is None) != (actual.rating is None)
        if status is not None:
            overall_n += 1
            overall_matches += status == actual.status and expected.rating == actual.rating
        if (
            status == actual.status == "ASSESSED"
            and expected.rating is not None
            and actual.rating is not None
        ):
            ordinal.append((expected.rating, actual.rating))
    return {
        "applicability": applicability_metrics(applicability),
        "status_agreement": {
            "n": status_n,
            "rate": ratio(status_matches, status_n),
            "confusion": confusion,
        },
        "overall_agreement": {"n": overall_n, "rate": ratio(overall_matches, overall_n)},
        "rating_null_mismatch": {
            "n": numeric_n,
            "count": null_mismatch,
            "rate": ratio(null_mismatch, numeric_n),
        },
        "ordinal": ordinal_metrics(ordinal),
    }


def percentiles(samples: Sequence[int]) -> dict[str, int | None]:
    ordered = sorted(samples)
    n = len(ordered)
    return {
        "n": n,
        "p50": ordered[ceil(n * 0.5) - 1] if n else None,
        "p95": ordered[ceil(n * 0.95) - 1] if n else None,
    }


def replicate_means(replicates: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Average defined replicate metrics equally and report replicate support."""
    fields = {
        "applicability_macro_f1": ("applicability", "macro_f1"),
        "status_agreement": ("status_agreement", "rate"),
        "overall_agreement": ("overall_agreement", "rate"),
        "exact": ("ordinal", "exact"),
        "within_one": ("ordinal", "within_one"),
        "mae": ("ordinal", "mae"),
        "qwk": ("ordinal", "qwk"),
    }
    means = {}
    for name, (group, field) in fields.items():
        values = [metric[group][field] for metric in replicates if metric[group][field] is not None]
        means[name] = {
            "replicates": len(values),
            "mean": sum(values) / len(values) if values else None,
        }
    return means
