"""本机单进程对局：后端保存棋局、累计时钟及版本，浏览器不能自行申报超时。"""
from threading import RLock
from time import monotonic
from uuid import uuid4
from core.rules import Game, match_clocks
from backend import dump_state, move_object


class LiveGames:
    def __init__(self, now=monotonic, budget=None):
        self.now, self.budget, self.games, self.lock = now, budget, {}, RLock()

    def new(self):
        with self.lock:
            # 内存中的本机演示对局；保留100局，满后要求重启或结束旧会话。
            if len(self.games) >= 100: raise ValueError('会话已满，请重启服务清理旧局')
            key = uuid4().hex
            remaining = match_clocks() if self.budget is None else {1:self.budget,2:self.budget}
            self.games[key] = dict(played=[],game=Game(), remaining=remaining, last=self.now(), revision=0)
            return self.state(key)

    def entry(self,key):
        if key not in self.games: raise ValueError('棋局不存在，服务可能重启；请重新开始')
        e = self.games[key]
        now = self.now()
        g = e['game']
        if not g.is_over():
            e['remaining'][g.player] = max(0, e['remaining'][g.player] - (now-e['last']))
            if e['remaining'][g.player] <= 0:
                g.declare_timeout(g.player)
                e['revision'] += 1
        e['last'] = now
        return e

    def state(self,key):
        with self.lock:
            e=self.entry(key)
            return dict(dump_state(e['game']), playedMoves=e['played'][:], gameId=key, revision=e['revision'],
                clocks={str(p):round(t*1000) for p,t in e['remaining'].items()})

    def snapshot(self,state):
        with self.lock:
            e=self.entry(state['gameId'])
            if state.get('revision') != e['revision']: raise ValueError('局面已更新，请等待同步')
            return e['game'].copy()

    def move(self,state,move):
        with self.lock:
            g=self.snapshot(state)
            e=self.games[state['gameId']]
            g.apply(move)
            e=self.entry(state['gameId'])
            if e['game'].is_over(): return self.state(state['gameId'])
            # D's repetition pruning reads the last 64 authoritative snapshots.
            # UI undo remains disabled; do not discard search-relevant real history.
            g.history = g.history[-64:]
            e['played'].append(move_object(move))
            e['game']=g
            e['revision']+=1
            # apply期间也属于原行棋方耗时，不额外重设last。
            return self.state(state['gameId'])

    def resign(self,key,player):
        with self.lock:
            e=self.entry(key)
            if not e['game'].is_over():
                e['game'].resign(player)
                e['revision']+=1
            return self.state(key)
