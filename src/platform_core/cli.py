"""Local SEACF command-line entry point."""

import asyncio
import csv
import io
import json
from collections import Counter
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

import typer
from pydantic import ValidationError

from platform_core.adapters.run_workspace import RunWorkspace
from platform_core.adapters.task_workspace import PreparedRevision, TaskWorkspace
from platform_core.application.config import CliSettings, EvaluationSettings
from platform_core.modules.benchmark.comparator import compare_experiment
from platform_core.modules.benchmark.ledger import read_experiment, recover_experiment
from platform_core.modules.benchmark.models import BenchmarkProtocol, ExperimentManifest
from platform_core.modules.benchmark.protocol_lock import lock_protocol
from platform_core.modules.benchmark.report import render_report, write_report
from platform_core.modules.benchmark.runner import run_benchmark
from platform_core.modules.benchmark.scripts import ScriptBook
from platform_core.modules.datasets.calibration import (
    CalibrationBaseline,
    validate_calibration_baseline,
)
from platform_core.modules.datasets.freeze import freeze_dataset, freeze_regression, write_new
from platform_core.modules.datasets.loader import load_dataset, read_contract
from platform_core.modules.datasets.models import AssertionSet
from platform_core.modules.evaluation.errors import EvaluationError
from platform_core.modules.evaluation.evaluation_config import EvaluationConfig
from platform_core.modules.evaluation.evaluation_context import EvaluationContext
from platform_core.modules.evaluation.orchestration import EvaluationOrchestrator
from platform_core.modules.evaluation.prompts import task_projection
from platform_core.modules.evaluation.result import validate_result
from platform_core.modules.evaluation.run_records import FinalArtifact
from platform_core.modules.evaluation.stage_validation import score_data, stamp_ratings
from platform_core.modules.evaluation.trace import criterion_trace
from platform_core.modules.evidence.scoring import ProfileFilter, score_profile
from platform_core.modules.evidence.validation import validate_evidence
from platform_core.modules.framework.registry import FrameworkError, load_framework
from platform_core.modules.ingest.task_input import load_input, load_manifest_task
from platform_core.modules.llm.fake import FakeClient
from platform_core.modules.task.errors import TaskError
from platform_core.modules.task.models import Approval, TaskSnapshot
from platform_core.modules.task.prepare import digest, prepare_task
from platform_core.strict_json import StrictJsonError, parse_json

app = typer.Typer(no_args_is_help=True, help="SEACF offline evaluation tools.")
framework_app = typer.Typer(no_args_is_help=True, help="Validate framework bundles.")
review_app = typer.Typer(no_args_is_help=True, help="Review prepared task revisions.")
app.add_typer(framework_app, name="framework")
app.add_typer(review_app, name="review")
dataset_app = typer.Typer(
    no_args_is_help=True, help="Freeze benchmark datasets and validate calibration labels."
)
benchmark_app = typer.Typer(
    no_args_is_help=True, help="Lock, run, recover, and compare offline benchmarks."
)
app.add_typer(dataset_app, name="dataset")
app.add_typer(benchmark_app, name="benchmark")


def _task_error(error: TaskError) -> typer.Exit:
    typer.echo(json.dumps({"code": error.code, "safe_message": str(error)}), err=True)
    return typer.Exit(code=error.exit_code)


def _eval_error(error: EvaluationError, run_id: str | None = None) -> typer.Exit:
    typer.echo(
        json.dumps({"code": error.code, "run_id": run_id, "safe_message": str(error)}), err=True
    )
    if error.code in {
        "INPUT_INVALID",
        "SOURCE_MISMATCH",
        "CONFIG_INVALID",
        "VERSION_MISMATCH",
        "PROTOCOL_MISMATCH",
    }:
        return typer.Exit(code=2)
    if error.code in {"APPROVAL_REQUIRED", "PRIVACY_BLOCKED"}:
        return typer.Exit(code=3)
    return typer.Exit(code=5 if error.code == "CANCELLED" else 4)


def _settings() -> CliSettings:
    try:
        return CliSettings()
    except ValidationError as error:
        fields = ", ".join(str(detail["loc"][0]) for detail in error.errors(include_input=False))
        raise _eval_error(
            EvaluationError("CONFIG_INVALID", f"Invalid CLI settings for {fields}.")
        ) from None


