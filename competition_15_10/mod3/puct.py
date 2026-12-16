"""PUCT 搜索（AlphaZero 式，无随机走子网络）。

与 mod2 的 MCTS 的区别：
- 选边用先验 P（策略网络给的概率）加探索项，而不是 UCB1；
- 叶子不再随机模拟到底，直接调用价值网络给出估值；
- 搜索结束返回访问次数分布，可作为策略网络的训练标签。

本模块不依赖 torch：策略/价值都以可调用对象传入，方便换网络、也方便单测。

    policy_fn(game) -> {走法: 概率}      # 只需覆盖合法走法
    value_fn(game)  -> float             # 当前行棋方视角，[-1, 1]
"""
from __future__ import annotations

import math
import random
import time
from typing import Callable, Dict, Optional, Tuple

from core.rules import Game

PolicyFn = Callable[[Game], Dict[Tuple, float]]
ValueFn = Callable[[Game], float]

DEFAULT_SIMULATIONS = 64
DEFAULT_C_PUCT = 1.5


class Node:
    __slots__ = ("game", "prior", "parent", "move", "children", "visits", "value_sum",
                 "expanded", "blocked")

    def __init__(self, game: Game, prior: float = 1.0, parent: "Node" = None, move: Tuple = None):
        self.game = game
        self.prior = prior
        self.parent = parent
        self.move = move
        self.children: Dict[Tuple, "Node"] = {}
        self.expanded = False
        self.blocked = False          # 这一步会把局面走回旧样子，剪掉
        self.visits = 0
        self.value_sum = 0.0

    @property
    def q(self) -> float:
        """该节点行棋方视角的平均收益。"""
        return self.value_sum / self.visits if self.visits else 0.0


def uniform_policy(game: Game) -> Dict[Tuple, float]:
    moves = game.legal_moves()
    if not moves:
        return {}
    return {move: 1.0 / len(moves) for move in moves}


def zero_value(game: Game) -> float:
    return 0.0


def _normalized_priors(game: Game, policy_fn: PolicyFn) -> Dict[Tuple, float]:
    moves = game.legal_moves()
    if not moves:
        return {}
    raw = policy_fn(game) or {}
    priors = {}
    for move in moves:
        value = float(raw.get(move, 0.0))
        if not math.isfinite(value):raise ValueError('策略先验必须为有限数')
        priors[move] = value if value > 0 else 0.0
    total = sum(priors.values())
    if total <= 0:
        return {move: 1.0 / len(moves) for move in moves}
    return {move: value / total for move, value in priors.items()}


def _terminal_value(game: Game) -> Optional[float]:
    if not game.is_over():
        return None
    if game.winner in (0, None):
        return 0.0
    return 1.0 if game.winner == game.player else -1.0


def _expand(node: Node, policy_fn: PolicyFn) -> None:
    """只给先验，不急着拷贝棋盘；子节点第一次被选中时才生成局面。"""
    node.expanded = True
    for move, prior in _normalized_priors(node.game, policy_fn).items():
        node.children[move] = Node(None, prior=prior, parent=node, move=move)


def _materialize(child: Node) -> None:
    if child.game is None:
        child.game = child.parent.game.copy()
        child.game.apply(child.move)


def state_key(game: Game) -> tuple:
    """判定“同一局面”的键：棋盘 + 行棋方 + 阶段 + 手牌 + 已吃。"""
    return (tuple(game.board), game.phase, game.player,
            game.sheep_in_hand, game.captured)


def repeated_position(game: Game, limit: int = 64) -> bool:
    """这步走完后的局面，是否在本局历史里出现过（只看最近 limit 手）。"""
    key = state_key(game)
    for snap in list(game.history)[-limit:]:
        if (tuple(snap["board"]), snap["phase"], snap["player"],
                snap["sheep_in_hand"], snap["captured"]) == key:
            return True
    return False


def _select_child(node: Node, c_puct: float) -> Optional[Node]:
    """选 -Q + U 最大的子节点（子节点 Q 是对手视角，所以取负）。"""
    sqrt_total = math.sqrt(max(node.visits, 1))
    best, best_score = None, -float("inf")
    for child in node.children.values():
        if child.blocked:
            continue
        u = c_puct * child.prior * sqrt_total / (1 + child.visits)
        score = -child.q + u
        if score > best_score:
            best, best_score = child, score
    return best


