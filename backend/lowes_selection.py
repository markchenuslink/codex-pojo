"""Read-only GIGA supply and Lowe's-only peer comparisons."""
from collections import defaultdict
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import unquote, urlsplit

from functools import lru_cache
from backend import market_scope as scope, matching, profit, stock_trend, agent_store
from backend import hot as leaders

GIGA = Path(__file__).resolve().parent.parent / 'data.db'


def title_spec(text):
    words=set(re.findall(r'[a-z0-9]+',text))-set('and with the for set pack inch inches from this that into'.split())
    words={w.rstrip('s') for w in words if len(w)>2 and not w.isdigit()}
    sizes=set(re.findall(r'(?<![\d.])(\d+(?:\.\d+)?)\s*[- ]?(?:in(?:ch(?:es)?)?\b|")',text))
    colors=words & set('black white gray grey green blue gold chrome walnut brown ivory beige silver red bronze'.split())
    attrs={'word:'+v:v for v in words-colors}
    attrs.update({'color:'+v:v for v in colors})
    attrs.update({'size:'+str(float(v)):v for v in sizes})
    light=matching.light_of(text) if re.search(r'\bfans?\b',text) else None
    if light: attrs['light:'+light]=light
    mirror='含镜' if matching.mirror_of(text)=='含' else '不含镜'
    if not re.search(r'mirror',scope.category(),re.I): attrs['mirror:'+mirror]=mirror
    return dict(width=None,source='商品标题',attrs=attrs,generic=True)


def spec(row):
    return parse(row.get('title') or row.get('name') or '',row.get('url') or '',scope.category() if scope.current.get() else None)


@lru_cache(maxsize=40000)
def parse(title,url,category):
    title = matching.clean(title)
    if category: return title_spec(title)
    slug = unquote(urlsplit(url).path).split('/')
    alt = slug[-2].replace('-',' ').lower() if len(slug)>2 else ''
    width = None
    source = ''
    for text, origin in ((title,'标题'),(alt,'商品链接')):
        m = re.search(r'(?<![\d.])(\d{2,3}(?:\.\d+)?)\s*(?:-?in(?:ch(?:es)?)?\b|["″]|[x×]\s*\d)',text,re.I)
        if m and 12<=float(m[1])<=120:
            width,source = float(m[1]),origin
            break
    attrs = matching.attributes(title)
    extra = matching.attributes(alt) if alt else {}
    mirror = '含' if '含' in (attrs.get('mirror'),extra.get('mirror')) else '不含'
    attrs = {**extra,**attrs,'mirror':mirror}
    if re.search(r'single (?:and|or|/) double',title): attrs.pop('sink',None)
    elif 'sink' not in attrs and width and width<=42 and attrs.get('top')=='yes': attrs['sink']='single'  # 42 寸以内放不下双盆
    return dict(width=width,source=source,attrs=attrs)


def known(detail):
    return sum(1 for k in detail['attrs'] if k!='mirror')


def is_vanity(name):
    """Loose basins and tops also mention vanities in their titles."""
    if not re.search(r'\bvanit(?:y|ies)\b',name,re.I): return False
    if re.search(r'\b(?:vanity tops?|side cabinet|sink only|mirror only)\b',name,re.I): return False
    part=re.search(r'vessel sink|sink bowl|sink top\b|bathroom sink\b|wash basin|compatible with',name,re.I)
    return not part or bool(re.search(r'cabinet|vanity (?:with|set|combo|cabinet)|drawer|doors?\b',name,re.I))


def supply():
    with closing(sqlite3.connect(GIGA.as_uri()+'?mode=ro',uri=True,timeout=3)) as con:
        con.row_factory=sqlite3.Row
        rows=con.execute("""SELECT sku,name,seller,image_url,updated, seller_available AS stock,
          CASE WHEN discounted_price>0 THEN discounted_price ELSE price END AS cost
          FROM products WHERE category=? AND seller_available>0""",(scope.category(),))
        if scope.current.get(): return {r["sku"]:dict(r) for r in rows}
        return {r['sku']:dict(r) for r in rows if is_vanity(r['name'])}


