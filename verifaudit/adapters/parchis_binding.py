"""Canonical v5 commitments to the exact confirmed game/history prefix."""

import hashlib
import json

from verifcrypto.drand import PARCHIS_MARGIN_MS, BeaconSelection, select_beacon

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
        "key": f"parchis:v5:{room}:{sequence}",
    }


def pending_items(pending):
    return pending if isinstance(pending, list) else [pending] if pending is not None else []


def opening_identities(room, game, counters, history):
    """All candidates bind the same immutable prefix, BEFORE any opening result."""
    if game["phase"] != "opening" or game["opening_results"]:
        raise ValueError("Opening batch must start before any results")
    first = sum(counters.values()) + 1
    binding = binding_hash(game, history)
    return [
        {
            "color": color,
            "index": counters[color] + 1,
            "sequence": first + offset,
            "binding": binding,
            "key": f"parchis:v5:{room}:{first + offset}",
            "opening_round": game["opening_round"],
        }
        for offset, color in enumerate(game["candidates"])
    ]


def roll_groups(events):
    """Group consecutive opening rolls by the committed opening round.

    Replay independently enforces the exact candidate list and group size.
    """
    group = []
    for position, event in enumerate(events):
        if event["type"] != "roll":
            if group:
                yield group
                group = []
            continue
        opening = event["reservation"].get("opening_round")
        if group and (
            opening is None or group[0][1]["reservation"].get("opening_round") != opening
        ):
            yield group
            group = []
        group.append((position, event))
        if opening is None:
            yield group
            group = []
    if group:
        yield group


def configuration(room, identity):
    context = (
        f"parchis:v5:{room}:{identity['color']}:{identity['index']}:"
        f"{identity['sequence']}:{identity['binding']}"
    )
    return {"context": context, "dice": [[1, 2, 3, 4, 5, 6]], "target": identity["target"]}


def target_for(prepared_at_ms):
    return select_beacon(prepared_at_ms, PARCHIS_MARGIN_MS).model_dump()


def valid_target(reservation):
    try:
        target = BeaconSelection.model_validate(reservation["target"])
    except (ValueError, KeyError):
        return False
    return target.model_dump() == target_for(reservation["prepared_at_ms"])
