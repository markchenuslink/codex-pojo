"""Read-only GIGA supply and Lowe's-only peer comparisons."""
from collections import defaultdict
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import unquote, urlsplit

from backend.competition import features

GIGA = Path(__file__).resolve().parent.parent / 'data.db'
LABELS = dict(color='柜色',sink='盆数',mount='安装',top='台面',material='材质',style='风格')


def spec(row):
    title = (row.get('title') or row.get('name') or '').lower().replace("''",'"')
    slug = unquote(urlsplit(row.get('url','')).path).split('/')
    alt = slug[-2].replace('-',' ') if len(slug)>2 else ''
    width = None
    source = ''
    for text, origin in ((title,'标题'),(alt,'商品链接')):
        m = re.search(r'(?<![\d.])(\d{2,3}(?:\.\d+)?)\s*(?:-?in(?:ch(?:es)?)?\b|["″]|[x×]\s*\d)',text,re.I)
        if m and 12<=float(m[1])<=120:
            width,source = float(m[1]),origin
            break
    _,attrs,_=features(title)
    _,extra,_=features(alt)
    attrs={**extra,**attrs}
    if 'single and double' in title:
        attrs.pop('sink',None)
    if 'top' not in attrs and re.search(r'\bwith\b.{0,35}\b(sink|basin)\b',title):
        attrs['top']='yes'
    return dict(width=width,source=source,attrs=attrs)


def supply():
    with closing(sqlite3.connect(GIGA.as_uri()+'?mode=ro',uri=True,timeout=3)) as con:
        con.row_factory=sqlite3.Row
        rows=con.execute("""SELECT sku,name,seller,image_url,updated, seller_available AS stock,
          CASE WHEN discounted_price>0 THEN discounted_price ELSE price END AS cost
          FROM products WHERE category='Bathroom Vanities' AND seller_available>0""")
        return {r['sku']:dict(r) for r in rows if re.search(r'\bvanit(?:y|ies)\b',r['name'],re.I)
                and not re.search(r'\b(?:vanity tops?|side cabinet|sink only|mirror only)\b',r['name'],re.I)}


def compare(a,b):
    if not a['width'] or not b['width'] or abs(a['width']-b['width'])>1: return None
    x,y=a['attrs'],b['attrs']
    if any(k in x and k in y and x[k]!=y[k] for k in ('sink','mount','top')): return None
    common=[k for k in LABELS if k in x and x[k]==y.get(k)]
    conflicts=[k for k in LABELS if k in x and k in y and x[k]!=y[k]]
    score=(40 if a['width']==b['width'] else 35)+sum(15 if k in ('sink','mount','color') else 10 for k in common)-10*len(conflicts)
    return dict(score=min(100,score),matches=[LABELS[k]+' '+x[k] for k in common],
                differences=[LABELS[k]+' '+x[k]+' → '+y[k] for k in conflicts])


def catalog(db):
    return [json.loads(r[0]) for r in db.execute("""SELECT o.body FROM observations o JOIN
        (SELECT pid,max(job) AS job FROM observations GROUP BY pid) USING(pid,job)""")]


class Market:
    def __init__(self, listings, stock):
        self.peers=[(p,spec(p)) for p in listings]
        self.stock=[(p,spec(p)) for p in stock.values()]

    def evaluate(self,item,rules,price):
        base=spec(item)
        peers,hits,offers=[],[],[]
        for p,detail in self.peers:
            if p['id']==item['id'] or not p.get('price') or not price: continue
            if p['price']>price*1.25 or (p.get('high') or p['price'])<price*.75: continue
            match=compare(base,detail)
            if not match or len(detail['attrs'])<2: continue
            peers.append(p)
            if match['score']>=65:
                hits.append(dict(id=p['id'],title=p['title'],url=p['url'],score=match['score']))
        hits.sort(key=lambda p:-p['score'])
        for p,detail in self.stock:
            match=compare(base,detail)
            if match and match['score']>=65 and len(match['matches'])>=2:
                offers.append(dict(**p,**match,width=detail['width']))
        offers.sort(key=lambda p:(-p['score'],-p['stock'],p['sku']))
        if not base['width'] or len(base['attrs'])<2: pressure='规格不足'
        elif len(peers)<rules.min_peers: pressure='样本不足'
        elif len(hits)>rules.max_similar: pressure='竞争偏高'
        else: pressure='竞争较低'
        return dict(spec=base,pressure=pressure,peers=len(peers),similar=len(hits),
                    examples=hits[:3],offers=offers[:3])


def admit(db,pid,day,samples,metrics,rules):
    item=json.loads(db.execute('SELECT body FROM observations WHERE pid=? ORDER BY job DESC LIMIT 1',(pid,)).fetchone()[0])
    market=Market(catalog(db),supply())
    result=market.evaluate(item,rules,samples[str(day)]['price'])
    if result['pressure']!='竞争较低' or not result['offers']: return
    reference=dict(item=item,day=str(day),samples=samples,metrics=metrics,
                   rules=rules.model_dump(),market=result)
    for offer in result['offers']:
        db.execute('INSERT OR IGNORE INTO giga_picks VALUES(?,?,?,?)',
                   (offer['sku'],pid,str(day),json.dumps(reference,ensure_ascii=False)))
    db.execute('UPDATE watchlist SET approved=? WHERE pid=?',(str(day),pid))


def library(db,stock):
    groups=defaultdict(list)
    for sku,pid,day,body in db.execute('SELECT * FROM giga_picks ORDER BY day DESC'):
        ref=json.loads(body)
        ref['match']=next(x for x in ref['market'].pop('offers') if x['sku']==sku)
        groups[sku].append(ref)
    return [dict(sku=sku,product=stock.get(sku),references=refs) for sku,refs in groups.items()]
