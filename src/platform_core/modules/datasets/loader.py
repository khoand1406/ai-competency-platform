"""Read frozen benchmark inputs without opening their baseline."""

from pathlib import Path

from pydantic import ValidationError

from platform_core.adapters.task_workspace import TaskWorkspace
from platform_core.modules.datasets.models import DatasetManifest, DatasetSplit, FrozenTaskRef
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evaluation.evaluation_context import EvaluationContext
from platform_core.modules.framework.registry import FrameworkSnapshot
from platform_core.modules.task.models import TaskModel, TaskSnapshot
from platform_core.modules.task.prepare import digest
from platform_core.strict_json import StrictJsonError, parse_json

_MAX_BYTES = 5 * 1024 * 1024


def read_contract[Model: TaskModel](path: Path, model: type[Model]) -> Model:
    try:
        if not path.is_file():
            raise OSError
        with path.open("rb") as stream:
            raw = stream.read(_MAX_BYTES + 1)
        return model.model_validate(parse_json(raw, max_bytes=_MAX_BYTES))
    except (OSError, ValidationError, StrictJsonError):
        raise EvaluationError("INPUT_INVALID", f"Invalid {model.__name__} file.") from None


def task_ref(snapshot: TaskSnapshot, split: DatasetSplit) -> FrozenTaskRef:
    content = snapshot.content
    return FrozenTaskRef(
        task_id=content.task.task_id,
        task_key=snapshot.task_key,
        task_revision_id=snapshot.task_revision_id,
        snapshot_hash=snapshot.snapshot_hash,
        split=split,
        synthetic=content.task.synthetic,
        project_group=content.project_group,
        conversation_key=digest([content.source_platform, content.task.conversation_id]),
    )


def dataset_digest(manifest: DatasetManifest) -> str:
    data = manifest.model_dump(mode="json", exclude={"dataset_hash"})
    data["tasks"].sort(key=lambda task: (task["split"], task["task_key"]))
    return digest(data)


def _validate_framework_pin(manifest: DatasetManifest, framework: FrameworkSnapshot) -> None:
    if (
        manifest.framework_version != framework.framework_version
        or manifest.framework_hash != framework.config_sha256
        or manifest.framework_schema_hash != framework.schema_sha256
        or manifest.rubric_version != framework.rubric_version
    ):
        raise EvaluationError(
            "VERSION_MISMATCH", "Dataset requires its pinned framework and rubric."
        )


def _validate_task_identity(
    task: FrozenTaskRef,
    keys: set[str],
    ids: set[str],
    hashes: set[str],
) -> None:
    if task.task_key in keys or task.snapshot_hash in hashes or task.task_id in ids:
        raise EvaluationError("DATASET_MISMATCH", "Dataset repeats a task or snapshot.")
    keys.add(task.task_key)
    ids.add(task.task_id)
    hashes.add(task.snapshot_hash)


def _validate_task_split(
    task: FrozenTaskRef,
    splits: dict[tuple[str, str], DatasetSplit],
) -> None:
    if task.synthetic != (task.split == "SYNTHETIC_REGRESSION"):
        raise EvaluationError("DATASET_MISMATCH", "Task scope disagrees with its dataset split.")
    if task.synthetic:
        return
    for identity in (("project", task.project_group), ("conversation", task.conversation_key)):
        if splits.setdefault(identity, task.split) != task.split:
            raise EvaluationError(
                "DATASET_MISMATCH", "Project or conversation crosses dataset splits."
            )


def _validate_task_refs(tasks: tuple[FrozenTaskRef, ...]) -> None:
    keys: set[str] = set()
    ids: set[str] = set()
    hashes: set[str] = set()
    splits: dict[tuple[str, str], DatasetSplit] = {}
    for task in tasks:
        _validate_task_identity(task, keys, ids, hashes)
        _validate_task_split(task, splits)


def validate_manifest(manifest: DatasetManifest, framework: FrameworkSnapshot) -> None:
    if manifest.dataset_hash != dataset_digest(manifest):
        raise EvaluationError("DATASET_MISMATCH", "Frozen dataset checksum does not match.")
    _validate_framework_pin(manifest, framework)
    _validate_task_refs(manifest.tasks)


def load_dataset(path: Path, framework: FrameworkSnapshot) -> DatasetManifest:
    manifest = read_contract(path, DatasetManifest)
    validate_manifest(manifest, framework)
    return manifest


def resolve_task(
    ref: FrozenTaskRef,
    workspace: TaskWorkspace,
    framework: FrameworkSnapshot,
) -> EvaluationContext:
    record, approval = workspace.load_for_evaluation(ref.task_id, ref.task_revision_id)
    if task_ref(record.snapshot, ref.split) != ref:
        raise EvaluationError(
            "DATASET_MISMATCH", "Prepared task differs from the frozen reference."
        )
    if record.snapshot.content.privacy_status != "PENDING" or (
        not ref.synthetic and (approval is None or not approval.allows(record.snapshot))
    ):
        raise EvaluationError(
            "APPROVAL_REQUIRED", "Dataset task is quarantined or lacks current approval."
        )
    return EvaluationContext(record.snapshot, record.alias_map, framework, approval)
