import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core.rules import Game, SHEEP, TIGER
from backend import dump_state, load_state
from live import LiveGames


class NewRulesTest(unittest.TestCase):
    def test_third_traversal_blocked_after_other_piece_moves(self):
        g=Game();g.phase=2;g.player=SHEEP
        m=g.legal_moves()[0];a,b=m[1:]
        g.apply(m);g.player=SHEEP
        self.assertIn(('move',b,a),g.legal_moves())
        g.apply(('move',b,a));g.player=SHEEP
        self.assertNotIn(('move',a,b),g.legal_moves())
        other=next(m for m in g.legal_moves() if m[1]!=a and m[2]!=b)
        g.apply(other);g.player=SHEEP
        self.assertNotIn(('move',a,b),g.legal_moves())
        with self.assertRaises(ValueError):g.apply(('move',a,b))

    def test_history_undo_copy(self):
        g=Game();g.phase=2;g.player=SHEEP
        before=g.sheep_previous.copy()
        m=g.legal_moves()[0];g.apply(m)
        self.assertEqual(g.copy().sheep_previous,g.sheep_previous)
        g.undo();self.assertEqual(g.sheep_previous,before)

    def test_no_draw_after_300(self):
        g=Game();g.moves=301;g._check_end()
        self.assertIsNone(g.winner)
        self.assertFalse(load_state(dump_state(g)).is_over())

    def test_reason_codes(self):
        g=Game();g.captured=11;g._check_end()
        self.assertEqual(g.win_reason,'capture_11')
        for side,code in [(TIGER,'kings_trapped'),(SHEEP,'white_stalemate')]:
            g=Game();g.board=[SHEEP]*37;g.board[0]=g.board[36]=TIGER
            g.phase=2;g.player=side;g._check_end()
            self.assertEqual(g.win_reason,code)
        g=Game();g.resign(SHEEP)
        self.assertEqual((g.winner,g.win_reason),(TIGER,'resign'))

    def test_backend_clock_and_timeout(self):
        now=[0.0]
        live=LiveGames(now=lambda:now[0],budget=2400)
        s=live.new();key=s['gameId']
        now[0]=30
        g=live.snapshot(s)
        s=live.move(s,g.legal_moves()[0])
        self.assertEqual(s['clocks'],{'1':2370000,'2':2400000})
        now[0]=2430
        s=live.state(key)
        self.assertEqual((s['winner'],s['win_reason']),(TIGER,'timeout'))
        self.assertEqual(s['clocks']['2'],0)

    def test_live_reject_stale_and_client_board_override(self):
        live=LiveGames(now=lambda:0)
        s=live.new();s['board']=[0]*37
        self.assertEqual(live.snapshot(s).board.count(TIGER),2)
        m=live.snapshot(s).legal_moves()[0]
        live.move(s,m)
        with self.assertRaises(ValueError):live.move(s,m)

    def test_live_resign_during_ai_and_keeps_terminal(self):
        live=LiveGames(now=lambda:0)
        s=live.new()
        result=live.resign(s['gameId'],SHEEP)
        self.assertEqual(result['win_reason'],'resign')
        self.assertEqual(result['winner'],TIGER)
