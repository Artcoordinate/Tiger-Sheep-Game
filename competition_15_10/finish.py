"""Exact bounded last-capture search. Only active at 10 captures in phase 2."""
from time import monotonic
from collections import Counter
from endgame import key


def finishes(g):
    return next((m for m in g.legal_moves(1) if m[0]=="eat"),None)


def defenses(g):
    # After a king move, every current jump has to be stopped simultaneously.
    # The only changes in phase 2 are vacating a source and filling a target.
    threats=[(a[2],a[3]) for a in g.legal_moves(1) if a[0]=="eat"]
    responses=g.legal_moves()
    if not threats:
        return responses
    return [r for r in responses if all(r[1]==over or r[2]==to for over,to in threats)]


def solve(g, seconds):
    """A proof requires every legal defense to fail, including new jumps."""
    start=monotonic()
    deadline=start+seconds
    memo={}
    nodes=0
    complete=0
    root_key=key(g)
    scores={}
    recent=Counter(s["board"] for s in g.history[-48:])
    past=Counter(s["last_move"] for s in g.history[-48:] if s["player"]==2)

    def visit(left):
        nonlocal nodes
        if monotonic()>deadline:
            raise TimeoutError
        nodes+=1
        if g.is_over():
            return (None,0) if g.winner==1 else None
        immediate=finishes(g)
        if immediate:
            return immediate,1
        if left<3:
            return None
        k=key(g)
        if memo.get(k,0)>=left:
            return None
        ordered=[]
        for move in g.legal_moves():
            g.apply(move)
            try:
                if g.winner==1:
                    return move,1
                replies=defenses(g)
                if not replies:
                    return move,3
                if k==root_key:
                    # For the heuristic fallback only; never a proof.
                    mobility=len(g.legal_moves(1))
                    scores[move]=(-len(replies)+.4*mobility
                                  -5*recent[tuple(g.board)]-2*past[move])
                ordered.append((len(replies),move,replies))
            finally:
                g.undo()
        for _,move,replies in sorted(ordered):
            if monotonic()>deadline:
                raise TimeoutError
            g.apply(move)
            try:
                bound=3
                for reply in replies:
                    g.apply(reply)
                    try:
                        child=visit(left-2)
                    finally:
                        g.undo()
                    if not child:
                        break
                    bound=max(bound,child[1]+2)
                else:
                    return move,bound
            finally:
                g.undo()
        memo[k]=left
        return None

    try:
        for d in (3,5,7,9,11):
            answer=visit(d)
            if answer:
                return answer,scores,dict(depth=d,nodes=nodes,seconds=monotonic()-start)
            complete=d
    except TimeoutError:
        pass
    return None,scores,dict(depth=complete,nodes=nodes,seconds=monotonic()-start)
