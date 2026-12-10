# 实验四 C 最终接入与提交（2026-12-11）

本包以组员PR #16的提交`16de3f0be4274d8dacdc77b91575f2425be4a451`为基础。交付前确认PR已合并，main为`9d8cd1f4014f5b3e9a6db80b4de181239134d238`。不要上传此前“实验四-C后端接入版”的占位包。

## C完成的内容

- 复用组员策略网络、三层卷积价值网络及format=2的原生权重，不要求重新导出TorchScript，不重写网络/训练程序。
- `POST /api/ai`的`alphazero`引擎接入双网络PUCT分析、异步选步、访问次数分布、当前行棋方估值和搜索耗时。
- `/api/hw4/status`检查两网络可加载性、规则版本及输出合同。模型以服务器配置路径加载，HTTP请求不能指定文件路径。
- 提交任务时固定模型对象；权重替换后下一任务按路径/时间/大小重新加载。检查点round/seed/games/input不一致时拒绝混用。
- 搜索次数和时间参数验证；队列仍为两线程、最多四个运行/排队任务。模拟间协作检查1秒默认预算，不强制中止正在执行的前向/模拟。
- 真人走子、认输、超时后，旧任务返回409 stale，不能再应用旧走法。搜索等待及推理耗时仍计入服务器累计棋钟。
- 保留最近64手真实撤销快照，供组员重复局面剪枝读取；计时局仍不允许用户悔棋。未改变core规则。
- 校验监督棋谱和PUCT训练数据，区分真实下一手标签与访问分布标签，不把监督数据冒充自对弈强化学习数据。

## 其他组员代码如何保留

组员的`mod3/policy_net.py`、`value_net.py`、`agents.py`、`alphazero.py`、`selfplay.py`、`train_rl.py`及原始训练权重均不修改；自对弈数据及训练报告也保持原样。

`mod3/puct.py`只增加可选预算、运行统计和非有限数拒绝，保留PR16的重复局面剪枝及根噪声；没有使用旧接入包中清空history的做法，以免破坏重复剪枝。此处请D审查。

前端只做接口配套：选择实验四后使用双网络分析，显示搜索访问比例/耗时，任务失败立即提示；补上终局winner字段同步。请B审查，未重做棋盘。

## HTTP合同

获取初局：`GET /api/state`；计时对局：`POST /api/live/new`。将返回的完整state对象放入下面请求的state位置，勿传字符串：

```json
{
  "state": {},
  "engine": "alphazero",
  "networkMode": "paired",
  "analyzeOnly": true,
  "search": {"simulations":64,"timeLimit":1.0,"cPuct":1.5}
}
```

默认paired使用`models/policy_rl.pt`和`models/value_rl.pt`，沿用组员的`TIGER_POLICY_MODEL`/`TIGER_VALUE_MODEL`环境变量；initial为明确选择的实验三对照模式，缺少双网络不会自动回退。

返回202任务ID，轮询`GET /api/tasks/<taskId>`。`analyzeOnly=true`不推进局面；否则返回走后副本，但计时服务器尚未落子，前端仍需`POST /api/move`正式应用。任务返回`request_context`标识gameId/revision。若对局版本已改变，返回409并附权威state。

参数：simulations为1..512整数，timeLimit为0.01..1秒，cPuct为0.1..5；拒绝布尔数、NaN/无穷及未知参数。仅alphazero支持search/networkMode。

analysis中value为当前行棋方视角`p(win)-p(loss)`；recommendations概率为访问次数占比，非校准胜率。若首次模拟前预算已尽，会明确标记`network_prior_fallback`。加载模型及队列等待不包括在搜索预算内，但包括在比赛累计钟内；这不是硬实时服务。

## 本地运行

解压完整运行包到新目录，先停止占用5000端口的旧服务，双击`启动实验四.cmd`。优先使用项目本地`.venv`，本机也可复用相邻的“实验三环境”。无新增依赖；其他组员按`requirements-cnn.txt`安装。

手动启动：`python scripts/run_hw4.py --port 5000`，打开http://127.0.0.1:5000，选择“AlphaZero（实验四）”。其他端口可用于并行测试。

本服务仍为本地单进程、内存会话；重启会清空当前对局，不是跨组联网裁判服务器。

## 验证与限制

89项Python测试通过，覆盖组员原有测试与C新增的双网络加载、缓存、参数、分析、队列、计时、过期结果和数据格式测试；未重新训练或替换正式权重。16项前端规则自测通过，新增真实HTTP前端联调通过：双网络分析、电脑双方、重新开始、计时禁悔棋和认输。

命令：

```text
python -m unittest discover -s tests -q
node tests/test_frontend_new_rules.cjs
# 另开终端启动 python scripts/run_hw4.py --port 5036，再执行：
node tests/test_c_hw4_frontend.cjs
python -m mod4.validate_selfplay data/mixed_balanced_selfplay.json
```

原`tests/test_frontend_modes.cjs`是旧版非计时局脚本，缺localStorage模拟且要求可悔棋，不适用于当前计时局。已保留原文件，不将其作为验收；C的新联调脚本覆盖当前计时行为。

组员混合数据60局均通过回放/标签检查：50局监督下一手、10局PUCT访问分布。只含50局的另一数据文件也通过监督棋谱回放。组员权重metadata报告第4轮训练；加载及数据校验不代表独立复现强化学习过程，更不代表比赛胜率。需要全组另做统一预算的棋力对战和课程文档验收。

## GitHub提交：一步一步

1. PR #16已确认合并到main；打开仓库，切换main。
2. 新建分支`hw4-c-final-20261211`。
3. 选择Add file → Upload files。
4. 在本机打开旁边的`GitHub上传_实验四C最终版`目录，把里面的文件/子目录拖入上传框，保持仓库相对路径。不要上传完整项目外层文件夹、ZIP、缓存或.venv。
5. 提交到新分支，标题和正文可使用下方内容。
6. 点击Compare & pull request，base=main，compare=hw4-c-final-20261211；创建PR，请组员审核后合并。

标题：`实验四C：完成双网络PUCT后端接入与联调`

正文：

```text
基于已合并PR16的双网络与PUCT实现，接入真实policy_rl/value_rl权重。
完成C的异步分析/选步、状态与模型检查、搜索预算、任务失效保护及数据交接校验。
保留组员网络、训练、自对弈、重复剪枝和权重；前端仅作接口配套及winner同步。
89项Python测试、16项前端规则自测、真实HTTP前端双方对弈联调通过。
60局混合数据通过校验（50局监督+10局PUCT标签）。
这些是接口/数据验证，不代表独立棋力评测。请D审查预算参数，B审查前端配套。
```

如创建分支前main有新的代码更新，先核对`C最终修改文件清单.json`及对照diff再合入，不用旧包覆盖新改动。本次未推送或修改GitHub远程仓库。
