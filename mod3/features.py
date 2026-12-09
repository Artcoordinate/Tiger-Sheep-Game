import hashlib
import json
import torch
from core.board import BOARD_37, SHEEP_TOTAL, SHEEP_IN_HAND
from core.rules import TIGER_WIN_CAPTURE

CHANNELS, ROWS, COLS = 10, 9, 5
ACTION_SIZE = 37 + 37 * 37
RULE_ID = hashlib.sha256(json.dumps(dict(points=BOARD_37.points, edges=BOARD_37.edges,
    initial=BOARD_37.initial, total=SHEEP_TOTAL, hand=SHEEP_IN_HAND,
    capture=TIGER_WIN_CAPTURE, first=1, draw=None, anti_reverse="third_per_piece", clock_seconds=2400), sort_keys=True).encode()).hexdigest()


def encode(game):
    """绝对棋子通道；价值输出视角为当前行棋方。无效格全为零。"""
    x = torch.zeros(CHANNELS, ROWS, COLS)
    for i, (r, c) in enumerate(game.spec.points):
        x[0, r, c] = game.board[i] == 1
        x[1, r, c] = game.board[i] == 2
        x[2, r, c] = 1
        x[3, r, c] = game.player == 1
        x[4, r, c] = game.phase == 1
        x[5, r, c] = game.sheep_in_hand / SHEEP_IN_HAND
        x[6, r, c] = game.captured / TIGER_WIN_CAPTURE
        x[7, r, c] = game.moves / (game.moves + 300)
        x[8,r,c] = (game.sheep_previous.get(i,-1)+1) / 37
        x[9,r,c] = (game.sheep_before_previous.get(i,-1)+1) / 37
    return x


def action_id(move):
    return move[-1] if move[0] == 'place' else 37 + move[1] * 37 + move[-1]


def legal_mask(game):
    mask = torch.zeros(ACTION_SIZE, dtype=torch.bool)
    for move in game.legal_moves():
        mask[action_id(move)] = True
    return mask
