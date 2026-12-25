"""GIGA inventory movement from daily snapshots. Falling stock hints at sales; it is not a sales figure."""
from collections import defaultdict
from contextlib import closing
from datetime import date, timedelta
import sqlite3


def trends(path,category,days=30):
    since = str(date.today()-timedelta(days=days))
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=3)) as db:
        try:
            rows = db.execute("""SELECT p.sku,substr(s.captured_at,1,10),s.seller_available FROM inventory_snapshots s
                JOIN products p ON p.id=s.product_id WHERE p.category=? AND s.captured_at>=? AND s.seller_available IS NOT NULL
                ORDER BY s.captured_at,s.id""",(category,since)).fetchall()
        except sqlite3.OperationalError:
            return {}
    history = defaultdict(dict)
    for sku,day,count in rows: history[sku][day] = count
    return {sku:measure(points) for sku,points in history.items()}


def measure(points):
    """Sum small daily drops. A rise is a restock; one huge drop looks like a transfer or withdrawal."""
    series = sorted(points.items())
    if len(series)<2: return dict(days=len(series),sold=0,daily=None,restocks=0,transfers=0,steady=False,label='快照不足')
    sold = restocks = transfers = falling = 0
    for (_,a),(_,b) in zip(series,series[1:]):
        drop = a-b
        if drop<0: restocks += 1
        elif drop>max(20,a*.4): transfers += 1
        elif drop>0:
            sold += drop
            falling += 1
    span = (date.fromisoformat(series[-1][0])-date.fromisoformat(series[0][0])).days
    daily = round(sold/max(1,span),2)
    steady = falling>=3 and falling>=(len(series)-1)*.4
    label = '库存持续下降' if steady else '有零星消耗' if sold else '库存未动'
    if transfers: label += '，含疑似调仓'
    if restocks: label += f'，补货 {restocks} 次'
    return dict(days=len(series),sold=sold,daily=daily,restocks=restocks,transfers=transfers,steady=steady,label=label)
