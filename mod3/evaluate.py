"""独立评估：读取已保存模型，指定留出的整局验证集。"""
import argparse
import json
import os
from pathlib import Path
from .data import load_games, tensors
from .inference import checkpoint
from .train import metrics


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--input', required=True)
    p.add_argument('--model', default='models/cnn_demo.pt')
    p.add_argument('--split-report', help='仅评估报告中列出的validation_game_ids；不传则评估整个输入')
    p.add_argument('--output', default='reports/evaluation.json')
    args = p.parse_args()
    os.environ['TIGER_CNN_MODEL'] = str(Path(args.model).resolve())
    games = load_games(args.input)
    if args.split_report:
        ids = set(json.loads(Path(args.split_report).read_text())['validation_game_ids'])
        games = [game for game in games if game[0] in ids]
        if len(games) != len(ids): raise ValueError('输入中缺少部分验证棋谱')
    if not games: raise ValueError('没有可评估棋局')
    model, _ = checkpoint()
    data = tensors(games)
    result = dict(model=Path(args.model).name, games=len(games), positions=len(data[0]),
        metrics=metrics(model,data), note='模仿走法和结果预测指标，不等于对局胜率')
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result,indent=2))


if __name__ == '__main__': main()