def compare(a,b,hard=matching.HARD):
    if not a.get('generic'): return matching.compare(a,b,hard)
    x,y=a['attrs'],b['attrs']
    # Colour separates sources but not competitors.
    for prefix in ('size:','light:','mirror:')+(('color:',) if hard is matching.HARD else ()):
        left={k for k in x if k.startswith(prefix)}
        right={k for k in y if k.startswith(prefix)}
        if left and right and left.isdisjoint(right): return None
    common={k for k in x.keys() & y.keys() if not k.startswith('mirror:')}
    total=sum(not k.startswith('mirror:') for k in (*x,*y))
    unknown=[name for prefix,name in (('size:','尺寸'),('color:','颜色'),('light:','灯具'))
             if any(k.startswith(prefix) for k in x)!=any(k.startswith(prefix) for k in y)]
    return dict(score=round(200*len(common)/max(1,total)),matches=sorted({x[k] for k in common}),differences=[],unknown=unknown)


def catalog(db):
    return [json.loads(r[0]) for r in db.execute("""SELECT o.body FROM observations o JOIN
        (SELECT pid,max(job) AS job FROM observations GROUP BY pid) USING(pid,job)""")]


def rated(p):
    return 0 < (p.get('rating') or 0) <= 5 and p.get('reviews') is not None and p['reviews'] > 0


def model_key(text): return re.sub(r'[^a-z0-9]','',(text or '').lower())


class Market:
    """Peers and GIGA offers for one platform and category, with profit, stock movement and image verdicts."""
    def __init__(self, listings, stock, platform=''):
        self.peers=[(p,spec(p)) for p in listings]
        self.stock=[(p,spec(p)) for p in stock.values()]
        self.platform=platform
        self.costs=profit.costs(scope.category())
        self.verdicts=agent_store.verdicts(platform) if platform else {}
        self._trends=None
        self.models={}
        for p,_ in self.peers:
            for text in (p.get('model'),(p.get('url') or '').rstrip('/').split('/')[-2:-1]):
                key=model_key(text if isinstance(text,str) else text[0] if text else '')
                if len(key)>=6: self.models.setdefault(key,p)

    @property
    def trends(self):
        if self._trends is None:
            try: self._trends=stock_trend.trends(GIGA,scope.category())
            except sqlite3.Error: self._trends={}
        return self._trends

    def on_sale(self,sku,detail,item):
        """Same GIGA source already listed: its SKU inside a model number is proof, a near-identical spec is a hint."""
        key=model_key(sku)
        exact=[p for m,p in self.models.items() if len(key)>=8 and key in m]
        likely=[]
        for p,d in self.peers:
            if p in exact or p['id']==item['id']: continue
            m=compare(detail,d)
            if m and m['score']>=90 and not m['differences'] and not m['unknown']: likely.append(p)
        def brief(p): return dict(id=p['id'],title=p['title'],url=p.get('url'),price=p.get('price'),reviews=p.get('reviews'))
        return dict(exact=len(exact),likely=len(likely),examples=[brief(p) for p in (exact+likely)[:3]])

    def offers(self,item,base,price,rules):
        found,low=[],0
        for p,detail in self.stock:
            verdict=self.verdicts.get((item['id'],p['sku']))
            if verdict and verdict['verdict']=='不同款': continue
            match=compare(base,detail)
            accepted=bool(verdict and verdict['verdict'] in ('同款','相似款'))
            if not accepted and not (match and match['score']>=65 and len(match['matches'])>=2): continue
            match=match or dict(score=0,matches=[],differences=['标题规格不符，按图片认定'],unknown=[])
            if p['stock']<rules.min_stock:
                low+=1
                continue
            money=profit.margin(price,p,self.costs,detail['width'] or base['width'])
            check=not accepted and any(k in match['unknown'] for k in ('柜色','台面材质','安装','颜色','灯具','尺寸'))
            found.append(dict(**p,**match,width=detail['width'],profit=money,viable=bool(money and money['viable']),needs_check=check,
                              verdict=verdict and {k:verdict[k] for k in ('verdict','reason','source')}))
        rank={'同款':0,'相似款':1}
        found.sort(key=lambda p:(not p['viable'],rank.get((p['verdict'] or {}).get('verdict'),2),p['needs_check'],-p['score'],
                                 -(p['profit'] or {}).get('profit',-1e9),p['sku']))
        return found,low

    def evaluate(self,item,rules,reference):
        price=reference.get('price')
        base=spec(item)
        peers,hits,variants=[],[],0
        for p,detail in self.peers:
            if p['id']==item['id'] or not p.get('price') or not price: continue
            if p['price']>price*1.25 or (p.get('high') or p['price'])<price*.75: continue
            match=compare(base,detail,matching.PEER_HARD)
            if not rated(p) or not match or known(detail)<2: continue
            if leaders.same_family(item,p):
                variants+=1
                continue
            peers.append(p)
            # 只看规格、款式和价格。评论多少不影响是否为竞品
            if match['score']>=65 and abs(p['price']-price)<=price*.15+1e-9:
                if any(leaders.same_family(p,h) for h in hits): continue
                hits.append(dict(id=p['id'],title=p['title'],url=p.get('url'),score=match['score'],brand=p.get('brand'),
                                 image=p.get('image'),price=p['price'],rating=p['rating'],reviews=p['reviews']))
        hits.sort(key=lambda p:-p['score'])
        found,low=self.offers(item,base,price,rules)
        offers=found[:3]
        for p in offers:
            p['trend']=self.trends.get(p['sku'])
            p['on_sale']=self.on_sale(p['sku'],spec(p),item)
        enough=known(base)>=2 and (base.get('generic') or base['width'])
        if not enough: pressure='规格不足'
        elif len(hits)>rules.max_similar: pressure='竞争偏高'
        elif len(peers)<rules.min_peers: pressure='样本不足'
        elif len(hits)>rules.max_similar/2: pressure='竞争适中'
        else: pressure='竞争较低'
        best=offers[0] if offers else None
        if best and best['viable']: state='待核图' if best['needs_check'] else '可做'
        elif best: state='无利润'
        elif low: state='库存不足'
        else: state='无货源' if enough else '规格不足'
        return dict(spec=base,pressure=pressure,peers=len(peers),similar=len(hits),variants=variants,low_stock=low,state=state,
                    matched=len(found),examples=hits[:3],offers=offers)