WorkspaceOption = Annotated[Path, typer.Option(default_factory=lambda: _settings().workspace)]
FrameworkOption = Annotated[Path, typer.Option(default_factory=lambda: _settings().framework_path)]
EvaluationConfigOption = Annotated[
    Path | None, typer.Option(default_factory=lambda: _settings().evaluation_config)
]
BenchmarkRepeatsOption = Annotated[
    int, typer.Option(min=1, max=50, default_factory=lambda: _settings().benchmark_repeats)
]
BenchmarkScriptsOption = Annotated[
    Path | None, typer.Option(default_factory=lambda: _settings().benchmark_scripts)
]


def _config(path: Path | None, provider: str | None) -> EvaluationConfig:
    if provider is not None and provider != "fake":
        raise EvaluationError("CONFIG_INVALID", "Only the offline fake provider is available.")
    try:
        if path is None:
            defaults = (
                EvaluationSettings() if provider is None else EvaluationSettings(provider=provider)
            )
            # Preserve the serialized defaults used by existing run fingerprints.
            return EvaluationConfig.model_validate(defaults.model_dump(exclude_defaults=True))
        with path.open("rb") as stream:
            raw = stream.read(16_385)
        return EvaluationConfig.model_validate(parse_json(raw, max_bytes=16_384))
    except (OSError, StrictJsonError, ValidationError):
        raise EvaluationError("CONFIG_INVALID", "Invalid offline evaluation config.") from None


@dataset_app.command("freeze")
def freeze_dataset_command(
    source: Annotated[Path, typer.Option("--input")],
    manifest: Annotated[Path, typer.Option()],
    baseline: Annotated[Path, typer.Option()],
    dataset_id: Annotated[str, typer.Option(default_factory=lambda: _settings().dataset_id)],
    version: Annotated[str, typer.Option(default_factory=lambda: _settings().dataset_version)],
    framework_path: FrameworkOption,
    workspace: WorkspaceOption,
) -> None:
    """Prepare and pin synthetic tasks, writing expected assertions separately."""
    try:
        if manifest.resolve() == baseline.resolve() or manifest.exists() or baseline.exists():
            raise EvaluationError(
                "INPUT_INVALID", "Choose separate new manifest and baseline files."
            )
        framework = load_framework(framework_path)
        frozen, labels = freeze_regression(
            source, dataset_id, version, TaskWorkspace(workspace), framework
        )
        write_new(baseline, labels.model_dump(mode="json", exclude_unset=True))
        write_new(manifest, frozen.model_dump(mode="json"))
        typer.echo(json.dumps({"dataset_hash": frozen.dataset_hash, "tasks": len(frozen.tasks)}))
    except TaskError as error:
        raise _task_error(error) from None
    except FrameworkError as error:
        raise _eval_error(EvaluationError("CONFIG_INVALID", str(error))) from None
    except EvaluationError as error:
        raise _eval_error(error) from None


@dataset_app.command("freeze-calibration")
def freeze_calibration_command(
    revisions: Annotated[list[str], typer.Option("--revision")],
    output: Annotated[Path, typer.Option()],
    dataset_id: Annotated[str, typer.Option()],
    version: Annotated[str, typer.Option(default_factory=lambda: _settings().dataset_version)],
    framework_path: FrameworkOption,
    workspace: WorkspaceOption,
) -> None:
    """Freeze explicitly selected, approved personal revisions for calibration."""
    try:
        framework = load_framework(framework_path)
        tasks = TaskWorkspace(workspace)
        snapshots: list[tuple[TaskSnapshot, Literal["CALIBRATION"]]] = []
        approvals: dict[str, Approval] = {}
        for revision in revisions:
            selected = tasks.require_approved(revision).snapshot
            record, approval = tasks.load_for_evaluation(selected.content.task.task_id, revision)
            if approval is None:
                raise EvaluationError(
                    "APPROVAL_REQUIRED", "Calibration requires approved personal snapshots."
                )
            snapshots.append((record.snapshot, "CALIBRATION"))
            approvals[revision] = approval
        manifest = freeze_dataset(dataset_id, version, snapshots, framework, approvals=approvals)
        write_new(output, manifest.model_dump(mode="json"))
        typer.echo(
            json.dumps({"dataset_hash": manifest.dataset_hash, "tasks": len(manifest.tasks)})
        )
    except TaskError as error:
        raise _task_error(error) from None
    except FrameworkError as error:
        raise _eval_error(EvaluationError("CONFIG_INVALID", str(error))) from None
    except EvaluationError as error:
        raise _eval_error(error) from None


