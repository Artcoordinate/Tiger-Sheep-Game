"""Crash-resumable self-play, training and model selection. Run from any folder."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parent


def write(path, obj):
    temp = path.with_suffix(".tmp")
    with temp.open("w",encoding="utf8") as f:
        json.dump(obj,f,ensure_ascii=False,indent=2,allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp,path)


def read(path, default=None):
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else default


@contextmanager
def exclusive(folder):
    with (folder/"writer.lock").open("a+b") as f:
        f.seek(0)
        try:
            if os.name=="nt":
                import msvcrt
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("该目录已有训练进程。")
        yield


def settings(args):
    cfg = dict(games=args.games,sims=args.sims,cap=args.cap,pairs=args.pairs,
               eval_cap=args.eval_cap,eval_sims=args.eval_sims,epochs=args.epochs,
               seed=args.seed,lr=.00012,window=args.window,ab_depth=4,demo=args.demo)
    if args.demo:
        cfg.update(games=4,sims=6,cap=80,pairs=4,eval_cap=48,eval_sims=6,
                   epochs=1,ab_depth=2,window=12)
    return cfg


def run(folder,args):
    stop = folder/"STOP"
    stop.unlink(missing_ok=True)
    import torch
    from learning import (connect, counts, Player, store_game, released_books,
                          database, RULE_ID, FILES, read_pair, completed_games)
    from paired_arena import evaluate
    from specialists import SIDES, allocation, fit, play
    torch.set_num_threads(1)
    db = connect(folder)
    state_path = folder/"best.json"
    if not state_path.exists():
        seed_dir = folder/"initial"
        seed_dir.mkdir(exist_ok=True)
        for name in FILES:
            shutil.copy2(ROOT/"models"/name,seed_dir/name)
        read_pair(seed_dir)
        write(state_path,dict(best={k:"initial" for k in SIDES.values()},completed=0,
                              promoted={k:["initial"] for k in SIDES.values()},rule=RULE_ID,version=2,legacy=0))
    state = read(state_path)
    if state["rule"]!=RULE_ID:
        raise ValueError("Rule mismatch")
    if state.get("version")!=2:
        raise ValueError("Requires side-specific training state")
    database()
    def show(phase, **parts):
        summary = dict(phase=phase,best=state["best"],completed=state["completed"],
                       **counts(db),**parts)
        write(folder/"status.json",summary)
        print(time.strftime("%H:%M:%S"),phase,parts,flush=True)
    def check():
        if stop.exists():
            raise KeyboardInterrupt
        if shutil.disk_usage(folder).free < 512*1024*1024:
            raise RuntimeError("剩余空间低于 512 MiB，已暂停。")
    try:
        target = state["completed"]+args.rounds
        while args.forever or state["completed"]<target:
            check()
            rnd = state["completed"]+1
            name = f"round_{rnd:05}"
            dest = folder/name
            dest.mkdir(exist_ok=True)
            progress_path = dest/"progress.json"
            progress = read(progress_path)
            if progress is None:
                cfg = settings(args)
                last = read(folder/f"round_{rnd-1:05}"/"report.json",{})
                results = last.get("results",{}).get("best")
                cfg["allocation"] = allocation(results)
                history = {k:v[-2] if len(v)>1 else v[-1] for k,v in state["promoted"].items()}
                progress = dict(round=rnd,parent=state["best"].copy(),config=cfg,history=history)
                write(progress_path,progress)
            else:
                cfg = progress["config"]
                if progress["parent"]!=state["best"]:
                    raise ValueError("Resume parent mismatch")
                print("继续未完成轮次，使用已保存配置",cfg,flush=True)
            if "training" not in progress:
                # Each committed trajectory is a checkpoint, including interrupted rounds.
                # Freeze self-play books for the whole round, including a restart.
                previous = folder/f"round_{rnd-1:05}"
                library = released_books(previous/"king" if (previous/"king").exists() else previous) if rnd>1 else ({},{})
                players = {side:Player(folder/state["best"][k],library) for side,k in SIDES.items()}
                while True:
                    n,latest = db.execute("SELECT COUNT(*),MAX(seed) FROM games WHERE round=?",(rnd,)).fetchone()
                    if n>=cfg["games"]:
                        break
                    check()
                    seed = latest+1 if latest is not None else rnd*1000000000+cfg["seed"]
                    for offset in range(50):
                        record = play(players,seed+offset,cfg,n)
                        if store_game(db,rnd,seed+offset,record):
                            break
                        check()
                    else:
                        raise RuntimeError("连续50次重复棋谱，请增加探索")
                    show("自对弈",round=rnd,game=n+1,total=cfg["games"],plies=len(record),
                         cache_hits=sum(p.hits for p in players.values()))
                outcomes = dict(db.execute("SELECT COALESCE(winner,0),COUNT(*) FROM games WHERE round=? GROUP BY winner",(rnd,)))
                progress["outcomes"] = dict(king=outcomes.get(1,0),minister=outcomes.get(2,0),
                                            unfinished=outcomes.get(0,0))
                progress["decided"] = n-outcomes.get(0,0)
                check()
                show("复盘并训练黑白双网络",round=rnd,outcomes=progress["outcomes"])
                progress["training"] = fit(db,players,folder,state["best"],dest,rnd,cfg,write)
                write(progress_path,progress)
                del players
            check()
            def checkpoint():
                write(progress_path,progress)
                show("换边评测",round=rnd,finished=len(progress["records"]),
                     total=cfg["pairs"]*4)
                check()
            decision = evaluate(folder,dest,progress,checkpoint)
            write(dest/"selfplay.json",completed_games(db,rnd))
            write(dest/"report.json",dict(round=rnd,parent=state["best"],config=cfg,
                   outcomes=progress["outcomes"],training=progress["training"],
                   database=counts(db),**decision))
            for k in decision["changed"]:
                state["best"][k]=name+"/"+k
                state["promoted"][k].append(state["best"][k])
            state["completed"]=rnd
            write(state_path,state)
            show("本轮结束",round=rnd,selected=state["best"],change=decision["changed"])
        show("已完成",selected=state["best"])
    except KeyboardInterrupt:
        show("已暂停",resume="重新运行训练即可续接")
    finally:
        db.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--demo",action="store_true",help="独立试跑，不晋级")
    action = p.add_mutually_exclusive_group()
    for name in ("status","stop","forever"):
        action.add_argument("--"+name,action="store_true")
    for name,default in dict(rounds=1,games=16,sims=24,cap=180,pairs=8,
            eval_cap=240,eval_sims=64,epochs=3,window=64,seed=20261215).items():
        p.add_argument("--"+name.replace("_","-"),type=int,default=default)
    args = p.parse_args()
    if min(args.games,args.rounds,args.sims,args.epochs,args.window,args.eval_sims)<1 or not 1<=args.pairs<=100:
        p.error("参数必须为正数，评测开局对数至多100")
    if args.cap<8 or args.eval_cap<8 or not 0<=args.seed<100000000 or args.games>1000000:
        p.error("步数上限至少8，种子范围0到99999999，每轮至多100万局")
    folder = ROOT/("practice" if args.demo else "training")
    if args.status:
        print(json.dumps(read(folder/"status.json",dict(phase="尚未训练")),ensure_ascii=False,indent=2))
        return
    folder.mkdir(exist_ok=True)
    if args.stop:
        (folder/"STOP").touch()
        print("已请求暂停，将在当前步骤结束时保存。")
        return
    with exclusive(folder):
        if not args.demo:
            from restore_snapshot import restore
            restore()
        run(folder,args)


if __name__=="__main__":
    main()
