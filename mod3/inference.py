import os
from pathlib import Path
from threading import Lock
import torch
from backend import move_object
from .features import RULE_ID, encode, legal_mask, action_id
from .network import PolicyValueNet

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = ROOT / 'models/cnn_demo.pt'
_lock = Lock()
_cache = None
torch.set_num_threads(2)


def model_path():
    return Path(os.environ.get('TIGER_CNN_MODEL', str(DEFAULT_MODEL))).resolve()


def checkpoint():
    global _cache
    path = model_path()
    if not path.is_file():
        raise ValueError('CNN模型不存在，请先训练或设置 TIGER_CNN_MODEL')
    key = (str(path), path.stat().st_mtime_ns, path.stat().st_size)
    with _lock:
        if _cache is None or _cache[0] != key:
            data = torch.load(path, map_location='cpu', weights_only=True)
            if data.get('rule_id') != RULE_ID or data.get('format') != 1:
                raise ValueError('模型规则不匹配：需要23枚大臣、吃11枚获胜的本版棋盘模型')
            model = PolicyValueNet()
            model.load_state_dict(data['state_dict'])
            model.eval()
            _cache = (key, model, data.get('metadata', {}))
        return _cache[1:]


def status():
    try:
        _, metadata = checkpoint()
        return dict(ready=True, model=model_path().name, rule_id=RULE_ID, metadata=metadata)
    except Exception as e:
        return dict(ready=False, error=str(e), rule_id=RULE_ID)


def predict(game):
    model, metadata = checkpoint()
    legal = game.legal_moves()
    if not legal:
        return dict(move=None, value=None, recommendations=[], model=model_path().name,
                    metadata=metadata, perspective='current_player', turn=game.player)
    with torch.inference_mode():
        logits, value = model(encode(game).unsqueeze(0))
        probabilities = torch.softmax(logits[0].masked_fill(~legal_mask(game), -1e9), dim=0)
    ranked = sorted(((m, float(probabilities[action_id(m)])) for m in legal),
                    key=lambda item: item[1], reverse=True)
    return dict(move=move_object(ranked[0][0]), value=float(value[0]),
                recommendations=[dict(move=move_object(m), probability=p) for m, p in ranked],
                model=model_path().name, metadata=metadata,
                perspective='current_player', turn=game.player)


def choose_move(game):
    from backend import move_tuple
    move = predict(game)['move']
    return None if move is None else move_tuple(move)
