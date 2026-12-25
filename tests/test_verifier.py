import copy
import json

import pytest
from verifcrypto import vrf
from verifcrypto.drand import CHAIN_HASH, GENESIS_MS, Beacon, round_time_ms
from verifcrypto.session import (
    SessionAnchor,
    SessionDrawRequest,
    SessionReceipt,
    SessionRequest,
    make_session_proof,
    session_commitment,
)

from verifaudit import verify_document
from verifaudit.adapters import parchis_rules as rules
from verifaudit.adapters.parchis import ALGORITHM, ParchisAudit, configuration, session_id
from verifaudit.cli import main
from verifaudit.document import parse_document

# Public historical Quicknet round one. The scalar keys below are synthetic
# fixture-only values, never real player keys or credentials.
BEACON = Beacon(
    round=1,
    randomness="1466a6cd24e327188770752f6134001c64d6efcc590ccc26b721611ad96f165a",
    signature=(
        "b55e7cb2d5c613ee0b2e28d6750aabbb78c39dcc96bd9d38c2c2e12198df95571"
        "de8e8e402a0cc48871c7089a2b3af4b"
    ),
)
ROOM = "a" * 32


def generate_audit(max_rolls=12, colors=None, bots=(), beacons=None):
    colors = colors or ["yellow", "red"]
    commitments, sessions, keys, anchors = {}, {}, {}, {}
    for i, color in enumerate(colors, start=1):
        key = i.to_bytes(32, "big")
        public_key = vrf.public_key_for(key).hex()
        config = configuration(ROOM, color)
        sid = session_id(config)
        beacon = beacons[color] if beacons else BEACON
        scheduled = round_time_ms(beacon.round)
        request = SessionRequest(context=f"verifdices:v1:{sid}:0", round=beacon.round)
        receipt = SessionReceipt(
            id=session_commitment(request, public_key),
            index=i,
            request=request,
            public_key=public_key,
            committed_at_ms=scheduled - 1000,
            scheduled_at_ms=scheduled,
        )
        anchor = SessionAnchor(receipt=receipt, beacon=beacon)
        keys[color] = key
        anchors[color] = anchor
        commitments[color] = {
            "id": sid,
            "algorithm": ALGORITHM,
            "configuration": config,
            "round": beacon.round,
            "status": "committed",
            "dice": [
                {
                    "position": 0,
                    "receipt": receipt.model_dump(),
                    "anchor": None,
                    "observed_at_ms": scheduled - 500,
                }
            ],
        }
        sessions[color] = copy.deepcopy(commitments[color])
        sessions[color]["status"] = "ready"
        sessions[color]["dice"][0]["anchor"] = anchor.model_dump()

    game = rules.new_game(colors)
    counters = dict.fromkeys(colors, 0)
    events = []
    while game["phase"] != "finished" and sum(counters.values()) < max_rolls:
        color = game["turn"]
        if game["phase"] in ("opening", "roll"):
            purpose = game["phase"]
            counters[color] += 1
            index = counters[color]
            proof = make_session_proof(
                anchors[color], SessionDrawRequest(index=index, min=0, max=5), keys[color]
            )
            face = proof.result + 1
            rules.apply_roll(game, face)
            events.append(
                {
                    "type": "roll",
                    "color": color,
                    "index": index,
                    "value": face,
                    "purpose": purpose,
                    "proof": {
                        "session_id": sessions[color]["id"],
                        "roll": index,
                        "status": "complete",
                        "result": [face],
                        "proofs": [{"position": 0, "proof": proof.model_dump()}],
                    },
                    "notes": game["notes"],
                }
            )
        # Resolve all forced movements exactly like the server. For genuine
        # choices, use a deterministic fixture policy (not a cryptographic draw).
        while game["phase"] == "move":
            color = game["turn"]
            bot = color in bots
            forced = rules.forced_piece(game)
            piece = (
                rules.bot_piece(game)
                if bot
                else forced
                if forced is not None
                else max(rules.legal_moves(game), key=lambda m: m["to"])["piece"]
            )
            rules.apply_move(game, piece)
            events.append(
                {
                    "type": "move",
                    "color": color,
                    "piece": piece,
                    "automatic": not bot and forced is not None,
                    **({"bot": True} if bot else {}),
                    "notes": game["notes"],
                }
            )
    return {
        "format": ParchisAudit.format,
        "room": ROOM,
        "players": [{"color": color, "name": f"Player {i + 1}"} for i, color in enumerate(colors)],
        "commitments": commitments,
        "sessions": sessions,
        "events": events,
        "game": game,
        "pending": None,
    }


