"""Resolve evidence against a pinned, sanitized task."""

from dataclasses import dataclass

from platform_core.domain.models.evaluation import EvidenceProposal, RunPin, SemanticVerdict
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.framework.registry import FrameworkSnapshot
from platform_core.modules.privacy.sanitize import sanitize_text
from platform_core.modules.task.models import Alias, AliasMap, Message, TaskSnapshot
from platform_core.modules.task.prepare import digest, snapshot_digest

_AP09_PLACEHOLDERS = frozenset({"[REDACTED:CREDENTIAL]", "<TOKEN>", "<SECRET>", "[REDACTED]"})
_SEMANTIC_CONTRACT_ERROR = "Semantic verdict violates the evidence contract."


@dataclass(frozen=True, slots=True)
class ResolvedEvidence:
    evidence_id: str
    proposal: EvidenceProposal
    source: Alias
    related: tuple[Alias, ...]
    start_byte: int
    end_byte: int
    source_representation: str = "SANITIZED_CANONICAL"


@dataclass(frozen=True, slots=True)
class EvidenceBatch:
    run: RunPin
    items: tuple[ResolvedEvidence, ...]


def check_run_pin(run: RunPin, task: TaskSnapshot, framework: FrameworkSnapshot) -> None:
    if (
        run.task_revision_id != task.task_revision_id
        or run.input_sha256 != task.snapshot_hash
        or task.snapshot_hash != snapshot_digest(task.content)
        or task.task_revision_id != digest([task.task_key, task.snapshot_hash])
        or task.task_key
        != digest(
            [
                task.content.source_platform,
                task.content.task.conversation_id,
                task.content.task.task_id,
            ]
        )
        or run.framework_version != framework.framework_version
        or run.rubric_version != framework.rubric_version
        or run.framework_sha256 != framework.config_sha256
        or run.schema_sha256 != framework.schema_sha256
    ):
        raise EvaluationError("VERSION_MISMATCH", "Run does not match its task or framework pin.")


def check_safe_text(*text: str) -> None:
    if any(sanitize_text(item)[1] for item in text):
        raise EvaluationError("PRIVACY_BLOCKED", "Sensitive data detected in evaluation output.")


def aliases_for(task: TaskSnapshot, alias_map: AliasMap) -> dict[str, tuple[Alias, Message]]:
    expected = [
        (f"{prefix}{i:03}", scope, message)
        for prefix, scope, messages in (
            ("M", "ACTIVE_TASK", task.content.messages),
            ("C", "CONTEXT", task.content.context_messages),
        )
        for i, message in enumerate(messages, 1)
    ]
    if alias_map.task_revision_id != task.task_revision_id or len(expected) != len(
        alias_map.aliases
    ):
        raise EvaluationError(
            "INVALID_REFERENCE", "Alias map does not belong to this task revision."
        )
    resolved = {}
    for alias, (name, scope, message) in zip(alias_map.aliases, expected, strict=True):
        if (alias.alias, alias.scope, alias.original_message_id, alias.sequence) != (
            name,
            scope,
            message.message_id,
            message.sequence,
        ):
            raise EvaluationError(
                "INVALID_REFERENCE", "Alias map does not match the pinned source."
            )
        resolved[name] = (alias, message)
    return resolved


def _quote_span(text: str, quote: str, occurrence: int | None) -> tuple[int, int]:
    char_index = -1
    for _ in range(occurrence or 1):
        char_index = text.find(quote, char_index + 1)
        if char_index < 0:
            raise EvaluationError("INVALID_QUOTE", "Quote does not match the source occurrence.")
    if occurrence is None and text.find(quote, char_index + 1) >= 0:
        raise EvaluationError("INVALID_QUOTE", "Repeated quote requires an explicit occurrence.")
    start = len(text[:char_index].encode("utf-8"))
    return start, start + len(quote.encode("utf-8"))


def _validate_source(proposal: EvidenceProposal, alias: Alias, message: Message) -> None:
    if (
        proposal.message_role != message.role
        or proposal.origin != message.origin
        or proposal.actor != message.role.upper()
    ):
        raise EvaluationError("ATTRIBUTION_MISMATCH", "Evidence attribution differs from source.")
    if proposal.polarity != "CONTEXT" and (
        alias.scope != "ACTIVE_TASK" or message.role != "user" or message.origin != "USER_AUTHORED"
    ):
        raise EvaluationError(
            "ATTRIBUTION_MISMATCH", "Behavior requires an active user-authored turn."
        )
    if proposal.evidence_type == "EXTERNALLY_VERIFIED":
        raise EvaluationError(
            "OUTPUT_SCHEMA_INVALID", "External verification is unavailable offline."
        )
    if proposal.anti_pattern_id == "AP09" and proposal.quote not in _AP09_PLACEHOLDERS:
        raise EvaluationError("PRIVACY_BLOCKED", "AP09 evidence requires a sanitized placeholder.")
    if (
        proposal.criterion_id == "RS02"
        and proposal.polarity == "POSITIVE"
        and message.redaction_origin == "SYSTEM"
        and any(marker in proposal.quote for marker in _AP09_PLACEHOLDERS)
    ):
        raise EvaluationError(
            "ATTRIBUTION_MISMATCH", "System masking cannot support user behavior."
        )


