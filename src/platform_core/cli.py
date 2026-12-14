"""Local SEACF command-line entry point."""

import json
from pathlib import Path
from typing import Annotated

import typer

from platform_core.adapters.task_workspace import PreparedRevision, TaskWorkspace
from platform_core.framework.registry import FrameworkError, load_framework
from platform_core.ingest.task_input import load_input, load_manifest_task
from platform_core.task.errors import TaskError
from platform_core.task.prepare import prepare_task

app = typer.Typer(no_args_is_help=True, help="SEACF offline evaluation tools.")
framework_app = typer.Typer(no_args_is_help=True, help="Validate framework bundles.")
review_app = typer.Typer(no_args_is_help=True, help="Review prepared task revisions.")
app.add_typer(framework_app, name="framework")
app.add_typer(review_app, name="review")


def _task_error(error: TaskError) -> typer.Exit:
    typer.echo(json.dumps({"code": error.code, "safe_message": str(error)}), err=True)
    return typer.Exit(code=error.exit_code)


@app.command("prepare")
def prepare(
    input_path: Annotated[Path | None, typer.Option("--input")] = None,
    normalized: Annotated[Path | None, typer.Option()] = None,
    manifest: Annotated[Path | None, typer.Option()] = None,
    task_id: Annotated[str | None, typer.Option("--task")] = None,
    workspace: Annotated[Path, typer.Option()] = Path(".seacf"),
    dry_run: Annotated[bool, typer.Option()] = False,
) -> None:
    """Build a sanitized task preview from a local source."""
    try:
        if input_path is not None and normalized is None and manifest is None:
            data = load_input(input_path, task_id)
        elif input_path is None and normalized is not None and manifest is not None and task_id:
            data = load_manifest_task(normalized, manifest, task_id)
        else:
            raise TaskError(
                "INPUT_INVALID", "Use --input or supply --normalized, --manifest and --task."
            )
        snapshot, aliases = prepare_task(data)
        if dry_run:
            revision, deduplicated = PreparedRevision(snapshot=snapshot, alias_map=aliases), False
        else:
            revision, deduplicated = TaskWorkspace(workspace).save(snapshot, aliases)
    except TaskError as error:
        raise _task_error(error) from None

    typer.echo(
        json.dumps(
            {
                **revision.model_dump(mode="json"),
                "boundary_status": "PROPOSED",
                "persisted": not dry_run,
                "deduplicated": deduplicated,
            }
        )
    )


@review_app.command("task")
def review_task(
    task_id: Annotated[str, typer.Option("--task")],
    revision: Annotated[str, typer.Option()],
    snapshot_hash: Annotated[str, typer.Option()],
    reviewer: Annotated[str, typer.Option()],
    reason: Annotated[str, typer.Option()],
    approve: Annotated[bool, typer.Option()] = False,
    reject: Annotated[bool, typer.Option()] = False,
    confirm_scope: Annotated[bool, typer.Option()] = False,
    workspace: Annotated[Path, typer.Option()] = Path(".seacf"),
) -> None:
    """Approve or reject the exact prepared revision after reviewing its preview."""
    try:
        if approve == reject:
            raise TaskError("INPUT_INVALID", "Select exactly one of --approve and --reject.")
        review = TaskWorkspace(workspace).review(
            task_id=task_id,
            revision_id=revision,
            snapshot_hash=snapshot_hash,
            reviewer_id=reviewer,
            reason=reason,
            approve=approve,
            confirm_scope=confirm_scope,
        )
    except TaskError as error:
        raise _task_error(error) from None
    typer.echo(review.model_dump_json())


@framework_app.command("validate")
def validate_framework(
    path: Annotated[Path, typer.Option(help="Directory containing the framework bundle.")],
) -> None:
    """Verify manifest checksums, JSON Schema, rubric projection and cross-references."""
    try:
        snapshot = load_framework(path)
    except FrameworkError as error:
        typer.echo(json.dumps({"code": "CONFIG_INVALID", "safe_message": str(error)}), err=True)
        raise typer.Exit(code=2) from None

    typer.echo(
        json.dumps(
            {
                "config_validation": "PASS",
                "behavioral_validation": snapshot.behavioral_validation,
                "framework_version": snapshot.framework_version,
                "rubric_version": snapshot.rubric_version,
                "config_sha256": snapshot.config_sha256,
                "schema_sha256": snapshot.schema_sha256,
                "counts": dict(snapshot.config["counts"]),
            }
        )
    )
