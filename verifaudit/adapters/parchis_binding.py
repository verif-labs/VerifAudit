"""Canonical v8 commitments to the exact confirmed game/history prefix."""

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


LOOKAHEAD = 2


def normal_queue(room, game, counters, history, retained=()):
    """Reserve each of the next two distinct players' next personal rolls.

    A six can put the same player back at the head. Never replace the
    following player's already committed reservation.
    """
    if game["phase"] not in ("roll", "move"):
        raise ValueError("Normal reservation requires a revealed result")
    colors = game["colors"]
    color = game["turn"]
    if game["phase"] == "move" and game["last_roll"]["value"] != 6:
        color = colors[(colors.index(color) + 1) % len(colors)]
    wanted = [colors[(colors.index(color) + i) % len(colors)] for i in range(LOOKAHEAD)]
    existing = {p["color"]: p for p in retained}
    if len(existing) != len(retained) or not existing.keys() <= set(wanted):
        raise ValueError("An existing reservation cannot be discarded")
    after = sum(counters.values())
    sequence = after + len(retained) + 1
    binding = binding_hash(game, history)
    queue = []
    for color in wanted:
        index = counters[color] + 1
        if color in existing:
            if existing[color]["index"] != index:
                raise ValueError("An existing reservation cannot be replaced")
            queue.append(existing[color])
            continue
        queue.append(
            {
                "color": color,
                "index": index,
                "sequence": sequence,
                "after_sequence": after,
                "binding": binding,
                "key": f"parchis:v8:{room}:{color}:{index}",
                "group": f"parchis:v8:{room}:{sequence}:{binding}",
            }
        )
        sequence += 1
    return queue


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
            "after_sequence": first - 1,
            "binding": binding,
            "key": f"parchis:v8:{room}:{first + offset}",
            "group": f"parchis:v8:{room}:{first}:{binding}",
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
        f"parchis:v8:{room}:{identity['color']}:{identity['index']}:"
        f"{identity['sequence']}:{identity['binding']}"
    )
    return {"context": context, "dice": [[1, 2, 3, 4, 5, 6]], "group": identity["group"]}


def preparation_floor(reservation, prior):
    """Only the revealed prefix at reservation time constrains its beacon."""
    return max(
        (
            max(
                p["requested_at_ms"],
                p["draw_completed_at_ms"],
                p["commitment"]["dice"][0]["receipt"]["scheduled_at_ms"],
            )
            for p in prior[: reservation["after_sequence"]]
        ),
        default=0,
    )
