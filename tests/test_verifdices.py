"""Generic dice audits use the public protocol only, with genuine VRF proofs."""

import copy

import pytest
from test_verifier import BEACON
from verifcrypto import vrf
from verifcrypto.allocation import Allocation
from verifcrypto.drand import GENESIS_MS, select_beacon
from verifcrypto.session import (
    SessionAnchor,
    SessionDrawRequest,
    SessionReceipt,
    make_session_proof,
    session_commitment,
)

from verifaudit import verify_document
from verifaudit.adapters.verifdices import VerifDicesAudit
from verifaudit.dice import ALGORITHM, Configuration, allocation_group, canonical, configuration_id
from verifaudit.statistics import dice_statistics


def generate_dice_audit(faces, rolls=8):
    config = Configuration(context="test:generic", dice=faces)
    sid = configuration_id(config)
    allocation = Allocation.create(allocation_group(config), select_beacon(GENESIS_MS - 1000))
    dice, keys, anchors = [], [], []
    for pos, _ in enumerate(faces):
        key = (pos + 1).to_bytes(32, "big")
        public_key = vrf.public_key_for(key).hex()
        request = allocation.request(f"verifdices:v2:{sid}:{pos}")
        receipt = SessionReceipt(
            id=session_commitment(request, public_key),
            index=pos + 1,
            request=request,
            public_key=public_key,
            committed_at_ms=GENESIS_MS - 1000,
            scheduled_at_ms=GENESIS_MS,
        )
        anchor = SessionAnchor(receipt=receipt, beacon=BEACON)
        keys.append(key)
        anchors.append(anchor)
        dice.append(
            {
                "position": pos,
                "receipt": receipt.model_dump(),
                "observed_at_ms": GENESIS_MS - 500,
                "anchor": anchor.model_dump(),
            }
        )
    history = []
    for index in range(1, rolls + 1):
        outcomes, proofs = [], []
        for pos, labels in enumerate(faces):
            proof = make_session_proof(
                anchors[pos],
                SessionDrawRequest(index=index, min=0, max=len(labels) - 1),
                keys[pos],
            )
            outcomes.append(labels[proof.result])
            proofs.append({"position": pos, "proof": proof.model_dump()})
        history.append(
            {
                "session_id": sid,
                "roll": index,
                "status": "complete",
                "result": outcomes,
                "proofs": proofs,
            }
        )
    return {
        "format": VerifDicesAudit.format,
        "session": {
            "id": sid,
            "algorithm": ALGORITHM,
            "configuration": config.model_dump(),
            "round": 1,
            "allocation": allocation.model_dump(),
            "status": "ready",
            "dice": dice,
        },
        "rolls": history,
    }


@pytest.fixture(scope="module")
def mixed():
    return generate_dice_audit(
        [
            list(range(1, 7)),
            list(range(1, 21)),
            ["red", "red", "blue", "green"],
            ["A", "B", "C"],
            [2, 2, 8],
            [True, 1, "1", None, {"b": 2, "a": 1}, {"a": 1, "b": 2}, ["x"]],
            ["constant"],
        ]
    )


@pytest.fixture
def document(mixed):
    return copy.deepcopy(mixed)


def assert_failed(data, stage):
    report = verify_document(data)
    assert not report["verified"] and report["statistics"] is None
    assert report["evidence"] is None
    assert next(item for item in report["checks"] if item["id"] == stage)["status"] == "failed"


def test_heterogeneous_dice(document):
    document["statistics"] = {"total": 999}
    report = verify_document(document)
    assert report["verified"] and report["scope"] == "dice"
    assert not report["complete"]
    assert report["roll_count"] == 8
    assert not any(check["id"] == "game" for check in report["checks"])
    stats = report["statistics"]
    assert stats["total"] == 56 and stats["overall"] is None
    dice = stats["dice"]
    assert [die["sides"] for die in dice] == [6, 20, 4, 3, 3, 7, 1]
    assert [len(die["faces"]) for die in dice] == [6, 20, 3, 3, 2, 6, 1]
    assert dice[0]["expected_mean"] == 3.5
    assert dice[1]["expected_mean"] == 10.5
    assert dice[2]["expected_mean"] is None and dice[3]["mean"] is None
    assert dice[4]["expected_mean"] == 4
    assert dice[5]["expected_mean"] is None
    assert dice[6]["faces"][0]["expected_percent"] == 100
    red = dice[2]["faces"][0]
    assert red["face"] == "red" and red["slots"] == 2
    assert red["expected_percent"] == 50 and red["expected_count"] == 4
    weighted = dice[4]["faces"][0]
    assert weighted["expected_percent"] == pytest.approx(200 / 3)
    assert weighted["expected_count"] == pytest.approx(16 / 3)
    assert [canonical(row["face"]) for row in dice[5]["faces"]][:4] == [
        b"true",
        b"1",
        b'"1"',
        b"null",
    ]
    assert dice[5]["faces"][4]["slots"] == 2
    for i, die in enumerate(dice):
        results = [roll["result"][i] for roll in document["rolls"]]
        assert die["total"] == len(results)
        assert sum(die["position_counts"]) == len(results)
        assert sum(row["expected_percent"] for row in die["faces"]) == pytest.approx(100)
        for row in die["faces"]:
            assert row["count"] == sum(
                canonical(value) == canonical(row["face"]) for value in results
            )


