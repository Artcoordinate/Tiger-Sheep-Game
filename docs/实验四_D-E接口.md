# 实验四：D / E 接口约定与交接清单

> 版本：2026-12-09　适用分支：`feature/D-4start`
> 一句话：**棋谱按 `rule_id` 认版本，状态编码/动作编号/价值视角以本文为准，D 给搜索入口，E 给两个网络和权重。**

## 1. 棋谱（数据）的位置和版本

| 文件 | 内容 | 状态 |
|---|---|---|
| `data/balanced_initial_games.json` | 50 局 Alpha-Beta 合成均衡棋谱（虎胜 25 / 羊胜 25），用于策略网络初始监督训练 | 现行 |
| `data/demo_games.json` | 旧 12 局演示数据（全虎胜） | 仅追溯，不用于训练 |
| `data/puct_selfplay.json` | 实验四自对弈数据（由 `python -m mod3.selfplay` 生成） | 待生成 |

**版本判定只认 `rule_id`**：

```python
from mod3.features import RULE_ID   # 6b4e7ec0ac2276b92f105d96f6b59a280ca75dbd9b7a13e977d967403a9f625c
```

- 每条棋谱记录都带 `rule_id`，与该值不一致的一律拒收。
- 当前规则版本：`rules-20261209-third-repeat`（23 大臣、吃 11 胜、40 分钟超时、**同一枚大臣禁止第三次往返**、取消 300 手和棋）。
- 旧 8 通道权重、旧规则棋谱**不兼容**，不要混用。

校验方式：把每条棋谱逐手喂给 `core.rules.Game`，走法必须都在 `legal_moves()` 里，末局面必须与 `result` 一致。现行 50 局已校验：1877 手、0 个非法走法。

## 2. 状态编码 / 动作编号 / 价值视角

### 2.1 状态

编码实现：`mod3/features.encode(game)`，输出 `torch.FloatTensor`，形状 `10 × 9 × 5`。

| 通道 | 含义 |
|---|---|
| 0 | 虎（王）位置 |
| 1 | 羊（大臣）位置 |
| 2 | 合法点掩码（37 个点中有效的置 1） |
| 3 | 当前行棋方是否为虎 |
| 4 | 是否处于添子阶段（phase == 1） |
| 5 | 手中待放大臣数 / 15 |
| 6 | 已被吃大臣数 / 11 |
| 7 | 已走步数 / (步数 + 300) |
| 8 | 每枚大臣上一次移动的起点（无记录为 -1） |
| 9 | 每枚大臣上上次移动的起点（无记录为 -1） |

**第 8、9 通道必须有值**：没有往返历史，就无法判断第三次往返是否非法，网络学到的合法动作会错。

状态对象 `Game` 上的对应字段：`board / phase / player / sheep_in_hand / captured / moves / sheep_previous / sheep_before_previous`。
走线格式（前端 ↔ 后端）对应键名：`board / phase / turn / inHand / captured / ply / sheepPrevious / sheepBeforePrevious`。

### 2.2 动作编号

实现：`mod3/features.action_id(move)`，`ACTION_SIZE = 37 + 37 × 37 = 1406`。

| 走法 | 编号 |
|---|---|
| `("place", to)` | `to`（0..36） |
| `("move", frm, to)` | `37 + frm * 37 + to` |
| `("eat", frm, over, to)` | `37 + frm * 37 + to`（`over` 由规则唯一确定） |

训练时用 `legal_mask(game)` 把非法动作的概率置 0 再 softmax。

### 2.3 价值视角

- 价值网络输出 `v` 的含义：**当前行棋方**的期望结果，`+1` 胜、`0` 和、`-1` 负。不是"虎方视角"。
- 训练标签 `z` 同理：由终局结果按每个局面的 `turn` 换算。
- 价值网络按老师要求做 3 分类（负/和/胜），softmax 后：

```python
v = p[win] - p[loss]        # 取值范围 [-1, 1]
loss = cross_entropy(logits, class_of(z))
```

### 2.4 搜索用时上限

| 引擎 | 参数 | 默认 |
|---|---|---|
| Alpha-Beta（mod1） | `TIGER_TIME_LIMIT` / `TIGER_DEPTH` | 1.0 s / 4 层 |
| MCTS（mod2） | `TIGER_MCTS_TIME` / `TIGER_MCTS_PLAYOUTS` | 1.5 s / 不限 |
| PUCT（mod3） | `--simulations` / `--c-puct` | 64 / 1.5 |

**实验四统一按 1 秒/步**，自对弈可放宽到 64~128 次模拟。
参考耗时（本机纯 CPU、64 次模拟）：均匀先验 0.058 s/步，CNN 先验 0.234 s/步。

## 3. 分工：谁交什么

### D 交付（已完成）

搜索入口，签名固定：

```python
# engines/cnn.py → mod3.inference.choose_move(game) -> tuple | None
# engines/rule_based.py / engines/mcts.py 同理
choose_move(game: Game) -> ("place", to) | ("move", frm, to) | ("eat", frm, over, to) | None
```

- `mod3/puct.py`：PUCT 搜索，策略/价值以函数传入，返回 `(走法, 访问次数分布 π)`。
- `mod3/selfplay.py`：自对弈数据生成，每个局面输出 `policy(π)` 与 `z`。
- `mod1/`、`mod2/`：Alpha-Beta、MCTS 对照引擎。

### E 交付（待完成）

1. `mod3/policy_net.py`：策略网络，输出 1406 维 logits，输入为上述 10 通道状态。
2. `mod3/value_net.py`：价值网络，3 层卷积 + ReLU + softmax 3 类，交叉熵训练，输出标量 `v = p_win - p_loss`。
3. `mod3/train_rl.py`：读自对弈数据的 `positions[].policy` 与 `positions[].z`，分别训练两个网络。
4. 训练好的两个权重文件（或一个包含 state_dict 的 checkpoint，需带 `rule_id`）。

### 联调方式

E 的两个网络包装成两个函数即可，其余不用动：

```python
def policy_fn(game) -> {move: probability}   # 合法走法上的概率，和为 1
def value_fn(game) -> float                  # 当前行棋方视角，[-1, 1]
choose(game, policy_fn, value_fn, simulations=64)
```

## 4. 自对弈数据格式

```json
{
  "version": 1,
  "rule_id": "6b4e7ec0...",
  "engine": "puct",
  "mode": "selfplay",
  "result": "king_win",
  "reason": "虎累计吃掉 11 只羊，虎胜",
  "source": "puct_network",
  "seed": 20261210,
  "simulations": 96,
  "c_puct": 1.5,
  "moves": [{"kind": "move", "from": 28, "over": -1, "to": 33, "side": "king"}],
  "positions": [
    {
      "board": [0, 0, 1, 0, 0, 0, 0, 0, 1],
      "phase": 1, "turn": 1, "inHand": 15, "captured": 0, "ply": 0,
      "sheepPrevious": {}, "sheepBeforePrevious": {},
      "policy": [[18, 0.0625], [19, 0.0625]],
      "z": 1.0
    }
  ]
}
```

- `policy` 只列合法走法，概率和为 1；`z ∈ {-1, 0, 1}`，按该局面的 `turn` 换算。
- 生成命令：`python -m mod3.selfplay --games 100 --simulations 96 --network --output data/puct_selfplay.json`
