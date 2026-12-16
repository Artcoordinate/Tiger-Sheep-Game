"""Paired matches against a cooperating team over HTTP, or local Alpha-Beta."""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import random
import time
from urllib.request import Request, urlopen

import torch
from competition import choose
from backend import dump_state, move_object, move_tuple
from core.rules import Game, match_clocks
from mod1.rule_based import choose_move
from mod3.features import RULE_ID
from mod4.models import Provider


def request_move(url, game, moves, seconds):
    packet = dict(rule=RULE_ID, state=dump_state(game), moves=moves,
                  remainingSeconds=seconds, thinkSeconds=min(seconds, 1.0))
    req = Request(url, data=json.dumps(packet).encode(),
                  headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=10) as response:
        obj = json.loads(response.read(65536))
    return move_tuple(obj["move"])


def play(provider, url, own, opening, limit):
    game = Game()
    moves = []
    for m in opening:
        game.apply(m)
        moves.append(move_object(m))
    clocks = match_clocks()
    error = None
    while not game.is_over() and game.moves < limit:
        side = game.player
        start = time.monotonic()
        try:
            if side == own:
                m, _ = choose(game, provider, budget=min(1., clocks[side]))
            elif url:
                m = request_move(url, game, moves, clocks[side])
            else:
                m = choose_move(game, max_depth=4, time_limit=1.)
            clocks[side] -= time.monotonic() - start
            if clocks[side] <= 0:
                game.declare_timeout(side)
                break
            if m not in game.legal_moves():
                raise ValueError("illegal move")
            game.apply(m)
            moves.append(move_object(m))
        except Exception as exc:
            error = dict(side=side, ply=game.moves, message=str(exc))
            break
    status = ("error" if error else "unfinished" if not game.is_over()
              else "win" if game.winner == own else "loss")
    return dict(ourSide=own, result=status, reason=game.win_reason, moves=moves,
                openingLength=len(opening), remaining=clocks, error=error)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", help="HTTP POST endpoint of the opposing team")
    parser.add_argument("--pairs", type=int, default=1)
    parser.add_argument("--limit", type=int, default=300)
    parser.add_argument("--seed", type=int, default=20261215)
    args = parser.parse_args()
    if args.pairs < 1 or args.limit < 8:
        parser.error("pairs >= 1 and limit >= 8 required")
    torch.set_num_threads(2)
    from endgame import database
    database()
    from learning import current_best, ROOT
    from paired_arena import score
    from train_loop import read
    state = read(ROOT/"training/best.json")
    players = {s:current_best(s,state) for s in (1,2)}
    dest = Path(__file__).parent / ("match_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".json")
    rng = random.Random(args.seed)
    games = []
    for index in range(args.pairs):
        board = Game()
        opening = []
        if index:
            for _ in range(6):
                m = rng.choice(board.legal_moves())
                board.apply(m)
                opening.append(m)
        for side in (1, 2):
            result = play(players[side], args.url, side, opening, args.limit)
            games.append(result)
            pairs = [(a["result"],b["result"]) for a,b in zip(games[::2],games[1::2])
                     if "error" not in (a["result"],b["result"])]
            summary = dict(opponent="remote" if args.url else "local AB4", rule=RULE_ID,
                           paired=score(pairs),complete_pairs=len(pairs),
                           seed=args.seed, model={s:p.metadata["model"] for s,p in players.items()}, limit=args.limit,
                           results=Counter(g["result"] for g in games),
                           by_side={s: Counter(g["result"] for g in games if g["ourSide"] == s)
                                    for s in (1, 2)}, games=games)
            dest.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
            print(dest.name, len(games), result["result"], summary["results"], flush=True)
            if result["error"]:
                raise SystemExit(str(result["error"]))


if __name__ == "__main__":
    main()
