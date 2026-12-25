"""Public verification of per-roll, history-bound Parchis v3 commitments."""

import copy
import re

from verifaudit.adapters import parchis_rules as rules
from verifaudit.adapters.parchis_binding import (
    ZERO_HISTORY,
    advance_history,
    canonical,
    configuration,
    roll_identity,
)
from verifaudit.dice import ALGORITHM as ALGORITHM
from verifaudit.dice import (
    Configuration,
    DiceSession,
    Roll,
    configuration_id,
    match_manifest,
    verify_anchors,
    verify_commitments,
    verify_roll,
)
from verifaudit.document import MAX_EVENTS
from verifaudit.evidence import Evidence, roll_examples
from verifaudit.statistics import dice_statistics

FACES = [1, 2, 3, 4, 5, 6]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def session_id(config):
    return configuration_id(Configuration.model_validate(config))


class ParchisAudit:
    format = "parchis-audit-v3"
    scope = "game"

    def __init__(self, data, observed=None):
        self.data = data
        self.observed = observed
        self.sessions = {}
        self.commitments = {}
        self.faces = {}
        self.counters = {}
        self.face_counts = {}
        self.examples = {}
        self.observed_count = 0
        self.observed_sequences = set()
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
        require(
            isinstance(data["events"], list) and len(data["events"]) <= MAX_EVENTS,
            "Invalid or excessively long event history",
        )
        require(isinstance(data["game"], dict), "Missing initialized game")
        require(
            data["pending"] is None or isinstance(data["pending"], dict), "Invalid pending action"
        )

    def verify_commitments(self):
        keys, ids = set(), set()
        last_round = 0
        last_scheduled = 0

        def validate(reservation, completed, actual=None):
            nonlocal last_round, last_scheduled
            seq = reservation["sequence"]
            require(
                type(seq) is int and seq >= 1 and seq not in self.commitments,
                "Duplicate or invalid global roll sequence",
            )
            require(
                type(reservation["prepared_at_ms"]) is int
                and reservation["prepared_at_ms"] >= last_scheduled,
                "Claimed preparation precedes previous beacon",
            )
            requested = reservation["requested_at_ms"]
            require(
                (requested is None and not completed)
                or (type(requested) is int and requested >= reservation["prepared_at_ms"]),
                "Invalid claimed roll request time",
            )
            config = Configuration.model_validate(configuration(self.data["room"], reservation))
            if reservation["commitment"] is None:
                require(
                    not completed and reservation["observed_at_ms"] is None, "Missing commitment"
                )
                return None
            before = DiceSession.model_validate(reservation["commitment"])
            verify_commitments(before, ready=False)
            require(
                before.status == "committed" and before.configuration == config,
                "Incorrect pre-beacon dice commitment",
            )
            receipt = before.dice[0].receipt
            require(before.round > last_round, "Each roll must use a strictly newer drand round")
            observed = reservation["observed_at_ms"]
            require(
                type(observed) is int
                and reservation["prepared_at_ms"] <= observed < receipt.scheduled_at_ms,
                "Missing or late claimed Parchis receipt observation",
            )
            require(
                receipt.public_key not in keys and receipt.id not in ids,
                "Rolls must have independent randomness sessions",
            )
            keys.add(receipt.public_key)
            ids.add(receipt.id)
            last_round, last_scheduled = before.round, receipt.scheduled_at_ms
            self.commitments[seq] = before
            if completed:
                session = DiceSession.model_validate(actual)
                verify_commitments(session)
                match_manifest(before, session)
                return session
            return None

        for pos, event in enumerate(self.data["events"]):
            require(event["type"] in ("roll", "move"), f"Event {pos + 1}: unknown action")
            require(event["color"] in self.colors, "Unknown player")
            if event["type"] == "roll":
                reservation = event["reservation"]
                require(
                    reservation["color"] == event["color"]
                    and reservation["index"] == event["index"],
                    "Roll reservation mismatch",
                )
                self.sessions[pos] = validate(reservation, True, event["session"])
        if self.data["pending"] is not None:
            validate(self.data["pending"], False)

    def verify_observation(self):
        observed = self.observed
        require(observed["room"] == self.data["room"], "Observation belongs to another room")
        if observed["format"] == "parchis-observations-v1":
            records = observed["observations"]
        else:
            require(observed["format"] == self.format, "Observation belongs to another format")
            records = [observed["pending"]]
        require(
            isinstance(records, list) and 1 <= len(records) <= MAX_EVENTS,
            "No independently observed commitments",
        )
        seen = set()
        for record in records:
            seq = record["sequence"]
            require(
                type(seq) is int and seq not in seen and seq in self.commitments,
                "Observed commitment is missing or duplicate",
            )
            snapshot = DiceSession.model_validate(record["commitment"])
            require(snapshot.status == "committed", "Observation must precede beacon resolution")
            match_manifest(snapshot, self.commitments[seq])
            if observed["format"] == "parchis-observations-v1":
                stamp = record["observed_at_ms"]
                require(
                    type(stamp) is int and 0 <= stamp < snapshot.dice[0].receipt.scheduled_at_ms,
                    "Late claimed independent observation",
                )
            seen.add(seq)
        self.observed_count = len(seen)
        self.observed_sequences = seen

    def verify_beacons(self):
        for session in self.sessions.values():
            verify_anchors(session)

    def verify_rolls(self):
        self.counters = dict.fromkeys(self.colors, 0)
        self.configurations = {color: FACES for color in self.colors}
        self.face_counts = {color: [0] * len(FACES) for color in self.colors}
        for pos, event in enumerate(self.data["events"]):
            if event["type"] != "roll":
                continue
            color = event["color"]
            index = self.counters[color] + 1
            require(
                type(event["index"]) is int
                and event["index"] == index
                and event["reservation"]["sequence"] == sum(self.counters.values()) + 1,
                "Skipped, duplicate or reordered roll",
            )
            roll = Roll.model_validate(event["proof"])
            require(roll.status == "complete", "Roll is not complete")
            (face_index,) = verify_roll(self.sessions[pos], roll, 1)
            actual = FACES[face_index]
            require(
                type(event["value"]) is int and actual == event["value"],
                "Reported face differs from cryptographic result",
            )
            example = roll_examples(roll, f"/events/{pos}/proof")[0]
            example["index"] = index
            example["sequence"] = event["reservation"]["sequence"]
            self.examples[pos] = example
            self.counters[color] = index
            self.faces[pos] = actual
            self.face_counts[color][face_index] += 1

    def replay(self):
        game = rules.new_game(self.colors)
        counters = dict.fromkeys(self.colors, 0)
        history = ZERO_HISTORY

        def check_identity(reservation):
            expected = roll_identity(self.data["room"], game, counters, history)
            require(
                all(
                    type(reservation.get(k)) is type(v) and reservation[k] == v
                    for k, v in expected.items()
                ),
                "Commitment does not bind confirmed game history",
            )

        for pos, event in enumerate(self.data["events"]):
            color = event["color"]
            require(color == game["turn"], f"Event {pos + 1}: action taken out of turn")
            if event["type"] == "roll":
                require(event["purpose"] == game["phase"], "Incorrect roll purpose")
                check_identity(event["reservation"])
                require(game["phase"] in ("opening", "roll"), "Roll before final movement decision")
                rules.apply_roll(game, self.faces[pos])
                counters[color] += 1
            else:
                automatic = event.get("automatic", False)
                bot = event.get("bot", False)
                require(type(automatic) is bool, "Invalid automatic move flag")
                require(type(bot) is bool and not (bot and automatic), "Invalid bot move flag")
                if bot:
                    require(event["piece"] == rules.bot_piece(game), "Incorrect bot move")
                else:
                    forced = rules.forced_piece(game)
                    require(
                        automatic == (forced is not None), "Incorrect automatic move classification"
                    )
                    if automatic:
                        require(event["piece"] == forced, "Incorrect forced move")
                before = copy.deepcopy(game["positions"])
                rules.apply_move(game, event["piece"])
                require(
                    event["motion"] == {"before": before, "after": game["positions"]},
                    "Movement animation differs from replay",
                )
            require(
                game["notes"] == event["notes"], f"Event {pos + 1}: outcome differs from replay"
            )
            history = advance_history(history, event)
        require(
            canonical(game) == canonical(self.data["game"]), "Final game state differs from replay"
        )
        require(rules.forced_piece(game) is None, "Export ends before a mandatory automatic move")
        pending = self.data["pending"]
        require(
            (pending is not None) == (game["phase"] in ("opening", "roll")),
            "Missing or unexpected next roll reservation",
        )
        if pending is not None:
            check_identity(pending)
        self.game = game

    def summary(self):
        stats = dice_statistics(self.configurations, self.face_counts)
        for die in stats["dice"]:
            die["color"] = die["id"]
        evidence = Evidence()
        for pos, session in self.sessions.items():
            event = self.data["events"][pos]
            reservation = event["reservation"]
            evidence.add(event["color"], session, 0, 1, self.examples[pos])
            receipt = session.dice[0].receipt
            evidence.beacons[session.round]["roll"] = {
                "sequence": reservation["sequence"],
                "index": event["index"],
                "value": event["value"],
                "binding": reservation["binding"],
                "session_id": session.id,
                "receipt_id": receipt.id,
                "public_key": receipt.public_key,
                "prepared_at_ms": reservation["prepared_at_ms"],
                "observed_at_ms": reservation["observed_at_ms"],
                "requested_at_ms": reservation["requested_at_ms"],
                "independently_matched": reservation["sequence"] in self.observed_sequences,
                "proof_path": self.examples[pos]["proof_path"],
            }
        public = evidence.summary()
        public["mode"] = "per-roll"
        public["observation_count"] = self.observed_count
        public["commitment_count"] = len(self.commitments)
        return {
            "evidence": public,
            "room": self.data["room"],
            "rolls": self.counters,
            "statistics": stats,
            "roll_count": sum(self.counters.values()),
            "players": [{"color": p["color"], "name": p["name"]} for p in self.data["players"]],
            "winner": self.game["winner"],
            "complete": self.game["phase"] == "finished",
            "pending": bool(
                self.data["pending"] and self.data["pending"]["requested_at_ms"] is not None
            ),
        }