@dataset_app.command("validate-calibration")
def validate_calibration_command(
    dataset: Annotated[Path, typer.Option()],
    baseline: Annotated[Path, typer.Option()],
    framework_path: FrameworkOption,
    workspace: WorkspaceOption,
) -> None:
    """Verify human labels and current approvals for a frozen calibration dataset."""
    try:
        framework = load_framework(framework_path)
        manifest = load_dataset(dataset, framework)
        labels = read_contract(baseline, CalibrationBaseline)
        validate_calibration_baseline(labels, manifest, framework, TaskWorkspace(workspace))
        typer.echo(
            json.dumps(
                {
                    "dataset_hash": manifest.dataset_hash,
                    "baseline_hash": digest(labels.model_dump(mode="json", exclude_unset=True)),
                    "tasks": len(labels.tasks),
                    "independent_tasks": sum(
                        task.reviewer_kind == "INDEPENDENT" for task in labels.tasks
                    ),
                }
            )
        )
    except TaskError as error:
        raise _task_error(error) from None
    except FrameworkError as error:
        raise _eval_error(EvaluationError("CONFIG_INVALID", str(error))) from None
    except EvaluationError as error:
        raise _eval_error(error) from None


def _echo_experiment(experiment: ExperimentManifest) -> None:
    counts = Counter(slot.status for slot in experiment.slots)
    typer.echo(
        json.dumps(
            {
                "experiment_id": experiment.experiment_id,
                "protocol_hash": experiment.protocol_hash,
                "status": experiment.status,
                "planned": len(experiment.slots),
                "completed": counts["COMPLETED"],
                "failed": counts["FAILED"],
                "incomplete": counts["INCOMPLETE"],
                "cancelled": counts["CANCELLED"],
                "not_started": counts["PLANNED"] if experiment.status != "RUNNING" else None,
                "pending": counts["PLANNED"] if experiment.status == "RUNNING" else 0,
                "config_fingerprint": experiment.config_fingerprint,
                "max_experiment_tokens": experiment.max_experiment_tokens,
                "reserved_tokens": experiment.reserved_tokens,
                "usage_overage_tokens": experiment.usage_overage_tokens,
                "accounted_tokens": experiment.accounted_tokens,
                "stop_reason": experiment.stop_reason,
            }
        )
    )


@benchmark_app.command("lock")
def benchmark_lock_command(
    dataset: Annotated[Path, typer.Option()],
    baseline: Annotated[Path, typer.Option()],
    output: Annotated[Path, typer.Option()],
    repeats: BenchmarkRepeatsOption,
    max_experiment_tokens: Annotated[
        int,
        typer.Option(min=1, default_factory=lambda: _settings().benchmark_max_experiment_tokens),
    ],
    scripts: BenchmarkScriptsOption,
    config: EvaluationConfigOption,
    framework_path: FrameworkOption,
    workspace: WorkspaceOption,
    provider: Annotated[str | None, typer.Option()] = None,
) -> None:
    """Write a new protocol with execution settings and the baseline checksum."""
    try:
        limits = _config(config, provider)
        framework = load_framework(framework_path)
        protocol = lock_protocol(
            load_dataset(dataset, framework),
            read_contract(baseline, AssertionSet),
            framework,
            limits,
            RunWorkspace(workspace),
            repeats=repeats,
            scripts=read_contract(scripts, ScriptBook) if scripts is not None else None,
            max_experiment_tokens=max_experiment_tokens,
        )
        write_new(output, protocol.model_dump(mode="json"))
        typer.echo(
            json.dumps(
                {
                    "protocol_hash": protocol.protocol_hash,
                    "max_experiment_tokens": protocol.max_experiment_tokens,
                }
            )
        )
    except TaskError as error:
        raise _task_error(error) from None
    except FrameworkError as error:
        raise _eval_error(EvaluationError("CONFIG_INVALID", str(error))) from None
    except EvaluationError as error:
        raise _eval_error(error) from None