def _simulate(root: Node, policy_fn: PolicyFn, value_fn: ValueFn, c_puct: float,
              avoid_repetition: bool = True) -> None:
    node = root
    path = [node]
    while node.expanded and node.children:
        child = _select_child(node, c_puct)
        if child is None:            # 所有分支都被判定为重复，停在这里
            break
        _materialize(child)
        if avoid_repetition and repeated_position(child.game):
            child.blocked = True     # 剪掉“走回旧局面”的分支，换下一个
            continue
        node = child
        path.append(node)

    value = _terminal_value(node.game)
    if value is None:
        if node.expanded and node.children and _select_child(node, c_puct) is None:
            value = 0.0              # 所有走法都会重复：只能按和棋估值
        else:
            value = float(value_fn(node.game))
            if not math.isfinite(value):raise ValueError('价值预测必须为有限数')
            value = max(-1.0, min(1.0, value))
            _expand(node, policy_fn)

    # 回传：value 是叶子行棋方视角，逐层翻转
    for item in reversed(path):
        item.visits += 1
        item.value_sum += value
        value = -value


def choose(game: Game,
           policy_fn: PolicyFn = uniform_policy,
           value_fn: ValueFn = zero_value,
           simulations: int = DEFAULT_SIMULATIONS,
           c_puct: float = DEFAULT_C_PUCT,
           temperature: float = 0.0,
           rng: Optional[random.Random] = None,
           root_noise: float = 0.0,
           noise_alpha: float = 0.3,
           avoid_repetition: bool = True,
           time_limit: Optional[float] = None,
           stats: Optional[dict] = None,
           root_moves=None,
           ) -> Tuple[Optional[Tuple], Dict[Tuple, float]]:
    """对当前局面做一次 PUCT 搜索。

    返回 (选中的走法, 访问次数分布)；终局返回 (None, {})。
    temperature=0 时选访问次数最多的走法，>0 时按 visits^(1/T) 采样。
    root_noise > 0 时在根节点按 Dirichlet(noise_alpha) 混合先验（自对弈探索用）。
    avoid_repetition=True 时，把“走回本局出现过的局面”的分支直接剪掉。
    """
    if type(simulations) is not int or simulations<1:raise ValueError('simulations必须为正整数')
    if not math.isfinite(c_puct) or c_puct<=0:raise ValueError('c_puct必须为有限正数')
    if not math.isfinite(temperature) or temperature<0:raise ValueError('temperature必须为有限非负数')
    if time_limit is not None and (not math.isfinite(time_limit) or time_limit<=0):
        raise ValueError('time_limit必须为有限正数')
    started=time.monotonic()
    if stats is not None:stats.update(simulations=0,elapsed_seconds=0.0,stopped_by_time=False)
    moves = game.legal_moves()
    if not moves:
        return None, {}

    root = Node(game.copy())
    _expand(root, policy_fn)
    if root_moves is not None:
        root.children = {m: c for m, c in root.children.items() if m in root_moves}
        total_prior = sum(c.prior for c in root.children.values())
        if not root.children or total_prior <= 0:
            raise ValueError("No legal root moves with positive prior")
        for child in root.children.values():
            child.prior /= total_prior
    if root_noise > 0.0 and root.children:
        rng = rng or random.Random()
        noise = [rng.gammavariate(noise_alpha, 1.0) for _ in root.children]
        total_noise = sum(noise) or 1.0
        for (_, child), n in zip(root.children.items(), noise):
            child.prior = (1.0 - root_noise) * child.prior + root_noise * (n / total_noise)
    completed=0
    for _ in range(simulations):
        if time_limit is not None and time.monotonic()-started>=time_limit:break
        _simulate(root, policy_fn, value_fn, c_puct, avoid_repetition)
        completed+=1
    if stats is not None:
        stats.update(simulations=completed,elapsed_seconds=time.monotonic()-started,
                     stopped_by_time=time_limit is not None and completed<simulations)

    total = sum(child.visits for child in root.children.values())
    if total <= 0:
        candidates = {m: c.prior for m, c in root.children.items() if not c.blocked}
        if not candidates:
            candidates = {m: c.prior for m, c in root.children.items()}
        norm = sum(candidates.values()) or 1.0
        distribution = {m: p / norm for m, p in candidates.items()}
        return max(distribution, key=distribution.get), distribution

    distribution = {move: child.visits / total for move, child in root.children.items()}
    if temperature and temperature > 0:
        rng = rng or random.Random()
        weights = {move: prob ** (1.0 / temperature) for move, prob in distribution.items()}
        total_w = sum(weights.values())
        pick = rng.random() * total_w
        acc = 0.0
        for move, weight in weights.items():
            acc += weight
            if pick <= acc:
                return move, distribution
        return next(reversed(weights)), distribution
    return max(distribution, key=distribution.get), distribution
