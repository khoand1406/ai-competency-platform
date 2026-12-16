"""Validate and pin one local SEACF framework bundle."""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any, Literal

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from jsonschema.exceptions import ValidationError as SchemaValidationError
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from referencing import Registry
from referencing.exceptions import Unresolvable

from platform_core.domain.models.rating import STATUS_CONTRACT
from platform_core.strict_json import StrictJsonError, parse_json

SCHEMA_FILE = "framework.schema.json"
DIALECT = "https://json-schema.org/draft/2020-12/schema"
MAX_BUNDLE_FILE_BYTES = 1024 * 1024
PROJECTION_FIELDS = frozenset(
    {
        "schema_version",
        "framework_id",
        "framework_version",
        "rubric_version",
        "validation_status",
        "rating_scale",
        "global_rules",
        "interaction_modes",
        "criteria",
        "applicability_matrix",
        "evidence_policy",
    }
)


class FrameworkError(ValueError):
    """Invalid framework bundle with a safe, displayable message."""


class _FileDigest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    sha256: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    bytes: Annotated[int, Field(ge=1, le=MAX_BUNDLE_FILE_BYTES)]


class _Manifest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    framework_id: Literal["SEACF"]
    framework_version: str
    status: Literal["DRAFT"]
    behavioral_validation: Literal["NOT_RUN"]
    config_validation: Literal["PASS"]
    canonical_config: Literal["framework.json"]
    rubric_projection: Literal["rubrics.json"]
    files: dict[str, _FileDigest]


@dataclass(frozen=True, slots=True)
class FrameworkSnapshot:
    """Validated config and indexes with immutable nested values."""

    framework_version: str
    rubric_version: str
    behavioral_validation: str
    config_sha256: str
    schema_sha256: str
    config: Mapping[str, Any]
    criteria_by_id: Mapping[str, Mapping[str, Any]]
    anchors_by_id: Mapping[str, Mapping[str, Any]]
    dimension_by_criterion: Mapping[str, str]
    detectors: Mapping[str, Mapping[str, Any]]


def _freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(child) for key, child in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(child) for child in value)
    return value


def _require(valid: bool, message: str) -> None:
    if not valid:
        raise FrameworkError(message)


def _read_local(root: Path, filename: str) -> bytes:
    try:
        path = (root / filename).resolve(strict=True)
    except (OSError, ValueError):
        raise FrameworkError(f"Cannot resolve bundle file: {filename}.") from None
    _require(path.parent == root and path.is_file(), f"Invalid bundle file location: {filename}.")
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_BUNDLE_FILE_BYTES + 1)
    except OSError:
        raise FrameworkError(f"Cannot read bundle file: {filename}.") from None
    _require(len(raw) <= MAX_BUNDLE_FILE_BYTES, f"Bundle file too large: {filename}.")
    return raw


def _parse_object(raw: bytes, filename: str) -> dict[str, Any]:
    try:
        value = parse_json(raw, max_bytes=MAX_BUNDLE_FILE_BYTES)
    except StrictJsonError as error:
        raise FrameworkError(f"{filename}: {error}") from None
    if not isinstance(value, dict):
        raise FrameworkError(f"Expected a JSON object in {filename}.")
    return value


def _checked_object(root: Path, manifest: _Manifest, filename: str) -> tuple[dict[str, Any], str]:
    spec = manifest.files.get(filename)
    if spec is None:
        raise FrameworkError(f"Missing manifest entry for {filename}.")
    raw = _read_local(root, filename)
    digest = sha256(raw).hexdigest()
    _require(len(raw) == spec.bytes, f"Byte count mismatch for {filename}.")
    _require(digest == spec.sha256, f"SHA-256 mismatch for {filename}.")
    return _parse_object(raw, filename), digest


def _index(rows: list[dict[str, Any]], count: int, label: str) -> dict[str, dict[str, Any]]:
    index = {item["id"]: item for item in rows}
    _require(len(rows) == len(index) == count, f"Invalid count or duplicate ID: {label}.")
    return index


def _check_dimensions(
    dimensions: dict[str, dict[str, Any]],
    catalog: dict[str, dict[str, Any]],
    criteria: dict[str, dict[str, Any]],
) -> None:
    weights = [item["weight"] for item in dimensions.values()]
    _require(
        all(type(weight) is int for weight in weights) and sum(weights) == 100,
        "Dimension weights must be integers summing to 100.",
    )
    counts = Counter(item["dimension_id"] for item in catalog.values())
    _require(counts.keys() <= dimensions.keys(), "Unknown catalog dimension.")
    for dim_id, dimension in dimensions.items():
        members = dimension["active_criteria"]
        expected = {cid for cid, item in criteria.items() if item["dimension_id"] == dim_id}
        _require(
            counts[dim_id] == dimension["catalog_count"]
            and len(members) == len(expected)
            and set(members) == expected,
            "Dimension membership disagrees with the criterion catalog.",
        )


