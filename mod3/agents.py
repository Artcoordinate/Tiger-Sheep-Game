# -*- coding: utf-8 -*-
"""把训练好的策略网络 / 价值网络包装成 PUCT 需要的两个函数。

    policy_fn(game) -> {走法: 概率}
    value_fn(game)  -> float   # 当前行棋方视角，[-1, 1]

两个网络分别存成两个检查点（format=2，带 rule_id），这里负责加载与缓存。
"""

from __future__ import annotations

import os
from pathlib import Path

import torch

from mod3.features import action_id, encode, legal_mask
from mod3.policy_net import PolicyNet
from mod3.value_net import ValueNet

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_POLICY = ROOT / "models" / "policy_rl.pt"
DEFAULT_VALUE = ROOT / "models" / "value_rl.pt"

_cache: dict = {}


def _load(path: Path, model):
    """按 (路径, mtime, 大小) 缓存，避免每步都读盘。"""
    from mod3.features import RULE_ID

    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError(f"模型不存在：{path}（先跑 python -m mod3.train_rl）")
    key = (str(path), path.stat().st_mtime_ns, path.stat().st_size)
    hit = _cache.get(key)
    if hit is None:
        data = torch.load(path, map_location="cpu", weights_only=True)
        if data.get("format") != 2 or data.get("rule_id") != RULE_ID:
            raise ValueError(f"模型格式或规则指纹不匹配：{path.name}")
        model.load_state_dict(data["state_dict"])
        model.eval()
        hit = (model, data.get("metadata", {}))
        _cache[key] = hit
    return hit


def load_policy(path=None):
    return _load(Path(path or os.environ.get("TIGER_POLICY_MODEL", DEFAULT_POLICY)), PolicyNet())


def load_value(path=None):
    return _load(Path(path or os.environ.get("TIGER_VALUE_MODEL", DEFAULT_VALUE)), ValueNet())


def make_functions(policy=None, value=None, cache_size: int = 8192):
    """返回 (policy_fn, value_fn)；同一局面只跑一次网络。"""
    policy = policy or load_policy()[0]
    value = value or load_value()[0]
    cache: dict = {}

    def key_of(game):
        return (tuple(game.board), game.phase, game.player, game.sheep_in_hand,
                game.captured, game.moves,
                tuple(sorted(game.sheep_previous.items())),
                tuple(sorted(game.sheep_before_previous.items())))

    def evaluate(game):
        key = key_of(game)
        hit = cache.get(key)
        if hit is None:
            with torch.inference_mode():
                x = encode(game).unsqueeze(0)
                probs = torch.softmax(policy(x)[0].masked_fill(~legal_mask(game), -1e9), dim=0)
                v = float(value(x)[1][0])
            hit = (probs, v)
            if len(cache) > cache_size:
                cache.clear()
            cache[key] = hit
        return hit

    def policy_fn(game):
        probs, _ = evaluate(game)
        return {move: float(probs[action_id(move)]) for move in game.legal_moves()}

    def value_fn(game):
        return evaluate(game)[1]

    return policy_fn, value_fn


def load_agent(policy_path=None, value_path=None):
    """一次加载两个网络并返回 (policy_fn, value_fn)。"""
    policy = load_policy(policy_path)[0]
    value = load_value(value_path)[0]
    return make_functions(policy, value)
