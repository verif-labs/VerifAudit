import json
from pathlib import Path

import pytest

from verifaudit.core import verify_document


@pytest.fixture
def hand():
    return json.loads(Path(__file__).with_name("domino.json").read_text())


def test_legacy_and_versioned(hand):
    report = verify_document(hand)
    assert report["verified"] and report["complete"]
    assert report["domino"]["blocked"]
    assert report["observation_matched"] is None
    observed = {k: report["domino"][k] for k in ("commit", "round")}
    hand["format"] = "domino-audit-v1"
    assert verify_document(hand, observed)["observation_matched"]
    observed["round"] += 1
    assert not verify_document(hand, observed)["verified"]


@pytest.mark.parametrize(
    "change",
    [
        lambda h: h.update(secret="0" * 64),
        lambda h: h.update(proof=None),
        lambda h: h["proof"]["beacon"].update(signature="0" * 96),
        lambda h: h["order"].reverse(),
        lambda h: h["moves"][0].__setitem__(0, True),
        lambda h: h["moves"][0].__setitem__(1, "00"),
        lambda h: next(m for m in h["moves"][1:] if m[1]).__setitem__(slice(1, None), ["", ""]),
        lambda h: h["moves"].pop(),
        lambda h: h["moves"].append([0, "", ""]),
        lambda h: h["result"].update(winners=[]),
        lambda h: h["result"].update(blocked=1),
    ],
)
def test_reject_modified(hand, change):
    change(hand)
    assert not verify_document(hand)["verified"]
