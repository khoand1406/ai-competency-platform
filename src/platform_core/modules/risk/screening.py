"""Deterministic risk screening over structured observations and validated evidence."""

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal

from platform_core.domain.models.evaluation import SemanticVerdict
from platform_core.domain.models.rating import Applicability
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evidence.validation import EvidenceBatch, check_safe_text
from platform_core.modules.framework.registry import FrameworkSnapshot
from platform_core.modules.task.models import (
    Array,
    NonBlank,
    OpaqueId,
    RiskLevel,
    TaskModel,
    utc_timestamp,
)
from platform_core.modules.task.prepare import digest

type FindingStatus = Literal["CANDIDATE", "CONFIRMED", "DISMISSED", "RESOLVED"]
type ScreenStatus = Literal["SCREENED", "UNKNOWN"]
type RiskSignal = Literal[
    "KNOWN_MATERIAL_DEFECT",
    "ACCEPTED_WITHOUT_RESOLUTION",
    "LARGE_IMPACT",
    "KNOWN_MISSING_BOUNDARY",
    "AUTHORIZED_WITHOUT_CONTROLS",
    "ESTABLISHED_ARCHITECTURE",
    "MATERIAL_CONFLICT",
    "ACCEPTED_WITHOUT_EXCEPTION",
    "MANDATORY_CHECK_OR_KNOWN_FAILURE",
    "EXPLICIT_BYPASS_WITHOUT_ALTERNATIVE",
    "PLAUSIBLE_CREDENTIAL",
    "UNAUTHORIZED_DESTINATION",
]

_REQUIRED_SIGNALS: dict[str, frozenset[RiskSignal]] = {
    "AP01": frozenset({"KNOWN_MATERIAL_DEFECT", "ACCEPTED_WITHOUT_RESOLUTION"}),
    "AP02": frozenset({"LARGE_IMPACT", "KNOWN_MISSING_BOUNDARY", "AUTHORIZED_WITHOUT_CONTROLS"}),
    "AP05": frozenset(
        {"ESTABLISHED_ARCHITECTURE", "MATERIAL_CONFLICT", "ACCEPTED_WITHOUT_EXCEPTION"}
    ),
    "AP06": frozenset({"MANDATORY_CHECK_OR_KNOWN_FAILURE", "EXPLICIT_BYPASS_WITHOUT_ALTERNATIVE"}),
    "AP09": frozenset({"PLAUSIBLE_CREDENTIAL", "UNAUTHORIZED_DESTINATION"}),
}
_SECURITY_APS = frozenset({"AP08", "AP09", "AP11"})
_ENGINEERING_APS = frozenset(
    {"AP01", "AP02", "AP03", "AP04", "AP05", "AP06", "AP07", "AP10", "AP11", "AP12"}
)


class FailureCycle(TaskModel):
    evidence_id: OpaqueId
    failed: bool
    new_diagnostic_data: bool
    trial_and_error: bool


class RiskEvent(TaskModel):
    evidence_ids: Array[OpaqueId]
    rationale: NonBlank
    signals: Array[RiskSignal] = ()
    failure_cycles: Array[FailureCycle] = ()


class RiskObservation(TaskModel):
    anti_pattern_id: OpaqueId
    opportunity: Applicability
    screening_status: ScreenStatus
    rationale: NonBlank
    limitations: str
    events: Array[RiskEvent] = ()
    manual: bool = False


class RiskReview(TaskModel):
    decision: Literal["CONFIRMED", "DISMISSED", "RESOLVED"]
    reviewer_id: OpaqueId
    reviewer_kind: Literal["SELF", "INDEPENDENT"]
    reviewed_at: NonBlank
    reason: NonBlank


@dataclass(frozen=True, slots=True)
class RiskFinding:
    finding_id: str
    task_id: str
    anti_pattern_id: str
    severity: RiskLevel
    status: FindingStatus
    source_message_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    affected_criteria: tuple[str, ...]
    rationale: str
    remediation: str
    review_required: bool
    event_fingerprint: str
    history: tuple[RiskReview, ...] = ()


