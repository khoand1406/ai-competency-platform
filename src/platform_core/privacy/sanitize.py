"""Local, conservative redaction for imported task text."""

import re
from typing import Literal

type Category = Literal["CREDENTIAL", "PERSONAL"]

_RULES: tuple[tuple[Category, re.Pattern[str]], ...] = (
    (
        "CREDENTIAL",
        re.compile(
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?"
            r"(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
        ),
    ),
    ("CREDENTIAL", re.compile(r"(?i)\bBearer[ \t]+[A-Za-z0-9._~+/=-]+")),
    (
        "CREDENTIAL",
        re.compile(
            r"""(?ix)\b(?:[a-z0-9_-]*[_-])?"""
            r"""(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|"""
            r"""secret|token|pass(?:word|wd))\b['"]?\s*[:=]\s*"""
            r"""(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s&;,<>{}\[\]"']+)"""
        ),
    ),
    (
        "CREDENTIAL",
        re.compile(
            r"\b(?:sk-(?:proj-)?[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9]{12,}|AKIA[A-Z0-9]{16})\b"
        ),
    ),
    ("CREDENTIAL", re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")),
    (
        "CREDENTIAL",
        re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@"),
    ),
    ("PERSONAL", re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b")),
)


def sanitize_text(text: str) -> tuple[str, tuple[Category, ...]]:
    """Replace local matches and return only categories, never original values."""
    categories: dict[Category, None] = {}
    for category, pattern in _RULES:
        text, count = pattern.subn(f"[REDACTED:{category}]", text)
        if count:
            categories[category] = None
    return text, tuple(categories)
