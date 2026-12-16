"""Root tactical search embedded in the team's PUCT. No change to game rules."""
from math import exp, tanh
from time import monotonic
from core.rules import Game
from finish_fight import choose as tactical, position
from mod3.puct import choose as puct
from endgame import probe


class SearchGame(Game):
    def copy(self):
        # Old snapshots are read-only. Each branch owns all mutable rule fields.
        child = SearchGame()
        child._restore(self._snapshot())
        child.history = self.history[-64:]
        return child


def choose(game, provider, budget=1.0, simulations=64, c_puct=1.5, output=None):
    start = monotonic()
    g = SearchGame()
    g._restore(game._snapshot())
    g.history = game.history[-64:]
    from finish import solve
    proven = probe(g, 0)
    scoring = {}
    detail = {}
    if not proven and not g.is_over():
        answer, scoring, detail = solve(g, min(.19, budget*.24))
        if answer:
            proven = (*answer, "last_capture")
    if proven:
        move, distance, source = proven
        return move, dict(depth=distance, simulations=0, changed_by_mcts=False,
                          proof=source, win_in_at_most=distance, seconds=monotonic()-start)
    guidance = {}
    preferred, stats = tactical(g, provider, budget=min(.3, budget * .35),
                                depth=4, guidance=guidance, pressure=scoring)
    stats["finish_search"] = detail
    stats.update(simulations=0, changed_by_mcts=False)
    remaining = budget - (monotonic() - start)
    if not guidance or remaining <= 0:
        stats["seconds"] = monotonic() - start
        return preferred, stats
    net = provider.policy_fn(g)
    weights = {m: (.01 + net[m]) * exp(b / 16) for m, b in guidance.items()}
    total = sum(weights.values())
    # An unproductive stretch is a reason to widen exploration.
    stalled = len(g.history) >= 20 and g.history[-20]["captured"] == g.captured and g.phase==2
    share = .46 if stalled else .72
    root = {m: (1-share) * w / total + share * (m == preferred) for m,w in weights.items()}

    def priors(node):
        if node.moves == g.moves:
            return root
        return provider.policy_fn(node)

    def score(node):
        # Keep the network estimate, damp overconfidence on low-mobility boards.
        raw = position(node)
        sign = 1 if node.player == 1 else -1
        if raw > 500000:
            return float(sign)
        tactical_value = tanh((raw - 165 * g.captured - 215) / 165)
        return .45 * provider.value_fn(node) + .55 * sign * tactical_value

    visits = {}
    move, distribution = puct(g, priors, score, simulations=simulations, c_puct=c_puct,
                              time_limit=remaining, avoid_repetition=False,
                              root_moves=guidance, stats=visits)
    if output is not None:
        output.update(distribution)
    stats.update(simulations=visits["simulations"], changed_by_mcts=move != preferred,
                 visit_fraction=distribution[move], seconds=monotonic() - start)
    return move, stats
