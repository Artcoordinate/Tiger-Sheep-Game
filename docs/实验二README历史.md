# 实验二：23大臣、吃11子获胜版

已基于含 B 新棋谱面板、SGF导入导出、MCTS下拉的完整版本修改。

- 王2枚，大臣总数23枚：开局8枚在场，15枚待放。
- 前端数据、界面文字、规则阶段、后端子力守恒、旧算法状态转换均已同步。
- 37点/76边、王先手、吃满11枚王胜、300步和棋均沿用原规则。
- 37项Python测试通过；Node模拟DOM执行前端规则自测16/16通过。未进行新的浏览器视觉验收。

## 使用

全部解压后双击“启动游戏.cmd”。需安装Python 3.10以上；首次安装Flask需要联网。自动打开 http://127.0.0.1:5000 。保持终端窗口打开，在算法下拉选择MCTS进行实验二对局。

若5000端口被旧版占用，请在旧终端按Ctrl+C停止旧版，再启动本包。

也可在本目录打开PowerShell手动运行：

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python app.py
```

## 棋谱与旧数据

浏览器存档键已改为 tiger_sheep_archive_v1_23_capture11，旧24子存档不会自动混入；没有删除旧浏览器存档。旧24子SGF基于不同的添子数，不能保证在23子规则下重放，请保留原文件并为本版重新记录对局。SGF编解码与本版棋谱栏继续沿用B的实现。

## 给组员的修改清单

core/board.py、core/rules.py、backend.py、mod1/generate_moves.py、static/js/board_data.js、static/js/game.js、static/js/rules_stub.js、templates/index.html、templates/test.html、scripts/export_board.py、tests/test_23_sheep.py。

SHEEP_TOTAL和SHEEP_IN_HAND位于core/board.py，后端和旧签名转换复用常量，避免以后改数量时漏改。其他已有docs及交接说明保留作历史资料，数量与测试数以本README及当前代码为准。

本包未向GitHub提交或推送。