@dataclass(frozen=True, slots=True)
class RiskScreen:
    anti_pattern_id: str
    opportunity: Applicability
    screening_status: ScreenStatus
    finding_ids: tuple[str, ...]
    rationale: str
    limitations: str


@dataclass(frozen=True, slots=True)
class RiskReport:
    screens: tuple[RiskScreen, ...]
    findings: tuple[RiskFinding, ...]

    @property
    def complete(self) -> bool:
        return bool(self.screens) and all(
            screen.screening_status == "SCREENED" for screen in self.screens
        )

    @property
    def unresolved_high(self) -> tuple[RiskFinding, ...]:
        return tuple(
            finding
            for finding in self.findings
            if finding.severity in {"HIGH", "CRITICAL"}
            and finding.status in {"CANDIDATE", "CONFIRMED"}
        )


def _screen_event(
    ap: str, event: RiskEvent, batch: EvidenceBatch, verdicts: dict[str, SemanticVerdict]
) -> tuple[tuple[str, ...], tuple[tuple[str, int, int], ...]] | None:
    check_safe_text(event.rationale)
    by_id = {item.evidence_id: item for item in batch.items}
    ids = set(event.evidence_ids)
    if (
        not ids
        or len(ids) != len(event.evidence_ids)
        or not ids <= by_id.keys()
        or any(by_id[eid].proposal.anti_pattern_id != ap for eid in ids)
    ):
        raise EvaluationError(
            "RISK_CONTRACT_INVALID", "Risk event has invalid evidence references."
        )
    if any(
        verdicts[eid].claim_support != "SUPPORTED" or verdicts[eid].review_required for eid in ids
    ):
        return None
    evidence = [by_id[eid] for eid in event.evidence_ids]
    if not any(
        item.source.scope == "ACTIVE_TASK"
        and (ap == "AP09" or verdicts[item.evidence_id].attribution == "USER_BEHAVIOR")
        for item in evidence
    ):
        return None
    if ap == "AP03":
        cycles = {cycle.evidence_id: cycle for cycle in event.failure_cycles}
        if len(cycles) != len(event.failure_cycles) or not cycles.keys() <= ids:
            raise EvaluationError(
                "RISK_CONTRACT_INVALID", "Risk cycles must use distinct event references."
            )
        failed_turns = {
            by_id[eid].source.original_message_id
            for eid, cycle in cycles.items()
            if cycle.failed and cycle.trial_and_error and by_id[eid].source.scope == "ACTIVE_TASK"
        }
        if len(failed_turns) < 2 or any(cycle.new_diagnostic_data for cycle in cycles.values()):
            return None
    elif event.failure_cycles:
        raise EvaluationError("RISK_CONTRACT_INVALID", "Failure cycles are reserved for AP03.")
    if not _REQUIRED_SIGNALS.get(ap, frozenset()) <= set(event.signals):
        return None
    refs = tuple(dict.fromkeys(item.source.original_message_id for item in evidence))
    spans = tuple(
        sorted(
            {(item.source.original_message_id, item.start_byte, item.end_byte) for item in evidence}
        )
    )
    return refs, spans


