import copy
import hashlib
import json

import pytest
from py_arkworks_bls12381 import G1Point, G2Point, Scalar
from verifcrypto import drand, vrf
from verifcrypto.allocation import Allocation
from verifcrypto.drand import CHAIN_HASH, GENESIS_MS, Beacon, round_time_ms
from verifcrypto.session import (
    SessionAnchor,
    SessionDrawRequest,
    SessionReceipt,
    make_session_proof,
    session_commitment,
)

from verifaudit import verify_document
from verifaudit.adapters import parchis_rules as rules
from verifaudit.adapters.parchis import ALGORITHM, ParchisAudit, configuration, session_id
from verifaudit.adapters.parchis_binding import (
    ZERO_HISTORY,
    advance_history,
    normal_queue,
    opening_identities,
)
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


# Use a synthetic network only in this test module for long matches across
# hundreds of distinct BLS-signed rounds. The generic tests still use BEACON.
TEST_SCALAR = Scalar.from_be_bytes((17).to_bytes(32, "big"))


@pytest.fixture(scope="module", autouse=True)
def test_network():
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(
            drand, "PUBLIC_KEY", (G2Point() * TEST_SCALAR).to_compressed_bytes().hex()
        )
        drand._public_key_and_generator.cache_clear()
        drand._verify_signature.cache_clear()
        yield
    drand._public_key_and_generator.cache_clear()
    drand._verify_signature.cache_clear()


def beacon_for(number):
    message = hashlib.sha256(number.to_bytes(8, "big")).digest()
    signature = (G1Point.hash_to_curve(message, drand.DST) * TEST_SCALAR).to_compressed_bytes()
    return Beacon(
        round=number, signature=signature.hex(), randomness=hashlib.sha256(signature).hexdigest()
    )


def generate_audit(max_rolls=12, colors=None, bots=(), bot_reason="bot", mode=None):
    colors = colors or ["yellow", "red"]
    game = rules.new_game(colors)
    counters = dict.fromkeys(colors, 0)
    events = []
    history = ZERO_HISTORY
    queue = []

    def append(event):
        nonlocal history
        events.append(event)
        history = advance_history(history, event)

    def prepare(reservation, number):
        sequence = reservation["sequence"]
        beacon = beacon_for(number)
        scheduled = round_time_ms(number)
        key = sequence.to_bytes(32, "big")
        public_key = vrf.public_key_for(key).hex()
        allocation = Allocation.create(reservation["group"], drand.select_beacon(scheduled - 1100))
        config = configuration(ROOM, reservation)
        sid = session_id(config)
        request = allocation.request(f"verifdices:v2:{sid}:0")
        receipt = SessionReceipt(
            id=session_commitment(request, public_key),
            index=sequence,
            request=request,
            public_key=public_key,
            committed_at_ms=scheduled - 1000,
            scheduled_at_ms=scheduled,
        )
        anchor = SessionAnchor(receipt=receipt, beacon=beacon)
        reservation.update(
            prepared_at_ms=scheduled - 1100,
            observed_at_ms=scheduled - 500,
            requested_at_ms=None,
            commitment={
                "id": sid,
                "algorithm": ALGORITHM,
                "configuration": config,
                "round": number,
                "allocation": allocation.model_dump(),
                "status": "committed",
                "dice": [
                    {
                        "position": 0,
                        "receipt": receipt.model_dump(),
                        "anchor": None,
                        "observed_at_ms": scheduled - 500,
                    }
                ],
            },
        )
        return reservation, anchor, key

    number = 1

    def fill():
        nonlocal queue
        if game["phase"] == "opening":
            queue = [prepare(r, number) for r in opening_identities(ROOM, game, counters, history)]
        else:
            retained = {r["sequence"]: (r, anchor, key) for r, anchor, key in queue}
            identities = normal_queue(ROOM, game, counters, history, [r for r, _, _ in queue])
            queue = [
                retained[r["sequence"]] if r["sequence"] in retained else prepare(r, number)
                for r in identities
            ]

    fill()
    while game["phase"] != "finished" and sum(counters.values()) < max_rolls:
        opening = game["phase"] == "opening"
        batch = queue if opening else queue[:1]
        if sum(counters.values()) + len(batch) > max_rolls:
            break
        queue = [] if opening else queue[1:]
        for reservation, anchor, key in batch:
            reservation["requested_at_ms"] = round_time_ms(number)
            reservation["draw_requested_at_ms"] = anchor.receipt.scheduled_at_ms
            reservation["draw_completed_at_ms"] = anchor.receipt.scheduled_at_ms
            session = copy.deepcopy(reservation["commitment"])
            session["status"] = "ready"
            session["dice"][0]["anchor"] = anchor.model_dump()
            purpose = game["phase"]
            color = reservation["color"]
            counters[color] += 1
            index = counters[color]
            proof = make_session_proof(anchor, SessionDrawRequest(index=1, min=0, max=5), key)
            face = proof.result + 1
            rules.apply_roll(game, face)
            append(
                {
                    "type": "roll",
                    "color": color,
                    "index": index,
                    "value": face,
                    "purpose": purpose,
                    "roll_sequence": sum(counters.values()),
                    "reservation": reservation,
                    "session": session,
                    "proof": {
                        "session_id": session["id"],
                        "roll": 1,
                        "status": "complete",
                        "result": [face],
                        "proofs": [{"position": 0, "proof": proof.model_dump()}],
                    },
                    "notes": game["notes"],
                }
            )
        number += 1
        fill()
        while game["phase"] == "move":
            color = game["turn"]
            forced = rules.forced_piece(game)
            bot = color in bots and (bot_reason != "timeout" or forced is None)
            metadata = {"bot": True, "bot_reason": bot_reason} if bot else {}
            if bot and bot_reason == "timeout":
                start = round_time_ms(number - 1)
                metadata["timeout"] = {
                    "started_at_ms": start,
                    "deadline_ms": start + 5000,
                    "decided_at_ms": start + 5000,
                }
                number += 2
            piece = (
                rules.bot_piece(game)
                if bot
                else forced
                if forced is not None
                else max(rules.legal_moves(game), key=lambda m: m["to"])["piece"]
            )
            before = copy.deepcopy(game["positions"])
            rules.apply_move(game, piece)
            append(
                {
                    "type": "move",
                    "color": color,
                    "piece": piece,
                    "automatic": not bot and forced is not None,
                    **metadata,
                    "notes": game["notes"],
                    "motion": {"before": before, "after": copy.deepcopy(game["positions"])},
                }
            )
    pending = [r for r, _, _ in queue]
    return {
        "format": ParchisAudit.format,
        "room": ROOM,
        "mode": mode or ("local" if bot_reason in ("bot", "auto") else "online"),
        "move_timeout_ms": 5000,
        "players": [{"color": color, "name": f"Player {i + 1}"} for i, color in enumerate(colors)],
        "events": events,
        "game": game,
        "pending": pending if game["phase"] != "finished" else None,
        "unused": pending if game["phase"] == "finished" else None,
    }


