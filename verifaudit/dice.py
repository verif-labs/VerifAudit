"""VerifDices v2 public wire protocol: models and independent proof validation."""

import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator
from verifcrypto.allocation import GROUP_PATTERN, Allocation, AutomaticSessionRequest
from verifcrypto.drand import MAX_SAFE_INTEGER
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

ALGORITHM = "verifdices-faces-v2"
MAX_DICE = 16
MAX_FACES = 256
MAX_CONFIG_BYTES = 65536
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Faces = Annotated[list[JsonValue], Field(min_length=1, max_length=MAX_FACES)]


def canonical(value) -> bytes:
    return json.dumps(
        value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")


def validate_face(value, depth=0):
    # Restrict JSON numbers to interoperable safe integers. Strings can encode decimals.
    if depth > 8:
        raise ValueError("Face nesting exceeds eight levels")
    if type(value) is int and not -MAX_SAFE_INTEGER <= value <= MAX_SAFE_INTEGER:
        raise ValueError("Face integer outside safe integer range")
    if isinstance(value, float):
        raise ValueError("Face numbers must be safe integers; use strings for decimals")
    if isinstance(value, str):
        value.encode("utf-8")  # Reject isolated surrogate code points.
    if isinstance(value, list):
        for item in value:
            validate_face(item, depth + 1)
    if isinstance(value, dict):
        for key, item in value.items():
            key.encode("utf-8")
            validate_face(item, depth + 1)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Configuration(StrictModel):
    context: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,159}$")
    dice: list[Faces] = Field(min_length=1, max_length=MAX_DICE)
    group: str | None = Field(default=None, pattern=GROUP_PATTERN)

    @model_validator(mode="after")
    def check_faces(self):
        for dice in self.dice:
            for face in dice:
                validate_face(face)
        if len(canonical(self.model_dump())) > MAX_CONFIG_BYTES:
            raise ValueError("Configuration exceeds 64 KiB")
        return self


def configuration_id(configuration: Configuration) -> str:
    return hashlib.sha256(
        canonical({"algorithm": ALGORITHM, **configuration.model_dump(exclude_none=True)})
    ).hexdigest()


def upstream_context(session_id: str, position: int) -> str:
    return f"verifdices:v2:{session_id}:{position}"


class DieState(StrictModel):
    position: int = Field(ge=0, lt=MAX_DICE)
    receipt: SessionReceipt | None = None
    observed_at_ms: int | None = None
    anchor: SessionAnchor | None = None


class DiceSession(StrictModel):
    id: Digest
    algorithm: Literal["verifdices-faces-v2"]
    configuration: Configuration
    round: int | None = Field(ge=1, le=MAX_SAFE_INTEGER)
    allocation: Allocation | None = None
    status: Literal["committing", "committed", "ready"]
    dice: list[DieState]


class DieProof(StrictModel):
    position: int = Field(ge=0, lt=MAX_DICE)
    proof: SessionDrawProof


class Roll(StrictModel):
    session_id: Digest
    roll: int = Field(ge=1, le=MAX_SAFE_INTEGER)
    status: Literal["pending", "complete"]
    result: list[JsonValue] | None = None
    proofs: list[DieProof]


def allocation_group(configuration: Configuration) -> str:
    return configuration.group or f"verifdices:{configuration_id(configuration)}"


def automatic_request(session: DiceSession, position: int) -> AutomaticSessionRequest:
    return AutomaticSessionRequest(
        group=allocation_group(session.configuration),
        context=upstream_context(session.id, position),
    )


def expected_request(session: DiceSession, position: int) -> SessionRequest:
    allocation = session.allocation
    if allocation is None or allocation.group != allocation_group(session.configuration):
        raise ValueError("Missing or incorrect allocation group")
    if allocation.selection.round != session.round:
        raise ValueError("Manifest round differs from allocated round")
    return allocation.request(upstream_context(session.id, position))


