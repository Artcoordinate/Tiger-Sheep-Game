# 实验三：CNN策略与价值网络

规则：23枚大臣（8在场、15待放），王吃满11枚获胜，37点棋盘、300步和棋。包含D的数据处理、E的CNN训练与策略/价值预测、C的Flask推理接口，以及配套分析面板。

**可以直接运行，仅附演示模型。50份正式棋谱、正式训练及棋力测评按用户要求留待后补。**

## 启动

全部解压，双击“启动实验三.cmd”。本机优先复用相邻“实验三环境/.venv”；其他电脑会创建本项目.venv并安装CPU版PyTorch、NumPy和Flask，需要Python3.12和网络。无需CUDA。

自动打开 http://127.0.0.1:5000 。保持终端运行；若被旧程序占用端口，先在旧终端Ctrl+C，再启动新版。顶部默认CNN，点击棋子和高亮落点即可对弈；“对手”可切电脑执王/执大臣或双人。点击“分析当前局面”显示估值和前5个推荐动作。

估值−1至+1，以当前行棋方为视角，**不是校准后的胜率**；策略概率只在合法动作间归一化。原棋谱记录、回看、SGF导入导出仍保留。

手动安装和运行：

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
.venv\Scripts\python -m pip install -r requirements-cnn.txt
Remove-Item Env:TIGER_ENGINE_API -ErrorAction SilentlyContinue
.venv\Scripts\python app.py
```

普通依赖下载慢，可在安装requirements-cnn.txt的命令后加 `--index-url https://pypi.tuna.tsinghua.edu.cn/simple`。验证时依赖版本见reports/验证环境依赖.txt。

## 训练和评估

在项目根目录选择解释器：

```powershell
$py = '.\.venv\Scripts\python.exe'
# 本机复用已安装的相邻环境时，改用：
# $py = '..\实验三环境\.venv\Scripts\python.exe'
```

复现演示训练：

```powershell
& $py -m mod3.train --input data/demo_games.json --output models/cnn_demo.pt --report reports/demo_training.json --epochs 10 --demo
& $py -m mod3.evaluate --input data/demo_games.json --model models/cnn_demo.pt --split-report reports/demo_training.json
& $py -m unittest discover -s tests -v
```

以后正式棋谱放入data/private/，支持本组P/M/E动作格式的SGF集合、单局JSON或JSON数组。逐步通过当前规则重放、核验终局，拒绝旧规则/未结束/错结果棋谱；按整局去重和划分训练验证，避免同一盘棋的数据泄漏。

正式数据补齐后再运行：

```powershell
& $py -m mod3.train --input data/private --output models/cnn_model.pt --report reports/formal_training.json --epochs 30
$env:TIGER_CNN_MODEL = (Resolve-Path models/cnn_model.pt).Path
& $py app.py
```

自动生成数据的参数可通过 `& $py -m mod3.generate --help` 查看；本次没有执行50局正式数据任务。

## 主要文件

| 文件 | 用途 |
|---|---|
| mod3/features.py、network.py | 8×9×5张量、1406动作空间、CNN策略/价值头 |
| mod3/data.py、sgf.py、generate.py | JSON/SGF验证导入、MCTS生成演示对局 |
| mod3/train.py、evaluate.py | 训练、验证、选优保存及独立评估 |
| mod3/inference.py、engines/cnn.py | CPU模型缓存、规则指纹检查、合法动作推理 |
| static/js/cnn_panel.js | 局面估值、推荐概率，忽略旧局面响应 |
| models/cnn_demo.pt | 已训练演示模型（非随机初始化） |
| data/demo_games.json | 12局自动生成演示数据，不计正式棋谱 |
| reports/ | 训练指标、整局划分和演示模型说明 |
| docs/实验三交接说明.md | 接口、分工、GitHub上传步骤 |

46项Python测试通过；浏览器验证了概率/估值显示及CNN电脑执王自动走子记谱。演示数据12局全王胜，模型有明显结果偏向，不能证明棋力或优于MCTS。详情见reports/演示模型说明.md。

这是监督学习CNN，不含AlphaZero。历史docs保留，本版规则和接口以本说明及实验三交接说明为准。未向GitHub推送。
