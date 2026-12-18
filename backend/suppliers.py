"""Supplier reporting for GIGA favorites. Monetary amounts are integer USD cents."""
from datetime import datetime, date, timedelta
from bisect import bisect_right
from decimal import Decimal
from collections import defaultdict
from sqlalchemy import text
from fastapi import HTTPException


def setup(conn):
    conn.execute(text("""CREATE TABLE IF NOT EXISTS giga_ratings(
        name TEXT PRIMARY KEY, code TEXT, score REAL, checked TEXT)"""))
    conn.execute(text("""CREATE TABLE IF NOT EXISTS giga_snapshot_info(
        captured_at TEXT, product_id INTEGER, name TEXT, currency TEXT,
        PRIMARY KEY(captured_at,product_id))"""))


def save_rating(session, info, checked):
    name = info.get('sellerStore')
    if not name or not info.get('sellerCode'):
        return
    try:
        score = float(info.get('gigaIndex'))
        if not 0 <= score <= 100:
            return
    except (ValueError, TypeError):
        score = info.get('gigaIndex')
        if score not in ('<60','N/A'):
            return
    session.execute(text("INSERT OR REPLACE INTO giga_ratings VALUES (:name,:code,:score,:checked)"),
                    dict(name=name, code=info['sellerCode'], score=score, checked=checked))


def refresh(session, post):
    rows = session.execute(text("""SELECT seller,sku FROM products
        WHERE seller<>'' AND id IN (SELECT product_id FROM inventory_snapshots
        WHERE captured_at=(SELECT max(captured_at) FROM inventory_snapshots))
        ORDER BY seller,seller_available DESC"""))
    samples = defaultdict(list)
    for name, sku in rows:
        samples[name].append(sku)
    checked = datetime.now().isoformat(timespec='seconds')
    found = {}
    for attempt in range(2):
        batch = [v[attempt] for k,v in samples.items() if k not in found and len(v)>attempt]
        for start in range(0,len(batch),50):
            try:
                data = post('/buyer/product/price/v1',dict(skus=batch[start:start+50]))
            except HTTPException:
                continue
            for item in data if isinstance(data,list) else data.get('records',[]):
                info = item.get('sellerInfo') or {}
                if info.get('gigaIndex') is not None:
                    found[info.get('sellerStore')] = info
    for info in found.values():
        save_rating(session,info,checked)
    if not found and samples:
        raise HTTPException(502,'未取得供应商评分，已保留原记录')
    session.commit()
    return dict(checked=checked, updated=session.scalar(text(
        'SELECT count(*) FROM giga_ratings WHERE checked=:t'),dict(t=checked)))


def compare(before, after):
    old, new = ({k:v for k,v in items.items() if v is not None} for items in (before,after))
    same = old.keys() & new.keys()
    def total(items):
        return sum(q*p for q,p in items.values())
    stock = sum((new[k][0]-old[k][0])*old[k][1] for k in same)
    incoming = sum(max(0,new[k][0]-old[k][0])*old[k][1] for k in same)
    base = sum(max(new[k][0],old[k][0])*old[k][1] for k in same)
    price = sum((new[k][1]-old[k][1])*new[k][0] for k in same)
    added = new.keys()-old.keys()
    lost = old.keys()-new.keys()
    return dict(incoming=incoming,outgoing=incoming-stock,base=base,count=len(after), missing=len(after)-len(new), previousMissing=len(before)-len(old),
                value=total(new) if new else None, previous=total(old) if old else None,
                common=len(same), delta=stock+price if same else None, stock=stock, price=price,
                added=len(added), lost=len(lost), coverage=total(new)-total(old)-stock-price)


def score_suppliers(items):
    """Use daily gross movement and its share of comparable inventory, in equal parts."""
    eligible = [r for r in items if r['days'] and r['count']]
    amounts = sorted(r['daily'] for r in eligible)
    ratios = sorted(r['ratio'] for r in eligible)

    def percentile(series,value):
        return 100 * bisect_right(series,value)/len(series) if value else 0

    for r in items:
        r.update(activity=None, composite=None, upper=False)
        if not r['days'] or not r['count']:
            continue
        activity = (percentile(amounts,r['daily'])+percentile(ratios,r['ratio']))/2
        r['activity'] = round(activity,1)
        if r['score'] is not None:
            r['composite'] = round(0.6*r['score']+0.4*activity,1)
        elif r['label']=='<60':
            from math import ceil
            r.update(upper=True,composite=ceil((36+0.4*activity)*10)/10)


