# -*- coding: utf-8 -*-
"""实验四：策略网络 / 价值网络 / RL 训练 / AlphaZero 引擎的单元测试。"""
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import torch

from core.rules import Game
from engines.adapter import AVAILABLE_ENGINES
from mod3.agents import make_functions
from mod3.features import ACTION_SIZE, RULE_ID, action_id, encode
from mod3.policy_net import PolicyNet
from mod3.puct import choose, uniform_policy, zero_value
from mod3.selfplay import play_one_game
from mod3.train_rl import load_positions, train_policy, train_value, value_metrics
from mod3.value_net import CLASSES, ValueNet, class_of


class ValueNetTest(unittest.TestCase):
    def test_output_is_three_classes_and_scalar(self):
        net = ValueNet()
        logits, value = net(torch.zeros(4, 10, 9, 5))
        self.assertEqual(tuple(logits.shape), (4, CLASSES))
        self.assertEqual(tuple(value.shape), (4,))
        probs = torch.softmax(logits, dim=1)
        expected = probs[:, 2] - probs[:, 0]
        self.assertTrue(torch.allclose(value, expected, atol=1e-6))
        self.assertTrue(bool(((value >= -1) & (value <= 1)).all()))

    def test_class_of_mapping(self):
        z = torch.tensor([-1.0, 0.0, 1.0])
        self.assertEqual(class_of(z).tolist(), [0, 1, 2])

    def test_learns_synthetic_labels(self):
        torch.manual_seed(0)
        net = ValueNet()
        x = torch.randn(32, 10, 9, 5)
        z = torch.tensor([1.0 if i % 2 else -1.0 for i in range(32)])
        before = value_metrics(net, x, z)["value_ce"]
        train_value(net, x, z, epochs=3, batch=16, lr=3e-3, seed=1)
        after = value_metrics(net, x, z)["value_ce"]
        self.assertLess(after, before)


class PolicyNetTest(unittest.TestCase):
    def test_output_size(self):
        net = PolicyNet()
        logits = net(torch.zeros(2, 10, 9, 5))
        self.assertEqual(tuple(logits.shape), (2, ACTION_SIZE))

    def test_warm_start_from_cnn_demo(self):
        demo = Path(__file__).resolve().parents[1] / "models" / "cnn_demo.pt"
        if not demo.is_file():
            self.skipTest("没有 cnn_demo.pt")
        data = torch.load(demo, map_location="cpu", weights_only=True)
        net = PolicyNet()
        net.load_shared_weights(data["state_dict"])
        self.assertTrue(torch.equal(net.body[0].weight, data["state_dict"]["body.0.weight"]))


class AgentTest(unittest.TestCase):
    def test_functions_match_legal_moves(self):
        torch.manual_seed(0)
        policy, value = make_functions(PolicyNet(), ValueNet())
        game = Game()
        priors = policy(game)
        self.assertEqual(set(priors), set(game.legal_moves()))
        self.assertAlmostEqual(sum(priors.values()), 1.0, places=4)
        v = value(game)
        self.assertGreaterEqual(v, -1.0)
        self.assertLessEqual(v, 1.0)

    def test_puct_with_networks_returns_legal_move(self):
        torch.manual_seed(0)
        policy, value = make_functions(PolicyNet(), ValueNet())
        game = Game()
        move, distribution = choose(game, policy, value, simulations=8)
        self.assertIn(move, game.legal_moves())
        self.assertAlmostEqual(sum(distribution.values()), 1.0, places=6)

    def test_adapter_whitelists_alphazero(self):
        self.assertIn("alphazero", AVAILABLE_ENGINES)


class TrainRLTest(unittest.TestCase):
    def _tiny_selfplay(self):
        """手工造两局短棋谱：不跑完整自对弈，只验证数据加载与训练链路。"""
        records = []
        for first in (0, 1):
            game = Game()
            positions = []
            for _ in range(6):
                legal = game.legal_moves()
                if not legal:
                    break
                positions.append(dict(
                    board=list(game.board), phase=game.phase, turn=game.player,
                    inHand=game.sheep_in_hand, captured=game.captured, ply=game.moves,
                    sheepPrevious={str(k): v for k, v in game.sheep_previous.items()},
                    sheepBeforePrevious={str(k): v for k, v in game.sheep_before_previous.items()},
                    policy=[[action_id(m), 1.0 / len(legal)] for m in legal], z=1.0,
                ))
                game.apply(legal[first % len(legal)])
            records.append(dict(version=1, rule_id=RULE_ID, engine="puct",
                                mode="selfplay", result="king_win", reason="测试",
                                moves=[], positions=positions, source="test"))
        return records

    def test_load_and_train_one_epoch(self):
        records = self._tiny_selfplay()
        # 沙箱对临时目录的清理/子目录写入会拒绝，这里直接写到项目的 .tmp 下
        path = Path(__file__).resolve().parents[1] / ".tmp" / "alphazero_test_selfplay.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
        games = load_positions(path)
        self.assertEqual(len(games), 2)
        x = torch.cat([g["x"] for g in games])
        pi = torch.cat([g["pi"] for g in games])
        z = torch.cat([g["z"] for g in games])

        policy, value = PolicyNet(), ValueNet()
        history = train_policy(policy, x, pi, epochs=1, batch=16, lr=1e-3, seed=1)
        self.assertEqual(len(history), 1)
        self.assertTrue(history[0]["train_policy_ce"] > 0)
        history = train_value(value, x, z, epochs=1, batch=16, lr=1e-3, seed=1)
        self.assertEqual(len(history), 1)
        self.assertTrue(history[0]["train_value_ce"] > 0)

    def test_rejects_wrong_rule_id(self):
        records = self._tiny_selfplay()
        records[0]["rule_id"] = "old-rule"
        path = Path(__file__).resolve().parents[1] / ".tmp" / "alphazero_test_bad.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(records), encoding="utf-8")
        with self.assertRaises(ValueError):
            load_positions(path)


if __name__ == "__main__":
    unittest.main()