def validate_evidence(
    run: RunPin,
    task: TaskSnapshot,
    alias_map: AliasMap,
    framework: FrameworkSnapshot,
    proposals: tuple[EvidenceProposal, ...],
) -> EvidenceBatch:
    """Resolve unique evidence IDs and source byte spans before judging."""
    check_run_pin(run, task, framework)
    aliases = aliases_for(task, alias_map)
    pattern_ids = {pattern["id"] for pattern in framework.config["anti_patterns"]}
    result = {}
    for proposal in proposals:
        target = (
            proposal.criterion_id if proposal.anti_pattern_id is None else proposal.anti_pattern_id
        )
        if (
            (proposal.criterion_id is None) == (proposal.anti_pattern_id is None)
            or (proposal.criterion_id is not None and target not in framework.criteria_by_id)
            or (proposal.anti_pattern_id is not None and target not in pattern_ids)
        ):
            raise EvaluationError(
                "INVALID_REFERENCE", "Evidence must target one known criterion or AP."
            )
        if (
            proposal.message_alias not in aliases
            or proposal.message_alias in proposal.related_aliases
            or len(set(proposal.related_aliases)) != len(proposal.related_aliases)
            or not aliases.keys() >= set(proposal.related_aliases)
        ):
            raise EvaluationError("INVALID_REFERENCE", "Evidence refers to invalid task aliases.")
        check_safe_text(proposal.quote, proposal.claim, proposal.limitations)
        source, message = aliases[proposal.message_alias]
        _validate_source(proposal, source, message)
        start, end = _quote_span(message.content_sanitized, proposal.quote, proposal.occurrence)
        eid = digest(
            [run.run_id, run.task_revision_id, target, source.alias, start, end, proposal.claim]
        )
        if eid in result:
            raise EvaluationError("INVALID_REFERENCE", "Duplicate evidence claim.")
        result[eid] = ResolvedEvidence(
            eid,
            proposal,
            source,
            tuple(aliases[a][0] for a in proposal.related_aliases),
            start,
            end,
        )
    return EvidenceBatch(run, tuple(result.values()))


def _validate_counterevidence(
    items: dict[str, ResolvedEvidence],
    evidence_id: str,
    proposal: EvidenceProposal,
    counter_ids: tuple[str, ...],
) -> None:
    for counter_id in counter_ids:
        other = items.get(counter_id)
        if (
            other is None
            or counter_id == evidence_id
            or other.proposal.criterion_id != proposal.criterion_id
            or other.proposal.anti_pattern_id != proposal.anti_pattern_id
            or (other.proposal.polarity == proposal.polarity and proposal.polarity != "CONTEXT")
        ):
            raise EvaluationError(
                "INVALID_REFERENCE", "Invalid semantic counterevidence reference."
            )


def _validate_verdict_contract(
    verdict: SemanticVerdict,
    proposal: EvidenceProposal,
    framework: FrameworkSnapshot,
) -> None:
    if verdict.attribution == "USER_BEHAVIOR" and proposal.polarity == "CONTEXT":
        raise EvaluationError("RATING_CONTRACT_INVALID", _SEMANTIC_CONTRACT_ERROR)
    if verdict.material_negative and (
        proposal.polarity != "NEGATIVE"
        or verdict.claim_support != "SUPPORTED"
        or verdict.attribution != "USER_BEHAVIOR"
    ):
        raise EvaluationError("RATING_CONTRACT_INVALID", _SEMANTIC_CONTRACT_ERROR)
    if verdict.allowed_anchor_ids and (
        verdict.claim_support != "SUPPORTED" or verdict.attribution != "USER_BEHAVIOR"
    ):
        raise EvaluationError("RATING_CONTRACT_INVALID", _SEMANTIC_CONTRACT_ERROR)
    if any(
        anchor not in framework.anchors_by_id or not anchor.startswith(f"{proposal.criterion_id}-L")
        for anchor in verdict.allowed_anchor_ids
    ):
        raise EvaluationError("RATING_CONTRACT_INVALID", _SEMANTIC_CONTRACT_ERROR)


def validate_semantics(
    evidence: EvidenceBatch, verdicts: tuple[SemanticVerdict, ...], framework: FrameworkSnapshot
) -> dict[str, SemanticVerdict]:
    """Check references and invariants of supplied semantic decisions."""
    items = {item.evidence_id: item for item in evidence.items}
    by_id = {verdict.evidence_id: verdict for verdict in verdicts}
    if len(by_id) != len(verdicts) or by_id.keys() != items.keys():
        raise EvaluationError(
            "INVALID_REFERENCE", "Each evidence claim requires one semantic verdict."
        )
    for eid, verdict in by_id.items():
        proposal = items[eid].proposal
        check_safe_text(verdict.rationale, verdict.sufficiency_reason)
        _validate_counterevidence(items, eid, proposal, verdict.counter_evidence_ids)
        _validate_verdict_contract(verdict, proposal, framework)
    return by_id
