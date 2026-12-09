"""PUCT 搜索与自对弈流水线的单元测试（不依赖 torch）。"""
import random
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.rules import EMPTY, SHEEP, TIGER, Game  # noqa: E402
from mod3.puct import choose, uniform_policy, zero_value  # noqa: E402
from mod3.selfplay import action_id, play_one_game  # noqa: E402


class PuctTest(unittest.TestCase):
    def test_returns_legal_move_and_distribution(self):
        g = Game()
        move, distribution = choose(g, simulations=16)
        self.assertIn(move, g.legal_moves())
        self.assertAlmostEqual(sum(distribution.values()), 1.0, places=6)
        self.assertEqual(set(distribution), set(g.legal_moves()))

    def test_does_not_mutate_input(self):
        g = Game()
        board = g.board[:]
        choose(g, simulations=16)
        self.assertEqual(g.board, board)
        self.assertEqual(g.moves, 0)

    def test_terminal_returns_none(self):
        g = Game()
        g.winner = TIGER
        move, distribution = choose(g, simulations=8)
        self.assertIsNone(move)
        self.assertEqual(distribution, {})

    def test_prefers_high_prior(self):
        g = Game()
        favourite = g.legal_moves()[3]

        def policy(game):
            return {move: (0.99 if move == favourite else 0.01 / (len(game.legal_moves()) - 1))
                    for move in game.legal_moves()}

        move, _ = choose(g, policy_fn=policy, simulations=64, temperature=0)
        self.assertEqual(move, favourite)

    def test_respects_third_repeat_history(self):
        g = Game()
        frm = to = None
        for i, value in enumerate(g.board):
            if value != SHEEP:
                continue
            for j in g.spec.adj[i]:
                if g.board[j] == EMPTY:
                    frm, to = i, j
                    break
            if frm is not None:
                break
        self.assertIsNotNone(frm)
        g.phase, g.player = 2, SHEEP
        g.sheep_in_hand = 15
        g.sheep_previous[frm] = to
        g.sheep_before_previous[frm] = frm

        _, distribution = choose(g, simulations=16)
        self.assertNotIn(("move", frm, to), distribution)


class SelfplayTest(unittest.TestCase):
    def test_positions_have_policy_and_z(self):
        rng = random.Random(7)
        game = play_one_game(uniform_policy, zero_value, simulations=8,
                             rng=rng, max_plies=200, temperature=1.0)
        self.assertEqual(len(game["positions"]), len(game["moves"]))
        for record in game["positions"]:
            self.assertAlmostEqual(sum(p for _, p in record["policy"]), 1.0, places=5)
            self.assertIn(record["z"], (-1.0, 0.0, 1.0))
            self.assertEqual(len(record["board"]), 37)
        self.assertIn(game["result"], ("king_win", "minister_win", "draw"))

    def test_action_id_matches_feature_encoding(self):
        self.assertEqual(action_id(("place", 18)), 18)
        self.assertEqual(action_id(("move", 8, 9)), 37 + 8 * 37 + 9)
        self.assertEqual(action_id(("eat", 8, 13, 18)), 37 + 8 * 37 + 18)


if __name__ == "__main__":
    unittest.main()
