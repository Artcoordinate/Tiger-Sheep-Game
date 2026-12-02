import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.rules import Game, SHEEP
from backend import dump_state, load_state
from mod1.generate_moves import game_from_state


class Sheep23Test(unittest.TestCase):
    def test_initial_total_and_legacy_conversion(self):
        g = Game()
        self.assertEqual(g.board.count(SHEEP), 8)
        self.assertEqual(g.sheep_in_hand, 15)
        self.assertEqual(load_state(dump_state(g)).captured, 0)
        restored = game_from_state(g.board, g.phase, g.player, g.sheep_in_hand)
        self.assertEqual(restored.captured, 0)

    def test_reject_old_24_sheep_state(self):
        state = dump_state(Game())
        state['inHand'] = 16
        with self.assertRaises(ValueError):
            load_state(state)

    def test_last_placement_switches_phase(self):
        # 构造最后一枚待放的合法局面，验证阶段转换和子力守恒。
        g = Game()
        empties = [i for i, v in enumerate(g.board) if v == 0]
        for i in empties[:14]:
            g.board[i] = SHEEP
        g.sheep_in_hand = 1
        g.player = SHEEP
        state = dump_state(g)
        g = load_state(state)
        g.apply(('place', empties[14]))
        self.assertEqual(g.phase, 2)
        self.assertEqual(g.sheep_in_hand, 0)
        self.assertEqual(g.board.count(SHEEP) + g.captured, 23)
