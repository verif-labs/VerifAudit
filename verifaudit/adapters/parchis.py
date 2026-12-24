"""Public verifier for parchis-audit-v2, with no private service dependency."""

import hashlib
import json
import re

from verifcrypto.session import (
    SessionAnchor,
    SessionDrawProof,
    SessionDrawRequest,
    SessionReceipt,
    SessionRequest,
    verify_session_anchor,
    verify_session_proof,
    verify_session_receipt,
)

from verifaudit.adapters import parchis_rules as rules
from verifaudit.document import MAX_EVENTS
from verifaudit.statistics import dice_statistics

FACES = [1, 2, 3, 4, 5, 6]
ALGORITHM = "verifdices-faces-v1"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def configuration(room, color):
    return {"context": f"parchis:v1:{room}:{color}", "dice": [FACES]}


def session_id(config):
    return hashlib.sha256(canonical({"algorithm": ALGORITHM, **config}).encode("ascii")).hexdigest()


def manifest_receipt(manifest, config):
    """Validate the VerifDices D6 manifest and the committed receipt."""
    sid = session_id(config)
    require(
        manifest["id"] == sid and manifest["algorithm"] == ALGORITHM,
        "Invalid dice session ID or algorithm",
    )
    require(
        canonical(manifest["configuration"]) == canonical(config), "Incorrect dice configuration"
    )
    require(manifest["status"] in ("committed", "ready"), "Invalid dice session status")
    require(
        isinstance(manifest["dice"], list) and len(manifest["dice"]) == 1,
        "Expected exactly one die",
    )
    require(type(manifest["round"]) is int and manifest["round"] >= 1, "Invalid drand round")
    die = manifest["dice"][0]
    require(type(die["position"]) is int and die["position"] == 0, "Invalid die position")
    receipt = SessionReceipt.model_validate(die["receipt"])
    expected = SessionRequest(context=f"verifdices:v1:{sid}:0", round=manifest["round"])
    require(receipt.request == expected, "Receipt does not bind this die and round")
    verify_session_receipt(receipt)
    observed_at = die["observed_at_ms"]
    require(
        type(observed_at) is int and 0 <= observed_at < receipt.scheduled_at_ms,
        "Invalid claimed commitment observation time",
    )
    if manifest["status"] == "ready":
        require(die["anchor"] is not None, "Missing drand anchor")
        anchor = SessionAnchor.model_validate(die["anchor"])
        require(anchor.receipt == receipt, "Anchor receipt differs from committed receipt")
    else:
        require(die["anchor"] is None, "Unexpected anchor in unready session")
    return receipt, observed_at


def match_manifest(before, after, config):
    a, ta = manifest_receipt(before, config)
    b, tb = manifest_receipt(after, config)
    require(a == b and ta == tb, "Dice commitment changed")
    if before["dice"][0]["anchor"] is not None:
        require(
            canonical(before["dice"][0]["anchor"]) == canonical(after["dice"][0]["anchor"]),
            "Dice anchor changed",
        )
    return b


