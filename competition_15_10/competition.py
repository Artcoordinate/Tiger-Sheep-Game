"""Select one fixed engine per side. Both use certified tactical search."""
from last_capture import choose as finish
from champion import choose as king
from book_only import choose as minister


def critical(game):
    """Constrained exits, multi-capture threats and imminent endgames."""
    exits = game.legal_moves(1)
    return (game.captured>=9 or len(exits)<=4 or len({m[1] for m in exits})<2
            or sum(m[0]=="eat" for m in exits)>=2)


def choose(game, provider, **options):
    if not game.is_over() and getattr(provider,"forced",None):
        from learning import token
        hit = provider.forced.get(token(game))
        if hit and hit[0] in game.legal_moves():
            return hit[0],dict(depth=hit[1],win_in_at_most=hit[1],proof="book",
                               simulations=0,strategy="learned_book",changed_by_mcts=False)
    # Keep the caller's simulation/time ceilings. Save work in quiet positions.
    if not game.is_over() and not critical(game):
        options["simulations"] = max(1,options.get("simulations",64)*3//4)
        options["budget"] = options.get("budget",1.)*.8
    engine = king if game.player == 1 else minister
    if game.player==1 and game.phase==2 and game.captured==10 and not game.is_over():
        engine=finish
    move, stats = engine(game, provider, **options)
    stats["strategy"] = "last_capture" if engine is finish else "king_mobility" if game.player == 1 else "minister_trap"
    return move, stats
