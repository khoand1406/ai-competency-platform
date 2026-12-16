import json
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from typing import Any

import pytest
from typer.testing import CliRunner

from platform_core.cli import app
from platform_core.modules.framework.registry import FrameworkError, load_framework

BUNDLE = Path(__file__).resolve().parents[1] / "docs" / "description" / "v1"


@pytest.fixture
def local_bundle(tmp_path: Path) -> Path:
    for filename in ("manifest.json", "framework.json", "framework.schema.json", "rubrics.json"):
        copyfile(BUNDLE / filename, tmp_path / filename)
    return tmp_path


def _replace_json(path: Path, filename: str, data: dict[str, Any]) -> None:
    payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
    (path / filename).write_bytes(payload)
    manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"][filename] = {"sha256": sha256(payload).hexdigest(), "bytes": len(payload)}
    (path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_registry_indexes_the_shipped_bundle(local_bundle: Path) -> None:
    snapshot = load_framework(local_bundle)
    assert snapshot.framework_version == "1.0.1-personal-draft"
    assert snapshot.config_sha256 == sha256((BUNDLE / "framework.json").read_bytes()).hexdigest()
    assert len(snapshot.criteria_by_id) == 16
    assert len(snapshot.anchors_by_id) == 80
    assert snapshot.dimension_by_criterion["PU01"] == "D1"
    assert set(snapshot.detectors) == {"AP01", "AP02", "AP03", "AP05", "AP06", "AP09"}
    with pytest.raises(TypeError):
        snapshot.config["scoring"]["display_rounding"]["mode"] = "HALF_EVEN"


@pytest.mark.parametrize("filename", ["framework.json", "framework.schema.json", "rubrics.json"])
def test_checksum_is_verified_before_use(local_bundle: Path, filename: str) -> None:
    target = local_bundle / filename
    payload = target.read_bytes()
    target.write_bytes(b" " + payload[1:])
    with pytest.raises(FrameworkError, match="SHA-256 mismatch"):
        load_framework(local_bundle)


@pytest.mark.parametrize(
    ("case", "error"),
    [
        ("schema", "does not match its JSON Schema"),
        ("weights", "weights must"),
        ("missing_anchor", "does not match its JSON Schema"),
        ("anchor_id", "Anchor ID or rating"),
        ("matrix", "does not match its JSON Schema"),
        ("status", "Invalid rating status contract"),
        ("scoring", "Invalid scoring contract"),
    ],
)
def test_rehashed_config_still_needs_validation(local_bundle: Path, case: str, error: str) -> None:
    config = json.loads((local_bundle / "framework.json").read_bytes())
    if case == "schema":
        config["private_payload"] = "SYNTHETIC_PII"
    elif case == "weights":
        config["dimensions"][0]["weight"] += 1
    elif case == "missing_anchor":
        config["criteria"][0]["anchors"].pop()
    elif case == "anchor_id":
        config["criteria"][0]["anchors"][0]["id"] = "PU05-L0"
    elif case == "matrix":
        del config["applicability_matrix"]["PU01"]["REQ"]
    elif case == "status":
        config["global_rules"]["status_contract"][0]["rating"] = None
    elif case == "scoring":
        config["scoring"]["risk_penalty"] = True
    _replace_json(local_bundle, "framework.json", config)
    projection = json.loads((local_bundle / "rubrics.json").read_bytes())
    _replace_json(local_bundle, "rubrics.json", {key: config[key] for key in projection})
    with pytest.raises(FrameworkError, match=error):
        load_framework(local_bundle)


def test_projection_must_match_even_with_valid_checksum(local_bundle: Path) -> None:
    projection = json.loads((local_bundle / "rubrics.json").read_bytes())
    projection["criteria"][0]["definition"] = "Changed."
    _replace_json(local_bundle, "rubrics.json", projection)
    with pytest.raises(FrameworkError, match="Rubric projection disagrees"):
        load_framework(local_bundle)


def test_schema_cannot_resolve_a_remote_reference(local_bundle: Path) -> None:
    schema = json.loads((local_bundle / "framework.schema.json").read_bytes())
    schema["$ref"] = "https://example.invalid/external-schema.json"
    _replace_json(local_bundle, "framework.schema.json", schema)
    with pytest.raises(FrameworkError, match="cannot be resolved locally"):
        load_framework(local_bundle)


def test_cli_reports_config_result_independently_of_behavioral_validation(
    local_bundle: Path,
) -> None:
    result = CliRunner().invoke(app, ["framework", "validate", "--path", str(local_bundle)])
    assert result.exit_code == 0
    body = json.loads(result.stdout)
    assert body["config_validation"] == "PASS"
    assert body["behavioral_validation"] == "NOT_RUN"
    assert body["counts"]["active_criteria"] == 16


def test_cli_uses_safe_stderr_and_exit_code_two(local_bundle: Path) -> None:
    config = json.loads((local_bundle / "framework.json").read_bytes())
    config["private_payload"] = "SYNTHETIC_PII"
    _replace_json(local_bundle, "framework.json", config)
    result = CliRunner().invoke(app, ["framework", "validate", "--path", str(local_bundle)])
    assert result.exit_code == 2
    assert result.stdout == ""
    assert json.loads(result.stderr)["code"] == "CONFIG_INVALID"
    assert "SYNTHETIC_PII" not in result.stderr
