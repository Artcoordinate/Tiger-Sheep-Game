# -*- coding: utf-8 -*-
"""手写 Adam。

本机 PyTorch 缺少 sympy，`torch.optim` 一导入就会连带 `torch._dynamo → sympy`
报 ModuleNotFoundError；这里用等价实现绕开，接口与 `torch.optim.Adam` 基本一致：
    opt = Adam(model.parameters(), lr=1e-3)
    opt.zero_grad(); loss.backward(); opt.step()
"""

from __future__ import annotations

import torch


class Adam:
    def __init__(self, params, lr: float = 1e-3, betas=(0.9, 0.999), eps: float = 1e-8):
        self.params = [p for p in params if p.requires_grad]
        self.lr, self.eps = lr, eps
        self.b1, self.b2 = betas
        self.m = [torch.zeros_like(p) for p in self.params]
        self.v = [torch.zeros_like(p) for p in self.params]
        self.t = 0

    def zero_grad(self):
        for p in self.params:
            p.grad = None

    def step(self):
        self.t += 1
        with torch.no_grad():
            for i, p in enumerate(self.params):
                grad = p.grad
                if grad is None:
                    continue
                self.m[i] = self.b1 * self.m[i] + (1 - self.b1) * grad
                self.v[i] = self.b2 * self.v[i] + (1 - self.b2) * grad * grad
                m_hat = self.m[i] / (1 - self.b1 ** self.t)
                v_hat = self.v[i] / (1 - self.b2 ** self.t)
                p -= self.lr * m_hat / (v_hat.sqrt() + self.eps)