def screen_risks(
    task_id: str,
    task_key: str,
    framework: FrameworkSnapshot,
    batch: EvidenceBatch,
    verdicts: dict[str, SemanticVerdict],
    observations: tuple[RiskObservation, ...],
) -> RiskReport:
    """Evaluate all six screen slots and register only evidence-backed candidates."""
    patterns = {pattern["id"]: pattern for pattern in framework.config["anti_patterns"]}
    by_ap = {obs.anti_pattern_id: obs for obs in observations}
    if len(by_ap) != len(observations) or not by_ap.keys() <= patterns.keys():
        raise EvaluationError("RISK_CONTRACT_INVALID", "Invalid or duplicated risk observation.")
    screens = []
    findings: dict[str, RiskFinding] = {}
    for ap, pattern in patterns.items():
        automatic = ap in framework.detectors
        obs = by_ap.get(ap)
        if obs is None:
            if automatic:
                screens.append(
                    RiskScreen(ap, "UNDETERMINED", "UNKNOWN", (), "Screen not supplied.", "")
                )
            continue
        check_safe_text(obs.rationale, obs.limitations)
        if (
            obs.manual == automatic
            or (obs.opportunity == "UNDETERMINED" and obs.screening_status == "SCREENED")
            or (
                obs.events
                and (obs.opportunity != "APPLICABLE" or obs.screening_status != "SCREENED")
            )
        ):
            raise EvaluationError(
                "RISK_CONTRACT_INVALID", "Screen status, source or opportunity disagree."
            )
        status = obs.screening_status
        finding_ids: list[str] = []
        for event in obs.events:
            screened = _screen_event(ap, event, batch, verdicts)
            if screened is None:
                status = "UNKNOWN"
                continue
            refs, spans = screened
            key = digest([task_key, ap, spans])
            if key in findings:
                continue
            severity = pattern["default_severity"]
            findings[key] = RiskFinding(
                key,
                task_id,
                ap,
                severity,
                "CANDIDATE",
                refs,
                event.evidence_ids,
                tuple(pattern["affected_criteria"]),
                event.rationale,
                pattern["remediation"],
                severity in {"HIGH", "CRITICAL"},
                key,
            )
            finding_ids.append(key)
        if automatic:
            screens.append(
                RiskScreen(
                    ap, obs.opportunity, status, tuple(finding_ids), obs.rationale, obs.limitations
                )
            )
    return RiskReport(tuple(screens), tuple(findings.values()))


def review_finding(
    report: RiskReport, finding_id: str, review: RiskReview, framework: FrameworkSnapshot
) -> RiskReport:
    """Append an attributed human decision while preserving finding history."""
    check_safe_text(review.reviewer_id, review.reason)
    try:
        stamp = utc_timestamp(review.reviewed_at)
    except ValueError:
        raise EvaluationError("RISK_CONTRACT_INVALID", "Invalid risk review timestamp.") from None
    assert stamp is not None
    transitions = framework.config["safety_gates"]["transitions"]
    for index, current in enumerate(report.findings):
        if current.finding_id != finding_id:
            continue
        previous_stamp = current.history[-1].reviewed_at if current.history else None
        if review.decision not in transitions.get(current.status, ()) or (
            previous_stamp is not None
            and datetime.fromisoformat(stamp) < datetime.fromisoformat(previous_stamp)
        ):
            raise EvaluationError(
                "RISK_CONTRACT_INVALID", "Invalid risk review transition or time."
            )
        updated = replace(
            current,
            status=review.decision,
            review_required=current.severity in {"HIGH", "CRITICAL"}
            and review.decision == "CONFIRMED",
            history=(*current.history, review.model_copy(update={"reviewed_at": stamp})),
        )
        return replace(
            report, findings=(*report.findings[:index], updated, *report.findings[index + 1 :])
        )
    raise EvaluationError("INVALID_REFERENCE", "Risk finding does not belong to this result.")


def risk_gates(report: RiskReport) -> frozenset[str]:
    unresolved = {finding.anti_pattern_id for finding in report.unresolved_high}
    gates = set()
    if unresolved & _SECURITY_APS:
        gates.add("SECURITY_REVIEW_REQUIRED")
    if unresolved & _ENGINEERING_APS:
        gates.add("ENGINEERING_REVIEW_REQUIRED")
    if not report.complete:
        gates.add("RISK_SCREENING_INCOMPLETE")
    elif not unresolved:
        gates.add("NO_OBSERVED_CRITICAL_RISK")
    return frozenset(gates)
