"""Bounded parsing for untrusted JSON files and payloads."""

import json
from collections.abc import Collection
from math import isfinite
from typing import Any, Never


class StrictJsonError(ValueError):
    """JSON failed a syntax, encoding, or resource-limit check."""


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise StrictJsonError("Duplicate object key.")
        result[key] = value
    return result


def _reject_constant(_: str) -> Never:
    raise StrictJsonError("Non-finite JSON number.")


def parse_json(
    data: bytes,
    *,
    max_bytes: int = 5 * 1024 * 1024,
    max_depth: int = 64,
    max_nodes: int = 100_000,
) -> Any:
    """Decode one UTF-8 JSON value and enforce structural limits."""
    if len(data) > max_bytes:
        raise StrictJsonError("JSON byte limit exceeded.")
    try:
        decoded = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except StrictJsonError:
        raise
    except (ValueError, RecursionError):
        raise StrictJsonError("Invalid UTF-8 JSON.") from None

    pending = [(decoded, 1)]
    visited = 0
    while pending:
        value, depth = pending.pop()
        children: Collection[Any]
        visited += 1
        if depth > max_depth or visited > max_nodes:
            raise StrictJsonError("JSON structure limit exceeded.")
        if isinstance(value, dict):
            children = value.values()
            if any(any(0xD800 <= ord(char) <= 0xDFFF for char in key) for key in value):
                raise StrictJsonError("Invalid Unicode in JSON object key.")
        elif isinstance(value, list):
            children = value
        else:
            if isinstance(value, float) and not isfinite(value):
                raise StrictJsonError("Non-finite JSON number.")
            if isinstance(value, str) and any(0xD800 <= ord(char) <= 0xDFFF for char in value):
                raise StrictJsonError("Invalid Unicode in JSON string.")
            continue
        if visited + len(pending) + len(children) > max_nodes:
            raise StrictJsonError("JSON node limit exceeded.")
        pending.extend((child, depth + 1) for child in children)
    return decoded
