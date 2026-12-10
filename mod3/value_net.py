# -*- coding: utf-8 -*-
"""价值网络：3 层卷积 + ReLU + softmax(3 类)，输出标量 v = P(win) - P(loss)。

老师实验四的要求：
- 3 层卷积神经网络；
- 中间层 ReLU；
- 最后一层 softmax；
- 分类交叉熵损失；
- 输出一个标量 v，表示当前局面对**当前行棋方**的评估。

三类是「负 / 和 / 胜」，对应 z = -1 / 0 / +1。
"""

from __future__ import annotations

import torch
from torch import nn

from .features import CHANNELS, COLS, ROWS

CLASSES = 3          # 0 = 负, 1 = 和, 2 = 胜
CLASS_NAMES = ("loss", "draw", "win")


def class_of(z: torch.Tensor) -> torch.Tensor:
    """把 z ∈ {-1, 0, +1} 映射成类别 0/1/2。"""
    return (z + 1).round().long().clamp(0, 2)


class ValueNet(nn.Module):
    def __init__(self, channels=(32, 64, 64), fc: int = 128):
        super().__init__()
        c1, c2, c3 = channels
        self.features = nn.Sequential(
            nn.Conv2d(CHANNELS, c1, 3, padding=1), nn.ReLU(),
            nn.Conv2d(c1, c2, 3, padding=1), nn.ReLU(),
            nn.Conv2d(c2, c3, 3, padding=1), nn.ReLU(),
            nn.Flatten(),
            nn.Linear(c3 * ROWS * COLS, fc), nn.ReLU(),
            nn.Linear(fc, CLASSES),
        )

    def forward(self, x: torch.Tensor):
        logits = self.features(x)
        probs = torch.softmax(logits, dim=1)
        value = probs[:, 2] - probs[:, 0]      # P(win) - P(loss) ∈ [-1, 1]
        return logits, value
