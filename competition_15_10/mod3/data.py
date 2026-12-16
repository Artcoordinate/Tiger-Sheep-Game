import hashlib
import json
from pathlib import Path
import torch
from backend import move_tuple
from core.rules import Game
from .features import RULE_ID, encode, action_id, legal_mask
from .sgf import parse_sgf


def replay(record):
    """只接受按本版规则走完的对局；结果/轮次错误直接拒绝。"""
    if record.get('version') != 1:
        raise ValueError('棋谱version必须为1')
    if record.get('rule_id') not in (None, RULE_ID,'rules-20261209-third-repeat'):
        raise ValueError('棋谱规则指纹不匹配')
    moves = record.get('moves')
    if not isinstance(moves, list) or not 1 <= len(moves) <= 1000000:
        raise ValueError('训练棋谱须有1..1000000步')
    g, samples = Game(), []
    for i, obj in enumerate(moves, 1):
        try:
            if obj.get('side') != ('king' if g.player == 1 else 'minister'):
                raise ValueError('行棋方错误')
            move = move_tuple(obj)
            if move not in g.legal_moves(): raise ValueError('非法动作或终局后继续走子')
            samples.append((encode(g), action_id(move), legal_mask(g), g.player))
            g.apply(move)
        except (ValueError, AttributeError) as e:
            raise ValueError(f'第{i}步：{e}') from None
    if not g.is_over() and record.get('win_reason') in ('timeout','resign'):
        loser = 2 if record.get('result')=='king_win' else 1 if record.get('result')=='minister_win' else None
        if loser is None: raise ValueError('超时/认输结果不能是和棋')
        getattr(g,'declare_timeout' if record['win_reason']=='timeout' else 'resign')(loser)
    result = {1: 'king_win', 2: 'minister_win', 0: 'draw', None: None}[g.winner]
    if result is None or result != record.get('result'):
        raise ValueError('对局未结束或result与实际终局不一致；不接受旧规则棋谱')
    targets = [(x, a, mask, 0.0 if g.winner == 0 else (1.0 if side == g.winner else -1.0))
               for x, a, mask, side in samples]
    identity = hashlib.sha256(json.dumps(moves, sort_keys=True).encode()).hexdigest()
    return identity, targets


def load_games(path):
    path = Path(path)
    files = sorted(p for p in path.rglob('*') if p.suffix.lower() in ('.json', '.sgf')) if path.is_dir() else [path]
    games, seen = [], set()
    for file in files:
        raw = file.read_text(encoding='utf-8-sig')
        records = parse_sgf(raw) if file.suffix.lower() == '.sgf' else json.loads(raw)
        if isinstance(records, dict): records = [records]
        if not isinstance(records, list): raise ValueError(f'{file}:需要棋谱对象或数组')
        for n, record in enumerate(records, 1):
            try:
                key, samples = replay(record)
            except (ValueError, TypeError, AttributeError) as e:
                raise ValueError(f'{file.name} 第{n}局：{e}') from None
            if key not in seen:
                games.append((key, samples))
                seen.add(key)
    if len(games) < 2: raise ValueError('至少需要两局不重复的完整合法棋谱，按整局划分训练/验证')
    return games


def tensors(games):
    rows = [row for _, samples in games for row in samples]
    return (torch.stack([r[0] for r in rows]), torch.tensor([r[1] for r in rows]),
            torch.stack([r[2] for r in rows]), torch.tensor([r[3] for r in rows]))
