"""Select a team by matching each side against identical fixed opponents."""
import random
import time
from collections import Counter
from competition import choose
from core.rules import match_clocks
from learning import Player, released_books, SearchGame, search
from mod1.rule_based import choose_move as ab
from mod2.mcts import choose_move as mcts
from specialists import SIDES


def schedule(rnd,cfg):
    rng = random.Random(cfg["seed"]+20_000_000+rnd)
    opponents = ["ab","history","puct","mcts"]
    fixtures = []
    for i in range(cfg["pairs"]):
        g = SearchGame()
        opening = []
        if i>=4:
            for _ in range(6):
                m = rng.choice(g.legal_moves())
                g.apply(m)
                opening.append(m)
        fixtures.append(dict(opening=opening,opponent=opponents[i%4],seed=rng.randrange(2**30)))
    return fixtures


def match(fixture,actor,opponent,side,cfg):
    g = SearchGame()
    for m in fixture["opening"]:
        g.apply(tuple(m))
    clocks = match_clocks()
    actions = []
    while not g.is_over() and g.moves<cfg["eval_cap"]:
        turn = g.player
        start = time.monotonic()
        mode = "team" if turn==side else fixture["opponent"]
        limit = min(clocks[turn],.12 if cfg["demo"] else 1.)
        if mode=="ab":
            m = ab(g,max_depth=cfg["ab_depth"],time_limit=limit)
        elif mode=="mcts":
            m = mcts(g,max_depth=24,time_limit=limit,playouts=cfg["eval_sims"],
                     seed=fixture["seed"]+g.moves)
        elif mode=="puct":
            m,_ = search(g,opponent,cfg["eval_sims"])
        else:
            m,_ = choose(g,actor if turn==side else opponent,budget=limit,
                         simulations=cfg["eval_sims"])
        elapsed = time.monotonic()-start
        clocks[turn] -= elapsed
        if clocks[turn]<=0:
            g.declare_timeout(turn)
            break
        if m not in g.legal_moves():
            raise ValueError("Invalid tournament action")
        actions.append((m,elapsed))
        g.apply(m)
        g.history = g.history[-64:]
    result = "unfinished" if not g.is_over() else "win" if g.winner==side else "loss"
    return dict(side=side,result=result,winner=g.winner,reason=g.win_reason,
                moves=actions,initial_clocks=match_clocks(),remaining=clocks,opponent=fixture["opponent"])


def score(pairs):
    counts = Counter()
    for black,white in pairs:
        if "unfinished" in (black,white):
            counts["incomplete"] += 1
        elif black==white:
            counts["sweeps" if black=="win" else "swept"] += 1
        else:
            counts["split"] += 1
    result = {k:counts[k] for k in ("sweeps","split","swept","incomplete")}
    for i,name in enumerate(SIDES.values()):
        c = Counter(p[i] for p in pairs)
        result[name] = dict(wins=c["win"],losses=c["loss"],unfinished=c["unfinished"])
    return result


def select(rows,cfg,decided):
    """Recombine only games with identical fixture and the same fixed opponent."""
    index = {(r["group"],r["pair"],r["side"]):r for r in rows}
    n = cfg["pairs"]
    if len(index)!=len(rows) or len(rows)!=4*n:
        raise ValueError("Incomplete or duplicate pairs")
    results = {}
    for label,a,b in [("best","best","best"),("black_only","trial","best"),
                      ("white_only","best","trial"),("both","trial","trial")]:
        pairs = []
        for i in range(n):
            x,y = index[a,i,1],index[b,i,2]
            if x["opponent"]!=y["opponent"]:
                raise ValueError("Opponent mismatch")
            pairs.append((x["result"],y["result"]))
        results[label] = score(pairs)
    baseline = results["best"]
    veto = {}
    allowed = ["best"]
    for label,sides in [("black_only",[1]),("white_only",[2]),("both",[1,2])]:
        r = results[label]
        reasons = []
        if cfg["demo"] or not decided or n<8:
            reasons.append("试跑或样本不足")
        if r["sweeps"]<baseline["sweeps"] or r["swept"]>baseline["swept"]:
            reasons.append("双胜减少或双负增加")
        for s in sides:
            name = SIDES[s]
            old,new = baseline[name],r[name]
            if new["wins"]+new["losses"]<max(4,(n+1)//2):
                reasons.append(name+" 有效局不足")
            if new["wins"]<=old["wins"] or new["losses"]>old["losses"]:
                reasons.append(name+" 未增加胜局或负局增加")
            for rival in ("ab","mcts","history","puct"):
                def margin(tag):
                    return sum({"win":1,"loss":-1,"unfinished":0}[x["result"]] for x in rows
                               if x["opponent"]==rival and x["side"]==s and x["group"]==tag)
                if margin("trial")<margin("best"):
                    reasons.append(name+" 对 "+rival+" 退步")
        if r["sweeps"]==baseline["sweeps"] and sum(
                r[k]["wins"]-baseline[k]["wins"] for k in SIDES.values())<2:
            reasons.append("双胜未增加且新增胜局少于两局")
        veto[label] = reasons
        if not reasons:
            allowed.append(label)
    def ranking(label):
        r = results[label]
        return (r["sweeps"],-r["swept"],min(r[k]["wins"] for k in SIDES.values()),
                sum(r[k]["wins"] for k in SIDES.values()))
    selected = max(allowed,key=ranking)
    changed = {"best":[],"black_only":["king"],"white_only":["minister"],
               "both":["king","minister"]}[selected]
    return dict(selected=selected,changed=changed,results=results,veto=veto)


def evaluate(folder,dest,progress,checkpoint):
    cfg = progress["config"]
    fixtures = progress.setdefault("fixtures",schedule(progress["round"],cfg))
    records = progress.setdefault("records",[])
    loaded = {}
    def player(path):
        if path not in loaded:
            loaded[path] = Player(path,released_books(path))
        return loaded[path]
    ix = 0
    for i,fixture in enumerate(fixtures):
        for group in (("best","trial") if i%2==0 else ("trial","best")):
            for side in (1,2):
                name = SIDES[side]
                if ix==len(records):
                    actor = player(dest/name if group=="trial" else folder/progress["parent"][name])
                    opponent = player(folder/progress["history"][SIDES[3-side]])
                    row = match(fixture,actor,opponent,side,cfg)
                    records.append(dict(group=group,pair=i,**row))
                    checkpoint()
                row = records[ix]
                if (row["group"],row["pair"],row["side"],row["opponent"])!=(group,i,side,fixture["opponent"]):
                    raise ValueError("Evaluation checkpoint mismatch")
                ix += 1
    return select(records,cfg,progress["decided"])
