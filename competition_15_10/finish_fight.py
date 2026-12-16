"""Competition candidate. Neural root guidance plus iterative tactical search."""
from collections import Counter
from time import monotonic
from math import sqrt
import torch
from mod3.features import encode
from core.rules import TIGER, TIGER_WIN_CAPTURE

WIN = 1000000


def signature(s):
    return (tuple(s["board"]), s["player"], s["phase"], s["sheep_in_hand"],
            s["captured"], tuple(sorted(s["sheep_previous"].items())),
            tuple(sorted(s["sheep_before_previous"].items())))


def position(g):
    """King perspective. Count real jumping exits, including multiple threats."""
    moves = g.legal_moves(TIGER)
    jumps = sum(m[0] == "eat" for m in moves)
    active = len({m[1] for m in moves})
    space = len({m[-1] for m in moves})
    if g.player == TIGER and jumps and g.captured == TIGER_WIN_CAPTURE - 1:
        return WIN - g.moves - 1
    # Captures are irreversible. Keep both kings mobile even when ahead.
    # Distinct victims and landing squares make double attacks harder to parry.
    victims = {m[2] for m in moves if m[0] == "eat"}
    forks = min(len(victims),len({m[-1] for m in moves if m[0]=="eat"}))
    # Prefer keeping access to the main board over shuttling inside a palace.
    center = sum(len(g.spec.adj[i]) for i,p in enumerate(g.board) if p == 1)
    return (165 * g.captured + 7 * space + 4 * len(moves) + 38 * active
            + 3 * center + 45 * max(0,forks - 1)
            + (115 if g.player == TIGER else 32) * min(jumps, 1)
            + 27 * max(0, jumps - 1))


def choose(g, provider, budget=0.35, depth=4, guidance=None, pressure=None):
    if g.is_over():
        return None, {"depth": 0}
    start = monotonic()
    deadline = start + budget
    priors, _ = provider.evaluate(g)
    recent = Counter(signature(s) for s in g.history[-64:])
    past = [p for p in g.history[-48:] if p['captured']==g.captured and p['phase']==2]
    boards = Counter(p['board'] for p in past)
    stuck = len(past)>=18
    previous_actions = Counter(p["last_move"] for p in past if p["player"] != g.player)
    features, penalties, safe = [], {}, []
    for m in priors:
        g.apply(m)
        try:
            if g.winner == 3 - g.player:
                return m, {"depth": 1, "forced_win": True}
            if g.is_over():
                continue
            # Do not allow an immediate winning reply when there is a defense.
            danger = False
            if g.player == TIGER:
                danger = (g.captured == TIGER_WIN_CAPTURE - 1
                          and any(a[0] == "eat" for a in g.legal_moves()))
            else:
                for reply in g.legal_moves():
                    g.apply(reply)
                    try:
                        if g.winner == 2:
                            danger = True
                            break
                    finally:
                        g.undo()
            penalties[m] = min(3, recent[signature(g._snapshot())]) * 38
            if stuck and not g.is_over():
                penalties[m] += (min(3,boards[tuple(g.board)]) * 24
                                 + min(4,previous_actions[m]) * 14)
            features.append(encode(g))
            if not danger:
                safe.append(m)
        finally:
            g.undo()
    if not features:
        return max(priors, key=priors.get), {"depth": 1}
    with torch.inference_mode():
        _, values = provider.value(torch.stack(features))
        if not torch.isfinite(values).all():
            raise ValueError("non-finite value estimate")
    # The value network sees the opponent to move. Blend only a bounded bonus.
    bonus = {m: 12 * sqrt(priors[m]) - 8 * v - penalties[m]
             for m, v in zip(penalties, values.tolist())}
    if pressure:
        for m in bonus:
            bonus[m] += 3.0 * pressure.get(m, -30)
    roots = sorted(safe or list(bonus), key=bonus.get, reverse=True)
    if guidance is not None:
        guidance.update({m: bonus[m] for m in roots})
    best, completed, nodes = roots[0], 0, 0
    killers = {}

    def search(left, alpha, beta):
        nonlocal nodes
        nodes += 1
        if monotonic() >= deadline:
            raise TimeoutError
        sign = 1 if g.player == TIGER else -1
        if g.is_over():
            return (WIN - g.moves) * (1 if g.winner == g.player else -1)
        if not left:
            return sign * position(g)
        moves = g.legal_moves()
        preferred = killers.get(left)
        moves.sort(key=lambda m: (m[0] == "eat", m == preferred,
                                   len(g.spec.adj[m[-1]])), reverse=True)
        score = -float("inf")
        for m in moves:
            g.apply(m)
            try:
                score = max(score, -search(left - 1, -beta, -alpha))
            finally:
                g.undo()
            alpha = max(alpha, score)
            if alpha >= beta:
                killers[left] = m
                break
        return score

    for d in range(1, depth + 1):
        high = -float("inf")
        try:
            for m in roots:
                g.apply(m)
                try:
                    score = bonus[m] - search(d - 1, -float("inf"), bonus[m] - high)
                finally:
                    g.undo()
                if score > high:
                    high, pick = score, m
        except TimeoutError:
            break
        best, completed = pick, d
        roots.remove(best)
        roots.insert(0, best)
        if high > WIN / 2:
            break
    return best, dict(depth=completed, nodes=nodes, safe=len(safe),
                      repeats_penalized=sum(v > 0 for v in penalties.values()),
                      seconds=monotonic() - start)
