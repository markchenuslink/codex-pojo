"""Match and profit first, monitoring second. Products without a workable source never use page quota."""
from datetime import date, timedelta
import json
import sqlite3
from backend import agent_store as store

READY = ('可做','待核图')


def gate(items,market,rules,platform,category):
    """Split items into those worth monitoring and those needing another source. No stock data = no gate."""
    if not market.stock: return list(items),[]
    keep,rest = [],[]
    for item in items:
        result = market.evaluate(item,rules,item)
        (keep if result['state'] in READY else rest).append(item)
        remember(platform,category,item,result)
    return keep,rest


OFFER = ('sku','name','image_url','cost','stock','seller','score','profit','viable','needs_check','unknown','matches','differences','verdict')


def slim(result):
    best = result['offers'][0] if result['offers'] else None
    return best and {k:best.get(k) for k in OFFER}


def remember(platform,category,item,result):
    with store.connect() as db:
        db.execute("""INSERT INTO leads(platform,category,pid,state,body,day) VALUES(?,?,?,?,?,?)
            ON CONFLICT(platform,category,pid) DO UPDATE SET state=excluded.state,body=excluded.body,day=excluded.day,
            note=CASE WHEN leads.state=excluded.state THEN leads.note ELSE '' END""",
            (platform,category,item['id'],result['state'],
             json.dumps(dict({k:item.get(k) for k in ('id','title','url','image','price','rating','reviews','brand')},
                             label=result.get('label'),why=result.get('why'),pressure=result['pressure'],offer=slim(result)),ensure_ascii=False),
             str(date.today())))


def leads(platform,category,states):
    if not store.DB.exists(): return []
    with store.connect() as db:
        marks = ','.join('?'*len(states))
        return [dict(json.loads(r['body']),state=r['state'],day=r['day'],note=r['note']) for r in db.execute(
            f'SELECT * FROM leads WHERE platform=? AND category=? AND state IN ({marks}) ORDER BY day DESC',(platform,category,*states))]


def note(platform,category,pid,text):
    with store.connect() as db:
        db.execute('UPDATE leads SET note=? WHERE platform=? AND category=? AND pid=?',(text[:300],platform,category,pid))


def schedule(rows,today,limit=None):
    """Pick today's detail pages. rows: id, manual, state, days (set of dates).

    A verdict needs 5 valid days in 7, so products already on track come first and products
    that can afford to skip today come last. Uncapped monitoring also covers lower-priority members.
    """
    active = [r for r in rows if r['manual'] or r['state'] is None or r['state'] in READY]
    recent = {today-timedelta(days=i) for i in range(1,7)}
    def key(r):
        seen = len(r['days']&recent)
        return (seen>=5,not r['manual'],r['state']=='待核图',-seen,min((today-d).days for d in r['days']) if r['days'] else 0,r['id'])
    if limit is None:
        return [r['id'] for r in sorted(rows,key=lambda r:(not r['manual'] and r['state'] not in (*READY,None),*key(r)))],0,0
    ranked = sorted(active,key=key)
    return [r['id'] for r in ranked[:limit]],max(0,len(ranked)-limit),len(rows)-len(active)


def market_for(listings,platform):
    """Market with stock when the GIGA database is readable, else an empty one."""
    from backend import lowes_selection as selection
    try: stock = selection.supply()
    except sqlite3.Error: stock = {}
    return selection.Market(listings,stock,platform)


def first_ready(ranked,market,rules,platform,category,limit,most=400):
    """Walk a ranked list until enough workable products are found."""
    if not market.stock: return ranked[:limit]
    chosen = []
    for start in range(0,min(len(ranked),most),25):
        keep,_ = gate(ranked[start:min(start+25,most)],market,rules,platform,category)
        chosen += keep
        if len(chosen)>=limit: break
    return chosen[:limit]