def _check_rating_and_score(config: dict[str, Any]) -> None:
    statuses = config["global_rules"]["status_contract"]
    actual = {(row["applicability"], row["status"], row["rating"]) for row in statuses}
    expected = {
        (applicability, status, "INTEGER_0_4" if status == "ASSESSED" else None)
        for applicability, status in STATUS_CONTRACT
    }
    scale = [row["rating"] for row in config["rating_scale"]]
    _require(
        len(statuses) == len(expected)
        and actual == expected
        and all(type(rating) is int for rating in scale)
        and sorted(scale) == list(range(5)),
        "Invalid rating status contract or scale.",
    )
    score = config["scoring"]
    _require(
        score["accepted_status"] == "ASSESSED"
        and score["rating_range"] == [0, 4]
        and score["dimension_multiplier"] == 25
        and score["null_excluded"] is True
        and score["empty_score"] is None
        and score["display_rounding"] == {"mode": "HALF_UP", "decimals": 1}
        and score["risk_penalty"] is False,
        "Invalid scoring contract.",
    )


def _build_snapshot(config: dict[str, Any], config_sha: str, schema_sha: str) -> FrameworkSnapshot:
    dimensions = _index(config["dimensions"], 8, "dimensions")
    catalog = _index(config["criterion_catalog"], 43, "catalog criteria")
    criteria = _index(config["criteria"], 16, "active criteria")
    task_types = _index(config["task_taxonomy"], 9, "task types")
    anti_patterns = _index(config["anti_patterns"], 12, "anti-patterns")
    _require(
        criteria.keys() == {cid for cid, item in catalog.items() if item["active"]},
        "Active criteria disagree with the criterion catalog.",
    )
    _check_dimensions(dimensions, catalog, criteria)
    anchors: dict[str, Mapping[str, Any]] = {}
    for cid, criterion in criteria.items():
        _require(
            criterion["active"] and criterion["dimension_id"] == catalog[cid]["dimension_id"],
            "Criterion activation or dimension disagrees with the catalog.",
        )
        _require(set(criterion["risk_refs"]) <= anti_patterns.keys(), "Unknown anti-pattern ID.")
        for anchor_id, anchor in _index(criterion["anchors"], 5, "criterion anchors").items():
            rating = anchor["rating"]
            _require(
                type(rating) is int and 0 <= rating <= 4 and anchor_id == f"{cid}-L{rating}",
                "Anchor ID or rating is inconsistent.",
            )
            anchors[anchor_id] = anchor

    matrix = config["applicability_matrix"]
    _require(
        matrix.keys() == criteria.keys()
        and all(
            row.keys() == task_types.keys() and set(row.values()) <= {"R", "C", "—"}
            for row in matrix.values()
        ),
        "Applicability matrix must cover each active criterion and task type.",
    )
    for pattern in anti_patterns.values():
        _require(set(pattern["affected_criteria"]) <= criteria.keys(), "Unknown risk criterion ID.")
    detectors = {pid: item for pid, item in anti_patterns.items() if item["detector_mvp"]}
    _require(
        detectors.keys() == {"AP01", "AP02", "AP03", "AP05", "AP06", "AP09"},
        "Invalid MVP detector set.",
    )
    _check_rating_and_score(config)

    frozen_config = _freeze(config)
    return FrameworkSnapshot(
        framework_version=config["framework_version"],
        rubric_version=config["rubric_version"],
        behavioral_validation=config["validation_status"],
        config_sha256=config_sha,
        schema_sha256=schema_sha,
        config=frozen_config,
        criteria_by_id=MappingProxyType({item["id"]: item for item in frozen_config["criteria"]}),
        anchors_by_id=_freeze(anchors),
        dimension_by_criterion=MappingProxyType(
            {cid: item["dimension_id"] for cid, item in criteria.items()}
        ),
        detectors=_freeze(detectors),
    )


def load_framework(path: Path) -> FrameworkSnapshot:
    """Load only the fixed runtime JSON files from the selected local directory."""
    try:
        root = path.resolve(strict=True)
    except (OSError, ValueError):
        raise FrameworkError("Cannot resolve framework directory.") from None
    _require(root.is_dir(), "Framework path must be a directory.")
    raw_manifest = _parse_object(_read_local(root, "manifest.json"), "manifest.json")
    try:
        manifest = _Manifest.model_validate(raw_manifest)
    except ValidationError:
        raise FrameworkError("Invalid framework manifest.") from None

    config, config_sha = _checked_object(root, manifest, manifest.canonical_config)
    schema, schema_sha = _checked_object(root, manifest, SCHEMA_FILE)
    projection, _ = _checked_object(root, manifest, manifest.rubric_projection)

    _require(schema.get("$schema") == DIALECT, "Unsupported framework schema dialect.")
    try:
        Draft202012Validator.check_schema(schema)
        Draft202012Validator(schema, registry=Registry()).validate(config)
    except SchemaError:
        raise FrameworkError("Invalid framework JSON Schema.") from None
    except (Unresolvable, RecursionError):
        raise FrameworkError("Framework schema reference cannot be resolved locally.") from None
    except SchemaValidationError:
        raise FrameworkError("Framework document does not match its JSON Schema.") from None

    try:
        _require(
            config["framework_id"] == manifest.framework_id
            and config["framework_version"] == manifest.framework_version
            and config["validation_status"] == manifest.behavioral_validation,
            "Framework manifest metadata does not match the canonical config.",
        )
        _require(
            projection.keys() == PROJECTION_FIELDS
            and all(value == config[key] for key, value in projection.items()),
            "Rubric projection disagrees with the canonical config.",
        )
        return _build_snapshot(config, config_sha, schema_sha)
    except (AttributeError, KeyError, TypeError):
        raise FrameworkError("Malformed framework configuration.") from None
