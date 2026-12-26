"""Public verification of per-roll, history-bound Parchis v9 commitments."""

import copy
import re

from verifaudit.adapters import parchis_rules as rules
from verifaudit.adapters.parchis_binding import (
    LOOKAHEAD,
    ZERO_HISTORY,
    advance_history,
    canonical,
    check_automation_policy,
    check_move_automation,
    configuration,
    normal_queue,
    opening_identities,
    pending_items,
    preparation_floor,
    roll_groups,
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
    format = "parchis-audit-v9"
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
        check_automation_policy(data)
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
            data["pending"] is None or isinstance(data["pending"], list),
            "Invalid pending action",
        )

    def verify_commitments(self):
        keys, ids = set(), set()
        prior = []
        self.reservations = {}

        sequences = set()

        def validate(reservation, completed, actual=None):
            seq = reservation["sequence"]
            require(
                type(seq) is int and seq >= 1 and seq not in sequences,
                "Duplicate or invalid global roll sequence",
            )
            sequences.add(seq)
            self.reservations[seq] = reservation
            require(
                type(reservation["after_sequence"]) is int
                and 0 <= reservation["after_sequence"] <= len(prior)
                and reservation["after_sequence"] < seq,
                "Invalid preparation prefix",
            )
            require(
                type(reservation["prepared_at_ms"]) is int
                and reservation["prepared_at_ms"] >= preparation_floor(reservation, prior),
                "Claimed preparation precedes previous beacon",
            )
            requested = reservation["requested_at_ms"]
            require(
                (requested is None and not completed)
                or (
                    type(requested) is int
                    and requested
                    >= max(
                        reservation["prepared_at_ms"],
                        preparation_floor({"after_sequence": len(prior)}, prior),
                    )
                ),
                "Invalid claimed roll request time",
            )
            if completed:
                draw_requested, draw_completed = (
                    reservation["draw_requested_at_ms"],
                    reservation["draw_completed_at_ms"],
                )
                require(
                    type(draw_requested) is int
                    and type(draw_completed) is int
                    and reservation["prepared_at_ms"] <= draw_requested <= draw_completed,
                    "Invalid claimed draw timing",
                )
            else:
                require(
                    "draw_requested_at_ms" not in reservation
                    and "draw_completed_at_ms" not in reservation,
                    "Unrevealed reservation contains draw timing",
                )
            config = Configuration.model_validate(configuration(self.data["room"], reservation))
            if reservation["commitment"] is None:
                require(
                    not completed and requested is None and reservation["observed_at_ms"] is None,
                    "Missing commitment",
                )
                return None
            before = DiceSession.model_validate(reservation["commitment"])
            verify_commitments(before, ready=False)
            require(
                before.status == "committed" and before.configuration == config,
                "Incorrect pre-beacon dice commitment",
            )
            receipt = before.dice[0].receipt
            if completed:
                require(draw_requested >= receipt.scheduled_at_ms, "Draw requested before beacon")
            observed = reservation["observed_at_ms"]
            require(
                type(observed) is int
                and reservation["prepared_at_ms"]
                <= before.allocation.selection.selected_at_ms
                <= receipt.committed_at_ms
                <= observed
                < receipt.scheduled_at_ms,
                "Missing or late claimed Parchis receipt observation",
            )
            if "opening_round" not in reservation and requested is not None:
                require(observed <= requested, "Personal die committed after reveal request")
            require(
                receipt.public_key not in keys and receipt.id not in ids,
                "Rolls must have independent randomness sessions",
            )
            keys.add(receipt.public_key)
            ids.add(receipt.id)
            self.commitments[seq] = before
            if completed:
                session = DiceSession.model_validate(actual)
                verify_commitments(session)
                match_manifest(before, session)
                return session
            return None

        def finish_group(reservations):
            require(
                all(p["group"] == reservations[0]["group"] for p in reservations),
                "Opening batch group differs",
            )
            if len(reservations) > 1:
                require(
                    len({p["requested_at_ms"] for p in reservations}) == 1,
                    "Opening rolls must be requested together",
                )
            committed = [p for p in reservations if p["commitment"] is not None]
            if committed:
                require(
                    len({p["commitment"]["allocation"]["id"] for p in committed}) == 1,
                    "Opening batch allocation differs",
                )
                times = [
                    p["commitment"]["dice"][0]["receipt"]["scheduled_at_ms"] for p in committed
                ]
                require(
                    max(p["observed_at_ms"] for p in committed) < min(times)
                    and max(p["prepared_at_ms"] for p in reservations) < min(times),
                    "All opening commitments must precede the earliest beacon",
                )
            if any(p["requested_at_ms"] is not None for p in reservations):
                require(len(committed) == len(reservations), "Requested batch is not committed")

        for pos, event in enumerate(self.data["events"]):
            require(event["type"] in ("roll", "move"), f"Event {pos + 1}: unknown action")
            require(event["color"] in self.colors, "Unknown player")
        for group in roll_groups(self.data["events"]):
            reservations = []
            for pos, event in group:
                reservation = event["reservation"]
                require(
                    reservation["color"] == event["color"]
                    and reservation["index"] == event["index"],
                    "Roll reservation mismatch",
                )
                self.sessions[pos] = validate(reservation, True, event["session"])
                reservations.append(reservation)
            finish_group(reservations)
            prior.extend(reservations)
        unused = self.data["unused"]
        require(
            unused is None
            or (
                self.data["game"]["phase"] == "finished"
                and self.data["pending"] is None
                and isinstance(unused, list)
                and len(unused) == LOOKAHEAD
                and all(p["requested_at_ms"] is None for p in unused)
            ),
            "Only a winning move may leave an unused reservation",
        )
        pending = pending_items(self.data["pending"]) + pending_items(unused)
        for reservation in pending:
            validate(reservation, False)
        if pending and "opening_round" in pending[0]:
            finish_group(pending)
        else:
            require(
                all(p["requested_at_ms"] is None for p in pending[1:]),
                "Future die requested out of turn",
            )

    def verify_observation(self):
        observed = self.observed
        require(observed["room"] == self.data["room"], "Observation belongs to another room")
        if observed["format"] == "parchis-observations-v1":
            records = observed["observations"]
        else:
            require(observed["format"] == self.format, "Observation belongs to another format")
            records = [
                p
                for p in pending_items(observed["pending"]) + pending_items(observed["unused"])
                if p["commitment"] is not None
            ]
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
                and type(event["roll_sequence"]) is int
                and event["roll_sequence"] == sum(self.counters.values()) + 1,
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
            example["sequence"] = event["roll_sequence"]
            example["reservation_sequence"] = event["reservation"]["sequence"]
            self.examples[pos] = example
            self.counters[color] = index
            self.faces[pos] = actual
            self.face_counts[color][face_index] += 1

    def replay(self):
        game = rules.new_game(self.colors)
        counters = dict.fromkeys(self.colors, 0)
        history = ZERO_HISTORY

        opening = []
        expected_normal = []
        decision_floor = 0

        def check_identity(reservation, expected):
            require(
                all(
                    type(reservation.get(k)) is type(v) and reservation[k] == v
                    for k, v in expected.items()
                )
                and ("opening_round" in reservation) == ("opening_round" in expected),
                "Commitment does not bind confirmed game history",
            )

        for pos, event in enumerate(self.data["events"]):
            color = event["color"]
            require(color == game["turn"], f"Event {pos + 1}: action taken out of turn")
            if event["type"] == "roll":
                require(event["purpose"] == game["phase"], "Incorrect roll purpose")
                if game["phase"] == "opening":
                    if not opening:
                        opening = opening_identities(self.data["room"], game, counters, history)
                    expected = opening.pop(0)
                else:
                    require(not opening, "Incomplete opening batch")
                    require(len(expected_normal) == LOOKAHEAD, "Missing prefetched dice")
                    expected = expected_normal.pop(0)
                    require(
                        expected["color"] == color and expected["index"] == counters[color] + 1,
                        "Prefetched die belongs to a different turn",
                    )
                    following = self.reservations[expected_normal[0]["sequence"]]
                    require(
                        following["observed_at_ms"] is not None
                        and following["observed_at_ms"] <= event["reservation"]["requested_at_ms"],
                        "Following die not committed before reveal request",
                    )
                check_identity(event["reservation"], expected)
                require(game["phase"] in ("opening", "roll"), "Roll before final movement decision")
                rules.apply_roll(game, self.faces[pos])
                counters[color] += 1
                reservation = event["reservation"]
                decision_floor = max(
                    reservation["requested_at_ms"],
                    reservation["draw_completed_at_ms"],
                    decision_floor,
                )
            else:
                automatic = event.get("automatic", False)
                bot = event.get("bot", False)
                require(type(automatic) is bool, "Invalid automatic move flag")
                require(type(bot) is bool and not (bot and automatic), "Invalid bot move flag")
                decision_floor = check_move_automation(self.data, event, decision_floor)
                if event.get("bot_reason") == "timeout":
                    require(rules.forced_piece(game) is None, "Timeout used for a forced move")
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
            if event["type"] == "roll" and game["phase"] in ("move", "roll"):
                expected_normal = normal_queue(
                    self.data["room"], game, counters, history, expected_normal
                )
        require(
            canonical(game) == canonical(self.data["game"]), "Final game state differs from replay"
        )
        require(rules.forced_piece(game) is None, "Export ends before a mandatory automatic move")
        require(not opening, "Incomplete opening batch")
        pending = self.data["pending"]
        if game["phase"] == "opening":
            expected = opening_identities(self.data["room"], game, counters, history)
            require(
                isinstance(pending, list) and len(pending) == len(expected),
                "Incorrect opening batch",
            )
            for reservation, identity in zip(pending, expected, strict=True):
                check_identity(reservation, identity)
        else:
            remaining = pending if game["phase"] in ("roll", "move") else self.data["unused"]
            require(
                isinstance(remaining, list) and len(remaining) == len(expected_normal) == LOOKAHEAD,
                "Missing prefetched dice",
            )
            for reservation, identity in zip(remaining, expected_normal, strict=True):
                check_identity(reservation, identity)
            if remaining[0]["requested_at_ms"] is not None:
                require(
                    remaining[1]["observed_at_ms"] is not None
                    and remaining[1]["observed_at_ms"] <= remaining[0]["requested_at_ms"],
                    "Following die not committed before reveal request",
                )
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
            evidence.beacons[(receipt.chain_hash, session.round)].setdefault("rolls", []).append(
                {
                    "color": event["color"],
                    "sequence": event["roll_sequence"],
                    "reservation_sequence": reservation["sequence"],
                    "index": event["index"],
                    "value": event["value"],
                    "binding": reservation["binding"],
                    "allocation": reservation["commitment"]["allocation"],
                    "session_id": session.id,
                    "receipt_id": receipt.id,
                    "public_key": receipt.public_key,
                    "prepared_at_ms": reservation["prepared_at_ms"],
                    "observed_at_ms": reservation["observed_at_ms"],
                    "requested_at_ms": reservation["requested_at_ms"],
                    "draw_requested_at_ms": reservation["draw_requested_at_ms"],
                    "draw_completed_at_ms": reservation["draw_completed_at_ms"],
                    "independently_matched": reservation["sequence"] in self.observed_sequences,
                    "proof_path": self.examples[pos]["proof_path"],
                }
            )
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
            "pending": any(
                p["requested_at_ms"] is not None for p in pending_items(self.data["pending"])
            ),
        }