@benchmark_app.command("run")
def benchmark_run_command(
    dataset: Annotated[Path, typer.Option()],
    protocol: Annotated[Path, typer.Option()],
    repeats: BenchmarkRepeatsOption,
    scripts: BenchmarkScriptsOption,
    config: EvaluationConfigOption,
    framework_path: FrameworkOption,
    workspace: WorkspaceOption,
    provider: Annotated[str | None, typer.Option()] = None,
) -> None:
    """Run independent synthetic replicates without opening the baseline."""
    try:
        limits = _config(config, provider)
        framework = load_framework(framework_path)
        manifest = load_dataset(dataset, framework)
        book = read_contract(scripts, ScriptBook) if scripts is not None else None
        experiment = asyncio.run(
            run_benchmark(
                manifest,
                framework,
                limits,
                RunWorkspace(workspace),
                protocol=read_contract(protocol, BenchmarkProtocol),
                repeats=repeats,
                scripts=book,
            )
        )
        _echo_experiment(experiment)
        if experiment.status == "CANCELLED":
            raise typer.Exit(code=5)
        if experiment.status == "STOPPED":
            raise typer.Exit(
                code=3 if experiment.stop_reason in {"APPROVAL_REQUIRED", "PRIVACY_BLOCKED"} else 4
            )
    except TaskError as error:
        raise _task_error(error) from None
    except FrameworkError as error:
        raise _eval_error(EvaluationError("CONFIG_INVALID", str(error))) from None
    except EvaluationError as error:
        raise _eval_error(error) from None
    except KeyboardInterrupt:
        raise _eval_error(EvaluationError("CANCELLED", "Benchmark interrupted.")) from None


@benchmark_app.command("status")
def benchmark_status_command(
    experiment_id: Annotated[str, typer.Option("--experiment")],
    workspace: WorkspaceOption,
) -> None:
    """Show the latest durable checkpoint for an experiment."""
    try:
        _echo_experiment(read_experiment(RunWorkspace(workspace), experiment_id))
    except EvaluationError as error:
        raise _eval_error(error) from None


@benchmark_app.command("recover")
def benchmark_recover_command(
    experiment_id: Annotated[str, typer.Option("--experiment")],
    workspace: WorkspaceOption,
) -> None:
    """Reconcile an interrupted experiment with its run ledgers and seal it."""
    try:
        _echo_experiment(recover_experiment(RunWorkspace(workspace), experiment_id))
    except EvaluationError as error:
        raise _eval_error(error) from None


@benchmark_app.command("compare")
def benchmark_compare_command(
    experiment_id: Annotated[str, typer.Option("--experiment")],
    baseline: Annotated[Path, typer.Option()],
    format_name: Annotated[
        str, typer.Option("--format", default_factory=lambda: _settings().benchmark_format)
    ],
    framework_path: FrameworkOption,
    workspace: WorkspaceOption,
    output: Annotated[Path | None, typer.Option()] = None,
    require_pass: Annotated[bool, typer.Option()] = False,
) -> None:
    """Read a sealed benchmark and compare its verified results with assertions."""
    try:
        framework = load_framework(framework_path)
        report = compare_experiment(
            RunWorkspace(workspace),
            experiment_id,
            read_contract(baseline, AssertionSet),
            framework,
        )
        body = render_report(report, format_name)
        if output is None:
            typer.echo(body, nl=False)
        else:
            write_report(output, body)
            typer.echo(
                json.dumps(
                    {
                        "experiment_id": experiment_id,
                        "protocol_hash": report["protocol_hash"],
                        "exported": True,
                    }
                )
            )
        if require_pass and (
            report["execution"]["planned"] != report["execution"]["completed"]
            or not any(report[key]["pass"] for key in ("criterion_assertions", "risk_assertions"))
            or any(
                report[key].get(outcome, 0)
                for key in ("criterion_assertions", "risk_assertions")
                for outcome in ("fail", "missing", "unmeasured")
            )
        ):
            raise typer.Exit(code=6)
    except TaskError as error:
        raise _task_error(error) from None
    except FrameworkError as error:
        raise _eval_error(EvaluationError("CONFIG_INVALID", str(error))) from None
    except EvaluationError as error:
        raise _eval_error(error) from None


