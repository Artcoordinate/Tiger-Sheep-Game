# -*- coding: utf-8 -*-
"""AlphaZero 引擎入口：PUCT 搜索 + 策略网络 + 价值网络。

    choose_move(game) -> 走法 | None

对应实验四的「MCTS + CNN」融合：先验来自策略网络，叶子估值来自价值网络。
环境变量：
    TIGER_PUCT_SIMS   每步模拟次数，默认 64
"""

from __future__ import annotations

import os

from .agents import load_agent
from .puct import choose


def choose_move(game, simulations=None, temperature=0.0):
    if game.is_over():
        return None
    if not game.legal_moves():
        return None
    simulations = int(simulations or os.environ.get("TIGER_PUCT_SIMS", 64))
    policy_fn, value_fn = load_agent()
    move, _ = choose(game, policy_fn, value_fn,
                     simulations=simulations, temperature=temperature)
    return move
