"""Deterministic Spanish Parchís rules. No network, UI or randomness."""

from __future__ import annotations

COLORS = ("yellow", "blue", "red", "green")
START = dict(zip(COLORS, (5, 22, 39, 56), strict=True))
SAFE = frozenset((5, 12, 17, 22, 29, 34, 39, 46, 51, 56, 63, 68))
HOME, LAST_TRACK, GOAL = -1, 63, 71


class RuleError(ValueError):
    pass


def seats(count: int) -> list[str]:
    if count == 2:
        return ["yellow", "red"]
    if count in (3, 4):
        return list(COLORS[:count])
    raise RuleError("Se necesitan entre 2 y 4 jugadores")


def new_game(colors: list[str]) -> dict:
    return {
        "colors": colors,
        "positions": {c: [0] + [HOME] * 3 for c in colors},
        "arrivals": {c: [0] * 4 for c in colors},
        "tick": 0,
        "phase": "opening",
        "turn": colors[0],
        "opening_round": 1,
        "candidates": colors[:],
        "opening_results": {},
        "six_streak": 0,
        "last_moved": None,
        "last_roll": None,
        "steps": None,
        "action": None,
        "winner": None,
        "notes": [],
    }


def location(color: str, progress: int) -> tuple | None:
    if 0 <= progress <= LAST_TRACK:
        return ("track", (START[color] - 1 + progress) % 68 + 1)
    if LAST_TRACK < progress < GOAL:
        return (color, progress - LAST_TRACK)
    return None


def occupants(game: dict, cell: tuple) -> list[tuple[str, int]]:
    return [
        (color, i)
        for color, positions in game["positions"].items()
        for i, pos in enumerate(positions)
        if location(color, pos) == cell
    ]


def barrier(game: dict, cell: tuple) -> bool:
    people = occupants(game, cell)
    return len(people) == 2 and people[0][0] == people[1][0]


def destination(game: dict, color: str, piece: int, steps: int, exit_home=False) -> dict | None:
    pos = game["positions"][color][piece]
    if exit_home:
        if pos != HOME:
            return None
        cell = ("track", START[color])
        people = occupants(game, cell)
        enemies = [p for p in people if p[0] != color]
        if len(people) == 2 and not enemies:
            return None
        # A full exit is the sole exception to safe-square capture.
        victim = (
            max(enemies, key=lambda p: game["arrivals"][p[0]][p[1]]) if len(people) == 2 else None
        )
        return {"piece": piece, "to": 0, "capture": list(victim) if victim else None}
    if pos == HOME or pos == GOAL or pos + steps > GOAL:
        return None
    target = pos + steps
    for progress in range(pos + 1, target + 1):
        cell = location(color, progress)
        if cell and barrier(game, cell):
            return None
    cell = location(color, target)
    victim = None
    if cell:
        people = occupants(game, cell)
        if len(people) >= 2:
            return None
        if people and people[0][0] != color and cell[0] == "track" and cell[1] not in SAFE:
            victim = list(people[0])
    return {"piece": piece, "to": target, "capture": victim}


def barrier_breaking_moves(game: dict, moves: list[dict]) -> list[dict]:
    """Legal moves that open a barrier on a regular roll of six."""
    if not moves or game["action"] != "dice" or game["last_roll"]["value"] != 6:
        return []
    color = game["turn"]
    positions = game["positions"][color]
    return [
        move
        for move in moves
        if (cell := location(color, positions[move["piece"]])) and barrier(game, cell)
    ]


def legal_moves(game: dict) -> list[dict]:
    if game["phase"] != "move":
        return []
    color = game["turn"]
    steps = game["steps"]
    raw = game["last_roll"]["value"]
    if game["action"] == "dice" and raw == 5:
        exits = [destination(game, color, i, 5, True) for i in range(4)]
        if any(exits):
            return [m for m in exits if m is not None]
    moves = [destination(game, color, i, steps) for i in range(4)]
    moves = [m for m in moves if m is not None]
    return barrier_breaking_moves(game, moves) or moves


def forced_piece(game: dict) -> int | None:
    """Return the move to perform automatically, if any.

    Pieces at the same progress have equivalent moves, including pieces at
    home. Pick the lowest-index legal piece when there is only one possible
    origin, or when a six requires opening a barrier. Otherwise let the player
    choose between distinct origins.
    """
    moves = legal_moves(game)
    if not moves:
        return None
    positions = game["positions"][game["turn"]]
    if len({positions[move["piece"]] for move in moves}) == 1:
        return min(move["piece"] for move in moves)
    if breaking := barrier_breaking_moves(game, moves):
        return min(move["piece"] for move in breaking)
    return None


