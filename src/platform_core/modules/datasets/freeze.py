"""Freeze task membership and export assertions to a separate file."""

import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from platform_core.adapters.task_workspace import TaskWorkspace
from platform_core.modules.datasets.loader import dataset_digest, task_ref, validate_manifest
from platform_core.modules.datasets.models import (
    AssertionSet,
    DatasetManifest,
    DatasetSplit,
    TaskAssertions,
)
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.framework.registry import FrameworkSnapshot
from platform_core.modules.ingest.task_input import _records, adapt_synthetic_fixture
from platform_core.modules.task.models import Approval, TaskSnapshot
from platform_core.modules.task.prepare import canonical_bytes, prepare_task


def _shingles(snapshot: TaskSnapshot) -> frozenset[tuple[str, ...]]:
    text = " ".join(
        f"{message.role} {message.content_sanitized}" for message in snapshot.content.messages
    )
    words = re.findall(r"\w+", text.casefold())
    return frozenset(tuple(words[i : i + 3]) for i in range(len(words) - 2))


def _check_split_content(items: tuple[tuple[TaskSnapshot, DatasetSplit], ...]) -> None:
    # Block obvious cross-split duplicates. This lexical check is not semantic adjudication.
    seen: list[tuple[DatasetSplit, tuple[str, ...], frozenset[tuple[str, ...]]]] = []
    for task, split in items:
        if task.content.task.synthetic:
            continue
        exact = tuple(
            " ".join(m.content_sanitized.casefold().split()) for m in task.content.messages
        )
        current = _shingles(task)
        for other_split, other_exact, other in seen:
            if split != other_split and (
                exact == other_exact
                or (
                    min(len(current), len(other)) >= 10
                    and 10 * len(current & other) >= 9 * len(current | other)
                )
            ):
                raise EvaluationError(
                    "DATASET_MISMATCH",
                    "Similar task content crosses dataset splits; review membership.",
                )
        seen.append((split, exact, current))


def freeze_dataset(
    dataset_id: str,
    dataset_version: str,
    items: Iterable[tuple[TaskSnapshot, DatasetSplit]],
    framework: FrameworkSnapshot,
    *,
    approvals: Mapping[str, Approval] | None = None,
) -> DatasetManifest:
    snapshots = tuple(items)
    if any(snapshot.content.privacy_status != "PENDING" for snapshot, _ in snapshots):
        raise EvaluationError("APPROVAL_REQUIRED", "Quarantined tasks cannot enter a dataset.")
    for snapshot, _ in snapshots:
        if not snapshot.content.task.synthetic:
            approval = approvals.get(snapshot.task_revision_id) if approvals is not None else None
            if approval is None or not approval.allows(snapshot):
                raise EvaluationError(
                    "APPROVAL_REQUIRED", "Personal snapshots require a matching approval."
                )
    try:
        draft = DatasetManifest(
            dataset_id=dataset_id,
            dataset_version=dataset_version,
            dataset_hash="0" * 64,
            framework_version=framework.framework_version,
            framework_hash=framework.config_sha256,
            framework_schema_hash=framework.schema_sha256,
            rubric_version=framework.rubric_version,
            tasks=tuple(
                sorted(
                    (task_ref(snapshot, split) for snapshot, split in snapshots),
                    key=lambda ref: (ref.split, ref.task_key),
                )
            ),
        )
    except ValidationError:
        raise EvaluationError("INPUT_INVALID", "Invalid frozen dataset metadata.") from None
    frozen = draft.model_copy(update={"dataset_hash": dataset_digest(draft)})
    validate_manifest(frozen, framework)
    _check_split_content(snapshots)
    return frozen


def validate_assertions(
    baseline: AssertionSet,
    manifest: DatasetManifest,
    framework: FrameworkSnapshot,
) -> None:
    refs = {ref.task_revision_id: ref for ref in manifest.tasks}
    ap_ids = {item["id"] for item in framework.config["anti_patterns"]}
    seen: set[str] = set()
    if (
        baseline.dataset_hash != manifest.dataset_hash
        or baseline.framework_hash != manifest.framework_hash
        or baseline.rubric_version != manifest.rubric_version
    ):
        raise EvaluationError("DATASET_MISMATCH", "Baseline is not pinned to this dataset.")
    for task in baseline.tasks:
        ref = refs.get(task.task_revision_id)
        criteria = {item.criterion_id for item in task.criteria}
        risks = {item.anti_pattern_id for item in task.risks}
        if (
            ref is None
            or not ref.synthetic
            or task.task_id != ref.task_id
            or task.snapshot_hash != ref.snapshot_hash
            or task.task_revision_id in seen
            or len(criteria) != len(task.criteria)
            or not framework.criteria_by_id.keys() >= criteria
            or len(risks) != len(task.risks)
            or not ap_ids >= risks
        ):
            raise EvaluationError("DATASET_MISMATCH", "Invalid or duplicate baseline references.")
        seen.add(task.task_revision_id)


def freeze_regression(
    source: Path,
    dataset_id: str,
    version: str,
    workspace: TaskWorkspace,
    framework: FrameworkSnapshot,
) -> tuple[DatasetManifest, AssertionSet]:
    prepared = []
    assertions = []
    try:
        for raw in _records(source, jsonl=source.suffix.lower() == ".jsonl"):
            has_labels = bool(raw.get("expected_assertions") or raw.get("expected_risk_assertions"))
            if (has_labels or "framework_version" in raw) and (
                raw.get("framework_version") != framework.framework_version
            ):
                raise EvaluationError(
                    "VERSION_MISMATCH", "Expected assertions require the pinned framework version."
                )
            task, aliases = prepare_task(adapt_synthetic_fixture(raw))
            labels = TaskAssertions.model_validate(
                {
                    "task_id": task.content.task.task_id,
                    "task_revision_id": task.task_revision_id,
                    "snapshot_hash": task.snapshot_hash,
                    "criteria": raw.get("expected_assertions", []),
                    "risks": raw.get("expected_risk_assertions", []),
                }
            )
            members = {alias.original_message_id for alias in aliases.aliases}
            if any(not members >= set(row.supporting_message_ids) for row in labels.criteria):
                raise EvaluationError(
                    "DATASET_MISMATCH", "Baseline support refers outside the task."
                )
            prepared.append((task, aliases))
            if labels.criteria or labels.risks:
                assertions.append(labels)
    except ValidationError:
        raise EvaluationError(
            "INPUT_INVALID", "Invalid synthetic fixture or expected assertion."
        ) from None
    dataset = freeze_dataset(
        dataset_id,
        version,
        ((task, "SYNTHETIC_REGRESSION") for task, _ in prepared),
        framework,
    )
    baseline = AssertionSet(
        dataset_hash=dataset.dataset_hash,
        framework_hash=dataset.framework_hash,
        rubric_version=dataset.rubric_version,
        tasks=tuple(assertions),
    )
    validate_assertions(baseline, dataset, framework)
    for task, aliases in prepared:
        saved, _ = workspace.save(task, aliases)
        if saved.snapshot != task:
            raise EvaluationError(
                "DATASET_MISMATCH", "Existing prepared task has a different identity."
            )
    return dataset, baseline


def write_new(path: Path, data: dict[str, Any]) -> None:
    """Create an explicit user output; existing files are never replaced."""
    try:
        raw = canonical_bytes(data) + b"\n"
        with path.open("xb") as stream:
            stream.write(raw)
    except OSError:
        raise EvaluationError(
            "PERSIST_FAILED", "Cannot create output; choose a new writable path."
        ) from None
