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


def test_explorer_replays_the_verified_deal_and_all_passes(hand):
    evidence = verify_document(hand)["evidence"]
    order = evidence["canonical"].copy()
    for step in evidence["swaps"]:
        i, j = step["i"], step["j"]
        assert step["before"] == [order[i], order[j]]
        order[i], order[j] = order[j], order[i]
    assert order == hand["order"]
    hands = [order[i::4] for i in range(4)]
    for turn in evidence["turns"]:
        seat = turn["seat"]
        assert turn["before"] == hands[seat]
        if turn["tile"]:
            assert turn["tile"] in turn["options"][turn["side"]]
            hands[seat].remove(turn["tile"])
        else:
            assert not any(turn["options"].values())
        assert turn["after"] == hands[seat]
    assert hands == evidence["remaining"]
    hand["result"]["scores"] = []
    assert verify_document(hand)["evidence"] is None