@pytest.fixture(scope="module")
def audit():
    return generate_audit()


@pytest.fixture
def document(audit):
    return copy.deepcopy(audit)


def failed(report, stage):
    assert not report["verified"]
    assert report["complete"] is False
    assert report["statistics"] is None
    assert report["evidence"] is None
    assert next(item for item in report["checks"] if item["id"] == stage)["status"] == "failed"


def test_valid_incomplete_and_saved_observation(document):
    observation = {key: copy.deepcopy(document[key]) for key in ("format", "room", "commitments")}
    report = verify_document(document, observation)
    assert report["verified"] and report["observation_matched"]
    assert not report["complete"]
    assert report["winner"] is None
    assert sum(report["rolls"].values()) == 12
    assert all(check["status"] == "passed" for check in report["checks"])


def test_statistics_from_verified_faces(document):
    # A malicious export may contain a completely forged statistics summary.
    document["statistics"] = {"total": 999999, "dice": []}
    report = verify_document(document)
    assert report["verified"]
    stats = report["statistics"]
    assert stats["total"] == 12
    assert stats["expected_percent"] == pytest.approx(100 / 6)
    assert stats["expected_mean"] == 3.5
    rolls = [event for event in document["events"] if event["type"] == "roll"]
    for die in stats["dice"]:
        values = [event["value"] for event in rolls if event["color"] == die["color"]]
        assert die["total"] == len(values) == report["rolls"][die["color"]]
        assert die["expected_count"] == pytest.approx(len(values) / 6)
        assert die["mean"] == pytest.approx(sum(values) / len(values))
        assert [row["face"] for row in die["faces"]] == list(range(1, 7))
        for row in die["faces"]:
            assert row["count"] == values.count(row["face"])
            assert row["percent"] == pytest.approx(100 * row["count"] / len(values))
    overall = stats["overall"]
    assert overall["total"] == len(rolls)
    assert overall["mean"] == pytest.approx(sum(event["value"] for event in rolls) / len(rolls))
    for row in overall["faces"]:
        assert row["count"] == sum(event["value"] == row["face"] for event in rolls)
        assert row["percent"] == pytest.approx(100 * row["count"] / len(rolls))


@pytest.mark.parametrize("max_rolls", [0, 1])
def test_statistics_zero_rolls(max_rolls):
    report = verify_document(generate_audit(max_rolls=max_rolls, colors=list(rules.COLORS)))
    assert report["verified"] and not report["complete"]
    stats = report["statistics"]
    assert stats["total"] == max_rolls
    assert sum(die["total"] for die in stats["dice"]) == max_rolls
    assert len(stats["dice"]) == 4
    for die in [*stats["dice"], stats["overall"]]:
        if die["total"] == 0:
            assert die["mean"] is None and die["expected_count"] == 0
            assert len(die["faces"]) == 6
            assert all(row["count"] == 0 and row["percent"] is None for row in die["faces"])


def test_wrong_observation(document):
    observation = {key: copy.deepcopy(document[key]) for key in ("format", "room", "commitments")}
    observation["room"] = "b" * 32
    failed(verify_document(document, observation), "observation")


def test_legacy_and_unknown_formats(document):
    document["format"] = "parchis-audit-v1"
    failed(verify_document(document), "format")
    document["format"] = ["unexpected"]
    failed(verify_document(document), "format")


def test_manifest_substitution(document):
    document["sessions"]["yellow"]["dice"][0]["receipt"]["public_key"] = document["sessions"][
        "red"
    ]["dice"][0]["receipt"]["public_key"]
    failed(verify_document(document), "commitments")


