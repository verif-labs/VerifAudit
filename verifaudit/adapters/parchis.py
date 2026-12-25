"""Public verifier for parchis-audit-v2, with no private service dependency."""

import json
import re

from verifaudit.adapters import parchis_rules as rules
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


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def configuration(room, color):
    return {"context": f"parchis:v1:{room}:{color}", "dice": [FACES]}


def session_id(config):
    return configuration_id(Configuration.model_validate(config))


class ParchisAudit:
    format = "parchis-audit-v2"
    scope = "game"

    def __init__(self, data, observed=None):
        self.data = data
        self.observed = observed
        self.sessions = {}
        self.faces = {}
        self.counters = {}
        self.face_counts = {}
        self.examples = {}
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
            config = Configuration.model_validate(configuration(self.data["room"], color))
            session = DiceSession.model_validate(self.data["sessions"][color])
            before = DiceSession.model_validate(self.data["commitments"][color])
            require(session.configuration == config, "Incorrect dice configuration for Parchis")
            verify_commitments(session)
            match_manifest(before, session)
            receipt = session.dice[0].receipt
            require(
                receipt.public_key not in keys and receipt.id not in ids,
                "Player dice are not independent",
            )
            keys.add(receipt.public_key)
            ids.add(receipt.id)
            self.sessions[color] = session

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
                DiceSession.model_validate(observed["commitments"][color]),
                self.sessions[color],
            )

    def verify_beacons(self):
        for session in self.sessions.values():
            verify_anchors(session)

    def verify_rolls(self):
        self.counters = dict.fromkeys(self.colors, 0)
        self.configurations = {
            color: self.sessions[color].configuration.dice[0] for color in self.colors
        }
        self.face_counts = {color: [0] * len(faces) for color, faces in self.configurations.items()}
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
            roll = Roll.model_validate(event["proof"])
            require(roll.status == "complete", "Roll is not complete")
            (face_index,) = verify_roll(self.sessions[color], roll, index)
            actual = self.configurations[color][face_index]
            require(
                type(event["value"]) is int and actual == event["value"],
                f"{color}: reported face differs from cryptographic result",
            )
            if color not in self.examples:
                self.examples[color] = roll_examples(roll, f"/events/{pos}/proof")[0]
            self.counters[color] = index
            self.faces[pos] = actual
            self.face_counts[color][face_index] += 1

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
                bot = event.get("bot", False)
                require(type(bot) is bool and not (bot and automatic), "Invalid bot move flag")
                if bot:
                    require(event["piece"] == rules.bot_piece(game), "Incorrect bot move")
                else:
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
        stats = dice_statistics(self.configurations, self.face_counts)
        for die in stats["dice"]:
            die["color"] = die["id"]
        evidence = Evidence()
        for color in self.colors:
            evidence.add(
                color, self.sessions[color], 0, self.counters[color], self.examples.get(color)
            )
        return {
            "evidence": evidence.summary(),
            "room": self.data["room"],
            "rolls": self.counters,
            "statistics": stats,
            "roll_count": sum(self.counters.values()),
            "players": [{"color": p["color"], "name": p["name"]} for p in self.data["players"]],
            "winner": self.game["winner"],
            "complete": self.game["phase"] == "finished",
            "pending": self.data["pending"] is not None,
        }
