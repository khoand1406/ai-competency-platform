"""Render metadata-only benchmark reports for machines and reviewers."""

import csv
import io
import json
from pathlib import Path
from typing import Any

from platform_core.modules.evaluation.errors import EvaluationError


def render_report(report: dict[str, Any], format_name: str) -> str:
    if format_name == "json":
        return json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if format_name == "csv":
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        protocol_hash = report["protocol_hash"]
        writer.writerow(
            (
                "task_id",
                "replicate",
                "run_id",
                "run_status",
                "error_code",
                "check_kind",
                "check_id",
                "check_status",
                "mismatches",
                "protocol_hash",
            )
        )
        for run in report["runs"]:
            prefix = (
                run["task_id"],
                run["replicate"],
                run["run_id"],
                run["status"],
                run["error_code"],
            )
            checks = [
                (kind, item["id"], item["status"], ";".join(item.get("mismatches", [])))
                for kind, key in (("criterion", "criterion_checks"), ("risk", "risk_checks"))
                for item in run[key]
            ]
            writer.writerows(
                (*prefix, *check, protocol_hash) for check in checks or [("", "", "", "")]
            )
        return stream.getvalue()
    if format_name not in {"markdown", "md"}:
        raise EvaluationError("INPUT_INVALID", "Unknown benchmark report format.")
    execution = report["execution"]
    criterion = report["criterion_assertions"]
    risk = report["risk_assertions"]
    ordinal = report["pooled_descriptive"]["ordinal"]
    lines = [
        "# SEACF synthetic benchmark",
        "",
        f"Experiment {report['experiment_id']}",
        "",
        f"- Protocol: {report['protocol_hash'] or 'unlocked'}",
        f"- Metrics version: {report['metrics_version']}",
        *(
            [f"- Expected model revision: {report['expected_model_revision']}"]
            if report["expected_model_revision"]
            else []
        ),
        *(
            [f"- Accounted tokens: {report['accounted_tokens']}/{report['max_experiment_tokens']}"]
            if report["accounted_tokens"] is not None
            else []
        ),
        *([f"- Stop reason: {report['stop_reason']}"] if report["stop_reason"] else []),
        f"- Completed runs: {execution['completed']}/{execution['planned']}",
        f"- Failed / incomplete / invalid / missing / cancelled: "
        f"{execution['failed']} / {execution['incomplete']} / {execution['invalid']} / "
        f"{execution['missing']} / {execution['cancelled']}",
        f"- Criterion assertions pass / fail / missing: "
        f"{criterion['pass']} / {criterion['fail']} / {criterion['missing']}",
        f"- Risk assertions pass / fail / missing / unmeasured: "
        f"{risk['pass']} / {risk['fail']} / {risk['missing']} / {risk['unmeasured']}",
        f"- Paired ordinal ratings: {ordinal['n']}",
        "",
        *report["notes"],
        "",
        "| Task | Replicate | Status | Error |",
        "|---|---:|---|---|",
        *(
            f"| {row['task_id']} | {row['replicate']} | {row['status']} | "
            f"{row['error_code'] or ''} |"
            for row in report["runs"]
        ),
    ]
    return "\n".join(lines) + "\n"


def write_report(path: Path, text: str) -> None:
    try:
        with path.open("x", encoding="utf-8", newline="") as stream:
            stream.write(text)
    except OSError:
        raise EvaluationError("PERSIST_FAILED", "Cannot create benchmark report file.") from None