class ParchisAudit:
    format = "parchis-audit-v2"

    def __init__(self, data, observed=None):
        self.data = data
        self.observed = observed
        self.receipts = {}
        self.anchors = {}
        self.faces = {}
        self.counters = {}
        self.face_counts = {}
        self.game = None

    def validate_format(self):
        data = self.data
        require(
            isinstance(data["room"], str) and re.fullmatch(r"[a-f0-9]{32}", data["room"]),
            "Invalid room identifier",
        )
        require(
            isinstance(data["players"], list) and 2 <= len(data["players"]) <= 4,
            "Expected two to four players",
        )
        self.colors = [p["color"] for p in data["players"]]
        require(self.colors == rules.seats(len(self.colors)), "Invalid seat order")
        for p in data["players"]:
            require(isinstance(p["name"], str) and 1 <= len(p["name"]) <= 24, "Invalid player name")
            p["name"].encode("utf-8")
            require(not any(ord(char) < 32 for char in p["name"]), "Invalid player name")
        for field in ("sessions", "commitments"):
            require(
                isinstance(data[field], dict) and set(data[field]) == set(self.colors),
                f"Invalid {field} player set",
            )
        require(
            isinstance(data["events"], list) and len(data["events"]) <= MAX_EVENTS,
            "Invalid or excessively long event history",
        )
        require(isinstance(data["game"], dict), "Missing initialized game")
        require(
            data["pending"] is None or isinstance(data["pending"], dict), "Invalid pending action"
        )

    def verify_commitments(self):
        keys = set()
        ids = set()
        for color in self.colors:
            config = configuration(self.data["room"], color)
            session = self.data["sessions"][color]
            receipt = match_manifest(self.data["commitments"][color], session, config)
            require(session["status"] == "ready", f"{color}: dice session is not ready")
            require(
                receipt.public_key not in keys and receipt.id not in ids,
                "Player dice are not independent",
            )
            keys.add(receipt.public_key)
            ids.add(receipt.id)
            self.receipts[color] = receipt

    def verify_observation(self):
        observed = self.observed
        require(
            observed["room"] == self.data["room"] and observed["format"] == self.format,
            "Observation belongs to another room or format",
        )
        require(
            set(observed["commitments"]) == set(self.colors), "Observation is missing commitments"
        )
        for color in self.colors:
            match_manifest(
                observed["commitments"][color],
                self.data["sessions"][color],
                configuration(self.data["room"], color),
            )

    def verify_beacons(self):
        for color in self.colors:
            anchor = SessionAnchor.model_validate(self.data["sessions"][color]["dice"][0]["anchor"])
            verify_session_anchor(anchor, self.receipts[color])
            self.anchors[color] = anchor

    def verify_rolls(self):
        self.counters = dict.fromkeys(self.colors, 0)
        self.face_counts = {color: [0] * len(FACES) for color in self.colors}
        session_ids = {color: self.data["sessions"][color]["id"] for color in self.colors}
        for pos, event in enumerate(self.data["events"]):
            color = event["color"]
            require(color in self.counters, f"Event {pos + 1}: unknown player")
            require(event["type"] in ("roll", "move"), f"Event {pos + 1}: unknown action")
            if event["type"] != "roll":
                continue
            index = self.counters[color] + 1
            require(
                type(event["index"]) is int and event["index"] == index,
                f"{color}: skipped, duplicate or reordered roll",
            )
            roll = event["proof"]
            require(
                roll["session_id"] == session_ids[color]
                and type(roll["roll"]) is int
                and roll["roll"] == index
                and roll["status"] == "complete",
                f"{color}: wrong roll session, index or status",
            )
            require(
                isinstance(roll["result"], list)
                and len(roll["result"]) == 1
                and type(roll["result"][0]) is int
                and roll["result"][0] in FACES,
                "Invalid die result",
            )
            require(
                isinstance(roll["proofs"], list) and len(roll["proofs"]) == 1,
                "Expected one proof per roll",
            )
            entry = roll["proofs"][0]
            require(
                type(entry["position"]) is int and entry["position"] == 0,
                "Incorrect proof position",
            )
            proof = SessionDrawProof.model_validate(entry["proof"])
            actual = (
                verify_session_proof(
                    proof, self.anchors[color], SessionDrawRequest(index=index, min=0, max=5)
                )
                + 1
            )
            require(
                type(event["value"]) is int and actual == event["value"] == roll["result"][0],
                f"{color}: reported face differs from cryptographic result",
            )
            self.counters[color] = index
            self.faces[pos] = actual
            self.face_counts[color][actual - 1] += 1

    def replay(self):
        game = rules.new_game(self.colors)
        counters = dict.fromkeys(self.colors, 0)
        for pos, event in enumerate(self.data["events"]):
            color = event["color"]
            require(color == game["turn"], f"Event {pos + 1}: action taken out of turn")
            if event["type"] == "roll":
                require(event["purpose"] == game["phase"], "Incorrect roll purpose")
                rules.apply_roll(game, self.faces[pos])
                counters[color] += 1
            else:
                automatic = event.get("automatic", False)
                require(type(automatic) is bool, "Invalid automatic move flag")
                forced = rules.forced_piece(game)
                # The server always resolves forced moves itself in the same commit.
                require(
                    automatic == (forced is not None), "Incorrect automatic move classification"
                )
                if automatic:
                    require(event["piece"] == forced, "Incorrect forced move")
                rules.apply_move(game, event["piece"])
            require(
                game["notes"] == event["notes"], f"Event {pos + 1}: outcome differs from replay"
            )
        require(
            canonical(game) == canonical(self.data["game"]), "Final game state differs from replay"
        )
        require(rules.forced_piece(game) is None, "Export ends before a mandatory automatic move")
        pending = self.data["pending"]
        if pending is not None:
            color = game["turn"]
            index = counters[color] + 1
            require(
                game["phase"] in ("opening", "roll")
                and pending["color"] == color
                and type(pending["index"]) is int
                and pending["index"] == index
                and pending["key"] == f"parchis:{self.data['room']}:{color}:{index}",
                "Invalid pending action",
            )
        self.game = game

    def summary(self):
        return {
            "room": self.data["room"],
            "rolls": self.counters,
            "statistics": dice_statistics(self.face_counts),
            "players": [{"color": p["color"], "name": p["name"]} for p in self.data["players"]],
            "winner": self.game["winner"],
            "complete": self.game["phase"] == "finished",
            "pending": self.data["pending"] is not None,
        }
