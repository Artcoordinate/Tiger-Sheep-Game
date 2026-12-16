"""Validate D/E training hand-off: real terminal, exact histories, legal pi and perspective z."""
import argparse
import hashlib
import json
import math
from pathlib import Path
from backend import load_state,move_tuple
from core.rules import Game
from mod3.features import RULE_ID,action_id


def signature(g):
    return (tuple(g.board),g.player,g.phase,g.sheep_in_hand,g.captured,g.moves,
            g.sheep_previous,g.sheep_before_previous)


def validate_record(record):
    if not isinstance(record,dict) or record.get('version')!=1 or record.get('rule_id')!=RULE_ID:
        raise ValueError('棋谱格式或rule_id不匹配')
    moves,positions=record.get('moves'),record.get('positions')
    if not isinstance(moves,list) or not 1<=len(moves)<=10000:
        raise ValueError('完整训练棋谱须有1..10000手')
    if 'positions' not in record:
        # E intentionally mixes teacher next-move records with PUCT visit-label records.
        # Validate both, without pretending teacher labels are search distributions.
        from mod3.data import replay
        identity,samples=replay(record)
        return dict(plies=len(samples),result=record['result'],sha256=identity,
                    label_type='supervised_next_move')
    if not isinstance(positions,list) or len(positions)!=len(moves):
        raise ValueError('positions与moves必须逐手对齐')
    g=Game();sides=[]
    for i,(move_obj,pos) in enumerate(zip(moves,positions),1):
        try:
            if not isinstance(pos,dict):raise ValueError('position必须为对象')
            if signature(load_state(pos))!=signature(g):raise ValueError('局面或大臣历史不匹配')
            pi=pos.get('policy')
            if not isinstance(pi,list) or not pi:raise ValueError('缺少访问次数分布policy')
            legal={action_id(m) for m in g.legal_moves()};seen=set();total=0.0
            for item in pi:
                if not isinstance(item,list) or len(item)!=2:raise ValueError('policy条目必须为[id,概率]')
                index,p=item
                if type(index) is not int or index not in legal or index in seen:
                    raise ValueError('policy动作非法或重复')
                if type(p) not in (int,float) or not math.isfinite(p) or not 0<=p<=1:
                    raise ValueError('policy概率必须为0..1有限数')
                seen.add(index);total+=p
            if not math.isclose(total,1,abs_tol=1e-4):raise ValueError('policy概率和不为1')
            if not isinstance(move_obj,dict) or move_obj.get('side')!=('king' if g.player==1 else 'minister'):
                raise ValueError('行棋方不匹配')
            sides.append(g.player);g.apply(move_tuple(move_obj));g.history.clear()
        except (ValueError,TypeError,AttributeError) as exc:
            raise ValueError(f'第{i}手：{exc}') from None
    result={1:'king_win',2:'minister_win',0:'draw',None:None}[g.winner]
    if result is None or result!=record.get('result'):
        raise ValueError('真实终局与result不一致；未结束不能伪装成和棋')
    for i,(pos,side) in enumerate(zip(positions,sides),1):
        expected=0.0 if g.winner==0 else 1.0 if side==g.winner else -1.0
        z=pos.get('z')
        if type(z) not in (int,float) or not math.isfinite(z) or z!=expected:
            raise ValueError(f'第{i}手：z不是当前行棋方视角的真实终局标签')
    identity=hashlib.sha256(json.dumps(moves,sort_keys=True).encode()).hexdigest()
    return dict(plies=len(moves),result=result,win_reason=g.win_reason,sha256=identity,
                label_type='search_visits_and_outcome')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input');parser.add_argument('--output',default='reports/hw4_selfplay_validation.json')
    args=parser.parse_args()
    records=json.loads(Path(args.input).read_text(encoding='utf-8-sig'))
    if not isinstance(records,list) or not records:raise ValueError('需要非空棋谱数组')
    rows=[]
    for n,record in enumerate(records,1):
        try:rows.append(dict(game=n,**validate_record(record)))
        except ValueError as exc:raise ValueError(f'第{n}局：{exc}') from None
    report=dict(valid=True,games=len(rows),unique_games=len({r['sha256'] for r in rows}),
                positions=sum(r['plies'] for r in rows),rule_id=RULE_ID,details=rows)
    out=Path(args.output);out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='details'},ensure_ascii=False))


if __name__=='__main__':main()
