"""Descriptive statistics over verified indices of any configured dice."""

from collections import defaultdict
from fractions import Fraction

from verifaudit.dice import canonical


def _distribution(rows: list[dict]) -> dict:
    sides = sum(row["slots"] for row in rows)
    total = sum(row["count"] for row in rows)
    numeric = all(type(row["face"]) is int for row in rows)
    uniform = len({row["slots"] for row in rows}) == 1
    expected_mean = sum(row["face"] * row["slots"] for row in rows) / sides if numeric else None
    mean = sum(row["face"] * row["count"] for row in rows) / total if numeric and total else None
    return {
        "sides": sides,
        "total": total,
        "mean": mean,
        "expected_mean": expected_mean,
        "expected_percent": 100 / len(rows) if uniform else None,
        "expected_count": total / len(rows) if uniform else None,
        "faces": [
            {
                **row,
                "percent": 100 * row["count"] / total if total else None,
                "expected_percent": 100 * row["slots"] / sides,
                "expected_count": total * row["slots"] / sides,
            }
            for row in rows
        ],
    }


def _rows(faces, counts):
    labels = {}
    for value, count in zip(faces, counts, strict=True):
        # Canonical JSON distinguishes true, 1, "1" and structured values and
        # treats object keys in different orders as the same label.
        key = canonical(value)
        row = labels.setdefault(key, {"face": value, "slots": 0, "count": 0})
        row["slots"] += 1
        row["count"] += count
    return list(labels.values())


def _signature(rows, sides):
    # Compare probability distributions, including equivalent distributions on
    # differently ordered or differently sized dice (e.g. [A,B] vs [A,A,B,B]).
    return {canonical(row["face"]): Fraction(row["slots"], sides) for row in rows}


def dice_statistics(configurations: dict[str, list], counts: dict[str, list[int]]) -> dict:
    """Summarize each die, and pool only dice with the same label distribution.

    Counts are indexed by the exact committed face positions, not by labels.
    Repeated labels are grouped with their combined slot probability.
    """
    dice = []
    for identifier, faces in configurations.items():
        rows = _rows(faces, counts[identifier])
        dice.append(
            {
                "id": identifier,
                **_distribution(rows),
                "position_counts": counts[identifier].copy(),
            }
        )
    overall = None
    signatures = [_signature(die["faces"], die["sides"]) for die in dice]
    homogeneous = bool(dice) and all(sig == signatures[0] for sig in signatures)
    if homogeneous:
        pooled = defaultdict(int)
        for die in dice:
            for row in die["faces"]:
                pooled[canonical(row["face"])] += row["count"]
        # The first die's slots express the common theoretical distribution.
        rows = [
            {"face": row["face"], "slots": row["slots"], "count": pooled[canonical(row["face"])]}
            for row in dice[0]["faces"]
        ]
        if len(dice) > 1:
            overall = _distribution(rows)
    reference = dice[0] if homogeneous else {}
    return {
        "total": sum(die["total"] for die in dice),
        "expected_percent": reference.get("expected_percent"),
        "expected_mean": reference.get("expected_mean"),
        "dice": dice,
        "overall": overall,
    }
