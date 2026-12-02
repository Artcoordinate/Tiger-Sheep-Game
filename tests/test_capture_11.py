import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.rules import Game, SHEEP, TIGER
from backend import load_state, dump_state
from mod2.mcts import _heuristic


def fixture(captured):
    g = Game()
    g.phase, g.sheep_in_hand, g.captured = 2, 0, captured
    for i in [i for i, v in enumerate(g.board) if v == 0][:23 - captured - 8]:
        g.board[i] = SHEEP
    return load_state(dump_state(g))


class Capture11Test(unittest.TestCase):
    def test_ten_is_not_tiger_win(self):
        g = fixture(10)
        self.assertIsNone(g.winner)
        self.assertTrue(g.legal_moves())

    def test_eleven_is_tiger_win(self):
        g = fixture(11)
        self.assertEqual(g.winner, TIGER)
        self.assertIn('11', g.end_reason)

    def test_capture_tenth_to_eleventh(self):
        g = fixture(10)
        eat = next(m for m in g.legal_moves() if m[0] == 'eat')
        g.apply(eat)
        self.assertEqual(g.captured, 11)
        self.assertEqual(g.winner, TIGER)

    def test_mcts_progress_uses_eleven(self):
        self.assertAlmostEqual(_heuristic(fixture(10)), 2 * 10 / 11 - 1)
