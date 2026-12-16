# -*- coding: utf-8 -*-
"""实验四：用 PUCT 自对弈数据训练「策略网络」和「价值网络」。

数据：`data/puct_selfplay.json`（由 `python -m mod3.selfplay --network` 生成）
每个局面带：
    policy: [[动作编号, 概率], ...]   —— 策略网络的软标签 π（PUCT 的访问分布）
    z:      -1 / 0 / +1               —— 价值网络的标签（当前行棋方视角）

策略网络按 π 做交叉熵；价值网络把 z 映射成 3 类（负/和/胜）做交叉熵，
输出标量 v = P(win) - P(loss)。

    python -m mod3.train_rl --input data/puct_selfplay.json --epochs 2
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import torch
from torch.nn import functional as F

from backend import load_state
from mod3.features import ACTION_SIZE, RULE_ID, encode
from mod3.optim import Adam
from mod3.policy_net import PolicyNet
from mod3.value_net import ValueNet, class_of


def positions_from_moves(record, index):
    """没有 positions 的棋谱（如 balanced_initial_games.json）：重放局面，
    用实际走法当策略标签（one-hot），用最终胜负当价值标签。"""
    from backend import move_tuple
    from core.rules import Game
    from mod3.features import action_id

    game = Game()
    xs, pis, turns = [], [], []
    for step, obj in enumerate(record["moves"], 1):
        move = move_tuple(obj)
        if move not in game.legal_moves():
            raise ValueError(f"第 {index} 局第 {step} 手非法")
        pi = torch.zeros(ACTION_SIZE, dtype=torch.float32)
        pi[action_id(move)] = 1.0
        xs.append(encode(game))
        pis.append(pi)
        turns.append(game.player)
        game.apply(move)
    result = {1: "king_win", 2: "minister_win", 0: "draw", None: None}[game.winner]
    if result != record.get("result"):
        raise ValueError(f"第 {index} 局 result 与重放不一致")
    winner = game.winner
    zs = [0.0 if winner == 0 else (1.0 if winner == turn else -1.0) for turn in turns]
    return xs, pis, zs


def load_positions(path: Path):
    """读棋谱，返回 (局描述, x, π, z) 列表；按整局分组，避免泄漏。

    两种输入：
    - 自对弈数据：每个局面自带 positions[].policy 与 z；
    - 普通棋谱（balanced_initial_games.json）：只有 moves，按实际走法现推标签。
    """
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        raw = [raw]
    games = []
    for index, record in enumerate(raw, 1):
        if record.get("rule_id") != RULE_ID:
            raise ValueError(f"第 {index} 局 rule_id 与当前规则不匹配")
        positions = record.get("positions") or []
        if positions:
            xs, pis, zs = [], [], []
            for pos in positions:
                game = load_state(pos)
                pi = torch.zeros(ACTION_SIZE, dtype=torch.float32)
                for action, prob in pos["policy"]:
                    pi[int(action)] = float(prob)
                total = float(pi.sum())
                if total <= 0:
                    raise ValueError(f"第 {index} 局有局面策略概率全为 0")
                xs.append(encode(game))
                pis.append(pi / total)
                zs.append(float(pos["z"]))
        else:
            xs, pis, zs = positions_from_moves(record, index)
        games.append(dict(index=index, x=torch.stack(xs), pi=torch.stack(pis),
                          z=torch.tensor(zs, dtype=torch.float32)))
    if len(games) < 2:
        raise ValueError("至少需要两局数据")
    return games


def split_games(games, seed: int):
    order = list(range(len(games)))
    random.Random(seed).shuffle(order)
    cut = max(1, min(len(games) - 1, round(len(games) * 0.8)))
    return [games[i] for i in order[:cut]], [games[i] for i in order[cut:]]


def pack(games):
    return (torch.cat([g["x"] for g in games]), torch.cat([g["pi"] for g in games]),
            torch.cat([g["z"] for g in games]))


def policy_metrics(model, x, pi):
    model.eval()
    with torch.inference_mode():
        logits = model(x)
        loss = -(pi * F.log_softmax(logits, dim=1)).sum(1).mean().item()
        accuracy = (logits.argmax(1) == pi.argmax(1)).float().mean().item()
    return dict(policy_ce=loss, policy_accuracy=accuracy)


def value_metrics(model, x, z):
    model.eval()
    with torch.inference_mode():
        logits, value = model(x)
        loss = F.cross_entropy(logits, class_of(z)).item()
        accuracy = (logits.argmax(1) == class_of(z)).float().mean().item()
    return dict(value_ce=loss, value_accuracy=accuracy, value_mae=(value - z).abs().mean().item())


def train_policy(model, x, pi, epochs, batch, lr, seed, val=None):
    optimizer = Adam(model.parameters(), lr=lr)
    history = []
    n = len(x)
    for epoch in range(1, epochs + 1):
        model.train()
        order = torch.randperm(n, generator=torch.Generator().manual_seed(seed + epoch))
        total = 0.0
        for start in range(0, n, batch):
            ids = order[start:start + batch]
            loss = -(pi[ids] * F.log_softmax(model(x[ids]), dim=1)).sum(1).mean()
            optimizer.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 5)
            optimizer.step()
            total += loss.item() * len(ids)
        row = dict(epoch=epoch, train_policy_ce=total / n)
        if val is not None:
            row.update(policy_metrics(model, val[0], val[1]))
        history.append(row)
        print("  policy " + json.dumps(row), flush=True)
    return history


def train_value(model, x, z, epochs, batch, lr, seed, val=None):
    optimizer = Adam(model.parameters(), lr=lr)
    history = []
    n = len(x)
    target = class_of(z)
    for epoch in range(1, epochs + 1):
        model.train()
        order = torch.randperm(n, generator=torch.Generator().manual_seed(seed + epoch))
        total = 0.0
        for start in range(0, n, batch):
            ids = order[start:start + batch]
            logits, _ = model(x[ids])
            loss = F.cross_entropy(logits, target[ids])
            optimizer.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 5)
            optimizer.step()
            total += loss.item() * len(ids)
        row = dict(epoch=epoch, train_value_ce=total / n)
        if val is not None:
            row.update(value_metrics(model, val[0], val[1]))
        history.append(row)
        print("  value  " + json.dumps(row), flush=True)
    return history


def checkpoint(model, metadata):
    return dict(format=2, rule_id=RULE_ID, state_dict=model.state_dict(), metadata=metadata)


def main():
    parser = argparse.ArgumentParser(description="实验四：用自对弈数据训练策略/价值网络")
    parser.add_argument("--input", default="data/puct_selfplay.json")
    parser.add_argument("--policy-out", default="models/policy_rl.pt")
    parser.add_argument("--value-out", default="models/value_rl.pt")
    parser.add_argument("--report", default="reports/rl_training.json")
    parser.add_argument("--epochs", type=int, default=2)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--policy-init", default="models/cnn_demo.pt",
                        help="策略网络初始权重；传空字符串则随机初始化")
    parser.add_argument("--value-init", default="",
                        help="价值网络初始权重（第 2 轮迭代时传上一轮的 value_rl.pt）")
    parser.add_argument("--round", type=int, default=1, help="第几轮迭代，写进报告")
    args = parser.parse_args()
    if args.epochs < 1 or args.batch_size < 1:
        parser.error("epochs / batch-size 必须 >= 1")

    torch.manual_seed(args.seed)
    torch.set_num_threads(2)

    print(f"读取自对弈数据：{args.input}", flush=True)
    games = load_positions(Path(args.input))
    train_games, val_games = split_games(games, args.seed)
    x, pi, z = pack(train_games)
    vx, vpi, vz = pack(val_games)
    print(f"  {len(games)} 局，训练 {len(x)} 局面，验证 {len(vx)} 局面", flush=True)

    policy = PolicyNet()
    if args.policy_init:
        init = torch.load(args.policy_init, map_location="cpu", weights_only=True)
        policy.load_shared_weights(init["state_dict"])
        print(f"  策略网络已从 {args.policy_init} 热启动", flush=True)
    value = ValueNet()
    if args.value_init:
        init = torch.load(args.value_init, map_location="cpu", weights_only=True)
        value.load_state_dict(init["state_dict"])
        print(f"  价值网络已从 {args.value_init} 热启动", flush=True)

    policy_history = train_policy(policy, x, pi, args.epochs, args.batch_size, args.lr,
                                  args.seed, val=(vx, vpi))
    value_history = train_value(value, x, z, args.epochs, args.batch_size, args.lr,
                                args.seed, val=(vx, vz))

    metadata = dict(round=args.round, seed=args.seed, games=len(games),
                    train_positions=int(len(x)), validation_positions=int(len(vx)),
                    epochs=args.epochs, lr=args.lr, batch_size=args.batch_size,
                    input=Path(args.input).name, policy_init=args.policy_init or None)

    for model, path, history, metrics in (
            (policy, args.policy_out, policy_history, policy_metrics(policy, vx, vpi)),
            (value, args.value_out, value_history, value_metrics(value, vx, vz))):
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        torch.save(checkpoint(model, dict(metadata, final=metrics, history=history)), out)
        print(f"已保存 {out}  {json.dumps(metrics)}", flush=True)

    report = Path(args.report)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(dict(metadata=metadata, policy_history=policy_history,
                                      value_history=value_history), ensure_ascii=False, indent=2),
                      encoding="utf-8")
    print(f"报告：{report}", flush=True)


if __name__ == "__main__":
    main()
