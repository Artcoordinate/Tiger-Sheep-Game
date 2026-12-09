import json
import math
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import torch
from core.rules import Game
from core.board import SHEEP_TOTAL
from backend import dump_state, move_tuple
from mod3.features import encode, action_id, legal_mask, RULE_ID
from mod3.network import PolicyValueNet
from mod3.inference import predict
from mod3.data import load_games, replay
from mod3.sgf import parse_sgf

ROOT = Path(__file__).resolve().parents[1]


class CnnTest(unittest.TestCase):
    def test_shapes_holes_and_actions(self):
        g = Game()
        x = encode(g)
        self.assertEqual(tuple(x.shape), (10,9,5))
        self.assertEqual(float(x[2].sum()), 37)
        self.assertEqual(float(x[0].sum()), 2)
        self.assertEqual(float(x[1].sum()), 8)
        self.assertTrue(torch.all(x[:,0,1] == 0))
        ids = [action_id(m) for m in g.legal_moves()]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(legal_mask(g).sum(), len(ids))

    def test_network_backward(self):
        model = PolicyValueNet()
        p,v = model(encode(Game()).unsqueeze(0))
        self.assertEqual(tuple(p.shape), (1,1406))
        (p.sum()+v.sum()).backward()
        self.assertIsNotNone(model.body[0].weight.grad)

    def test_predict_masked_both_sides(self):
        g = Game()
        before = dump_state(g)
        for _ in range(2):
            prediction = predict(g)
            self.assertAlmostEqual(sum(r['probability'] for r in prediction['recommendations']), 1, places=5)
            self.assertTrue(-1 <= prediction['value'] <= 1)
            self.assertTrue(all(move_tuple(r['move']) in g.legal_moves() for r in prediction['recommendations']))
            self.assertTrue(all(math.isfinite(r['probability']) for r in prediction['recommendations']))
            if g.moves == 0: self.assertEqual(dump_state(g), before)
            g.apply(move_tuple(prediction['move']))

    def test_checkpoint_rule_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'bad.pt'
            torch.save(dict(format=1,rule_id='24-sheep-old-rule'),path)
            with patch.dict(os.environ, {'TIGER_CNN_MODEL':str(path)}):
                with self.assertRaisesRegex(ValueError, '规则不匹配'):
                    predict(Game())

    def test_missing_model(self):
        with patch.dict(os.environ, {'TIGER_CNN_MODEL':str(ROOT/'models/missing.pt')}):
            with self.assertRaisesRegex(ValueError, '不存在'): predict(Game())

    def test_game_split_and_labels(self):
        report = json.loads((ROOT/'reports/demo_training.json').read_text())
        self.assertFalse(set(report['train_game_ids']) & set(report['validation_game_ids']))
        games = load_games(ROOT/'data/demo_games.json')
        self.assertEqual(len(games),12)
        self.assertTrue(all(value in (-1.,0.,1.) for _, rows in games for _,_,_,value in rows))

    def test_reject_incomplete_and_wrong_side(self):
        record = dict(version=1,result='draw',moves=[dict(kind='move',side='minister',to=0)])
        with self.assertRaises(ValueError): replay(record)
        record['moves']=[]
        with self.assertRaises(ValueError): replay(record)

    def test_sgf_strict_and_replay(self):
        record = json.loads((ROOT/'data/demo_games.json').read_text(encoding='utf-8'))[0]
        tokens=[]
        for move in record['moves']:
            kind=move['kind']
            token = ('P'+str(move['to']) if kind=='place' else
                'M'+str(move['from'])+'-'+str(move['to']) if kind=='move' else
                f'E{move["from"]}-{move["over"]}-{move["to"]}')
            tokens.append(';'+('B' if move['side']=='king' else 'W')+'['+token+']')
        text='(;GM[1]SZ[37]RE[B+]AN[mcts]'+''.join(tokens)+')'
        parsed=parse_sgf(text)
        self.assertEqual(replay(parsed[0])[0], replay(record)[0])
        with self.assertRaises(ValueError): parse_sgf('(;RE[B+];B[unknown])')
        with self.assertRaises(ValueError): parse_sgf('(;RE[B+]')

    def test_cnn_async_api_analysis_only(self):
        from app import create_app
        app=create_app()
        client=app.test_client()
        try:
            self.assertTrue(client.get('/api/cnn/status').json['ready'])
            for analyze in (True,False):
                start = client.post('/api/ai',json=dict(state=dump_state(Game()),engine='cnn',analyzeOnly=analyze))
                self.assertEqual(start.status_code,202)
                for _ in range(200):
                    result=client.get('/api/tasks/'+start.json['taskId'])
                    if result.json['status']!='pending':break
                    time.sleep(.01)
                self.assertEqual(result.status_code,200,result.json)
                self.assertEqual(result.json['state']['ply'],0 if analyze else 1)
                self.assertEqual(result.json['engine'],'cnn')
                self.assertIsNotNone(result.json['analysis']['value'])
            invalid=client.post('/api/ai',json=dict(state=dump_state(Game()),engine='mcts',analyzeOnly=True))
            self.assertEqual(invalid.status_code,400)
        finally: app.extensions['ai_pool'].shutdown(wait=True)
