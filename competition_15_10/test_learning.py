"""Local regressions. Test fixtures never update the training directory."""
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import torch
from app import app
from paired_arena import select,score
from specialists import allocation
from learning import (Game, connect, books, dump_state, action_id, store_game,
                      samples, certified, current_best, ROOT, Player, released_books)
from backend import move_tuple


class TrainingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)

    def test_cap_duplicate_and_invalid(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            db = connect(Path(tmp))
            try:
                g = Game()
                move = g.legal_moves()[0]
                record = [dict(move=move,pi={action_id(move):1.})]
                self.assertTrue(store_game(db,1,1,record))
                self.assertFalse(store_game(db,1,2,record))
                self.assertEqual(next(samples(db,1))[3],-1)
                self.assertEqual(books(db),({},{}))
                record[0]["pi"] = {-1:1.}
                with self.assertRaises(ValueError):
                    store_game(db,1,3,record)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM games").fetchone()[0],1)
            finally:
                db.close()

    def test_missing_defense(self):
        g = Game()
        with self.assertRaisesRegex(ValueError,"Missing defense"):
            certified(g,[(g.legal_moves()[0],[])],2,{})

    def test_one_side_promotion(self):
        rows = []
        for i in range(8):
            for group in ("best","trial"):
                for side in (1,2):
                    good = (side==1 and group=="trial") or (side==2 and group=="best")
                    rows.append(dict(group=group,side=side,pair=i,opponent="ab",
                                     result="win" if good or i<4 else "loss"))
        cfg = dict(pairs=8,demo=False)
        report = select(rows,cfg,True)
        self.assertEqual(report["changed"],["king"])
        self.assertEqual(report["results"]["black_only"]["sweeps"],8)
        self.assertEqual(allocation(report["results"]["best"]),[6,2,2])
        self.assertEqual(select(rows,dict(cfg,demo=True),True)["changed"],[])
        self.assertEqual(select(rows,cfg,False)["changed"],[])
        for row in rows:
            row["side"] = 3-row["side"]
        self.assertEqual(select(rows,cfg,True)["changed"],["minister"])
        with self.assertRaises(ValueError):
            select(rows[:-1],cfg,True)

    def test_unfinished_and_sweep(self):
        r = score([("win","win"),("win","unfinished"),("loss","loss"),("win","loss")])
        self.assertEqual([r[k] for k in ("sweeps","incomplete","swept","split")],[1]*4)

    def test_dual_promotion(self):
        rows = [dict(pair=i,opponent="history",group=k,side=s,
                     result="win" if k=="trial" else "loss")
                for i in range(8) for k in ("best","trial") for s in (1,2)]
        cfg = dict(pairs=8,demo=False)
        self.assertEqual(select(rows,cfg,True)["selected"],"both")
        for row in rows:
            if row["group"]=="trial":
                row["result"]="unfinished"
        self.assertEqual(select(rows,cfg,True)["selected"],"best")

    def request_move(self,g):
        client = app.test_client()
        self.assertEqual(client.get("/").status_code,200)
        status = client.get("/api/hw4/status").get_json()
        self.assertTrue(status["paired_ready"])
        response = client.post("/api/ai",json=dict(state=dump_state(g),engine="alphazero",
                              search=dict(simulations=6,timeLimit=.25)))
        self.assertEqual(response.status_code,202,response.data)
        url = "/api/tasks/"+response.get_json()["taskId"]
        for _ in range(500):
            data = client.get(url).get_json()
            if data["status"]!="pending":
                break
            time.sleep(.02)
        self.assertEqual(data["status"],"done",data)
        self.assertIn(move_tuple(data["move"]),g.legal_moves())
        self.assertEqual(data["analysis"]["model"],status["paired"]["by_side"]["king" if g.player==1 else "minister"]["model"])
        return data["analysis"]

    def test_live_pair(self):
        g = Game()
        self.assertEqual(self.request_move(g)["metadata"]["side"],1)
        g.apply(g.legal_moves()[0])
        self.assertEqual(self.request_move(g)["metadata"]["side"],2)

    @unittest.skipUnless((ROOT/"training/round_00019/king/books.json").exists(),"no specialists")
    def test_switched_team(self):
        state = json.loads((ROOT/"training/best.json").read_text("utf8"))
        state["best"] = dict(king="round_00019/king",minister="round_00018/minister")
        with patch("learning.current_best",side_effect=lambda side=1: current_best(side,state)):
            g = Game()
            self.assertIn("round_00019/king",self.request_move(g)["model"])
            g.apply(g.legal_moves()[0])
            self.assertIn("round_00018/minister",self.request_move(g)["model"])

    @unittest.skipUnless((ROOT/"training/round_00019/king/books.json").exists(),"run a round first")
    def test_serving_candidate_without_promotion(self):
        dest = ROOT/"training/round_00019/king"
        trial = Player(dest,released_books(dest))
        self.assertTrue(trial.opening)
        with sqlite3.connect((ROOT/"training/games.sqlite").as_uri()+"?mode=ro",uri=True) as db:
            from backend import load_state
            from learning import token
            g = next(g for g in (load_state(json.loads(row[0])) for row in
                db.execute("SELECT board FROM proofs")) if token(g) in trial.forced)
        with patch("learning.current_best",return_value=trial):
            result = self.request_move(g)
        self.assertEqual(result["search"]["strategy"],"learned_book")
        self.assertEqual(move_tuple(result["move"]),trial.forced[token(g)][0])


if __name__=="__main__":
    from restore_snapshot import restore
    restore()
    unittest.main()
