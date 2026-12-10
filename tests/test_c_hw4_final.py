"""C backend integration, using E's actual native format=2 classes and deployed weights."""
import os,json,time,tempfile,math
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch
import torch
from app import create_app
from core.rules import Game
from backend import dump_state
from mod3.features import RULE_ID
from mod3.policy_net import PolicyNet
from mod3.value_net import ValueNet
from mod3.puct import choose
from mod4.models import Provider
from mod4.inference import options


class PairContractTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.env=patch.dict(os.environ,dict(TIGER_POLICY_MODEL=str(self.root/'policy.pt'),
                                           TIGER_VALUE_MODEL=str(self.root/'value.pt')))
        self.env.start()

    def tearDown(self):self.env.stop();self.temp.cleanup()

    def save(self,bad_rule=False,bad_round=False,nan=False):
        for name,model in [('policy',PolicyNet()),('value',ValueNet())]:
            if name=='value' and nan:
                with torch.no_grad():next(model.parameters()).fill_(float('nan'))
            torch.save(dict(format=2,rule_id='old' if bad_rule else RULE_ID,state_dict=model.state_dict(),
                metadata=dict(round=2 if bad_round and name=='value' else 1,seed=42)),self.root/(name+'.pt'))

    def test_missing_no_silent_fallback(self):
        with self.assertRaisesRegex(ValueError,'缺少'):Provider()

    def test_wrong_rule_and_mismatched_pair(self):
        self.save(bad_rule=True)
        with self.assertRaises(ValueError):Provider()
        self.save(bad_round=True)
        with self.assertRaisesRegex(ValueError,'不一致'):Provider()

    def test_nonfinite_output_rejected(self):
        self.save(nan=True)
        with self.assertRaisesRegex(ValueError,'NaN'):Provider()

    def test_native_models_current_player_view(self):
        self.save();provider=Provider();g=Game()
        for _ in range(2):
            priors,value=provider.evaluate(g)
            self.assertEqual(set(priors),set(g.legal_moves()));self.assertAlmostEqual(sum(priors.values()),1,places=5)
            from mod3.features import encode
            with torch.inference_mode():expected=float(provider.value(encode(g).unsqueeze(0))[1][0])
            self.assertAlmostEqual(value,expected,places=6)
            g.apply(g.legal_moves()[0])

    def test_weight_reload_preserves_queued_provider(self):
        self.save();first=Provider();before=first.value_fn(Game())
        model=ValueNet()
        with torch.no_grad():
            for p in model.parameters():p.zero_()
            model.features[-1].bias[-1]=2
        torch.save(dict(format=2,rule_id=RULE_ID,state_dict=model.state_dict(),metadata=dict(round=1,seed=42)),self.root/'value.pt')
        after=Provider().value_fn(Game())
        self.assertNotAlmostEqual(before,after,places=4)
        self.assertAlmostEqual(first.value_fn(Game()),before)


class SearchBudgetTest(unittest.TestCase):
    def test_preserves_input_with_history(self):
        g=Game();g.apply(g.legal_moves()[0]);snapshot=g._snapshot();history=g.history[:];stats={}
        move,pi=choose(g,simulations=100000,time_limit=.01,stats=stats)
        self.assertIn(move,g.legal_moves());self.assertAlmostEqual(sum(pi.values()),1)
        self.assertEqual(snapshot,g._snapshot());self.assertEqual(history,g.history)
        self.assertTrue(stats['stopped_by_time'])

    def test_prior_fallback_when_no_simulation_fits(self):
        g=Game();stats={}
        with patch('mod3.puct.time.monotonic',side_effect=[0,2,2]):
            move,pi=choose(g,time_limit=1,stats=stats)
        self.assertIn(move,g.legal_moves());self.assertEqual(stats['simulations'],0)
        self.assertAlmostEqual(sum(pi.values()),1)

    def test_nan_not_silently_used(self):
        with self.assertRaises(ValueError):choose(Game(),value_fn=lambda g:float('nan'))
        with self.assertRaises(ValueError):choose(Game(),policy_fn=lambda g:{g.legal_moves()[0]:float('inf')})

    def test_invalid_parameters(self):
        for obj in ({'simulations':True},{'simulations':513},{'timeLimit':2},{'timeLimit':float('nan')},
                    {'cPuct':0},{'path':'anything'},[]):
            with self.assertRaises(ValueError):options(obj)


