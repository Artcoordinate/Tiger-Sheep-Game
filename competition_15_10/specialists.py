"""Competition-style self-play and bounded reanalysis of losses."""
import json
import random
import zlib
from competition import choose, critical
from learning import SearchGame, action_id, dump_state, token, search, train, books

SIDES = {1:"king",2:"minister"}


def allocation(results):
    # Prioritise the side that converted fewer games against the same opponents.
    if results is None:
        return [6,2,2]
    gaps = [results[k]["wins"]-results[k]["losses"] for k in SIDES.values()]
    if gaps[0]<gaps[1]:
        return [6,2,2]
    if gaps[1]<gaps[0]:
        return [2,6,2]
    return [4,4,2]


def play(players, seed, cfg, index):
    rng = random.Random(seed)
    g = SearchGame()
    record = []
    black,white,_ = cfg["allocation"]
    slot = (index*7)%10
    focus = 1 if slot<black else 2 if slot<black+white else 0
    while not g.is_over() and g.moves<cfg["cap"]:
        actor = players[g.player]
        guided = not focus or g.player==focus
        if g.moves<4 or not guided:
            # Vary opponents and openings. Both networks still use tree search.
            move,pi = search(g,actor,cfg["sims"],rng,False)
            source = "puct"
        else:
            dist = {}
            move,stats = choose(g,actor,budget=.075 if cfg["demo"] else .25,
                                simulations=cfg["sims"]*(2 if critical(g) else 1),output=dist)
            if not dist:
                dist = {move:1.}
            if g.moves<16 and len(dist)>1 and not critical(g):
                move = rng.choices(list(dist),weights=list(dist.values()))[0]
            pi = {action_id(m):p for m,p in dist.items() if p>0}
            source = stats["strategy"]
        record.append(dict(move=move,pi=pi,focus=focus,source=source))
        g.apply(move)
        g.history = g.history[-64:]
    return record


def review(db,side,actor,cfg):
    """Revisit tactical collapses, never use held-out evaluation trajectories."""
    proposals = []
    seen = set()
    for gid,winner,blob in db.execute(
            "SELECT id,winner,data FROM games ORDER BY id DESC LIMIT ?",(cfg["window"],)):
        if winner!=3-side:
            continue
        g = SearchGame()
        trajectory = json.loads(zlib.decompress(blob))
        for i,step in enumerate(trajectory):
            m = tuple(step["move"])
            if g.player==side and len(g.legal_moves())>1:
                before = g.copy()
                mobility = len(g.legal_moves(1))
                g.apply(m)
                # King: avoid shrinking mobility. Minister: avoid gifting jumps.
                exits = g.legal_moves(1)
                severity = (mobility-len(exits) if side==1 else
                            len(exits)-mobility+4*sum(x[0]=="eat" for x in exits))
                rank = severity+int(critical(before))*3+8/(len(trajectory)-i)
                proposals.append((rank,gid,before,m))
            else:
                g.apply(m)
    changes = []
    examined = 0
    for _,gid,g,played in sorted(proposals,key=lambda x:-x[0]):
        if token(g) in seen:
            continue
        if examined>=(3 if cfg["demo"] else 16):
            break
        seen.add(token(g))
        examined += 1
        move,stats = choose(g,actor,budget=.2 if cfg["demo"] else .85,
                            simulations=max(32,4*cfg["sims"]))
        if move==played:
            continue
        # A changed move is a teacher suggestion, not a forced win.
        if not (stats.get("proof") or stats.get("forced_win") or
                stats.get("visit_fraction",0)>=.55):
            continue
        changes.append(dict(game=gid,state=dump_state(g),played=played,better=move,
                            simulations=stats.get("simulations",0),proof=stats.get("proof"),
                            visit_fraction=stats.get("visit_fraction")))
    return dict(examined=examined,changes=changes)


def fit(db,players,folder,parents,dest,rnd,cfg,write):
    frozen = books(db)
    reports = {}
    for side,name in SIDES.items():
        target = dest/name
        target.mkdir(exist_ok=True)
        analysis = review(db,side,players[side],cfg)
        write(target/"review.json",analysis)
        reports[name] = train(db,folder/parents[name],target,rnd,cfg,side,analysis["changes"])
        reports[name]["examined"] = analysis["examined"]
        # State keys include the turn. A complete snapshot also serves the
        # opponent's nodes inside this specialist's search.
        write(target/"books.json",frozen)
    return reports
