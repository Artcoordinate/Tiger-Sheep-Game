"""按整局分组，监督学习策略交叉熵 + 价值MSE。"""
import argparse
import copy
import json
import random
from pathlib import Path
import torch
from torch.nn import functional as F
from .data import load_games, tensors
from .features import RULE_ID
from .network import PolicyValueNet


def metrics(model, data):
    x, y, masks, values = data
    model.eval()
    with torch.inference_mode():
        logits, prediction = model(x)
        logits = logits.masked_fill(~masks, -1e9)
        ce = F.cross_entropy(logits, y).item()
        mse = F.mse_loss(prediction, values).item()
        return dict(loss=ce+mse, policy_ce=ce, value_mse=mse,
                    policy_accuracy=float((logits.argmax(1)==y).float().mean()),
                    value_mae=float((prediction-values).abs().mean()))


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--input', default='data/selfplay.json')
    p.add_argument('--output', default='models/cnn_model.pt')
    p.add_argument('--report', default='reports/training.json')
    p.add_argument('--epochs', type=int, default=20)
    p.add_argument('--batch-size', type=int, default=64)
    p.add_argument('--seed', type=int, default=23)
    p.add_argument('--demo', action='store_true')
    args = p.parse_args()
    if args.epochs < 1 or args.batch_size < 1: p.error('epochs/batch-size必须为正数')
    torch.set_num_threads(2)
    torch.manual_seed(args.seed)
    games = load_games(args.input)
    random.Random(args.seed).shuffle(games)
    split = max(1, min(len(games)-1, round(len(games)*.8)))
    train_games, val_games = games[:split], games[split:]
    train, val = tensors(train_games), tensors(val_games)
    model = PolicyValueNet()
    optimizer = torch.optim.Adam(model.parameters(), lr=.001)
    best, best_state, history = float('inf'), None, []
    initial = metrics(model, val)
    for epoch in range(args.epochs):
        model.train()
        permutation = torch.randperm(len(train[0]))
        for ids in permutation.split(args.batch_size):
            x,y,mask,value = [t[ids] for t in train]
            logits, v = model(x)
            loss = F.cross_entropy(logits.masked_fill(~mask, -1e9), y) + F.mse_loss(v,value)
            optimizer.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 5)
            optimizer.step()
        row = dict(epoch=epoch+1, train=metrics(model, train), validation=metrics(model, val))
        history.append(row)
        if row['validation']['loss'] < best:
            best, best_state = row['validation']['loss'], copy.deepcopy(model.state_dict())
        print(json.dumps(row), flush=True)
    metadata = dict(demo=args.demo, seed=args.seed, train_games=len(train_games),
        validation_games=len(val_games), train_positions=len(train[0]),
        validation_positions=len(val[0]), epochs=args.epochs,
        value_definition='expected_result_for_current_player; -1 loss,0 draw,+1 win',
        probability_warning='policy probabilities, not calibrated win probabilities',
        initial_validation=initial, best_validation_loss=best)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    torch.save(dict(format=1, rule_id=RULE_ID, state_dict=best_state, metadata=metadata), output)
    report = Path(args.report)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(dict(metadata=metadata, train_game_ids=[g[0] for g in train_games],
        validation_game_ids=[g[0] for g in val_games], history=history), indent=2), encoding='utf-8')
    print(f'Saved {output}; report={report}', flush=True)


if __name__ == '__main__': main()
