"""Audit an ordered history of any VerifDices session, without game rules."""

from verifaudit.dice import (
    DiceSession,
    Roll,
    match_manifest,
    verify_anchors,
    verify_commitments,
    verify_roll,
)
from verifaudit.document import MAX_EVENTS
from verifaudit.evidence import Evidence, roll_examples
from verifaudit.statistics import dice_statistics


class VerifDicesAudit:
    format = "verifdices-audit-v2"
    scope = "dice"

    def __init__(self, data, observed=None):
        self.data = data
        self.observed = observed
        self.pending = False
        self.completed_rolls = 0
        self.examples = {}

    def validate_format(self):
        self.session = DiceSession.model_validate(self.data["session"])
        if not isinstance(self.data["rolls"], list) or len(self.data["rolls"]) > MAX_EVENTS:
            raise ValueError("Invalid or excessively long roll history")
        self.configurations = {
            f"die-{position + 1}": faces
            for position, faces in enumerate(self.session.configuration.dice)
        }
        self.counts = {
            identifier: [0] * len(faces) for identifier, faces in self.configurations.items()
        }

    def verify_commitments(self):
        verify_commitments(self.session)

    def verify_observation(self):
        # The optional snapshot is the original VerifDices manifest, as saved
        # from the create-session endpoint, or an audit envelope.
        snapshot = self.observed
        if snapshot.get("format") == self.format:
            snapshot = snapshot["session"]
        observed = DiceSession.model_validate(snapshot)
        match_manifest(observed, self.session)

    def verify_beacons(self):
        verify_anchors(self.session)

    def verify_rolls(self):
        for index, value in enumerate(self.data["rolls"], start=1):
            if self.pending:
                raise ValueError("Roll after pending action")
            roll = Roll.model_validate(value)
            indices = verify_roll(self.session, roll, index)
            if roll.status == "pending":
                self.pending = True
                continue
            if not self.examples:
                self.examples = roll_examples(roll, f"/rolls/{index - 1}")
            self.completed_rolls += 1
            for identifier, face_index in zip(self.configurations, indices, strict=True):
                self.counts[identifier][face_index] += 1

    def summary(self):
        stats = dice_statistics(self.configurations, self.counts)
        for pos, die in enumerate(stats["dice"], start=1):
            die["label"] = f"Die {pos}"
        evidence = Evidence()
        for position, identifier in enumerate(self.configurations):
            evidence.add(
                identifier,
                self.session,
                position,
                self.completed_rolls,
                self.examples.get(position),
            )
        return {
            "evidence": evidence.summary(),
            "session": self.session.id,
            "rolls": {identifier: self.completed_rolls for identifier in self.configurations},
            "roll_count": self.completed_rolls,
            "statistics": stats,
            "pending": self.pending,
            "complete": False,  # VerifDices has no application/game ending.
        }
