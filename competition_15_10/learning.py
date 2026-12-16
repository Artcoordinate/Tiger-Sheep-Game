"""Incremental game store, certified tactics and network-guided self-play."""
from collections import Counter, OrderedDict
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import math
import random
import sqlite3
import zlib

import torch
from backend import dump_state, load_state
from champion import SearchGame
from core.rules import Game
from endgame import key, database, prove
from mod3.features import RULE_ID, action_id, encode, legal_mask, ACTION_SIZE
from mod3.policy_net import PolicyNet
from mod3.value_net import ValueNet
from mod3.optim import Adam
from mod3.puct import choose as puct
from mod4.models import Provider, outputs

ROOT = Path(__file__).resolve().parent
FILES = ("policy_rl.pt", "value_rl.pt")


def token(g):
    return hashlib.sha256(repr(key(g)).encode()).hexdigest()


def connect(folder):
    db = sqlite3.connect(folder / "games.sqlite", timeout=30)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS meta(rule TEXT PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS games(
        id INTEGER PRIMARY KEY, round INTEGER, seed INTEGER UNIQUE,
        digest TEXT UNIQUE, winner INTEGER, reason TEXT, plies INTEGER, data BLOB);
    CREATE INDEX IF NOT EXISTS by_round ON games(round);
    CREATE TABLE IF NOT EXISTS openings(
        state TEXT, action INTEGER, wins INTEGER, losses INTEGER,
        PRIMARY KEY(state,action));
    CREATE TABLE IF NOT EXISTS proofs(
        state TEXT PRIMARY KEY, ply INTEGER, move TEXT, board TEXT);
    """)
    with db:
        db.execute("INSERT OR IGNORE INTO meta VALUES(?)", (RULE_ID,))
        if db.execute("SELECT rule FROM meta").fetchall() != [(RULE_ID,)]:
            raise ValueError("Rule mismatch")
    return db


def counts(db):
    return {table: db.execute("SELECT COUNT(*) FROM "+table).fetchone()[0]
            for table in ("games","openings","proofs")}


def books(db):
    opening = {}
    for state,action,w,l in db.execute("SELECT * FROM openings WHERE wins+losses>=3"):
        # Shrink small samples toward neutral. Never eliminate a legal action.
        opening.setdefault(state,{})[action] = (w-l)/(w+l+8)
    forced = {k:(tuple(json.loads(m)),p) for k,p,m in
              db.execute("SELECT state,ply,move FROM proofs")}
    return opening,forced


def certified(g, tree, attacker, rows):
    """Recheck the proof against authoritative legal moves, not sampled replies."""
    if g.is_over():
        if tree or g.winner != attacker:
            raise ValueError("False terminal proof")
        return 0
    moves = [tuple(m) for m,_ in tree]
    if not moves or len(set(moves)) != len(moves):
        raise ValueError("Empty or duplicate branches")
    if g.player == attacker:
        if len(moves) != 1:
            raise ValueError("Expected one winning action")
    elif set(moves) != set(g.legal_moves()):
        raise ValueError("Missing defense")
    distance = 0
    for move,child in tree:
        g.apply(tuple(move))
        try:
            distance = max(distance,1+certified(g,child,attacker,rows))
        finally:
            g.undo()
    if g.player == attacker:
        k = token(g)
        if k not in rows or rows[k][0] > distance:
            state = dump_state(g)
            state.pop("legalMoves")
            rows[k] = distance,json.dumps(moves[0]),json.dumps(state)
    return distance


def store_game(db, rnd, seed, record):
    """A complete data transaction per trajectory. A duplicate gets no credit."""
    g = Game()
    opening = []
    near = []
    actions = []
    for step in record:
        move = tuple(step["move"])
        actions.append(move)
        legal = {action_id(m) for m in g.legal_moves()}
        pi = step["pi"]
        if (not set(pi).issubset(legal) or abs(sum(pi.values())-1)>1e-5
                or any(not math.isfinite(p) or p<0 for p in pi.values())):
            raise ValueError("Invalid training distribution")
        if g.moves < 12:
            opening.append((token(g),action_id(move),g.player))
        if (g.player==1 and g.captured>=9 or g.player==2 and len(g.legal_moves(1))<=4):
            near.append(dump_state(g))
        g.apply(move)
    digest = hashlib.sha256(json.dumps(actions).encode()).hexdigest()
    if db.execute("SELECT 1 FROM games WHERE digest=?", (digest,)).fetchone():
        return False
    rows = {}
    # Always include a rules-decided final winning move, even in unusual stalemates.
    if g.is_over() and g.history and g.winner == g.history[-1]["player"]:
        last = Game()
        last._restore(g.history[-1])
        certified(last,[(actions[-1],[])],last.player,rows)
    for state in near[-8:]:
        node = load_state(state)
        result = prove(node, 5, .025)
        if result:
            certified(node,result[2],node.player,rows)
    with db:
        db.execute("INSERT INTO games(round,seed,digest,winner,reason,plies,data) VALUES(?,?,?,?,?,?,?)",
                   (rnd,seed,digest,g.winner,g.win_reason or "unfinished",len(record),
                    zlib.compress(json.dumps(record,separators=(",",":")).encode())))
        if g.winner in (1,2):
            db.executemany("""INSERT INTO openings VALUES(?,?,?,?)
                ON CONFLICT(state,action) DO UPDATE SET
                wins=wins+excluded.wins, losses=losses+excluded.losses""",
                [(s,a,int(side==g.winner),int(side!=g.winner)) for s,a,side in opening])
        db.executemany("""INSERT INTO proofs VALUES(?,?,?,?)
            ON CONFLICT(state) DO UPDATE SET ply=excluded.ply,move=excluded.move,board=excluded.board
            WHERE excluded.ply < proofs.ply""",[(k,*v) for k,v in rows.items()])
    return True


def read_pair(folder):
    nets = [PolicyNet(),ValueNet()]
    metadata = []
    for model, name in zip(nets,FILES):
        data = torch.load(folder/name,map_location="cpu",weights_only=True)
        if data.get("format") != 2 or data.get("rule_id") != RULE_ID:
            raise ValueError("Checkpoint format or rules mismatch")
        model.load_state_dict(data["state_dict"])
        model.eval()
        metadata.append(data["metadata"])
    for field in ("round","seed","games","input","specialist"):
        if metadata[0].get(field)!=metadata[1].get(field):
            raise ValueError("Mismatched policy and value networks")
    if folder.name in ("king","minister") and metadata[0].get("specialist")!={"king":1,"minister":2}[folder.name]:
        raise ValueError("Wrong specialist checkpoint")
    outputs(*nets,torch.zeros(1,10,9,5))
    return nets


class Player(Provider):
    """Cache raw position evaluations per fixed pair of networks and book snapshot."""
    def __init__(self, folder, library):
        self.policy,self.value = read_pair(folder)
        self.mode = "paired"
        self._key = self._prediction = None
        self.opening,self.forced = library
        self.memo = OrderedDict()
        self.hits = 0
        self.metadata = dict(model=folder.name+" / policy_rl.pt + value_rl.pt",
                             network_mode="paired",initialization_only=False)

    def evaluate(self,g):
        k = key(g),g.moves
        if k in self.memo:
            self.hits += 1
            self.memo.move_to_end(k)
            return self.memo[k]
        probs,value = super().evaluate(g)
        prefs = self.opening.get(token(g)) if g.moves < 12 else None
        if prefs:
            probs = {m:p*math.exp(.6*prefs.get(action_id(m),0)) for m,p in probs.items()}
            norm = sum(probs.values())
            probs = {m:p/norm for m,p in probs.items()}
        self.memo[k] = probs,value
        if len(self.memo)>4096:
            self.memo.popitem(last=False)
        return probs,value


def search(g, player, sims, rng=None, guided=False):
    hit = player.forced.get(token(g)) or database().get(key(g))
    if hit and hit[0] in g.legal_moves():
        return hit[0],{action_id(hit[0]):1.}
    # Resolve immediate wins without relying on a low visit count.
    for m in g.legal_moves():
        g.apply(m)
        won = g.winner == 3-g.player
        g.undo()
        if won:
            return m,{action_id(m):1.}
    policy = player.policy_fn
    if guided:
        from hybrid import choose as tactical
        preferred,_ = tactical(g,player,budget=.075,depth=3)
        def policy(node):
            raw = player.policy_fn(node)
            if node.moves != g.moves:
                return raw
            return {m:.18*p+.82*(m==preferred) for m,p in raw.items()}
    move,dist = puct(g, policy, player.value_fn, simulations=sims,
                     temperature=(1.0 if g.moves<20 else .45) if rng else 0,
                     rng=rng, root_noise=(.12 if guided else .24) if rng else 0)
    return move,{action_id(m):p for m,p in dist.items() if p>0}


def selfplay(player, seed, sims, cap, focus=0):
    rng = random.Random(seed)
    g = SearchGame()
    record = []
    while not g.is_over() and g.moves < cap:
        # Vary tactical assistance while keeping both players on the same pair.
        # After a lopsided round, keep exploration on both sides at the start.
        # For half the seeds, let the struggling side exploit the assisted tree.
        focused = bool(focus and seed%2==0)
        greedy = focused and g.player==focus and g.moves>=4
        guided = greedy if focused else (seed%4!=0 if g.player==2 else seed%4==3)
        move,pi = search(g,player,sims,None if greedy else rng,guided)
        record.append(dict(move=move,pi=pi,guided=guided,greedy=greedy))
        g.apply(move)
        g.history = g.history[-64:]
    return record


def samples(db, window):
    for winner,blob in db.execute("SELECT winner,data FROM games ORDER BY id DESC LIMIT ?",(window,)):
        g = Game()
        for step in json.loads(zlib.decompress(blob)):
            target = torch.zeros(ACTION_SIZE)
            for a,p in step["pi"].items():
                target[int(a)] = p
            label = -1 if winner is None else (2 if winner==g.player else 0)
            yield encode(g),legal_mask(g),target,label,winner
            g.apply(tuple(step["move"]))


def value_replay(seed, totals):
    """Use only the original training split, and only for skewed value batches."""
    count = sum(totals.values())
    if not count or min(totals[1],totals[2])*4 >= count:
        return []
    reference = json.loads((ROOT/"value_replay.json").read_text(encoding="utf8"))
    if reference["rule"] != RULE_ID:
        raise ValueError("Reference rule mismatch")
    pool = {1:[],2:[]}
    for row in reference["games"]:
        g = Game()
        winner = row["winner"]
        for m in row["moves"]:
            pool[winner].append((encode(g),2 if winner==g.player else 0,winner))
            g.apply(tuple(m))
        if g.winner != winner:
            raise ValueError("Reference winner mismatch")
    rng = random.Random(seed)
    n = min(max(1,count//4),len(pool[1]),len(pool[2]))
    result = rng.sample(pool[1],n)+rng.sample(pool[2],n)
    rng.shuffle(result)
    return result


def train(db, parent, dest, rnd, cfg, side, corrections):
    seed = cfg["seed"]+rnd*2+side
    torch.manual_seed(seed)
    policy,value = read_pair(parent)
    policy.train()
    value.train()
    optimizers = [Adam(net.parameters(),lr=cfg["lr"]) for net in (policy,value)]
    data = list(samples(db,cfg["window"]))
    # Reanalysed alternatives supply policy targets only. The counterfactual
    # move has no observed winner and must never receive the actual outcome.
    for row in corrections:
        g = load_state(row["state"])
        move = tuple(row["better"])
        if g.player!=side or move not in g.legal_moves():
            raise ValueError("Invalid correction")
        target = torch.zeros(ACTION_SIZE)
        target[action_id(move)] = 1.
        data.extend([(encode(g),legal_mask(g),target,-1,None)]*4)
    if not data:
        raise ValueError("No samples")
    totals = Counter(s[4] for s in data if s[4] is not None)
    replay = value_replay(seed,totals)
    totals.update(w for _,_,w in replay)
    def weight(winner):
        if winner is None or len(totals)<2:
            return 1.
        return min(4.,sum(totals.values())/(2*totals[winner]))
    history = []
    for epoch in range(cfg["epochs"]):
        sums = [0.,0.]
        counts = [0,0]
        batches = torch.randperm(len(data)).split(64)
        for batch,ids in enumerate(batches):
            xs, masks, targets, labels, winners = zip(*(data[i] for i in ids.tolist()))
            x = torch.stack(xs)
            y = torch.tensor(labels)
            done = y>=0
            # Channel 3 encodes the player to move. Keep both perspectives
            # in the value net since a search can stop on either turn.
            own = (x[:,3].amax((1,2))>0)==(side==1)
            losses = []
            if own.any():
                logits = policy(x[own]).masked_fill(~torch.stack(masks)[own],-1e9)
                loss = -(torch.stack(targets)[own]*logits.log_softmax(1)).sum(1).mean()
                losses.append((0,policy,loss,int(own.sum())))
            extra = replay[batch::len(batches)]
            if done.any() or extra:
                vx,vy = x[done],y[done]
                weights = torch.tensor([weight(w) for w in winners])[done]
                if extra:
                    features,labels,results = zip(*extra)
                    vx = torch.cat((vx,torch.stack(features)))
                    vy = torch.cat((vy,torch.tensor(labels)))
                    weights = torch.cat((weights,torch.tensor([weight(w) for w in results])))
                per = torch.nn.functional.cross_entropy(value(vx)[0],vy,reduction="none")
                ce = (per*weights).sum()/weights.sum()
                losses.append((1,value,ce,len(vy)))
            for j,net,loss,n in losses:
                if not torch.isfinite(loss):
                    raise ValueError("Non-finite loss")
                optimizers[j].zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(net.parameters(),5,error_if_nonfinite=True)
                optimizers[j].step()
                counts[j] += n
                sums[j] += float(loss.detach())*n
        history.append(dict(policy_ce=sums[0]/counts[0],
                            value_ce=sums[1]/counts[1] if counts[1] else None))
    meta = dict(round=rnd, seed=seed, games=min(cfg["window"],game_count(db)),
                input="PUCT_selfplay", parent=str(parent.parent.name+"/"+parent.name) if parent.name!="initial" else "initial",
                specialist=side,corrections=len(corrections),value_positions=counts[1],
                policy_positions=counts[0],value_replay_positions=len(replay),
                selfplay_value_positions=counts[1]-len(replay))
    dest.mkdir(exist_ok=True)
    for net,name in zip((policy,value),FILES):
        torch.save(dict(format=2,rule_id=RULE_ID,metadata=meta,state_dict=net.state_dict()),dest/name)
    read_pair(dest)
    return dict(**meta,losses=history)


def game_count(db):
    return db.execute("SELECT COUNT(*) FROM games").fetchone()[0]


def completed_games(db,rnd):
    """Export only rule-decided trajectories in the team's version-1 format."""
    from backend import move_object
    rows = db.execute("SELECT seed,winner,reason,data FROM games "
                      "WHERE round=? AND winner IN (1,2) ORDER BY id",(rnd,))
    result = []
    for seed,winner,reason,blob in rows:
        g = Game()
        moves = []
        for step in json.loads(zlib.decompress(blob)):
            move = tuple(step["move"])
            moves.append(dict(**move_object(move),side="king" if g.player==1 else "minister"))
            g.apply(move)
        if g.winner!=winner or g.win_reason!=reason:
            raise ValueError("Result mismatch in game export")
        result.append(dict(version=1,rule_id=RULE_ID,engine="alphazero",mode="selfplay",
                           result="king_win" if winner==1 else "minister_win",reason=g.end_reason,
                           win_reason=reason,moves=moves,round=rnd,seed=seed))
    return result


def released_books(folder):
    if folder.name=="initial":
        return {},{}
    opening,forced = json.loads((folder/"books.json").read_text(encoding="utf8"))
    return ({k:{int(a):v for a,v in prefs.items()} for k,prefs in opening.items()},
            {k:(tuple(m),distance) for k,(m,distance) in forced.items()})


@lru_cache(maxsize=2)
def _serving_pair(folder):
    return Player(folder,released_books(folder))


def current_best(side=1, state=None):
    home = ROOT/"training"
    state_path = home/"best.json"
    if not state_path.exists():
        return Provider()
    if state is None:
        state = json.loads(state_path.read_text(encoding="utf8"))
    if state["rule"]!=RULE_ID:
        raise ValueError("Rule mismatch")
    selected = state["best"]
    if isinstance(selected,dict):
        selected = selected[{1:"king",2:"minister"}[side]]
        if selected!="initial" and Path(selected).name!={1:"king",2:"minister"}[side]:
            raise ValueError("Wrong competition side")
    folder = home/selected
    # Share only read-only weights and books. Search caches belong to one request.
    from copy import copy
    player = copy(_serving_pair(folder))
    player.memo = OrderedDict()
    player.metadata = dict(player.metadata,model=selected+" / policy_rl.pt + value_rl.pt",side=side)
    return player