def report(session):
    times = session.scalars(text("""SELECT max(captured_at) AS t FROM inventory_snapshots
        GROUP BY substr(captured_at,1,10) ORDER BY t DESC LIMIT 8""")).all()
    dates = [date.fromisoformat(t[:10]) for t in times]
    times = [t for i,t in enumerate(times) if i<2 or dates[0]-dates[i]<=timedelta(days=7)]
    ratings = {r.name:r for r in session.execute(text('SELECT * FROM giga_ratings'))}
    groups = defaultdict(lambda:[{} for _ in range(max(2,len(times)))])
    unknown = 0
    for i,t in enumerate(times):
        rows = session.execute(text("""SELECT s.product_id,coalesce(m.name,p.seller) AS name,
            s.seller_available AS qty,s.price,coalesce(m.currency,'USD') AS currency
            FROM inventory_snapshots s JOIN products p ON p.id=s.product_id
            LEFT JOIN giga_snapshot_info m ON m.product_id=s.product_id AND m.captured_at=s.captured_at
            WHERE s.captured_at=:t"""),dict(t=t))
        for r in rows:
            if not r.name:
                unknown += int(i==0)
                continue
            valid = r.qty is not None and r.qty >= 0 and r.price and r.price>0 and r.currency=='USD'
            groups[r.name][i][r.product_id] = (r.qty,round(Decimal(str(r.price))*100)) if valid else None
    items = []
    for name,series in groups.items():
        after,before = series[:2]
        if not after and not before:
            continue
        history = []
        for i in range(1,len(times)):
            change = compare(series[i],series[i-1])
            if dates[i-1]-dates[i]==timedelta(days=1) and change['common']:
                history.append(dict(day=times[i-1][:10],**change))
        gross = sum(h['incoming']+h['outgoing'] for h in history)
        base = sum(h['base'] for h in history)
        rating = ratings.get(name)
        items.append(dict(history=history,days=len(history),daily=gross/max(1,len(history)),
                          ratio=gross/max(1,base),name=name, code=rating.code if rating else '',score=rating.score if rating and isinstance(rating.score,(float,int)) else None,
                          label=rating.score if rating and isinstance(rating.score,str) else '',
                          checked=rating.checked if rating else None,**compare(before,after)))
    score_suppliers(items)
    return dict(times=times[:2], unknown=unknown, items=sorted(items,key=lambda x:x['value'] if x['value'] is not None else -1,reverse=True))


def fetch_batches(post, skus, known):
    """Finish network work before taking a write lock on the product database."""
    from concurrent.futures import ThreadPoolExecutor
    from time import sleep

    def read(path, batch):
        if not batch:
            return []
        for attempt in range(3):
            try:
                data = post('/buyer/'+path, {'skus':batch})
                return data if isinstance(data,list) else data['records']
            except HTTPException:
                if attempt == 2:
                    raise HTTPException(502,'GIGA 批次读取失败，保留上次快照')
                sleep(2**attempt)

    def fetch(batch):
        details = read('product/detailInfo/v1',[sku for sku in batch if sku not in known])
        inventories = read('inventory/quantity/v2',batch)
        prices = read('product/price/v1',batch)
        valid_qty = {r['sku'] for r in inventories if (r.get('sellerInventoryInfo') or {}).get('sellerAvailableInventory') is not None}
        valid_price = {r['sku'] for r in prices if r.get('currency')=='USD' and any(r.get(k) for k in ('exclusivePrice','price','promotionPrice','discountedPrice'))}
        if len(valid_qty & valid_price & set(batch)) < len(batch)*0.90:
            raise HTTPException(502,'GIGA 批次可估值率不足 90%，保留上次快照')
        return batch,details,inventories,prices

    with ThreadPoolExecutor(max_workers=3) as pool:
        return list(pool.map(fetch,[skus[i:i+200] for i in range(0,len(skus),200)]))
