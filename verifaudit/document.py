"""Bounded, strict JSON loading for untrusted audit exports."""

import json
import math
from pathlib import Path

MAX_DOCUMENT_BYTES = 16 * 1024 * 1024
MAX_EVENTS = 20000


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f"Non-JSON numeric constant: {value}")


def safe_message(value) -> str:
    """Bound diagnostic output and escape invalid Unicode from untrusted input."""
    return str(value)[:1000].encode("utf-8", errors="backslashreplace").decode("utf-8")


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON number")
    return number


def parse_document(raw: str | bytes, limit: int = MAX_DOCUMENT_BYTES) -> dict:
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    if len(raw) > limit:
        raise ValueError("JSON file exceeds the size limit")
    try:
        data = json.loads(
            raw,
            object_pairs_hook=_unique_pairs,
            parse_constant=_reject_constant,
            parse_float=_finite_float,
        )
    except RecursionError as exc:
        raise ValueError("JSON nesting is too deep") from exc
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


def load_document(path: Path) -> dict:
    with path.open("rb") as stream:
        return parse_document(stream.read(MAX_DOCUMENT_BYTES + 1))
