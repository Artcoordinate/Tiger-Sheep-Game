"""B 的状态/动作对象与 A 的 Game 之间的边界。状态由浏览器持有。"""
from core.rules import Game
from core.board import SHEEP_IN_HAND, SHEEP_TOTAL


def integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'需要 {low}..{high} 的整数')
    return value


def load_state(data):
    if not isinstance(data, dict):
        raise ValueError('state 必须是对象')
    g = Game()
    board = data.get('board')
    if not isinstance(board, list) or len(board) != 37:
        raise ValueError('board 必须为 37 长数组')
    g.board = [integer(v, 0, 2) for v in board]
    g.player = integer(data.get('turn'), 1, 2)
    g.phase = integer(data.get('phase'), 1, 2)
    g.sheep_in_hand = integer(data.get('inHand'), 0, SHEEP_IN_HAND)
    g.captured = integer(data.get('captured'), 0, SHEEP_TOTAL)
    g.moves = integer(data.get('ply'), 0, 1000000)
    previous = data.get('sheepPrevious', {})
    if not isinstance(previous, dict) or len(previous)>23: raise ValueError('sheepPrevious格式错误')
    for pos, origin in previous.items():
        try: index = int(pos)
        except (ValueError, TypeError): raise ValueError('大臣历史位置错误') from None
        integer(index,0,36); integer(origin,0,36)
        if g.board[index]!=2 or origin not in g.spec.adj[index]: raise ValueError('大臣历史与棋盘不符')
        g.sheep_previous[index] = origin
    if board.count(1) != 2 or board.count(2) + g.sheep_in_hand + g.captured != SHEEP_TOTAL:
        raise ValueError('棋子数量不守恒：2 王、23 大臣（含手牌和被吃）')
    if g.phase != (1 if g.sheep_in_hand else 2):
        raise ValueError('phase 与 inHand 不一致')
    older = data.get('sheepBeforePrevious',{})
    if not isinstance(older,dict) or len(older)>23: raise ValueError('sheepBeforePrevious格式错误')
    for pos,origin in older.items():
        try: index=int(pos)
        except (ValueError,TypeError): raise ValueError('历史位置错误') from None
        integer(index,0,36);integer(origin,0,36)
        if index not in g.sheep_previous or origin not in g.spec.adj[g.sheep_previous[index]]: raise ValueError('历史移动连线错误')
        g.sheep_before_previous[index]=origin
    g._check_end()
    return g


def move_object(m):
    if m is None:
        return None
    return dict(kind=m[0], to=m[-1], **{'from': -1 if m[0] == 'place' else m[1]},
                over=m[2] if m[0] == 'eat' else -1)


def move_tuple(m):
    if not isinstance(m, dict) or m.get('kind') not in ('place', 'move', 'eat'):
        raise ValueError('动作必须包含 kind: place/move/eat')
    to = integer(m.get('to'), 0, 36)
    if m['kind'] == 'place':
        return ('place', to)
    frm = integer(m.get('from'), 0, 36)
    if m['kind'] == 'eat':
        return ('eat', frm, integer(m.get('over'), 0, 36), to)
    return ('move', frm, to)


def dump_state(g):
    return dict(board=g.board[:], turn=g.player, phase=g.phase,
                inHand=g.sheep_in_hand, captured=g.captured, ply=g.moves,
                lastMove=move_object(g.last_move), over=g.is_over(),
                winner=g.winner, reason=g.end_reason, win_reason=g.win_reason,
                sheepPrevious=g.sheep_previous.copy(),sheepBeforePrevious=g.sheep_before_previous.copy(),
                rule_id="rules-20261209-third-repeat",
                legalMoves=[move_object(m) for m in g.legal_moves()])