def test_pool_only_same_probability_distribution():
    stats = dice_statistics(
        {"a": ["red", "blue"], "b": ["blue", "red", "blue", "red"]},
        {"a": [2, 3], "b": [3, 4, 5, 6]},
    )
    assert stats["overall"]["total"] == 23
    assert [row["count"] for row in stats["overall"]["faces"]] == [12, 11]
    assert all(row["expected_percent"] == 50 for row in stats["overall"]["faces"])
    mixed = dice_statistics({"a": [1, 2], "b": [1, 1, 2]}, {"a": [0, 0], "b": [0, 0, 0]})
    assert mixed["overall"] is None


def test_empty_history(document):
    document["rolls"] = []
    stats = verify_document(document)["statistics"]
    assert stats["total"] == 0
    assert all(die["mean"] is None for die in stats["dice"])
    assert all(row["percent"] is None for die in stats["dice"] for row in die["faces"])


def test_pending_excluded_but_verified(document):
    last = document["rolls"][-1]
    last["status"] = "pending"
    last["result"] = None
    last["proofs"] = last["proofs"][:-1]
    report = verify_document(document)
    assert report["verified"] and report["pending"]
    assert report["statistics"]["total"] == 49
    last["proofs"][0]["proof"]["vrf_proof"] = "00" * 81
    assert_failed(document, "rolls")


def test_pending_must_be_last(document):
    first = document["rolls"][0]
    first.update(status="pending", result=None, proofs=[])
    assert_failed(document, "rolls")


def test_tampered_config(document):
    document["session"]["configuration"]["dice"][1][0] = 100
    assert_failed(document, "commitments")


def test_wrong_bounds(document):
    document["rolls"][0]["proofs"][1]["proof"]["request"]["max"] = 5
    assert_failed(document, "rolls")


def test_wrong_label_preserves_type(document):
    document["rolls"][0]["result"][0] = str(document["rolls"][0]["result"][0])
    assert_failed(document, "rolls")


def test_skipped_roll(document):
    document["rolls"].pop(0)
    assert_failed(document, "rolls")


def test_swapped_proofs(document):
    proofs = document["rolls"][0]["proofs"]
    proofs[0], proofs[1] = proofs[1], proofs[0]
    assert_failed(document, "rolls")


def test_observed_manifest(document):
    initial = copy.deepcopy(document["session"])
    initial["status"] = "committed"
    for die in initial["dice"]:
        die["anchor"] = None
    report = verify_document(document, initial)
    assert report["verified"] and report["observation_matched"]
    initial["dice"][0]["observed_at_ms"] -= 1
    assert not verify_document(document, initial)["verified"]


def test_generic_http(document):
    import json

    from fastapi.testclient import TestClient

    from verifaudit.server import app

    with TestClient(app) as client:
        response = client.post("/api/v1/verify", json={"audit": json.dumps(document)})
    assert response.status_code == 200 and response.json() == verify_document(document)


def test_evidence_for_arbitrary_dice(document):
    report = verify_document(document)
    evidence = report["evidence"]
    assert len(evidence["beacons"]) == 1
    assert evidence["beacons"][0]["verified_outcomes"] == 56
    assert len(evidence["dice"]) == 7
    for pos, die in enumerate(evidence["dice"]):
        proof = document["rolls"][0]["proofs"][pos]["proof"]
        example = die["example"]
        assert die["verified_outcomes"] == 8
        assert die["face_positions"] == len(document["session"]["configuration"]["dice"][pos])
        assert die["receipt_id"] == proof["anchor"]["receipt"]["id"]
        assert example["index"] == 1
        assert canonical(example["face"]) == canonical(document["rolls"][0]["result"][pos])
        assert example["vrf_output"] == proof["vrf_output"]
        assert example["proof_path"] == f"/rolls/0/proofs/{pos}/proof"


def test_evidence_without_completed_outcomes(document):
    document["rolls"] = document["rolls"][:1]
    pending = document["rolls"][0]
    pending.update(status="pending", result=None, proofs=pending["proofs"][:-1])
    report = verify_document(document)
    assert report["verified"] and report["pending"]
    assert report["evidence"]["beacons"][0]["verified_outcomes"] == 0
    assert all(
        die["verified_outcomes"] == 0 and die["example"] is None
        for die in report["evidence"]["dice"]
    )