def observation_for(document):
    records = [event["reservation"] for event in document["events"] if event["type"] == "roll"]
    return {
        "format": "parchis-observations-v1",
        "room": document["room"],
        "observations": [
            {
                "sequence": r["sequence"],
                "commitment": copy.deepcopy(r["commitment"]),
                "observed_at_ms": r["observed_at_ms"],
            }
            for r in records
        ],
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
    observation = observation_for(document)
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


@pytest.mark.parametrize("max_rolls", [0, 4])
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
    observation = observation_for(document)
    observation["room"] = "b" * 32
    failed(verify_document(document, observation), "observation")


def test_legacy_and_unknown_formats(document):
    document["format"] = "parchis-audit-v1"
    failed(verify_document(document), "format")
    document["format"] = ["unexpected"]
    failed(verify_document(document), "format")


def test_manifest_substitution(document):
    document["events"][0]["session"]["dice"][0]["receipt"]["public_key"] = document["events"][1][
        "session"
    ]["dice"][0]["receipt"]["public_key"]
    failed(verify_document(document), "commitments")


def test_beacon_signature(document):
    anchor = document["events"][0]["session"]["dice"][0]["anchor"]
    # Preserve the signature hash relation while supplying an invalid point.
    import hashlib

    signature = bytes(48)
    anchor["beacon"]["signature"] = signature.hex()
    anchor["beacon"]["randomness"] = hashlib.sha256(signature).hexdigest()
    failed(verify_document(document), "beacons")


def test_claimed_commitment_time(document):
    receipt = document["events"][0]["reservation"]["commitment"]["dice"][0]["receipt"]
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
    failed(verify_document(document), "commitments")


def test_roll_omitted(document):
    document["events"].pop(0)
    failed(verify_document(document), "commitments")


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
    document["pending"][0]["requested_at_ms"] = max(
        p["observed_at_ms"] for p in document["pending"]
    )
    assert verify_document(document)["pending"] is True
    document["pending"][0]["key"] = "different"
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
    assert sum(b["verified_outcomes"] for b in evidence["beacons"]) == 12
    beacon = evidence["beacons"][0]
    assert beacon["round"] == 1 and beacon["scheduled_at_ms"] == GENESIS_MS
    assert beacon["randomness"] == beacon_for(1).randomness
    assert beacon["signature"] == beacon_for(1).signature
    assert beacon["url"] == f"https://api.drand.sh/{CHAIN_HASH}/public/1"
    assert beacon["mirror_url"] == f"https://drand.cloudflare.com/{CHAIN_HASH}/public/1"
    assert beacon["verified_outcomes"] == 2
    assert beacon["dice"] == ["yellow", "red"]
    assert [r["color"] for r in beacon["rolls"]] == ["yellow", "red"]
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


def test_public_evidence_for_distinct_rounds(document):
    report = verify_document(document)
    assert report["verified"]
    records = report["evidence"]["beacons"]
    assert [record["round"] for record in records] == list(range(1, len(records) + 1))
    assert sum(record["verified_outcomes"] for record in records) == 12
    assert records[0]["verified_outcomes"] == 2
    assert all(record["verified_outcomes"] == len(record["rolls"]) for record in records)


def test_wrong_history_binding(document):
    # A formerly legal move changed in the final export must not allow the
    # already committed next roll to be reassigned to the altered history.
    document["events"][0]["reservation"]["binding"] = "f" * 64
    failed(verify_document(document), "commitments")


def test_wrong_observed_receipt(document):
    observation = observation_for(document)
    observation["observations"][0]["commitment"] = observation["observations"][1]["commitment"]
    failed(verify_document(document, observation), "observation")


def test_parallel_opening_all_four_and_observation():
    data = generate_audit(max_rolls=4, colors=list(rules.COLORS))
    report = verify_document(data, observation_for(data))
    assert report["verified"] and report["observation_matched"]
    assert report["roll_count"] == 4
    first = report["evidence"]["beacons"][0]
    assert [r["color"] for r in first["rolls"]] == list(rules.COLORS)
    assert len({r["public_key"] for r in first["rolls"]}) == 4
    assert len({r["binding"] for r in first["rolls"]}) == 1
    # A partial opening must not verify as a valid game prefix.
    data["events"].pop()
    assert not verify_document(data)["verified"]


def test_parallel_opening_requires_all_candidates_before_first_beacon():
    data = generate_audit(max_rolls=4, colors=list(rules.COLORS))
    data["events"][1]["reservation"]["observed_at_ms"] = GENESIS_MS
    failed(verify_document(data), "commitments")
    data = generate_audit(max_rolls=4, colors=list(rules.COLORS))
    data["events"][1]["reservation"]["requested_at_ms"] += 1
    failed(verify_document(data), "commitments")


def test_wrong_prefetch_time_is_rejected(document):
    reservation = next(e["reservation"] for e in document["events"] if e["type"] == "roll")
    reservation["draw_requested_at_ms"] = (
        reservation["commitment"]["dice"][0]["receipt"]["scheduled_at_ms"] - 1
    )
    failed(verify_document(document), "commitments")


def test_unused_reservation_cannot_be_injected_into_unfinished_game(document):
    document["unused"] = copy.deepcopy(document["pending"])
    failed(verify_document(document), "commitments")


def test_browser_import_preserves_exact_files_and_independent_verification(document):
    import base64
    from html.parser import HTMLParser

    from fastapi.testclient import TestClient

    from verifaudit.server import app

    class Files(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.files, self.active = {}, None

        def handle_starttag(self, tag, attrs):
            name = dict(attrs).get("id", "")
            if tag == "textarea" and name.startswith("imported-"):
                self.active = name
                self.files[name] = ""

        def handle_endtag(self, tag):
            if tag == "textarea":
                self.active = None

        def handle_data(self, data):
            if self.active:
                self.files[self.active] += data

    # A hostile display name is still data, never markup or executable code.
    document["players"][0]["name"] = "</textarea><script>x"
    audit_json = json.dumps(document, indent=2)
    observed_json = json.dumps(observation_for(document))
    with TestClient(app) as client:
        page = client.post(
            "/import",
            data={"audit": audit_json, "observed": observed_json},
            headers={
                "sec-fetch-mode": "navigate",
                "sec-fetch-dest": "document",
                "sec-fetch-site": "cross-site",
            },
        )
        assert page.status_code == 200
        assert page.headers["cache-control"] == "no-store"
        assert "</textarea><script>x" not in page.text
        files = Files()
        files.feed(page.text)
        files.files = {
            key: base64.b64decode(value).decode("utf-8") for key, value in files.files.items()
        }
        assert files.files == {"imported-audit": audit_json, "imported-observed": observed_json}
        report = client.post(
            "/api/v1/verify",
            json={
                "audit": files.files["imported-audit"],
                "observed": files.files["imported-observed"],
            },
        )
        assert report.status_code == 200
        assert report.json()["verified"] and report.json()["observation_matched"]
        # Direct JSON API still rejects cross-site requests.
        assert (
            client.post(
                "/api/v1/verify",
                json={"audit": audit_json},
                headers={"sec-fetch-site": "cross-site"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/import", data={"audit": "{}"}, headers={"sec-fetch-mode": "cors"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/import", data={"audit": "{}"}, headers={"sec-fetch-dest": "iframe"}
            ).status_code
            == 403
        )
        assert client.post("/import", json={"audit": "{}"}).status_code == 415
        assert client.post("/import", data={"observed": "{}"}).status_code == 400
        assert (
            client.post("/import", data={"audit": "{}", "url": "https://example.com"}).status_code
            == 400
        )
        assert (
            client.post(
                "/import",
                content="audit=%7B%7D&audit=%7B%7D",
                headers={"content-type": "application/x-www-form-urlencoded"},
            ).status_code
            == 400
        )


def test_import_bounds_and_duplicate_json_keys(monkeypatch):
    import base64

    from fastapi.testclient import TestClient

    from verifaudit import server

    with TestClient(server.app) as client:
        page = client.post("/import", data={"audit": '{"x":1,"x":2}'})
        assert page.status_code == 200 and base64.b64encode(b'{"x":1,"x":2}').decode() in page.text
        response = client.post("/api/v1/verify", json={"audit": '{"x":1,"x":2}'})
        assert response.status_code == 400
        monkeypatch.setattr(server, "MAX_DOCUMENT_BYTES", 8)
        assert client.post("/import", data={"audit": " " * 9}).status_code == 413
        monkeypatch.setattr(server, "MAX_IMPORT_BYTES", 12)
        assert client.post("/import", data={"audit": " " * 20}).status_code == 413


def test_prefetched_personal_dice_can_be_consumed_out_of_reservation_order():
    data = generate_audit(max_rolls=80, colors=list(rules.COLORS), bots=rules.COLORS)
    rolls = [e for e in data["events"] if e["type"] == "roll"]
    assert any(e["roll_sequence"] != e["reservation"]["sequence"] for e in rolls)
    assert verify_document(data, observation_for(data))["verified"]
    # The player's reserve was bound to one exact earlier prefix. Changing
    # that claimed prefix without changing the commit must fail replay.
    changed = copy.deepcopy(data)
    reservation = next(
        e["reservation"]
        for e in changed["events"]
        if e["type"] == "roll"
        and e["purpose"] == "roll"
        and e["reservation"]["after_sequence"] >= 4
    )
    reservation["after_sequence"] -= 1
    assert not verify_document(changed)["verified"]


def test_second_personal_commitment_cannot_be_removed(document):
    document["pending"].pop()
    assert not verify_document(document)["verified"]


@pytest.mark.parametrize("reason", ["away", "timeout"])
def test_online_automation_replayed_and_claims_validated(reason):
    data = generate_audit(max_rolls=80, bots=("yellow", "red"), bot_reason=reason)
    report = verify_document(data)
    assert report["verified"], report["checks"]
    assert any(e.get("bot_reason") == reason for e in data["events"])
    tampered = copy.deepcopy(data)
    event = next(e for e in tampered["events"] if e.get("bot_reason") == reason)
    if reason == "timeout":
        event["timeout"]["decided_at_ms"] = event["timeout"]["deadline_ms"] - 1
    else:
        tampered["mode"] = "local"
    failed(verify_document(tampered), "game")


@pytest.mark.parametrize("mode", ["local", "online"])
def test_voluntary_auto_moves_use_the_same_verified_bot_strategy(mode):
    data = generate_audit(max_rolls=80, bots=("yellow", "red"), bot_reason="auto", mode=mode)
    report = verify_document(data)
    assert report["verified"], report["checks"]
    assert any(e.get("bot_reason") == "auto" for e in data["events"])
    tampered = copy.deepcopy(data)
    event = next(e for e in tampered["events"] if e.get("bot_reason") == "auto")
    event["piece"] = 4
    failed(verify_document(tampered), "game")
