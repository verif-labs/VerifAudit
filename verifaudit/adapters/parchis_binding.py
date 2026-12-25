"""Canonical v3 commitments to the exact confirmed game/history prefix."""

import hashlib
import json

ZERO_HISTORY = "0" * 64


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "ascii"
    )


def advance_history(previous, event):
    return hashlib.sha256(bytes.fromhex(previous) + canonical(event)).hexdigest()


def binding_hash(game, history):
    return hashlib.sha256(canonical({"game": game, "history": history})).hexdigest()


def roll_identity(room, game, counters, history):
    color = game["turn"]
    index = counters[color] + 1
    sequence = sum(counters.values()) + 1
    binding = binding_hash(game, history)
    return {
        "color": color,
        "index": index,
        "sequence": sequence,
        "binding": binding,
        "key": f"parchis:v3:{room}:{sequence}",
    }


def configuration(room, identity):
    context = (
        f"parchis:v3:{room}:{identity['color']}:{identity['index']}:"
        f"{identity['sequence']}:{identity['binding']}"
    )
    return {"context": context, "dice": [[1, 2, 3, 4, 5, 6]]}
