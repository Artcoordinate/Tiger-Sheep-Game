"""PUCT 自对弈数据生成（实验四）。

每个局面先做 PUCT 搜索，把"访问次数分布"记成策略网络的训练标签 π；
一局结束后按胜负给每个局面打 z（当前行棋方视角：+1 胜 / 0 和 / -1 负）。

默认用均匀先验 + 零估值（不需要任何网络），只用来验证流水线；
传 `--network` 时改用当前 CNN 检查点提供先验和估值。

    python -m mod3.selfplay --games 20 --simulations 64 --output data/puct_selfplay.json
    python -m mod3.selfplay --games 20 --network --output data/puct_selfplay.json
"""
from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from backend import move_object
from core.rules import Game
from mod3.features import RULE_ID
from mod3.puct import DEFAULT_C_PUCT, DEFAULT_SIMULATIONS, choose, uniform_policy, zero_value

POSITION_KEYS = ("board", "phase", "turn", "inHand", "captured", "ply",
                 "sheepPrevious", "sheepBeforePrevious")


def action_id(move: Tuple) -> int:
    """与 mod3.features.action_id 一致：添子=落点，其余=起点*37+落点。"""
    return move[-1] if move[0] == "place" else 37 + move[1] * 37 + move[-1]


def position_of(game: Game, distribution: Dict[Tuple, float]) -> dict:
    record = {
        "board": list(game.board),
        "phase": game.phase,
        "turn": game.player,
        "inHand": game.sheep_in_hand,
        "captured": game.captured,
        "ply": game.moves,
        "sheepPrevious": {str(k): v for k, v in game.sheep_previous.items()},
        "sheepBeforePrevious": {str(k): v for k, v in game.sheep_before_previous.items()},
    }
    record["policy"] = sorted(([action_id(move), round(p, 6)]
                               for move, p in distribution.items()), key=lambda item: item[0])
    return record


def play_one_game(policy_fn: Callable, value_fn: Callable,
                  simulations: int = DEFAULT_SIMULATIONS,
                  c_puct: float = DEFAULT_C_PUCT,
                  rng: Optional[random.Random] = None,
                  max_plies: int = 2000,
                  temperature: float = 1.0,
                  temp_moves: Optional[int] = None,
                  root_noise: float = 0.0) -> dict:
    """跑一局自对弈，返回 {moves, positions, result, reason, winner}。

    temp_moves：前 N 手用 temperature 采样（探索），之后改走访问次数最多的（greedy）。
    root_noise：根节点 Dirichlet 噪声强度，0 表示不加。
    """
    game = Game()
    moves, positions = [], []
    truncated = False
    while not game.is_over():
        if len(moves) >= max_plies:
            truncated = True
            break
        explore = temp_moves is None or len(moves) < temp_moves
        move, distribution = choose(game, policy_fn, value_fn, simulations=simulations,
                                    c_puct=c_puct, temperature=temperature if explore else 0.0,
                                    rng=rng, root_noise=root_noise)
        if move is None:
            break
        positions.append(position_of(game, distribution))
        moves.append(dict(move_object(move), side="king" if game.player == 1 else "minister"))
        game.apply(move)

    for record in positions:
        if truncated or game.winner in (0, None):
            value = 0.0
        else:
            value = 1.0 if game.winner == record["turn"] else -1.0
        record["z"] = value
    winner = game.winner
    return {"moves": moves, "positions": positions, "truncated": truncated,
            "winner": None if truncated else winner,
            "result": "draw" if truncated else {0: "draw", 1: "king_win", 2: "minister_win"}[winner],
            "reason": (f"达到 {max_plies} 手上限" if truncated else game.end_reason)}


