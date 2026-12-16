"""PUCT task adapter: network priors/value + visits, with explicit source metadata."""
import math
from backend import move_object
from mod3.puct import choose
from .models import Provider


def options(data=None):
    data={} if data is None else data
    if not isinstance(data,dict): raise ValueError('search必须为对象')
    if set(data)-{'simulations','timeLimit','cPuct'}: raise ValueError('未知搜索参数')
    simulations=data.get('simulations',64)
    if type(simulations) is not int or not 1<=simulations<=512:
        raise ValueError('simulations须为1..512整数')
    values={}
    for name,default,low,high in [('timeLimit',1.0,.01,1.0),('cPuct',1.5,.1,5.0)]:
        value=data.get(name,default)
        if type(value) not in (float,int) or not math.isfinite(value) or not low<=value<=high:
            raise ValueError(f'{name}须为{low}..{high}有限数')
        values[name]=float(value)
    return dict(simulations=simulations,time_limit=values['timeLimit'],c_puct=values['cPuct'])


def predict(game,provider=None,search=None):
    if provider is None:
        from learning import current_best
        provider=current_best(game.player)
    kwargs=options() if search is None else search
    stats={}
    if provider.mode == 'paired':
        from competition import choose as combined
        from time import monotonic
        start = monotonic()
        distribution = {}
        move, stats = combined(game, provider, budget=kwargs['time_limit'],
                               simulations=kwargs['simulations'], c_puct=kwargs['c_puct'],
                               output=distribution)
        if move is not None and not distribution:
            distribution[move] = 1.0
        stats.update(algorithm='Endgame + Alpha-Beta + PUCT', elapsed_seconds=monotonic()-start)
    else:
        move,distribution=choose(game,provider.policy_fn,provider.value_fn,temperature=0,
                                stats=stats,**kwargs)
    value=None if game.is_over() else provider.value_fn(game)
    ranked=sorted(distribution.items(),key=lambda item:item[1],reverse=True)
    return dict(move=move_object(move),value=value,
        recommendations=[dict(move=move_object(m),probability=p) for m,p in ranked],
        probability_kind='search_visit_fraction' if stats.get('simulations') else ('tactical_choice' if provider.mode=='paired' else 'network_prior_fallback'),
        model=provider.metadata['model'],
        metadata=provider.metadata,perspective='current_player',turn=game.player,
        search=dict(stats,requested_simulations=kwargs['simulations'],time_limit_seconds=kwargs['time_limit'],
                    c_puct=kwargs['c_puct'],cooperative_time_limit=True))
