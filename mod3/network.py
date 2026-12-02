import torch
from torch import nn
from .features import CHANNELS, ACTION_SIZE


class PolicyValueNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.body = nn.Sequential(nn.Conv2d(CHANNELS, 32, 3, padding=1), nn.ReLU(),
                                  nn.Conv2d(32, 32, 3, padding=1), nn.ReLU())
        self.policy = nn.Sequential(nn.Conv2d(32, 8, 1), nn.ReLU(), nn.Flatten(),
                                    nn.Linear(8 * 9 * 5, ACTION_SIZE))
        self.value = nn.Sequential(nn.Conv2d(32, 4, 1), nn.ReLU(), nn.Flatten(),
                                   nn.Linear(4 * 9 * 5, 64), nn.ReLU(), nn.Linear(64, 1), nn.Tanh())

    def forward(self, x):
        h = self.body(x)
        return self.policy(h), self.value(h).squeeze(-1)