def network_policy_value(model_path: Optional[str] = None,
                         policy_path: Optional[str] = None,
                         value_path: Optional[str] = None):
    """用网络提供先验与估值；返回 (policy_fn, value_fn)。

    两种用法：
    - 传 policy_path + value_path：实验四训练出的两个网络；
    - 只传 model_path / 不传：作业三的单网络检查点（cnn_demo.pt）。
    """
    import os

    if policy_path and value_path:
        from mod3.agents import load_agent
        return load_agent(policy_path, value_path)

    from mod3.inference import predict

    if model_path:
        os.environ["TIGER_CNN_MODEL"] = model_path

    cache: Dict[tuple, dict] = {}

    def key_of(game: Game) -> tuple:
        return (tuple(game.board), game.phase, game.player, game.sheep_in_hand,
                game.captured, game.moves,
                tuple(sorted(game.sheep_previous.items())),
                tuple(sorted(game.sheep_before_previous.items())))

    def evaluate(game: Game) -> dict:
        key = key_of(game)
        cached = cache.get(key)
        if cached is None:
            cached = predict(game)
            if len(cache) > 8192:
                cache.clear()
            cache[key] = cached
        return cached

    def policy_fn(game: Game) -> Dict[Tuple, float]:
        priors = {}
        for item in evaluate(game)["recommendations"]:
            move = item["move"]
            key = ("place", move["to"]) if move["kind"] == "place" else \
                  ("eat", move["from"], move["over"], move["to"]) if move["kind"] == "eat" else \
                  ("move", move["from"], move["to"])
            priors[key] = item["probability"]
        return priors

    def value_fn(game: Game) -> float:
        return float(evaluate(game)["value"])

    return policy_fn, value_fn


def generate(games: int, simulations: int, c_puct: float, seed: int,
             use_network: bool, model_path: Optional[str] = None,
             temperature: float = 1.0, policy_model: Optional[str] = None,
             value_model: Optional[str] = None, root_noise: float = 0.0,
             temp_moves: Optional[int] = None, max_plies: int = 200) -> List[dict]:
    rng = random.Random(seed)
    if use_network:
        policy_fn, value_fn = network_policy_value(model_path, policy_model, value_model)
        source = "puct_network" if not (policy_model and value_model) else "puct_twonet"
    else:
        policy_fn, value_fn = uniform_policy, zero_value
        source = "puct_uniform"

    records = []
    attempts = 0
    while len(records) < games:
        attempts += 1
        if attempts > games * 8:
            raise RuntimeError("自对弈反复超时，无法产生足够的胜负局，请提高 --max-plies 或换 --seed")
        started = time.time()
        game = play_one_game(policy_fn, value_fn, simulations=simulations,
                             c_puct=c_puct, rng=rng, temperature=temperature,
                             temp_moves=temp_moves, root_noise=root_noise,
                             max_plies=max_plies)
        if game["truncated"]:
            print(f"  跳过一局（超过 {max_plies} 手仍未分胜负），重下 ...", flush=True)
            continue
        records.append(dict(version=1, rule_id=RULE_ID, engine="puct", mode="selfplay",
                            result=game["result"], reason=game["reason"],
                            moves=game["moves"], positions=game["positions"],
                            source=source, seed=seed, simulations=simulations,
                            c_puct=c_puct, temperature=temperature,
                            temp_moves=temp_moves, root_noise=root_noise))
        print(f"game {len(records)}/{games}: {len(game['moves'])} plies, "
              f"{game['result']}, {time.time() - started:.1f}s", flush=True)
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description="PUCT 自对弈数据生成")
    parser.add_argument("--games", type=int, default=20)
    parser.add_argument("--simulations", type=int, default=DEFAULT_SIMULATIONS)
    parser.add_argument("--c-puct", type=float, default=DEFAULT_C_PUCT)
    parser.add_argument("--temperature", type=float, default=1.0)
    parser.add_argument("--seed", type=int, default=20261210)
    parser.add_argument("--network", action="store_true", help="用当前 CNN 检查点做先验与估值")
    parser.add_argument("--model", default=None, help="作业三单网络检查点（cnn_demo.pt）")
    parser.add_argument("--policy-model", default=None, help="实验四策略网络检查点")
    parser.add_argument("--value-model", default=None, help="实验四价值网络检查点")
    parser.add_argument("--root-noise", type=float, default=0.25, help="根节点 Dirichlet 噪声")
    parser.add_argument("--temp-moves", type=int, default=20, help="前 N 手按 temperature 采样")
    parser.add_argument("--max-plies", type=int, default=200, help="单局手数上限，超出按和棋处理")
    parser.add_argument("--output", default="data/puct_selfplay.json")
    args = parser.parse_args()
    if args.games < 1 or args.simulations < 1:
        parser.error("games/simulations 必须 >= 1")

    records = generate(args.games, args.simulations, args.c_puct, args.seed,
                       args.network, args.model, args.temperature,
                       args.policy_model, args.value_model,
                       args.root_noise, args.temp_moves, args.max_plies)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {len(records)} games -> {output}")


if __name__ == "__main__":
    main()
