"""Compare a candidate HD feed against historical IDs without writing production data."""
import argparse
import json
import re
import sqlite3
from pathlib import Path
from backend.hd_catalog import feed

def compare(path, category, baseline):
    with sqlite3.connect(baseline.resolve().as_uri()+'?mode=ro',uri=True) as db:
        ids={r[0] for r in db.execute('select distinct pid from snapshots where category=?',(category,))}
    if not ids:
        raise ValueError('基准类目为空')
    rows=bad=0
    seen=set()
    fields={k:set() for k in ('price','rating','reviews','model','brand','image_url')}
    zero=set()
    for _,_,x in feed(path,''):
        rows+=1
        pid=x['product_id']
        if not re.fullmatch('[0-9]{9}',pid):
            bad+=1
            continue
        seen.add(pid)
        for k in fields:
            if x.get(k):
                fields[k].add(pid)
        if re.fullmatch(r'0(?:\.0+)?',x['reviews']):
            zero.add(pid)
    return dict(基准类目=category,历史编号=len(ids),输入行=rows,无效编号行=bad,
                有效唯一编号=len(seen),重复行=rows-bad-len(seen),历史交集=len(ids&seen),
                历史库外编号=len(seen-ids),明确零评论=len(zero),
                有值商品数={k:len(s) for k,s in fields.items()})

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('file')
    p.add_argument('--category',default='Bathroom Vanities')
    p.add_argument('--baseline',type=Path,default=Path('hd_catalog/history/catalog.sqlite'))
    a=p.parse_args()
    print(json.dumps(compare(a.file,a.category,a.baseline),ensure_ascii=False,indent=2))
