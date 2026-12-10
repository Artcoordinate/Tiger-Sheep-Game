# -*- coding: utf-8 -*-
"""策略网络：输出 1406 类走法 logits。

结构与作业三的策略头保持一致（body 两层卷积 + 1×1 卷积 + 全连接），
所以可以直接从作业三的 `models/cnn_demo.pt` 里热启动 body/policy 的权重。

动作编号见 mod3.features.action_id：
    添子 = 落点（0..36）
    走/吃 = 37 + 起点 * 37 + 落点
"""

from __future__ import annotations

import torch
from torch import nn

from .features import ACTION_SIZE, CHANNELS, COLS, ROWS


class PolicyNet(nn.Module):
    def __init__(self, channels: int = 32, head: int = 8):
        super().__init__()
        self.body = nn.Sequential(
            nn.Conv2d(CHANNELS, channels, 3, padding=1), nn.ReLU(),
            nn.Conv2d(channels, channels, 3, padding=1), nn.ReLU(),
        )
        self.policy = nn.Sequential(
            nn.Conv2d(channels, head, 1), nn.ReLU(), nn.Flatten(),
            nn.Linear(head * ROWS * COLS, ACTION_SIZE),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.policy(self.body(x))

    def load_shared_weights(self, state_dict: dict) -> None:
        """从作业三的 PolicyValueNet 里挑出 body.* / policy.* 覆盖过来。"""
        own = self.state_dict()
        shared = {k: v for k, v in state_dict.items()
                  if k in own and own[k].shape == v.shape}
        if not shared:
            raise ValueError("检查点里没有可复用的策略层权重")
        own.update(shared)
        self.load_state_dict(own)
