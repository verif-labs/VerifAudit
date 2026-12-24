"""Descriptive D6 statistics calculated from verified face counts."""

FACES = range(1, 7)
EXPECTED_PERCENT = 100 / 6
EXPECTED_MEAN = 3.5


def _distribution(counts: list[int]) -> dict:
    total = sum(counts)
    return {
        "total": total,
        "mean": (
            sum(face * count for face, count in zip(FACES, counts, strict=True)) / total
            if total
            else None
        ),
        "expected_count": total / 6,
        "faces": [
            {
                "face": face,
                "count": count,
                "percent": 100 * count / total if total else None,
            }
            for face, count in zip(FACES, counts, strict=True)
        ],
    }


def dice_statistics(counts: dict[str, list[int]]) -> dict:
    """Summarize each D6 and the pooled history, including unseen faces."""
    combined = [sum(faces[index] for faces in counts.values()) for index in range(6)]
    overall = _distribution(combined)
    return {
        "total": overall["total"],
        "expected_percent": EXPECTED_PERCENT,
        "expected_mean": EXPECTED_MEAN,
        "dice": [{"color": color, **_distribution(faces)} for color, faces in counts.items()],
        "overall": overall,
    }