def test_beacon_signature(document):
    anchor = document["sessions"]["yellow"]["dice"][0]["anchor"]
    # Preserve the signature hash relation while supplying an invalid point.
    import hashlib

    signature = bytes(48)
    anchor["beacon"]["signature"] = signature.hex()
    anchor["beacon"]["randomness"] = hashlib.sha256(signature).hexdigest()
    failed(verify_document(document), "beacons")


def test_claimed_commitment_time(document):
    receipt = document["commitments"]["yellow"]["dice"][0]["receipt"]
    receipt["committed_at_ms"] = receipt["scheduled_at_ms"]
    failed(verify_document(document), "commitments")


def test_face_tampered(document):
    document["events"][0]["value"] = document["events"][0]["value"] % 6 + 1
    failed(verify_document(document), "rolls")


def test_vrf_tampered(document):
    proof = document["events"][0]["proof"]["proofs"][0]["proof"]
    proof["vrf_proof"] = "00" * 81
    failed(verify_document(document), "rolls")


def test_index_gap(document):
    document["events"][0]["index"] += 1
    failed(verify_document(document), "rolls")


def test_roll_omitted(document):
    document["events"].pop(0)
    failed(verify_document(document), "rolls")


def test_bad_move(document):
    move = next(event for event in document["events"] if event["type"] == "move")
    move["piece"] = 10
    failed(verify_document(document), "game")


def test_automatic_move_flag(document):
    move = next(
        event for event in document["events"] if event["type"] == "move" and event["automatic"]
    )
    move["automatic"] = False
    failed(verify_document(document), "game")


@pytest.mark.parametrize("bots", [("yellow",), ("yellow", "red")])
def test_bot_match(bots):
    data = generate_audit(max_rolls=2000, bots=bots)
    assert data["game"]["phase"] == "finished"
    assert {e["color"] for e in data["events"] if e.get("bot")} == set(bots)
    report = verify_document(data)
    assert report["verified"] and report["complete"]
    assert report["statistics"]["total"] == sum(report["rolls"].values())


def test_bot_move_classification():
    data = generate_audit(max_rolls=30, bots=("yellow",))
    for field, value in (("automatic", True), ("bot", "true"), ("piece", 4)):
        altered = copy.deepcopy(data)
        next(e for e in altered["events"] if e.get("bot"))[field] = value
        failed(verify_document(altered), "game")


def test_protected_fallback_uses_least_advanced():
    game = rules.new_game(["yellow", "red"])
    game["phase"] = "roll"
    game["positions"]["yellow"] = [17, 7, -1, -1]
    game["positions"]["red"] = [-1] * 4
    rules.apply_roll(game, 2)
    assert rules.bot_piece(game) == 1


def test_final_state_tampered(document):
    document["game"]["positions"]["yellow"][0] += 1
    failed(verify_document(document), "game")


def test_pending_action(document):
    game = document["game"]
    color = game["turn"]
    index = (
        sum(event["type"] == "roll" and event["color"] == color for event in document["events"]) + 1
    )
    document["pending"] = {"color": color, "index": index, "key": f"parchis:{ROOM}:{color}:{index}"}
    assert verify_document(document)["pending"] is True
    document["pending"]["key"] = "different"
    failed(verify_document(document), "game")


def test_complete_real_proof_game():
    data = generate_audit(max_rolls=2000)
    assert data["game"]["phase"] == "finished"
    report = verify_document(data)
    assert report["verified"] and report["complete"]
    assert report["winner"] == data["game"]["winner"]
    assert report["statistics"]["total"] == sum(report["rolls"].values())


@pytest.mark.parametrize("data", ['{"format":"a","format":"b"}', '{"x":NaN}', "[]", "{"])
def test_strict_json(data):
    with pytest.raises(ValueError):
        parse_document(data)


def test_file_size_limit():
    with pytest.raises(ValueError, match="size limit"):
        parse_document('{"a":"b"}', limit=4)


