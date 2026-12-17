"""Validate frozen, human-reviewed calibration labels before a controlled experiment."""

from typing import Literal, Self

from pydantic import model_validator

from platform_core.adapters.task_workspace import TaskWorkspace
from platform_core.modules.datasets.loader import resolve_task, validate_manifest
from platform_core.modules.datasets.models import CriterionAssertion, DatasetManifest
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evidence.validation import check_safe_text
from platform_core.modules.framework.registry import FrameworkSnapshot
from platform_core.modules.task.models import Array, Digest, NonBlank, OpaqueId, TaskModel


class HumanCriterionLabel(CriterionAssertion):
    rationale: NonBlank
    limitations: NonBlank

    @model_validator(mode="after")
    def validate_human_label(self) -> Self:
        if not {"applicability", "status", "rating", "matched_anchor"} <= self.model_fields_set:
            raise ValueError(
                "Human labels require explicit applicability, status, rating and anchor."
            )
        if self.status == "ASSESSED" and (
            self.matched_anchor is None or not self.supporting_message_ids
        ):
            raise ValueError("An assessed human label requires an anchor and evidence references.")
        if len(set(self.supporting_message_ids)) != len(self.supporting_message_ids):
            raise ValueError("Human label repeats an evidence reference.")
        return self


class HumanTaskLabels(TaskModel):
    task_id: OpaqueId
    task_revision_id: Digest
    snapshot_hash: Digest
    reviewer_id: OpaqueId
    reviewer_kind: Literal["SELF", "INDEPENDENT"]
    adjudication_status: Literal["ADJUDICATED"]
    criteria: Array[HumanCriterionLabel]


class CalibrationBaseline(TaskModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    kind: Literal["HUMAN_CALIBRATION"] = "HUMAN_CALIBRATION"
    dataset_hash: Digest
    framework_hash: Digest
    rubric_version: OpaqueId
    tasks: Array[HumanTaskLabels]


def validate_calibration_baseline(
    baseline: CalibrationBaseline,
    dataset: DatasetManifest,
    framework: FrameworkSnapshot,
    workspace: TaskWorkspace,
) -> None:
    validate_manifest(dataset, framework)
    labels = {task.task_revision_id: task for task in baseline.tasks}
    if (
        baseline.dataset_hash != dataset.dataset_hash
        or baseline.framework_hash != dataset.framework_hash
        or baseline.rubric_version != dataset.rubric_version
        or len(labels) != len(baseline.tasks)
        or labels.keys() != {ref.task_revision_id for ref in dataset.tasks}
        or any(ref.split != "CALIBRATION" for ref in dataset.tasks)
    ):
        raise EvaluationError(
            "DATASET_MISMATCH", "Human baseline must cover the frozen calibration split."
        )
    for ref in dataset.tasks:
        task = labels[ref.task_revision_id]
        context = resolve_task(ref, workspace, framework)
        criteria = {label.criterion_id for label in task.criteria}
        if (
            task.task_id != ref.task_id
            or task.snapshot_hash != ref.snapshot_hash
            or len(criteria) != len(task.criteria)
            or criteria != framework.criteria_by_id.keys()
        ):
            raise EvaluationError(
                "DATASET_MISMATCH", "Human labels must cover the exact task and active criteria."
            )
        active_messages = set(context.task.content.task.message_ids)
        for label in task.criteria:
            if not active_messages.issuperset(label.supporting_message_ids):
                raise EvaluationError(
                    "INVALID_REFERENCE", "Human evidence is outside the approved task."
                )
            check_safe_text(label.rationale, label.limitations)
