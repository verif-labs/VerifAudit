"""Offline verifier command line."""

import argparse
import json
from pathlib import Path

from verifaudit.core import verify_document
from verifaudit.document import load_document, safe_message


def main():
    parser = argparse.ArgumentParser(description="Independently verify a VerifLabs audit")
    parser.add_argument("audit", type=Path)
    parser.add_argument(
        "--observed", type=Path, help="independently saved initial commitment export"
    )
    parser.add_argument(
        "--require-complete", action="store_true", help="reject valid incomplete histories"
    )
    args = parser.parse_args()
    try:
        audit = load_document(args.audit)
        observed = load_document(args.observed) if args.observed else None
        report = verify_document(audit, observed)
    except (ValueError, OSError, UnicodeError) as exc:
        report = {
            "verified": False,
            "complete": False,
            "checks": [{"id": "input", "status": "failed", "error": safe_message(exc)}],
        }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["verified"] and (report["complete"] or not args.require_complete) else 1


if __name__ == "__main__":
    raise SystemExit(main())
