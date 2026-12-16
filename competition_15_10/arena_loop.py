"""Paired, held-out evaluation. Evaluation trajectories never enter replay."""
import random
import time
from collections import Counter
from competition import choose
from mod1.rule_based import choose_move
from learning import SearchGame, search, Player, action_id
from core.rules import Game, match_clocks


def fixture(rnd, cfg):
    rng = random.Random(cfg["seed"]+10_000_000+rnd)
    openings = []
    seen = set()
    while len(openings)<cfg["pairs"]:
        g = Game()
        opening = []
        for _ in range(6):
            if g.is_over():
                break
            move = rng.choice(g.legal_moves())
            g.apply(move)
            opening.append(move)
        if not g.is_over() and tuple(g.board) not in seen:
            seen.add(tuple(g.board))
            openings.append(opening)
    return openings


def match(opening, a, b, side, cfg):
    g = SearchGame()
    for m in opening:
        g.apply(tuple(m))
    clocks = match_clocks()
    actions = []
    while not g.is_over() and g.moves < cfg["eval_cap"]:
        turn = g.player
        actor = a if turn==side else b
        start = time.monotonic()
        if actor is None:
            m = choose_move(g,max_depth=cfg["ab_depth"],time_limit=1.)
        elif cfg["demo"]:
            m,_ = search(g,actor,cfg["sims"])
        else:
            m,_ = choose(g,actor,budget=min(1.,clocks[turn]),simulations=cfg["eval_sims"])
        elapsed = time.monotonic()-start
        clocks[turn] -= elapsed
        if clocks[turn]<=0:
            g.declare_timeout(turn)
            break
        if m not in g.legal_moves():
            raise ValueError("Illegal arena move")
        actions.append((m,elapsed))
        g.apply(m)
        g.history = g.history[-64:]
    result = "unfinished" if not g.is_over() else "win" if g.winner==side else "loss"
    return dict(side=side, result=result, winner=g.winner, reason=g.win_reason,
                moves=actions,initial_clocks=match_clocks(),remaining=clocks)


def summarize(records,group):
    rows = [r for r in records if r["group"]==group]
    def score(subset):
        c = Counter(r["result"] for r in subset)
        return dict(wins=c["win"],losses=c["loss"],unfinished=c["unfinished"],
                    margin=c["win"]-c["loss"])
    return dict(**score(rows),king=score([r for r in rows if r["side"]==1]),
                minister=score([r for r in rows if r["side"]==2]))


def decision(records,cfg,has_value):
    results = {k:summarize(records,k) for k in sorted({r["group"] for r in records})}
    duel = results["challenger_vs_best"]
    played = duel["wins"]+duel["losses"]
    reasons = []
    if cfg["demo"]:
        reasons.append("试跑模式不晋级")
    if not has_value:
        reasons.append("本轮没有完整胜负样本")
    if played < max(8,cfg["pairs"]):
        reasons.append("有效胜负局不足")
    if not played or duel["wins"]/played<.6 or duel["margin"]<2:
        reasons.append("对当前最佳的优势不足")
    for side in ("king","minister"):
        if duel[side]["margin"]<0:
            reasons.append(side+" 对当前最佳净胜为负")
        if results["challenger_vs_ab"][side]["margin"] < results["best_vs_ab"][side]["margin"]:
            reasons.append(side+" 对 Alpha-Beta 表现退步")
    if "challenger_vs_history" in results and results["challenger_vs_history"]["margin"]<0:
        reasons.append("对历史最佳净胜为负")
    return dict(promote=not reasons,reasons=reasons,results=results)


def evaluate(folder, parent, history, library, rnd, cfg, progress, checkpoint):
    challenger = Player(folder,library)
    from learning import released_books
    best = Player(parent,released_books(parent))
    groups = [("challenger_vs_best",challenger,best),
              ("challenger_vs_ab",challenger,None),("best_vs_ab",best,None)]
    if history is not None:
        groups.append(("challenger_vs_history",challenger,Player(history,released_books(history))))
    openings = progress.setdefault("openings",fixture(rnd,cfg))
    records = progress.setdefault("records",[])
    index = 0
    for group,a,b in groups:
        for pair,opening in enumerate(openings):
            for side in (1,2):
                if index==len(records):
                    record = match(opening,a,b,side,cfg)
                    records.append(dict(group=group,pair=pair,**record))
                    checkpoint()
                index += 1
    if len(records)!=index:
        raise ValueError("Unexpected evaluation game count")
    return decision(records,cfg,progress["training"]["value_positions"] and progress["decided"])
