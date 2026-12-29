"""Format dispatch and truthful, step-level verification reports."""

from verifaudit.adapters.domino import FIELDS, DominoAudit
from verifaudit.adapters.parchis import ParchisAudit
from verifaudit.adapters.verifdices import VerifDicesAudit
from verifaudit.document import safe_message

ADAPTERS = {
    DominoAudit.format: DominoAudit,
    ParchisAudit.format: ParchisAudit,
    VerifDicesAudit.format: VerifDicesAudit,
}


def verify_document(data: dict, observed: dict | None = None) -> dict:
    """Verify an untrusted export. A valid prefix is not a completed match."""
    format_id = data.get("format") if isinstance(data, dict) else None
    if isinstance(data, dict) and set(data) == FIELDS:
        format_id = DominoAudit.format
    report = {
        "format": safe_message(format_id[:128]) if isinstance(format_id, str) else None,
        "verified": False,
        "complete": False,
        "room": None,
        "scope": None,
        "roll_count": None,
        "rolls": {},
        "statistics": None,
        "evidence": None,
        "players": [],
        "winner": None,
        "pending": None,
        "observation_matched": None,
        "checks": [],
    }
    try:
        adapter_type = ADAPTERS.get(format_id) if isinstance(format_id, str) else None
        if not adapter_type:
            raise ValueError("Unsupported audit format")
        adapter = adapter_type(data, observed)
        report["scope"] = adapter.scope
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        report["checks"].append({"id": "format", "status": "failed", "error": safe_message(exc)})
        return report

    stages = [
        ("format", adapter.validate_format),
        ("commitments", adapter.verify_commitments),
        ("beacons", adapter.verify_beacons),
        ("deal" if isinstance(adapter, DominoAudit) else "rolls", adapter.verify_rolls),
    ]
    if adapter.scope == "game":
        stages.append(("game", adapter.replay))
    if observed is not None:
        stages.insert(2, ("observation", adapter.verify_observation))

    failed = False
    for name, check in stages:
        item = {"id": name, "status": "not_checked"}
        if not failed:
            try:
                check()
                item["status"] = "passed"
                if name == "observation":
                    report["observation_matched"] = True
            except (
                ValueError,
                KeyError,
                TypeError,
                IndexError,
                AttributeError,
                OverflowError,
            ) as exc:
                item.update(status="failed", error=safe_message(str(exc) or type(exc).__name__))
                failed = True
        report["checks"].append(item)
    if not failed:
        report.update(adapter.summary(), verified=True)
    return report