@app.command("evaluate")
def evaluate(
    task_id: Annotated[str, typer.Option("--task")],
    framework_path: FrameworkOption,
    config: EvaluationConfigOption,
    workspace: WorkspaceOption,
    revision: Annotated[str | None, typer.Option()] = None,
    framework: Annotated[str | None, typer.Option()] = None,
    provider: Annotated[str | None, typer.Option()] = None,
    select: Annotated[bool, typer.Option()] = False,
    dry_run: Annotated[bool, typer.Option()] = False,
) -> None:
    """Evaluate a prepared task with the offline fake provider."""
    run_id = None
    try:
        limits = _config(config, provider)
        bundle = load_framework(framework_path)
        if framework is not None and framework != bundle.framework_version:
            raise EvaluationError(
                "VERSION_MISMATCH", "Requested framework differs from the loaded bundle."
            )
        tasks = TaskWorkspace(workspace)
        prepared, approval = tasks.load_for_evaluation(task_id, revision)
        context = EvaluationContext(prepared.snapshot, prepared.alias_map, bundle, approval)
        if dry_run:
            if select:
                raise EvaluationError("INPUT_INVALID", "A dry run cannot be selected.")
            if prepared.snapshot.content.privacy_status != "PENDING":
                raise EvaluationError("PRIVACY_BLOCKED", "The task is under privacy quarantine.")
            projection = task_projection(context)
            typer.echo(
                json.dumps(
                    {
                        "dry_run": True,
                        "provider": limits.provider,
                        "payload_hash": digest(projection),
                        "message_count": len(projection["messages"]),
                    }
                )
            )
            return
        store = RunWorkspace(workspace)
        run_id = uuid4().hex
        manifest = asyncio.run(
            EvaluationOrchestrator(limits, FakeClient(), store).evaluate(context, run_id=run_id)
        )
        if manifest.status != "COMPLETED":
            raise EvaluationError(
                manifest.error_code or "PERSIST_FAILED", f"Run ended as {manifest.status}."
            )
        if select:
            store.select(run_id)
        _, result = store.load(run_id)
        typer.echo(
            json.dumps(
                {
                    "run_id": run_id,
                    "status": manifest.status,
                    "config_fingerprint": manifest.pin.config_fingerprint,
                    "selected": select,
                    "provider": limits.provider,
                    "score": result.score,
                    "warnings": manifest.warnings,
                }
            )
        )
    except TaskError as error:
        raise _task_error(error) from None
    except FrameworkError as error:
        raise _eval_error(EvaluationError("CONFIG_INVALID", str(error))) from None
    except EvaluationError as error:
        raise _eval_error(error, run_id) from None
    except (KeyboardInterrupt, asyncio.CancelledError):
        raise _eval_error(EvaluationError("CANCELLED", "Run cancelled."), run_id) from None


@app.command("trace")
def trace_rating(
    run_id: Annotated[str, typer.Option("--run")],
    criterion_id: Annotated[str, typer.Option("--criterion")],
    framework_path: FrameworkOption,
    workspace: WorkspaceOption,
) -> None:
    """Explain a committed rating and its evidence trail."""
    try:
        manifest, artifact, history = RunWorkspace(workspace).load_rating_audit(run_id)
        framework = load_framework(framework_path)
        typer.echo(
            json.dumps(criterion_trace(manifest, artifact, framework, criterion_id, history))
        )
    except FrameworkError as error:
        raise _eval_error(EvaluationError("CONFIG_INVALID", str(error)), run_id) from None
    except EvaluationError as error:
        raise _eval_error(error, run_id) from None


def _export_text(artifact: FinalArtifact, format_name: str) -> str:
    if format_name == "json":
        return json.dumps(artifact.payload(), ensure_ascii=False, indent=2) + "\n"
    if format_name == "jsonl":
        return json.dumps(artifact.payload(), ensure_ascii=False) + "\n"
    entries = [
        (row.criterion_id, row.status, row.rating, row.matched_anchor)
        for row in artifact.judge.ratings
    ]
    columns = ("criterion", "status", "rating", "anchor")
    if format_name == "csv":
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(columns)
        writer.writerows(entries)
        return stream.getvalue()
    lines = ["# SEACF task result", "", "| " + " | ".join(columns) + " |", "|---|---|---|---|"]
    lines.extend(
        "| " + " | ".join(str(value) if value is not None else "" for value in row) + " |"
        for row in entries
    )
    return "\n".join(lines) + "\n"


@app.command("export")
def export_result(
    run_id: Annotated[str, typer.Option("--run")],
    format_name: Annotated[
        str, typer.Option("--format", default_factory=lambda: _settings().export_format)
    ],
    workspace: WorkspaceOption,
    output: Annotated[Path | None, typer.Option()] = None,
) -> None:
    """Export a checksum-verified committed result."""
    try:
        if format_name not in {"json", "jsonl", "csv", "markdown", "md"}:
            raise EvaluationError("INPUT_INVALID", "Unknown export format.")
        _, artifact = RunWorkspace(workspace).load(run_id)
        text = _export_text(artifact, format_name)
        if output is None:
            typer.echo(text, nl=False)
        else:
            with output.open("x", encoding="utf-8", newline="") as stream:
                stream.write(text)
            typer.echo(json.dumps({"run_id": run_id, "format": format_name, "exported": True}))
    except OSError:
        raise _eval_error(
            EvaluationError("PERSIST_FAILED", "Cannot create the export file."), run_id
        ) from None
    except EvaluationError as error:
        raise _eval_error(error, run_id) from None