def test_cli_exit_codes(document, tmp_path, monkeypatch, capsys):
    path = tmp_path / "audit.json"
    path.write_text(json.dumps(document))
    monkeypatch.setattr("sys.argv", ["verifaudit", str(path)])
    assert main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["verified"] and result["statistics"]["total"] == 12
    monkeypatch.setattr("sys.argv", ["verifaudit", str(path), "--require-complete"])
    assert main() == 1
    assert json.loads(capsys.readouterr().out)["complete"] is False
    document["events"][0]["value"] = 0
    path.write_text(json.dumps(document))
    assert main() == 1
    assert not json.loads(capsys.readouterr().out)["verified"]


def test_web_api(document):
    from fastapi.testclient import TestClient

    from verifaudit.server import app

    with TestClient(app) as client:
        page = client.get("/")
        assert page.status_code == 200 and "Verify audit" in page.text
        assert page.headers["cache-control"] == "no-store"
        assert client.get("/static/app.js").status_code == 200
        response = client.post("/api/v1/verify", json={"audit": json.dumps(document)})
        assert response.status_code == 200
        assert response.json() == verify_document(document)
        bad = client.post("/api/v1/verify", json={"audit": '{"x":1,"x":2}'})
        assert bad.status_code == 400
        assert bad.json()["checks"][0]["status"] == "failed"
        document["events"][0]["index"] = 2
        response = client.post("/api/v1/verify", json={"audit": json.dumps(document)})
        assert response.status_code == 200 and not response.json()["verified"]
        assert client.post("/api/v1/verify", content="bad").status_code == 415
        assert (
            client.post(
                "/api/v1/verify", json={"audit": "{}"}, headers={"sec-fetch-site": "cross-site"}
            ).status_code
            == 403
        )


def test_public_evidence_from_verified_parchis(document):
    document["evidence"] = {"beacons": [{"url": "https://example.invalid"}]}
    report = verify_document(document)
    evidence = report["evidence"]
    assert report["verified"]
    assert evidence["chain"]["hash"] == CHAIN_HASH
    assert len(evidence["beacons"]) == 1
    beacon = evidence["beacons"][0]
    assert beacon["round"] == 1 and beacon["scheduled_at_ms"] == GENESIS_MS
    assert beacon["randomness"] == BEACON.randomness
    assert beacon["signature"] == BEACON.signature
    assert beacon["url"] == f"https://api.drand.sh/{CHAIN_HASH}/public/1"
    assert beacon["mirror_url"] == f"https://drand.cloudflare.com/{CHAIN_HASH}/public/1"
    assert beacon["verified_outcomes"] == report["roll_count"]
    assert beacon["dice"] == ["yellow", "red"]
    for die in evidence["dice"]:
        index, event = next(
            (index, event)
            for index, event in enumerate(document["events"])
            if event["type"] == "roll" and event["color"] == die["id"]
        )
        proof = event["proof"]["proofs"][0]["proof"]
        assert die["public_key"] == proof["anchor"]["receipt"]["public_key"]
        assert die["verified_outcomes"] == report["rolls"][die["id"]]
        example = die["example"]
        assert example["face"] == event["value"]
        assert example["face_index"] == proof["result"]
        assert example["vrf_proof"] == proof["vrf_proof"]
        assert example["proof_path"] == f"/events/{index}/proof/proofs/0/proof"


def test_public_evidence_for_distinct_rounds():
    # Another historical public Quicknet beacon.
    later = Beacon(
        round=35105605,
        randomness="ad6e04a8a9092f851c72b029c734337252039494df23eb864fe0f44532a4c027",
        signature=(
            "93b9d13b0fc1cac01e4593563cc7c565fe187872ee0db3abb1d070c4397168504"
            "c367801a1eb58888c48feaa6ebe7c6c"
        ),
    )
    document = generate_audit(beacons={"yellow": BEACON, "red": later})
    report = verify_document(document)
    assert report["verified"]
    records = report["evidence"]["beacons"]
    assert [record["round"] for record in records] == [1, later.round]
    for record, color in zip(records, ("yellow", "red"), strict=True):
        assert record["dice"] == [color]
        assert record["verified_outcomes"] == report["rolls"][color]
