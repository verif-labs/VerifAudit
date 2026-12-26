"""Public evidence derived exclusively from successfully verified protocol objects."""

from verifcrypto.drand import CHAIN_HASH, chain_info, round_time_ms

from verifaudit.dice import DiceSession, Roll


def network_metadata(chain_hash):
    return {
        **chain_info(chain_hash),
        "info_url": f"https://api.drand.sh/{chain_hash}/info",
        "documentation_url": "https://docs.drand.love/developer/",
        "website_url": "https://drand.love/",
    }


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
        chain = anchor.receipt.chain_hash
        key = (chain, beacon.round)
        if key not in self.beacons:
            self.beacons[key] = {
                **beacon.model_dump(),
                "chain_hash": chain,
                "network": chain_info(chain)["name"],
                "scheduled_at_ms": round_time_ms(beacon.round, chain),
                "url": f"https://api.drand.sh/{chain}/public/{beacon.round}",
                "mirror_url": f"https://drand.cloudflare.com/{chain}/public/{beacon.round}",
                "dice": [],
                "verified_outcomes": 0,
            }
        record = self.beacons[key]
        record["dice"].append(identifier)
        record["verified_outcomes"] += completed
        if identifier in self._by_id:
            group = self._by_id[identifier]
            group["verified_outcomes"] += completed
            group["rounds"].append(beacon.round)
            group["beacons"].append({"chain_hash": chain, "round": beacon.round})
            return
        entry = {
            "id": identifier,
            "position": position,
            "session_id": session.id,
            "allocation": session.allocation.model_dump(),
            "receipt_id": anchor.receipt.id,
            "public_key": anchor.receipt.public_key,
            "algorithm": anchor.receipt.algorithm,
            "round": beacon.round,
            "chain_hash": chain,
            "network": chain_info(chain)["name"],
            "rounds": [beacon.round],
            "beacons": [{"chain_hash": chain, "round": beacon.round}],
            "face_positions": len(session.configuration.dice[position]),
            "verified_outcomes": completed,
            "example": example,
        }
        self.dice.append(entry)
        self._by_id[identifier] = entry

    def summary(self):
        chains = [network_metadata(chain) for chain in sorted({key[0] for key in self.beacons})]
        return {
            "chain": chains[0] if chains else network_metadata(CHAIN_HASH),
            "chains": chains,
            "beacons": sorted(self.beacons.values(), key=lambda record: record["scheduled_at_ms"]),
            "dice": self.dice,
        }
