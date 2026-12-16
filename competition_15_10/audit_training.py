"""Offline verification of a completed run. No model selection or writes."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
import sqlite3
import zlib
from arena_loop import decision, fixture
from paired_arena import schedule,select
from specialists import SIDES
from learning import (ROOT, Game, RULE_ID, action_id, load_state, token, read_pair,
                      released_books, books, key, database, completed_games)
from train_loop import read, exclusive


def require(condition, where):
    if not condition:
        raise ValueError("校验失败 "+str(where))


def verify_library(db):
    require(db.execute("SELECT rule FROM meta").fetchall()==[(RULE_ID,)],"rule")
    stats = defaultdict(Counter)
    openings = defaultdict(Counter)
    for rnd,digest,winner,reason,n,blob in db.execute(
            "SELECT round,digest,winner,reason,plies,data FROM games"):
        g = Game()
        moves = []
        for step in json.loads(zlib.decompress(blob)):
            move = tuple(step["move"])
            pi = {int(a):p for a,p in step["pi"].items()}
            require(set(pi)<=set(map(action_id,g.legal_moves())) and
                    all(math.isfinite(p) and p>=0 for p in pi.values()) and
                    abs(sum(pi.values())-1)<1e-5,digest)
            if winner and g.moves<12:
                openings[token(g),action_id(move)][g.player==winner] += 1
            moves.append(move)
            g.apply(move)
        require(hashlib.sha256(json.dumps(moves).encode()).hexdigest()==digest,digest)
        require((g.winner,g.win_reason or "unfinished",g.moves)==(winner,reason,n),digest)
        stats[rnd][winner] += 1
    saved = {(s,a):(w,l) for s,a,w,l in db.execute("SELECT * FROM openings")}
    require(saved=={k:(v[True],v[False]) for k,v in openings.items()},"openings")
    table = books(db)[1]
    new = 0
    for state,board in db.execute("SELECT state,board FROM proofs"):
        g = load_state(json.loads(board))
        require(token(g)==state,state)
        new += int(key(g) not in database())
        attacker = g.player
        move,limit = table[state]
        require(1<=limit<=5,state)
        g.apply(move)
        if g.is_over():
            require(g.winner==attacker,state)
            continue
        replies = g.legal_moves()
        require(replies,state)
        for m in replies:
            g.apply(m)
            if g.is_over():
                require(g.winner==attacker and limit>=2,state)
            else:
                require(token(g) in table and table[token(g)][1]<=limit-2,state)
            g.undo()
    return stats,dict(opening_entries=len(saved),certified=len(table),outside_original=new)


def verify_weights(folder, dest):
    # Old non-deployed checkpoints are only retained in the full backup.
    omitted = read(folder/"archived_weights.json",[])
    if (dest/"policy_rl.pt").relative_to(folder).as_posix() not in omitted:
        read_pair(dest)


def verify_round(folder,rnd,results,best,history):
    dest = folder/f"round_{rnd:05}"
    r = read(dest/"report.json")
    p = read(dest/"progress.json")
    cfg = r["config"]
    require(p["config"]==cfg and r["parent"]==p["parent"]==best,rnd)
    require(p["training"]==r["training"],rnd)
    require(sum(results.values())==cfg["games"] and
            r["outcomes"]==dict(king=results[1],minister=results[2],unfinished=results[None]),rnd)
    modern = isinstance(best,dict)
    if modern:
        require(p["history"]==history and json.loads(json.dumps(schedule(rnd,cfg)))==p["fixtures"],rnd)
        expected = [(a,i,s) for i in range(cfg["pairs"])
                    for a in (("best","trial") if i%2==0 else ("trial","best")) for s in (1,2)]
    else:
        require(json.loads(json.dumps(fixture(rnd,cfg)))==p["openings"],rnd)
        groups = ["challenger_vs_best","challenger_vs_ab","best_vs_ab"]
        if history:
            groups.append("challenger_vs_history")
        expected = [(a,i,s) for a in groups for i in range(cfg["pairs"]) for s in (1,2)]
    require([(x["group"],x["pair"],x["side"]) for x in p["records"]]==expected,rnd)
    for row in p["records"]:
        g = Game()
        if modern:
            game = p["fixtures"][row["pair"]]
            require(game["opponent"]==row["opponent"],rnd)
            opening = game["opening"]
        else:
            opening = p["openings"][row["pair"]]
        for m in opening:
            g.apply(tuple(m))
        # 旧评测未记录初始时钟，当时双方各有 40 分钟。
        clocks = row.get("initial_clocks", {"1":2400.,"2":2400.}).copy()
        for m,elapsed in row["moves"]:
            require(math.isfinite(elapsed) and elapsed>=0,rnd)
            clocks[str(g.player)] -= elapsed
            require(clocks[str(g.player)]>0,rnd)
            g.apply(tuple(m))
        if row["reason"]=="timeout":
            require(row["remaining"][str(g.player)]<=0,rnd)
            clocks[str(g.player)] = row["remaining"][str(g.player)]
            g.declare_timeout(g.player)
        require(clocks==row["remaining"] and g.moves<=cfg["eval_cap"],rnd)
        require(g.is_over() or g.moves==cfg["eval_cap"],rnd)
        label = "unfinished" if not g.is_over() else "win" if row["side"]==g.winner else "loss"
        require((g.winner,g.win_reason,label)==(row["winner"],row["reason"],row["result"]),rnd)
    if modern:
        actual = select(p["records"],cfg,results[1]+results[2])
        require(all(r[k]==v for k,v in actual.items()),rnd)
        for side,k in SIDES.items():
            verify_weights(folder,dest/k)
            analysis = read(dest/k/"review.json")
            require(len(analysis["changes"])==r["training"][k]["corrections"],rnd)
            for change in analysis["changes"]:
                g = load_state(change["state"])
                require(g.player==side and tuple(change["better"]) in g.legal_moves()
                        and tuple(change["played"]) in g.legal_moves()
                        and change["played"]!=change["better"],rnd)
        return len(expected),r["changed"]
    actual = decision(p["records"],cfg,r["training"]["value_positions"] and results[1]+results[2])
    require(all(r[k]==v for k,v in actual.items()),rnd)
    verify_weights(folder,dest)
    return len(expected),r["promote"]


def audit(folder):
    state = read(folder/"best.json")
    require(state and state["rule"]==RULE_ID and (folder/"games.sqlite").is_file(),folder)
    with sqlite3.connect((folder/"games.sqlite").as_uri()+"?mode=ro",uri=True) as db:
        stats,report = verify_library(db)
        best = {k:["initial"] for k in SIDES.values()}
        read_pair(folder/"initial")
        matches = 0
        for rnd in range(1,state["completed"]+1):
            exported = folder/f"round_{rnd:05}"/"selfplay.json"
            if exported.exists():
                require(read(exported)==completed_games(db,rnd),"export")
            if rnd<=state["legacy"]:
                n,changed = verify_round(folder,rnd,stats[rnd],"initial",False)
                require(not changed,"legacy model")
            else:
                n,changed = verify_round(folder,rnd,stats[rnd],{k:v[-1] for k,v in best.items()},
                                         {k:v[-2] if len(v)>1 else v[-1] for k,v in best.items()})
                for k in changed:
                    best[k].append(f"round_{rnd:05}/"+k)
            matches += n
        require(best==state["promoted"] and {k:v[-1] for k,v in best.items()}==state["best"],"best")
        if state["completed"] and max(stats)==state["completed"]:
            for k in SIDES.values():
                require(released_books(folder/f"round_{max(stats):05}"/k)==books(db),"snapshot")
        return dict(rounds=state["completed"],selfplay=sum(sum(c.values()) for c in stats.values()),
                    matches=matches,best=state["best"],**report)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder",nargs="?",default="training")
    folder = (ROOT/parser.parse_args().folder).resolve()
    if folder==ROOT/"training":
        from restore_snapshot import restore
        restore()
    if not (folder/"games.sqlite").is_file():
        parser.error("找不到训练库")
    if (folder/"archived_weights.json").exists():
        print("精简包只检查保留的权重，所有棋谱和评测记录均会复核。")
    with exclusive(folder):
        print("校验通过",json.dumps(audit(folder),ensure_ascii=False))
