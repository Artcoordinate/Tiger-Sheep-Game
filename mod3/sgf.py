"""读取本组线性SGF集合。拒绝分支、坏属性和未知动作，不静默丢手。"""
import re


def parse_sgf(text):
    games, nodes, node = [], None, None
    i = 0
    while i < len(text):
        ch = text[i]
        if ch.isspace() or ch == '\ufeff':
            i += 1
            continue
        if ch == '(':
            if nodes is not None:
                raise ValueError('暂不接受SGF变化分支')
            nodes, node = [], None
            i += 1
        elif ch == ';':
            if nodes is None:
                raise ValueError('SGF节点缺少外层括号')
            node = {}
            nodes.append(node)
            i += 1
        elif ch == ')':
            if not nodes:
                raise ValueError('空SGF或括号不匹配')
            games.append(convert(nodes))
            nodes, node = None, None
            i += 1
        elif ch.isupper() and nodes is not None:
            # B 的导出头允许没有开头分号。
            if node is None:
                node = {}
                nodes.append(node)
            match = re.match(r'[A-Z]+', text[i:])
            key = match.group()
            i += len(key)
            while i < len(text) and text[i].isspace(): i += 1
            if i >= len(text) or text[i] != '[':
                raise ValueError('SGF属性缺少左方括号')
            i += 1
            value = ''
            while i < len(text) and text[i] != ']':
                if text[i] == '\\':
                    i += 1
                    if i >= len(text): raise ValueError('SGF转义不完整')
                value += text[i]
                i += 1
            if i >= len(text): raise ValueError('SGF属性未闭合')
            if key in node: raise ValueError('SGF重复属性')
            node[key] = value
            i += 1
        else:
            raise ValueError(f'SGF第{i+1}字符无法解析')
    if nodes is not None or not games:
        raise ValueError('SGF未闭合或没有棋局')
    return games


def convert(nodes):
    head = nodes[0]
    if head.get('SZ', '37') != '37': raise ValueError('只接受37点棋谱')
    result = {'B+': 'king_win', 'W+': 'minister_win', '0': 'draw'}.get(head.get('RE'))
    if result is None: raise ValueError('训练棋谱需要明确终局结果RE')
    moves = []
    for node in nodes:
        for key in ('B', 'W'):
            if key not in node: continue
            token = node[key]
            if re.fullmatch(r'P\d+', token):
                move = dict(kind='place', to=int(token[1:]), **{'from': -1}, over=-1)
            elif re.fullmatch(r'M\d+-\d+', token):
                a, b = map(int, token[1:].split('-'))
                move = dict(kind='move', to=b, **{'from': a}, over=-1)
            elif re.fullmatch(r'E\d+-\d+-\d+', token):
                a, b, c = map(int, token[1:].split('-'))
                move = dict(kind='eat', to=c, **{'from': a}, over=b)
            else:
                raise ValueError('不是本组P/M/E动作格式：' + token)
            moves.append(dict(move, side='king' if key == 'B' else 'minister'))
    return dict(version=1, result=result, moves=moves, engine=head.get('AN', 'unknown'),win_reason=head.get('WR',''),rule_id=head.get('RV') or None)
