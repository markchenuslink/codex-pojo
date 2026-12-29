"""Read-only Chrome pilot. Run python -m backend.listing_pilot lowes or hd while collectors are idle."""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from backend.collection_limits import reviewed

ROOT = Path(__file__).resolve().parents[1]


def baseline(site):
    path = ROOT / ('lowes.db' if site == 'lowes' else 'data.db')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        if site == 'lowes':
            return {str(pid) for pid, in db.execute('SELECT DISTINCT pid FROM observations')}
        ids = {str(pid) for pid, in db.execute('SELECT pid FROM hd_first_seen')}
        for raw, in db.execute('SELECT data FROM competitor_captures WHERE giga_category=?', ('Bathroom Vanities',)):
            ids.update(str(x['product_id']) for x in json.loads(raw) if x.get('product_id'))
        return ids


def score(rows, known, key, size=24):
    cards = rows[:size]
    qualified = {str(x[key]) for x in cards if x.get(key) and reviewed(x)}
    fresh = qualified - known
    return dict(cards=len(cards), qualified=len(qualified), new=len(fresh),
                percent=round(100*len(fresh)/len(cards),2) if cards else None,
                complete=len(cards)==size, ids=sorted(fresh))


def pilot(site):
    from backend.chrome_reader import ChromeReader
    reader = ChromeReader()
    known = baseline(site)
    if site == 'lowes':
        from backend.lowes import ROOTS
        routes = [ROOTS[i] for i in (0,4,3,6,1,2,5)]
    else:
        from backend.chrome_reader import request
        base='https://www.homedepot.com/b/Bath-Bathroom-Vanities-Bathroom-Vanities-'
        routes=[('搜索','https://www.homedepot.com/s/bathroom%20vanities'),
                ('带台面',base+'with-Tops/N-5yc1vZcfw5'),
                ('不带台面',base+'without-Tops/N-5yc1vZcfv9')]
    print(json.dumps(dict(site=site, baseline=len(known))),flush=True)
    for label, url in routes:
        if site == 'lowes':
            result = reader.lowes(url,None,lambda:False)
            if result.get('root')!=url or result.get('offset')!=0:
                raise ValueError('筛选入口或页码不符')
            stats = score(result['rows'],known,'id')
        else:
            url+='?sortorder=asc&sortby=mostpopular'
            result = request('hd',url)
            if result.get('wrongSort') or result.get('interrupted'):
                raise ValueError('排序或页面不符')
            if not result.get('range') or result['range'][0]!=1:
                raise ValueError('未确认首页')
            stats = score(result['items'],known,'product_id')
        print(json.dumps(dict(label=label,url=url,**stats),ensure_ascii=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('site',choices=['hd','lowes'])
    pilot(parser.parse_args().site)
