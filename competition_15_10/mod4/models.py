"""C adapter for E's native format=2 checkpoints. No new network or training code."""
import os
from pathlib import Path
from threading import Lock
import torch
from mod3.features import RULE_ID,ACTION_SIZE,encode,action_id,legal_mask

ROOT=Path(__file__).resolve().parents[1]
_lock=Lock()
_cache=None


def pair_paths():
    return tuple(Path(os.environ.get(name,str(ROOT/'models'/file))).resolve()
        for name,file in [('TIGER_POLICY_MODEL','policy_rl.pt'),('TIGER_VALUE_MODEL','value_rl.pt')])


def outputs(policy,value,x):
    try:
        with torch.inference_mode():
            logits=policy(x);classes,scalar=value(x)
    except (RuntimeError,TypeError,ValueError) as exc:
        raise ValueError('双网络输入输出不兼容，需要[1,10,9,5]及E的ValueNet接口') from exc
    if tuple(logits.shape)!=(1,ACTION_SIZE) or tuple(classes.shape)!=(1,3) or tuple(scalar.shape)!=(1,):
        raise ValueError('双网络输出必须是策略[1,1406]、价值logits[1,3]和标量[1]')
    if not all(bool(torch.isfinite(t).all()) for t in (logits,classes,scalar)):
        raise ValueError('双网络输出包含NaN或无穷数')
    probs=torch.softmax(classes,dim=1)
    expected=probs[:,2]-probs[:,0]
    if not torch.allclose(scalar,expected,atol=1e-5):raise ValueError('价值不等于p(win)-p(loss)')
    return logits[0],float(scalar[0])


def pair():
    global _cache
    paths=pair_paths()
    for path in paths:
        if not path.is_file():raise ValueError('缺少实验四权重：'+path.name)
    key=tuple((str(p),p.stat().st_mtime_ns,p.stat().st_size) for p in paths)
    with _lock:
        if _cache is None or _cache[0]!=key:
            from mod3.agents import load_policy,load_value
            try:
                policy,pm=load_policy(paths[0]);value,vm=load_value(paths[1])
                outputs(policy,value,torch.zeros(1,10,9,5))
            except (RuntimeError,KeyError,TypeError) as exc:
                raise ValueError('双网络权重损坏或与E的网络结构不兼容') from exc
            for field in ('round','seed','games','input'):
                if field in pm and field in vm and pm[field]!=vm[field]:
                    raise ValueError('策略与价值网络训练信息不一致：'+field)
            metadata=dict(model=paths[0].name+' + '+paths[1].name,network_mode='paired',
                initialization_only=False,policy_model=paths[0].name,value_model=paths[1].name,
                policy_training=pm,value_training=vm,training_verified=False,
                note='补训策略网络和原价值网络，比赛候选版')
            _cache=(key,policy,value,metadata)
        return _cache[1:]


class Provider:
    def __init__(self,mode='paired'):
        if mode=='paired':self.policy,self.value,self.metadata=pair()
        elif mode=='initial':
            from mod3.inference import checkpoint,model_path
            self.model,meta=checkpoint()
            self.metadata=dict(meta,model=model_path().name,network_mode='initial',initialization_only=True)
        else:raise ValueError('networkMode只能为paired或initial')
        self.mode=mode;self._key=self._prediction=None

    def evaluate(self,game):
        key=(tuple(game.board),game.player,game.phase,game.sheep_in_hand,game.captured,game.moves,
             tuple(sorted(game.sheep_previous.items())),tuple(sorted(game.sheep_before_previous.items())))
        if self._key==key:return self._prediction
        x=encode(game).unsqueeze(0)
        if self.mode=='paired':logits,value=outputs(self.policy,self.value,x)
        else:
            with torch.inference_mode():logits,values=self.model(x)
            logits,value=logits[0],float(values[0])
            if not torch.isfinite(logits).all() or not -1<=value<=1:raise ValueError('初始网络输出不合法')
        with torch.inference_mode():
            probabilities=torch.softmax(logits.masked_fill(~legal_mask(game),-1e9),dim=0)
        self._key=key
        self._prediction=({m:float(probabilities[action_id(m)]) for m in game.legal_moves()},value)
        return self._prediction

    def policy_fn(self,game):return self.evaluate(game)[0]
    def value_fn(self,game):return self.evaluate(game)[1]


def status():
    result=dict(rule_id=RULE_ID,default_mode='paired',ready=False,paired_ready=False,
        requirements_completed=False,engine='alphazero')
    for mode in ('paired','initial'):
        try:
            from learning import current_best
            provider=current_best() if mode=='paired' else Provider(mode)
            result[mode]=dict(ready=True,metadata=provider.metadata)
            if mode=="paired":
                result[mode]["by_side"] = dict(king=provider.metadata,minister=current_best(2).metadata)
        except Exception as exc:result[mode]=dict(ready=False,error=str(exc))
    result['ready']=result['paired_ready']=result['paired']['ready']
    return result