class DataHandoffTest(unittest.TestCase):
    def test_teacher_record_is_not_called_rl(self):
        from mod4.validate_selfplay import validate_record
        root=Path(__file__).resolve().parents[1]
        record=json.loads((root/'data/selfplay_balanced_50.json').read_text(encoding='utf-8'))[0]
        self.assertEqual(validate_record(record)['label_type'],'supervised_next_move')

    def test_real_puct_record_and_bad_perspective(self):
        from mod4.validate_selfplay import validate_record
        root=Path(__file__).resolve().parents[1]
        record=json.loads((root/'data/mixed_balanced_selfplay.json').read_text(encoding='utf-8'))[-1]
        self.assertEqual(validate_record(record)['label_type'],'search_visits_and_outcome')
        record['positions'][0]['z']*=-1
        with self.assertRaisesRegex(ValueError,'z不是'):validate_record(record)


class FinalApiTest(unittest.TestCase):
    def setUp(self):self.app=create_app();self.client=self.app.test_client()
    def tearDown(self):self.app.extensions['ai_pool'].shutdown(wait=True)
    def submit(self,state=None,**kwargs):
        return self.client.post('/api/ai',json=dict(state=state or dump_state(Game()),engine='alphazero',**kwargs))
    def wait(self,response):
        self.assertEqual(response.status_code,202,response.json)
        for _ in range(300):
            result=self.client.get('/api/tasks/'+response.json['taskId'])
            if result.json.get('status')!='pending':return result
            time.sleep(.005)
        self.fail('task timeout')

    def test_real_delivered_models_ready(self):
        data=self.client.get('/api/hw4/status').json
        self.assertTrue(data['paired_ready']);self.assertEqual(data['default_mode'],'paired')
        self.assertEqual(data['paired']['metadata']['policy_training']['round'],4)
        self.assertFalse(data['requirements_completed'])

    def test_analysis_real_pair_and_visit_distribution(self):
        result=self.wait(self.submit(analyzeOnly=True,search={'simulations':8}))
        self.assertEqual(result.json['state']['ply'],0)
        info=result.json['analysis'];self.assertEqual(info['metadata']['network_mode'],'paired')
        self.assertEqual(info['search']['simulations'],8)
        self.assertAlmostEqual(sum(row['probability'] for row in info['recommendations']),1,places=6)
        self.assertIn(info['move'],dump_state(Game())['legalMoves'])
        self.assertTrue(math.isfinite(info['value']))

    def test_compatibility_initial_mode_explicit(self):
        result=self.wait(self.submit(networkMode='initial',search={'simulations':2}))
        self.assertEqual(result.json['analysis']['metadata']['network_mode'],'initial')

    def test_live_snapshot_not_applied_and_history_retained(self):
        state=self.client.post('/api/live/new').json['state']
        job=self.submit(state=state,search={'simulations':4})
        result=self.wait(job)
        self.assertEqual(result.json['state']['ply'],1)
        self.assertEqual(self.client.get('/api/live/'+state['gameId']).json['state']['ply'],0)
        state=self.client.post('/api/move',json=dict(state=state,move=result.json['move'])).json['state']
        self.assertEqual(state['ply'],1)
        self.assertEqual(len(self.app.extensions['live_games'].games[state['gameId']]['game'].history),1)
        stale=self.client.get('/api/tasks/'+job.json['taskId'])
        self.assertEqual(stale.status_code,409)

    def test_missing_pair_bad_params_preflight(self):
        with patch.dict(os.environ,{'TIGER_POLICY_MODEL':'missing-no-fallback.pt'}):
            response=self.submit()
        self.assertEqual(response.status_code,400);self.assertNotIn('taskId',response.json)
        self.assertEqual(self.submit(networkMode='invalid').status_code,400)
        self.assertEqual(self.submit(search={'simulations':0}).status_code,400)

    def test_stale_after_resign_and_timeout(self):
        for timeout in (False,True):
            now=[0.0];self.app.extensions['live_games'].now=lambda:now[0]
            state=self.client.post('/api/live/new').json['state']
            job=self.submit(state=state,search={'simulations':2})
            if timeout:now[0]=2401
            else:self.client.post('/api/live/'+state['gameId']+'/resign',json={'player':1})
            response=self.client.get('/api/tasks/'+job.json['taskId'])
            self.assertEqual(response.status_code,409)
            self.assertEqual(response.json['state']['win_reason'],'timeout' if timeout else 'resign')

    def test_queue_and_worker_failure(self):
        gate=Event()
        def fail(*args,**kwargs):gate.wait(2);raise RuntimeError('test failure')
        with patch('mod4.inference.predict',side_effect=fail):
            try:
                jobs=[self.submit() for _ in range(4)]
                self.assertTrue(all(r.status_code==202 for r in jobs))
                self.assertEqual(self.submit().status_code,429)
            finally:gate.set()
            with self.assertLogs(self.app.logger,level='ERROR'):response=self.wait(jobs[0])
        self.assertEqual(response.status_code,500);self.assertEqual(response.json['status'],'failed')


if __name__=='__main__':unittest.main()