@app.command("delete")
def delete_task(
    task_id: Annotated[str, typer.Option("--task")],
    workspace: WorkspaceOption,
    confirm: Annotated[bool, typer.Option()] = False,
) -> None:
    """Delete a local task, its evaluation artifacts and workspace selections."""
    try:
        if not confirm:
            raise EvaluationError("INPUT_INVALID", "Deleting a task requires --confirm.")
        revisions, runs = RunWorkspace(workspace).delete_task(task_id)
        typer.echo(json.dumps({"task_revisions_deleted": revisions, "runs_deleted": runs}))
    except EvaluationError as error:
        raise _eval_error(error) from None


@app.command("recover")
def recover_run(
    run_id: Annotated[str, typer.Option("--run")],
    workspace: WorkspaceOption,
) -> None:
    """Close an interrupted local run before starting a new evaluation."""
    try:
        manifest = RunWorkspace(workspace).recover(run_id)
        typer.echo(
            json.dumps(
                {
                    "run_id": run_id,
                    "status": manifest.status,
                    "error_code": manifest.error_code,
                }
            )
        )
    except EvaluationError as error:
        raise _eval_error(error, run_id) from None


@app.command("profile")
def profile(
    config_fingerprint: Annotated[str, typer.Option()],
    period: Annotated[str, typer.Option(default_factory=lambda: _settings().profile_period)],
    timezone: Annotated[
        str | None, typer.Option(default_factory=lambda: _settings().profile_timezone)
    ],
    framework_path: FrameworkOption,
    workspace: WorkspaceOption,
) -> None:
    """Aggregate explicit selections from one evaluation configuration."""
    try:
        bundle = load_framework(framework_path)
        store = RunWorkspace(workspace)
        results = []
        for manifest, artifact in store.selected(config_fingerprint):
            record, approval = store.tasks.load_for_evaluation(
                manifest.task_id, artifact.pin.task_revision_id
            )
            context = EvaluationContext(record.snapshot, record.alias_map, bundle, approval)
            evidence = validate_evidence(
                artifact.pin,
                record.snapshot,
                record.alias_map,
                bundle,
                artifact.extraction.evidence,
            )
            results.append(
                validate_result(
                    record.snapshot,
                    record.alias_map,
                    bundle,
                    evidence,
                    applicability=artifact.applicability.decisions,
                    verdicts=artifact.semantic.verdicts,
                    ratings=stamp_ratings(context, artifact.judge),
                    risks=artifact.risk.screens,
                    approval=approval,
                )
            )
        summary = score_profile(
            results,
            bundle,
            ProfileFilter(
                month=None if period == "all-time" else period,
                timezone=timezone,
            ),
        )
        typer.echo(
            json.dumps(
                {
                    "label": summary.label,
                    "task_count": summary.task_count,
                    "month": summary.month,
                    "timezone": summary.timezone,
                    "aggregate_sha256": summary.aggregate_sha256,
                    "selected_runs": summary.selected_runs,
                    "score": score_data(summary.scores),
                    "advanced_candidate": summary.advanced_candidate,
                }
            )
        )
    except TaskError as error:
        raise _task_error(error) from None
    except FrameworkError as error:
        raise _eval_error(EvaluationError("CONFIG_INVALID", str(error))) from None
    except EvaluationError as error:
        raise _eval_error(error) from None


@app.command("prepare")
def prepare(
    workspace: WorkspaceOption,
    input_path: Annotated[Path | None, typer.Option("--input")] = None,
    normalized: Annotated[Path | None, typer.Option()] = None,
    manifest: Annotated[Path | None, typer.Option()] = None,
    task_id: Annotated[str | None, typer.Option("--task")] = None,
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
    workspace: WorkspaceOption,
    approve: Annotated[bool, typer.Option()] = False,
    reject: Annotated[bool, typer.Option()] = False,
    confirm_scope: Annotated[bool, typer.Option()] = False,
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
    path: Annotated[
        Path,
        typer.Option(
            help="Directory containing the framework bundle.",
            default_factory=lambda: _settings().framework_path,
        ),
    ],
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
