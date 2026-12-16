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
    # Construct in one tensor call instead of hundreds of scalar writes.
    grid = [[0.] * 45 for _ in range(10)]
    constants = [1., float(game.player==1), float(game.phase==1),
                 game.sheep_in_hand/SHEEP_IN_HAND, game.captured/TIGER_WIN_CAPTURE,
                 game.moves/(game.moves+300)]
    for i,(r,c) in enumerate(game.spec.points):
        j = 5*r+c
        if game.board[i]:
            grid[game.board[i]-1][j] = 1.
        for ch, val in enumerate(constants,2):
            grid[ch][j] = val
        grid[8][j] = (game.sheep_previous.get(i,-1)+1)/37
        grid[9][j] = (game.sheep_before_previous.get(i,-1)+1)/37
    return torch.tensor(grid,dtype=torch.float32).reshape(10,9,5)


def action_id(move):
    return move[-1] if move[0] == 'place' else 37 + move[1] * 37 + move[-1]


def legal_mask(game):
    mask = torch.zeros(ACTION_SIZE, dtype=torch.bool)
    for move in game.legal_moves():
        mask[action_id(move)] = True
    return mask
