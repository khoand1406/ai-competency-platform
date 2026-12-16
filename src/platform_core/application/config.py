"""Operator defaults for the offline CLI and evaluator."""

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from platform_core.modules.benchmark.models import DEFAULT_MAX_EXPERIMENT_TOKENS
from platform_core.modules.evaluation.evaluation_config import EvaluationConfig


class CliSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SEACF_",
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    framework_path: Path = Path("docs/description/v1")
    workspace: Path = Path(".seacf")
    dataset_id: str = "seacf-regression"
    dataset_version: str = "1.0.0"
    benchmark_repeats: int = Field(default=3, ge=1, le=50)
    benchmark_max_experiment_tokens: int = Field(default=DEFAULT_MAX_EXPERIMENT_TOKENS, ge=1)
    benchmark_format: Literal["json", "csv", "markdown", "md"] = "json"
    benchmark_scripts: Path | None = None
    export_format: Literal["json", "jsonl", "csv", "markdown", "md"] = "json"
    profile_period: str = "all-time"
    profile_timezone: str | None = None
    evaluation_config: Path | None = None


class EvaluationSettings(EvaluationConfig, BaseSettings):
    # Allow environment strings to parse as typed settings. The persisted
    # EvaluationConfig and explicitly supplied JSON still use strict validation.
    model_config = SettingsConfigDict(
        env_prefix="SEACF_EVALUATION_",
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        strict=False,
    )
