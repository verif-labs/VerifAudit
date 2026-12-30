"""Independent double-six, four-seat VerifCards v1 verifier."""

import hashlib
import json
import re

from verifcrypto.protocol import DrawRequest, Proof, sample_integer, verify_proof, verify_receipt

from verifaudit.evidence import network_metadata

CARDS = [str(a) + str(b) for a in range(7) for b in range(a, 7)]
FIELDS = {"secret", "proof", "order", "moves", "result"}


def digest(*values):
    return hashlib.sha256(
        json.dumps(values, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class DominoAudit:
    format = "domino-audit-v1"
    scope = "game"

    def __init__(self, data, observed):
        self.data = data
        self.observed = observed

    def validate_format(self):
        d = self.data
        if (
            set(d) - {"format"} != FIELDS
            or not isinstance(d["secret"], str)
            or not re.fullmatch("[0-9a-f]{64}", d["secret"])
        ):
            raise ValueError("Invalid Domino audit")
        if d["proof"] is None:
            raise ValueError("Local demo: no VerifRand proof")
        if not isinstance(d["moves"], list) or not 1 <= len(d["moves"]) <= 112:
            raise ValueError("Invalid move count")
        if (
            not isinstance(d["order"], list)
            or len(d["order"]) != 28
            or not all(isinstance(c, str) for c in d["order"])
        ):
            raise ValueError("Expected 28 tile IDs")
        self.proof = Proof.model_validate(d["proof"])

    def verify_commitments(self):
        receipt = self.proof.receipt
        verify_receipt(receipt)
        commit = digest("cards-v1", CARDS, self.data["secret"])
        self.public = {"commit": commit, "round": receipt.request.round}
        expected = DrawRequest(
            context="cards-v1:" + commit, min=0, max=2**32 - 1, round=receipt.request.round
        )
        if receipt.request != expected:
            raise ValueError("Deck secret does not match the VerifRand request")

    def verify_observation(self):
        if self.observed != self.public or type(self.observed["round"]) is not int:
            raise ValueError("Saved commitment or round differs")

    def verify_beacons(self):
        verify_proof(self.proof)

    def verify_rolls(self):
        seed = bytes.fromhex(
            digest("shuffle-v1", self.public, self.data["secret"], self.proof.beacon.randomness)
        )
        self.seed = seed.hex()
        self.swaps = []
        order = CARDS.copy()
        for i in range(27, 0, -1):
            j = sample_integer(0, i, seed + i.to_bytes(8, "big"))
            self.swaps.append({"i": i, "j": j, "before": [order[i], order[j]]})
            order[i], order[j] = order[j], order[i]
        if order != self.data["order"]:
            raise ValueError("Tile order differs from the verified shuffle")
        self.hands = [order[i::4] for i in range(4)]

    def replay(self):
        turn = next(i for i, h in enumerate(self.hands) if "66" in h)
        self.turns = []
        ends = []
        passes = 0
        finished = False
        for n, move in enumerate(self.data["moves"], 1):
            error = f"Illegal move or pass at turn {n}"
            if finished or not isinstance(move, list) or len(move) != 3:
                raise ValueError(error)
            player, tile, side = move
            hand = self.hands[turn]
            if type(player) is not int or player != turn or not isinstance(tile, str):
                raise ValueError(error)
            options = (
                {"L": [], "R": ["66"]}
                if not ends
                else {
                    side: [c for c in hand if end in c]
                    for side, end in zip(("L", "R"), ends, strict=True)
                }
            )
            step = {
                "seat": turn,
                "tile": tile,
                "side": side,
                "before": hand.copy(),
                "ends": ends.copy(),
                "options": options,
            }
            if not tile:
                if side != "" or not ends or any(e in c for e in ends for c in hand):
                    raise ValueError(error)
                passes += 1
            else:
                if tile not in hand or side not in ("L", "R"):
                    raise ValueError(error)
                if not ends:
                    if (tile, side) != ("66", "R"):
                        raise ValueError(error)
                    ends = list(tile)
                else:
                    index = 0 if side == "L" else 1
                    if ends[index] not in tile:
                        raise ValueError(error)
                    ends[index] = tile[1 - tile.index(ends[index])]
                hand.remove(tile)
                passes = 0
            self.turns.append(
                {**step, "after": hand.copy(), "new_ends": ends.copy(), "passes": passes}
            )
            finished = not hand or passes == 4
            if not finished:
                turn = (turn + 1) % 4
        if not finished:
            raise ValueError("Hand is incomplete")
        scores = [sum(int(p) for c in h for p in c) for h in self.hands]
        winners = [turn] if passes != 4 else [i for i, x in enumerate(scores) if x == min(scores)]
        self.result = {"winners": winners, "scores": scores, "blocked": passes == 4}
        if json.dumps(self.result, sort_keys=True) != json.dumps(
            self.data["result"], sort_keys=True
        ):
            raise ValueError("Incorrect scores, winners or ending")

    def evidence(self):
        receipt = self.proof.receipt
        chain = network_metadata(receipt.chain_hash)
        path = f"{receipt.chain_hash}/public/{receipt.request.round}"
        return {
            "mode": "domino",
            "chain": chain,
            "beacons": [
                {
                    **self.proof.beacon.model_dump(),
                    "scheduled_at_ms": receipt.scheduled_at_ms,
                    "url": "https://api.drand.sh/" + path,
                    "mirror_url": "https://drand.cloudflare.com/" + path,
                }
            ],
            "receipt": receipt.model_dump(),
            "result": self.proof.result,
            "secret": self.data["secret"],
            "seed": self.seed,
            "swaps": self.swaps,
            "canonical": CARDS.copy(),
            "order": self.data["order"].copy(),
            "remaining": self.hands,
            "turns": self.turns,
        }

    def summary(self):
        return {
            "complete": True,
            "evidence": self.evidence(),
            "winner": self.result["winners"][0] if len(self.result["winners"]) == 1 else None,
            "domino": {
                **self.result,
                **self.public,
                "moves": len(self.data["moves"]),
                "passes": sum(not m[1] for m in self.data["moves"]),
            },
        }
