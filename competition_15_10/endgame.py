"""Partial table of certified forced wins. Unknown positions fall back to search."""
import json
from pathlib import Path
from functools import lru_cache
from time import monotonic
from core.rules import TIGER, TIGER_WIN_CAPTURE
from backend import dump_state, load_state
from hybrid import signature

FILE = Path(__file__).with_name("endgames.json")


def key(g):
    return signature(g._snapshot())


def tactics(g, attacker, left, limit):
    moves = g.legal_moves()
    if g.player != attacker:
        # Every defense must be checked. Try captures first to refute early.
        return sorted(moves, key=lambda m: m[0] != "eat")
    if attacker == TIGER:
        if g.captured + (left + 1)//2 <= TIGER_WIN_CAPTURE:
            moves = [m for m in moves if m[0] == "eat"]
        return sorted(moves, key=lambda m: m[0] != "eat")
    # Heuristic pruning only for the side seeking a proof, never the defender.
    exits = g.legal_moves(TIGER)
    landing = {m[-1] for m in exits}
    jumped = {m[2] for m in exits if m[0] == "eat"}
    if left == 1 and len(landing) > 1 and not jumped:
        return []
    ranked = []
    for m in moves:
        if m[-1] not in landing and m[1] not in jumped and left <= 3:
            continue
        g.apply(m)
        try:
            replies = g.legal_moves()
            priority = len(replies) + 3 * sum(a[0] == "eat" for a in replies)
            ranked.append((priority, m))
        finally:
            g.undo()
    return [m for _,m in sorted(ranked)[:limit]]


def prove(g, horizon, seconds, width=5):
    """Return a move and an upper bound in plies, or None. Never infer a loss."""
    attacker = g.player
    deadline = monotonic() + seconds
    cache = {}
    def visit(left):
        if monotonic() >= deadline:
            raise TimeoutError
        if g.is_over():
            return (None, 0, []) if g.winner == attacker else None
        if not left:
            return None
        us = g.player == attacker
        if us and attacker == TIGER and g.captured + (left + 1)//2 < TIGER_WIN_CAPTURE:
            return None
        k = key(g), left
        if k in cache:
            return cache[k]
        options = tactics(g, attacker, left, width)
        longest = 0
        replies = []
        for move in options:
            g.apply(move)
            try:
                child = visit(left - 1)
            finally:
                g.undo()
            if us and child is not None:
                cache[k] = move, child[1] + 1, [(move, child[2])]
                return cache[k]
            if not us and child is None:
                cache[k] = None
                return None
            if not us:
                replies.append((move, child[2]))
                longest = max(longest, child[1] + 1)
        cache[k] = None if us or not options else (None, longest, replies)
        return cache[k]
    try:
        for d in range(1, horizon + 1, 2):
            found = visit(d)
            if found is not None:
                return found
    except TimeoutError:
        pass
    return None


@lru_cache(maxsize=1)
def database():
    from mod3.features import RULE_ID
    if not FILE.is_file():
        return {}
    data = json.loads(FILE.read_text(encoding="utf8"))
    if data["rule"] != RULE_ID:
        raise ValueError("endgame rule mismatch")
    return {key(load_state(r["state"])): (tuple(r["move"]),r["plies"]) for r in data["rows"]}


def probe(g, seconds):
    if g.is_over():
        return None
    saved = database().get(key(g))
    if saved and saved[0] in g.legal_moves():
        return (*saved, "book")
    if seconds <= 0:
        return None
    if g.player == TIGER:
        if g.captured < 8:
            return None
    elif len(g.legal_moves(TIGER)) > 4:
        return None
    result = prove(g, 7, seconds)
    if result:
        return (*result[:2], "online")
    return None