BLOCKED = ('竞争偏高','规格不足')


def admissible(result):
    """Offers that may enter the library for human confirmation."""
    if result['pressure'] in BLOCKED or result['state']!='可做': return []
    return [p for p in result['offers'] if p['viable'] and not p['needs_check']]


def admit(db,pid,day,samples,metrics,rules):
    item=json.loads(db.execute('SELECT body FROM observations WHERE pid=? ORDER BY job DESC LIMIT 1',(pid,)).fetchone()[0])
    market=Market(catalog(db),supply(),platform_key())
    result=market.evaluate(item,rules,samples[max(samples)])
    offers=admissible(result)
    if not offers: return
    result['offers']=offers
    reference=dict(item=item,day=str(day),samples=samples,metrics=metrics,
                   rules=rules.model_dump(),market=result)
    for offer in offers:
        db.execute('INSERT OR IGNORE INTO giga_picks VALUES(?,?,?,?)',
                   (offer['sku'],pid,str(day),json.dumps(reference,ensure_ascii=False)))
    db.execute('UPDATE watchlist SET approved=? WHERE pid=?',(str(day),pid))


def platform_key(): return 'hd' if scope.hd() else 'lowes'


def library(db,stock):
    groups=defaultdict(list)
    for sku,pid,day,body in db.execute('SELECT * FROM giga_picks ORDER BY day DESC'):
        ref=json.loads(body)
        ref['match']=next(x for x in ref['market'].pop('offers') if x['sku']==sku)
        groups[sku].append(ref)
    return [dict(sku=sku,product=stock.get(sku),references=refs) for sku,refs in groups.items()]
