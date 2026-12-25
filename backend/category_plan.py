"""Which GIGA categories are worth collecting, and the platform searches that match what GIGA really stocks."""
from contextlib import closing
import sqlite3
from statistics import median
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend import lowes, lowes_selection as selection, market_scope as scope, matching, profit, stock_trend, traits

router = APIRouter(prefix='/api/agent')
MIN_STOCK, MIN_SKUS = 20, 15
MIXED = {'Other','Accessories'}      # 杂项类目，按类目搜没有意义
_cache = {}


def search_url(platform,term):
    term = ' '.join(term.split())
    return 'https://www.homedepot.com/s/'+quote(term,safe='') if platform=='hd' else 'https://www.lowes.com/search?searchTerm='+quote(term,safe='')


def stock_rows(category):
    """GIGA products with enough units, each with its parsed title."""
    token = scope.current.set(scope.Scope('hd',category) if category!=scope.DEFAULT else None)
    try: return [(p,selection.spec(p)) for p in selection.supply().values() if p['stock']>=MIN_STOCK]
    finally: scope.current.reset(token)


def terms(category,rows=None):
    rows = stock_rows(category) if rows is None else rows
    return traits.demand(rows,category)


def supply_summary():
    """One row per category. Falling stock is a hint of demand, not a sales figure."""
    try:
        with closing(sqlite3.connect(selection.GIGA.as_uri()+'?mode=ro',uri=True)) as db:
            stamp = db.execute('SELECT max(updated),count(*) FROM products').fetchone()
            names = [r[0] for r in db.execute('SELECT category FROM products WHERE seller_available>=? GROUP BY 1 HAVING count(*)>=?',(MIN_STOCK,MIN_SKUS))]
    except sqlite3.Error: raise HTTPException(503,'无法读取 GIGA 云仓库存，请先同步')
    if _cache.get('stamp')==tuple(stamp): return _cache['rows']
    out = []
    for name in names:
        rows = stock_rows(name)
        if not rows: continue
        skus = {p['sku'] for p,_ in rows}
        moved = [t for sku,t in stock_trend.trends(selection.GIGA,name).items() if t['sold'] and sku in skus]
        cost,fee = median(p['cost'] or 0 for p,_ in rows),profit.costs(name).freight
        known = sum('kind' in d['attrs'] for _,d in rows)/len(rows) if name!=scope.DEFAULT else 1
        out.append(dict(category=name,skus=len(rows),sellers=len({p['seller'] for p,_ in rows}),cost=round(cost,2),freight=fee,
                        moving=len(moved),sold=sum(t['sold'] for t in moved),mixed=name in MIXED,readable=round(known*100),
                        terms=[] if name==scope.DEFAULT or name in MIXED else terms(name,rows)))
    # 有货、款多、库存在动的排前面；杂项放最后
    out.sort(key=lambda r:(r['mixed'],-(r['moving']*2+r['skus']),r['category']))
    _cache.update(stamp=tuple(stamp),rows=out)
    return out


def active(platform,category):
    """Search entries already switched on for this category."""
    target = scope.Scope(platform,category)
    if not target.path.exists(): return []
    token = scope.current.set(target)
    try:
        scope.prepare(target)
        with lowes.database() as db: return lowes.splits(db)
    finally: scope.current.reset(token)


@router.get('/categories')
def read_categories():
    return [dict(r,terms=[dict(t,urls={p:search_url(p,t['term']) for p in ('hd','lowes')}) for t in r['terms']],
                 active={p:[lowes.split_label(u) for u in active(p,r['category'])] if r['category']!=scope.DEFAULT else [scope.DEFAULT] for p in ('hd','lowes')}) for r in supply_summary()]


class Switch(BaseModel):
    category: str = Field(min_length=1,max_length=250)
    platforms: list[Literal['hd','lowes']] = Field(min_length=1)
    enabled: bool = True
    terms: list[str] = Field(default=[],max_length=12)


@router.put('/categories')
def switch(req:Switch):
    """Turn daily collection of a category on or off. Entries added by hand are kept."""
    if req.category==scope.DEFAULT: raise HTTPException(400,'浴室柜已默认采集')
    known = next((r for r in supply_summary() if r['category']==req.category),None)
    if not known: raise HTTPException(404,'这个类目没有足够的云仓现货')
    chosen = [t.strip() for t in req.terms if t.strip()] or [t['term'] for t in known['terms']]
    if req.enabled and not chosen: raise HTTPException(400,'这个类目太杂，请填写要搜的商品词')
    if any(len(t)>80 for t in chosen): raise HTTPException(400,'搜索词太长')
    for platform in dict.fromkeys(req.platforms):
        target = scope.Scope(platform,req.category)
        token = scope.current.set(target)
        try:
            scope.prepare(target)
            with lowes.database() as db: current = lowes.splits(db)
            urls = [search_url(platform,t) for t in chosen]
            wanted = [*urls,*(u for u in current if u not in urls and not search_entry(u))] if req.enabled else []
            with lowes.database() as db: entry = lowes.source(db)
            lowes.save_entry(lowes.Entry(url=entry,splits=wanted))
        finally: scope.current.reset(token)
    return dict(terms=chosen if req.enabled else [])


def search_entry(url): return '/search?searchTerm=' in url or '.com/s/' in url
