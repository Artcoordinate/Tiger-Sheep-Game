"""python -m mod3.generate --games 50 --output data/selfplay.json"""
import argparse
import json
import os
import random
from pathlib import Path
from backend import move_object
from core.rules import Game
from mod2.mcts import choose_move
from .features import RULE_ID


def generate(games, seed, playouts, rollout, epsilon):
    rng, records = random.Random(seed), []
    for n in range(games):
        g, moves = Game(), []
        while not g.is_over():
            if g.moves >= 2000: raise ValueError("数据生成达到2000步资源保护，未判和/负；请更换种子或增加搜索预算")
            g.history.clear()
            if rng.random() < epsilon:
                move = rng.choice(g.legal_moves())
            else:
                os.environ['TIGER_MCTS_SEED'] = str(rng.randrange(2**31))
                move = choose_move(g, max_depth=rollout, playouts=playouts, time_limit=3600)
            moves.append(dict(move_object(move), side='king' if g.player == 1 else 'minister'))
            g.apply(move)
        records.append(dict(version=1, rule_id=RULE_ID, engine='mcts', mode='selfplay',
            result={0:'draw', 1:'king_win', 2:'minister_win'}[g.winner], reason=g.end_reason,
            moves=moves, source='synthetic_mcts', seed=seed, playouts=playouts,
            rollout=rollout, epsilon=epsilon))
        print(f'game {n+1}/{games}: {len(moves)} plies, {records[-1]["result"]}', flush=True)
    return records


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--games', type=int, default=50)
    p.add_argument('--playouts', type=int, default=32)
    p.add_argument('--rollout', type=int, default=40)
    p.add_argument('--epsilon', type=float, default=.1)
    p.add_argument('--seed', type=int, default=23)
    p.add_argument('--output', default='data/selfplay.json')
    args = p.parse_args()
    if args.games < 2 or args.playouts < 1 or args.rollout < 1 or not 0 <= args.epsilon <= 1:
        p.error('games>=2, playouts/rollout>=1, epsilon在0..1')
    records = generate(args.games, args.seed, args.playouts, args.rollout, args.epsilon)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(records, ensure_ascii=False), encoding='utf-8')
    print(f'Saved {out}', flush=True)


if __name__ == '__main__': main()