def expected_draw(session: DiceSession, position: int, index: int) -> SessionDrawRequest:
    return SessionDrawRequest(index=index, min=0, max=len(session.configuration.dice[position]) - 1)


def verify_commitments(session: DiceSession, *, ready: bool = True):
    """Check all independent receipts and the committed configuration."""
    if session.id != configuration_id(session.configuration):
        raise ValueError("Invalid dice configuration commitment")
    if [die.position for die in session.dice] != list(range(len(session.configuration.dice))):
        raise ValueError("Invalid die positions")
    receipts, keys = set(), set()
    for die in session.dice:
        if die.receipt is None:
            raise ValueError("Missing die receipt")
        verify_session_receipt(die.receipt)
        if die.receipt.request != expected_request(session, die.position):
            raise ValueError("Die receipt does not match configuration and round")
        if die.receipt.committed_at_ms < session.allocation.selection.selected_at_ms:
            raise ValueError("Receipt predates deterministic beacon selection")
        if die.receipt.id in receipts or die.receipt.public_key in keys:
            raise ValueError("Dice must have independent VerifRand sessions and keys")
        receipts.add(die.receipt.id)
        keys.add(die.receipt.public_key)
        if die.observed_at_ms is None or not 0 <= die.observed_at_ms < die.receipt.scheduled_at_ms:
            raise ValueError("Missing or late claimed receipt observation")
        if die.anchor and die.anchor.receipt != die.receipt:
            raise ValueError("Anchor receipt differs from committed receipt")
    status = "ready" if all(die.anchor for die in session.dice) else "committed"
    if session.status != status or (ready and status != "ready"):
        raise ValueError("Invalid or unready session status")


def match_manifest(before: DiceSession, after: DiceSession):
    """Match an independently retained (possibly partially anchored) manifest."""
    verify_commitments(before, ready=False)
    if (
        before.id != after.id
        or before.round != after.round
        or before.allocation != after.allocation
        or canonical(before.configuration.model_dump())
        != canonical(after.configuration.model_dump())
    ):
        raise ValueError("Session configuration or round changed")
    for previous, actual in zip(before.dice, after.dice, strict=True):
        if previous.receipt != actual.receipt or previous.observed_at_ms != actual.observed_at_ms:
            raise ValueError("Die receipt changed")
        if previous.anchor and actual.anchor != previous.anchor:
            raise ValueError("Die anchor changed")


def verify_anchors(session: DiceSession):
    for die in session.dice:
        if die.anchor is None:
            raise ValueError("Die has no anchor")
        verify_session_anchor(die.anchor, die.receipt)


def verify_roll(session: DiceSession, roll: Roll, expected_index: int):
    """Return verified indices, including those in a pending roll (if any).

    Call only after validating the manifest and anchors. Pending proofs must
    also be valid, but callers must not count them as completed outcomes.
    """
    if session.status != "ready" or roll.session_id != session.id or roll.roll != expected_index:
        raise ValueError("Wrong roll session, index or status")
    positions = [die.position for die in roll.proofs]
    if positions != sorted(set(positions)) or any(p >= len(session.dice) for p in positions):
        raise ValueError("Invalid or duplicate proof position")
    if roll.status == "complete":
        if positions != list(range(len(session.dice))):
            raise ValueError("Roll must contain exactly one proof per configured die")
    elif roll.result is not None or len(positions) == len(session.dice):
        raise ValueError("Invalid pending roll")
    indices = [
        verify_session_proof(
            entry.proof,
            session.dice[entry.position].anchor,
            expected_draw(session, entry.position, expected_index),
        )
        for entry in roll.proofs
    ]
    if roll.status == "complete":
        faces = [
            session.configuration.dice[p][index]
            for p, index in zip(positions, indices, strict=True)
        ]
        if canonical(faces) != canonical(roll.result):
            raise ValueError("Reported faces differ from verified results")
    return indices
