"""Public evidence derived exclusively from successfully verified protocol objects."""

from verifcrypto.drand import CHAIN_HASH, PERIOD_MS, PUBLIC_KEY, SCHEME, round_time_ms

from verifaudit.dice import DiceSession, Roll

BASE_URL = f"https://api.drand.sh/{CHAIN_HASH}"
MIRROR_URL = f"https://drand.cloudflare.com/{CHAIN_HASH}"


def roll_examples(roll: Roll, path: str) -> dict:
    """One complete verified draw per die, linked to its exact location in the export."""
    return {
        entry.position: {
            "index": roll.roll,
            "face": roll.result[entry.position],
            "face_index": entry.proof.result,
            "min": entry.proof.request.min,
            "max": entry.proof.request.max,
            "vrf_output": entry.proof.vrf_output,
            "vrf_proof": entry.proof.vrf_proof,
            "proof_path": f"{path}/proofs/{offset}/proof",
        }
        for offset, entry in enumerate(roll.proofs)
    }


class Evidence:
    """Summarize anchors and sample proofs without duplicating whole audit histories."""

    def __init__(self):
        self.beacons = {}
        self.dice = []
        self._by_id = {}

    def add(
        self,
        identifier: str,
        session: DiceSession,
        position: int,
        completed: int,
        example: dict | None,
    ):
        die = session.dice[position]
        anchor = die.anchor
        beacon = anchor.beacon
        if beacon.round not in self.beacons:
            self.beacons[beacon.round] = {
                **beacon.model_dump(),
                "scheduled_at_ms": round_time_ms(beacon.round),
                "url": f"{BASE_URL}/public/{beacon.round}",
                "mirror_url": f"{MIRROR_URL}/public/{beacon.round}",
                "dice": [],
                "verified_outcomes": 0,
            }
        record = self.beacons[beacon.round]
        record["dice"].append(identifier)
        record["verified_outcomes"] += completed
        if identifier in self._by_id:
            group = self._by_id[identifier]
            group["verified_outcomes"] += completed
            group["rounds"].append(beacon.round)
            return
        entry = {
            "id": identifier,
            "position": position,
            "session_id": session.id,
            "receipt_id": anchor.receipt.id,
            "public_key": anchor.receipt.public_key,
            "algorithm": anchor.receipt.algorithm,
            "round": beacon.round,
            "rounds": [beacon.round],
            "face_positions": len(session.configuration.dice[position]),
            "verified_outcomes": completed,
            "example": example,
        }
        self.dice.append(entry)
        self._by_id[identifier] = entry

    def summary(self):
        return {
            "chain": {
                "name": "Quicknet",
                "hash": CHAIN_HASH,
                "public_key": PUBLIC_KEY,
                "scheme": SCHEME,
                "period_ms": PERIOD_MS,
                "info_url": f"{BASE_URL}/info",
                "documentation_url": "https://docs.drand.love/developer/",
                "website_url": "https://drand.love/",
            },
            "beacons": sorted(self.beacons.values(), key=lambda record: record["round"]),
            "dice": self.dice,
        }
