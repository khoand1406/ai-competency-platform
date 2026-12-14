import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from platform_core.domain.models.rating import STATUS_CONTRACT, CriterionRating

SCHEMA = Path(__file__).resolve().parents[1] / "contracts" / "v1" / "criterion-rating.schema.json"


@pytest.fixture
def proposed_rating() -> dict[str, Any]:
    return {
        "task_id": "syn-test",
        "criterion_id": "CV03",
        "framework_version": "1.0.1-personal-draft",
        "rubric_version": "1.0.1-personal-draft",
        "applicability": "APPLICABLE",
        "applicability_reason": "Task involves testing.",
        "status": "ASSESSED",
        "rating": 2,
        "matched_anchor": "CV03-L2",
        "evidence_ids": ["ev-001"],
        "counter_evidence_ids": [],
        "rationale": "User described an expected test result.",
        "limitations": "Execution is unobserved.",
        "review_required": False,
    }


def test_frozen_rating_schema_matches_model(proposed_rating: dict[str, Any]) -> None:
    schema = json.loads(SCHEMA.read_bytes())
    Draft202012Validator.check_schema(schema)
    assert Draft202012Validator(schema).is_valid(proposed_rating)
    assert {key: value for key, value in schema.items() if key not in {"$schema", "$id"}} == (
        CriterionRating.model_json_schema()
    )


@pytest.mark.parametrize(("applicability", "status"), STATUS_CONTRACT)
def test_each_status_pair(proposed_rating: dict[str, Any], applicability: str, status: str) -> None:
    proposed_rating.update(applicability=applicability, status=status)
    if status == "ASSESSED":
        proposed_rating.update(rating=0, matched_anchor="CV03-L0")
    else:
        proposed_rating.update(rating=None, matched_anchor=None, evidence_ids=[])
        proposed_rating["review_required"] = status == "NEEDS_REVIEW"
    assert CriterionRating.model_validate(proposed_rating).model_dump() == proposed_rating


@pytest.mark.parametrize(
    "changes",
    [
        {"rating": True},
        {"rating": 2.0},
        {"rating": "2"},
        {"rating": 5},
        {"matched_anchor": "CV04-L2"},
        {"evidence_ids": []},
        {"evidence_ids": [" "]},
        {"rationale": " "},
        {"limitations": " "},
        {"applicability": "UNDETERMINED"},
        {"status": "INSUFFICIENT_EVIDENCE"},
        {"status": "NEEDS_REVIEW", "rating": None, "matched_anchor": None},
        {"extra": "not allowed"},
    ],
)
def test_invalid_rating_is_rejected(
    proposed_rating: dict[str, Any], changes: dict[str, Any]
) -> None:
    with pytest.raises(ValidationError):
        CriterionRating.model_validate(proposed_rating | changes)