def protected(color: str, progress: int) -> bool:
    """Track safes, the private final corridor and goal are protected."""
    cell = location(color, progress)
    return progress == GOAL or (cell is not None and (cell[0] != "track" or cell[1] in SAFE))


def bot_piece(game: dict) -> int | None:
    """Choose a legal move, without using any additional randomness."""
    moves = legal_moves(game)
    if not moves:
        return None
    color = game["turn"]
    positions = game["positions"][color]

    def priority(move: dict) -> tuple[int, int, int]:
        piece = move["piece"]
        origin = positions[piece]
        if move["capture"]:
            rank = 3
        elif protected(color, move["to"]):
            rank = 2
        elif not protected(color, origin):
            rank = 1
        else:
            rank = 0
        # If every legal piece is protected and none can reach safety or
        # capture, expose the least advanced one instead.
        # The lowest piece index breaks exact ties.
        return rank, origin if rank else -origin, -piece

    return max(moves, key=priority)["piece"]


def advance_turn(game: dict) -> None:
    color = game["turn"]
    if game["last_roll"]["value"] != 6:
        colors = game["colors"]
        game["turn"] = colors[(colors.index(color) + 1) % len(colors)]
        game["six_streak"] = 0
        game["last_moved"] = None
    game.update(phase="roll", steps=None, action=None)


def pass_turn(game: dict) -> None:
    colors = game["colors"]
    game.update(
        phase="roll",
        turn=colors[(colors.index(game["turn"]) + 1) % len(colors)],
        six_streak=0,
        last_moved=None,
        steps=None,
        action=None,
    )


def begin_move(game: dict, steps: int, action: str) -> None:
    game.update(phase="move", steps=steps, action=action)
    if not legal_moves(game):
        game["notes"].append("Sin movimiento legal")
        if action == "dice":
            game["last_moved"] = None
        advance_turn(game)


def apply_roll(game: dict, value: int) -> None:
    if game["phase"] not in ("roll", "opening") or type(value) is not int or not 1 <= value <= 6:
        raise RuleError("Tirada no permitida")
    color = game["turn"]
    game["last_roll"] = {"color": color, "value": value}
    game["notes"] = []
    if game["phase"] == "opening":
        results = game["opening_results"]
        results[color] = value
        remaining = [c for c in game["candidates"] if c not in results]
        if remaining:
            game["turn"] = remaining[0]
            return
        high = max(results.values())
        tied = [c for c in game["candidates"] if results[c] == high]
        if len(tied) > 1:
            game["candidates"] = tied
            game["opening_results"] = {}
            game["opening_round"] += 1
            game["turn"] = tied[0]
            game["notes"].append("Empate: repiten los jugadores empatados")
        else:
            game.update(phase="roll", turn=tied[0], starter=tied[0])
            game["notes"].append("Comienza la partida")
        return
    if value == 6:
        game["six_streak"] += 1
        if game["six_streak"] == 3:
            piece = game["last_moved"]
            if piece is not None and 0 <= game["positions"][color][piece] <= LAST_TRACK:
                game["positions"][color][piece] = HOME
                game["notes"].append("Tres seises: la última ficha vuelve a casa")
            else:
                game["notes"].append("Tres seises: turno perdido")
            pass_turn(game)
            return
    else:
        game["six_streak"] = 0
    steps = 7 if value == 6 and HOME not in game["positions"][color] else value
    begin_move(game, steps, "dice")


def apply_move(game: dict, piece: int) -> None:
    if type(piece) is not int:
        raise RuleError("Ficha no válida")
    move = next((move for move in legal_moves(game) if move["piece"] == piece), None)
    if move is None:
        raise RuleError("Movimiento no permitido")
    color = game["turn"]
    game["notes"] = []
    game["positions"][color][piece] = move["to"]
    game["tick"] += 1
    game["arrivals"][color][piece] = game["tick"]
    game["last_moved"] = piece
    if move["capture"]:
        enemy, target = move["capture"]
        game["positions"][enemy][target] = HOME
        game["notes"].append("¡Captura! Premio de 20")
        begin_move(game, 20, "capture")
    elif move["to"] == GOAL:
        if all(pos == GOAL for pos in game["positions"][color]):
            game.update(phase="finished", winner=color, steps=None, action=None)
            game["notes"].append("¡Partida ganada!")
        else:
            game["notes"].append("¡Ficha en meta! Premio de 10")
            begin_move(game, 10, "goal")
    else:
        advance_turn(game)
