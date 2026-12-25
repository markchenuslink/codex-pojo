"""Independent daily detail observations for Lowe's. No listing quota writes."""
import base64
import json
import math
import sqlite3
from backend import market_scope as scope
from backend.chrome_reader import ChromeReader
from backend import lowes_selection as selection
import threading
from datetime import date, datetime, timedelta

from fastapi import HTTPException
from pydantic import BaseModel, Field


DETAIL = base64.b64encode(b"""(() => {
  if(location.origin!=='https://www.lowes.com'||!location.pathname.startsWith('/pd/')||
    /access denied|verify you are human|press & hold|captcha/i.test(document.body.innerText.slice(0,700)))
    return {blocked:true};
  const pid=location.pathname.split('/').filter(Boolean).pop();
  for(const node of document.querySelectorAll('script[type="application/ld+json"]')){
    let data;
    try{data=JSON.parse(node.textContent)}catch{continue}
    for(const p of [data].flat()){
      if(p?.['@type']!=='Product'||String(p.sku)!==pid)continue;
      const offer=[p.offers].flat().find(o=>o?.price && (!o.sku||String(o.sku)===pid));
      const a=p.aggregateRating;
      if(offer && a?.reviewCount!=null && a.ratingValue!=null)
        return {id:pid,price:Number(offer.price),reviews:Number(a.reviewCount),rating:Number(a.ratingValue)};
    }
  }
  return {};
})()""").decode()


class Rules(BaseModel):
    enabled: bool = False
    at: str = Field('09:00',pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    rating: float = Field(4.2,ge=0,le=5)
    reviews: int = Field(10,ge=0)
    growth: int = Field(2,ge=0)
    gain: float = Field(0.1,ge=0,le=5)
    swing: float = Field(15,ge=0,le=500)
    daily_limit: float = Field(10,ge=0,le=500)
    growth_pct: float = Field(0,ge=0,le=10000)
    min_peers: int = Field(8,ge=3,le=500)
    max_similar: int = Field(3,ge=0,le=500)


def init(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS watchlist(pid TEXT PRIMARY KEY, joined TEXT, approved TEXT);
        CREATE TABLE IF NOT EXISTS samples(pid TEXT, day TEXT, body TEXT, PRIMARY KEY(pid,day));
        CREATE TABLE IF NOT EXISTS giga_picks(sku TEXT, pid TEXT, day TEXT, evidence TEXT, PRIMARY KEY(sku,pid));
        CREATE TABLE IF NOT EXISTS watch_config(id INTEGER PRIMARY KEY, rules TEXT, last TEXT,
            queued INTEGER DEFAULT 0, running INTEGER DEFAULT 0, message TEXT DEFAULT '');
        UPDATE watch_config SET running=0,queued=1 WHERE running=1;
        UPDATE watch_config SET running=0,queued=0 WHERE running=2;
    """)
    db.execute("INSERT OR IGNORE INTO watch_config(id,rules,last) VALUES(1,?,'')",(Rules().model_dump_json(),))


def valid(p):
    return all(isinstance(p.get(k),(int,float)) and math.isfinite(p[k]) for k in ('price','rating','reviews')) and (
        p['price']>0 and 0<p['rating']<=5 and p['reviews']>=0 and int(p['reviews'])==p['reviews'])


def assess(history,rules,today):
    samples=[]
    cursor = today if str(today) in history else today-timedelta(days=1)
    for i in range(5):
        day=str(cursor-timedelta(days=i))
        if day not in history or not valid(history[day]): break
        samples.insert(0,history[day])
    reasons=[]
    if len(samples)<5: reasons.append(f'还需 {5-len(samples)} 个连续有效日')
    if str(today) not in history: reasons.append('今日待测')
    delta=gain=swing=growth_pct=daily_max=None
    if samples:
        last=samples[-1]
        if last['rating']<rules.rating: reasons.append('评分不足')
        if last['reviews']<rules.reviews: reasons.append('评论总数不足')
        if len(samples)>1:
            delta=last['reviews']-samples[0]['reviews']
            if samples[0]['reviews']>0:
                growth_pct=100*delta/samples[0]['reviews']
            if rules.growth_pct and (growth_pct is None or growth_pct<rules.growth_pct):
                reasons.append('评论增幅不足或基数为零')
            gain=round(last['rating']-samples[0]['rating'],4)
            prices=[s['price'] for s in samples]
            daily_max=max(abs(b-a)*100/a for a,b in zip(prices,prices[1:]))
            if daily_max>rules.daily_limit: reasons.append('单日价格波动过大')
            swing=round(100*(max(prices)-min(prices))/prices[0],6)
            if delta<rules.growth: reasons.append('评论增量不足')
            if gain<rules.gain: reasons.append('评分增幅不足')
            if swing>rules.swing: reasons.append('价格波动过大')
            if any(a['reviews']>b['reviews'] for a,b in zip(samples,samples[1:])):
                reasons.append('评论数回落')
    return dict(days=len(samples),delta=delta,gain=gain,swing=round(swing,2) if swing is not None else None,
                growth_pct=round(growth_pct,2) if growth_pct is not None else None,
                daily_max=round(daily_max,2) if daily_max is not None else None,
                approved=not reasons,reason='、'.join(reasons) or '达标')


def history(db,pid,joined):
    return {r['day']:json.loads(r['body']) for r in db.execute(
        'SELECT * FROM samples WHERE pid=? AND day>=? ORDER BY day DESC LIMIT 5',(pid,joined))}


def record(db,pid,data,today):
    member=db.execute('SELECT * FROM watchlist WHERE pid=? AND approved IS NULL',(pid,)).fetchone()
    if not member or not valid(data) or data.get('id')!=pid: return False
    db.execute('INSERT OR IGNORE INTO samples VALUES(?,?,?)',(pid,str(today),json.dumps(data)))
    rules=Rules.model_validate_json(db.execute('SELECT rules FROM watch_config').fetchone()[0])
    samples=history(db,pid,member['joined'])
    metrics=assess(samples,rules,today)
    if metrics['approved']:
        try:
            selection.admit(db,pid,today,samples,metrics,rules)
        except sqlite3.OperationalError as exc:
            if 'locked' in str(exc) or 'unable to open' in str(exc) or 'no such table: products' in str(exc):
                return True
            raise
    return True


def members(db):
    return db.execute("""SELECT w.*,(SELECT body FROM observations o WHERE o.pid=w.pid
        ORDER BY job DESC LIMIT 1) AS body FROM watchlist w ORDER BY joined DESC""").fetchall()


def report(db):
    config=dict(db.execute('SELECT * FROM watch_config').fetchone())
    rules=Rules.model_validate_json(config['rules'])
    config['rules']=rules.model_dump()
    config['items']=[]
    for row in members(db):
        samples=history(db,row['pid'],row['joined'])
        metrics=assess(samples,rules,date.fromisoformat(row['approved']) if row['approved'] else date.today())
        config['items'].append(dict(**json.loads(row['body']),metrics=metrics,
            admitted=row['approved'],samples=[dict(day=d,**p) for d,p in samples.items()]))
    return config


def add(db,pid):
    if not db.execute('SELECT 1 FROM observations WHERE pid=?',(pid,)).fetchone():
        raise HTTPException(404,'商品不存在')
    db.execute('INSERT OR IGNORE INTO watchlist VALUES(?,?,NULL)',(pid,str(date.today())))


def tick(database,guard):
    with database() as db:
        cfg=db.execute('SELECT * FROM watch_config').fetchone()
        rules=Rules.model_validate_json(cfg['rules'])
        if not cfg['queued'] and not (rules.enabled and cfg['last']!=str(date.today()) and
                                      datetime.now().strftime('%H:%M')>=rules.at): return False
        if not guard.acquire(False): return False
    try:
        with database() as db:
            db.execute("UPDATE watch_config SET running=1,queued=0,last=?,message='开始检查'",(str(date.today()),))
        threading.Thread(target=scope.worker(run),args=(database,guard),daemon=True).start()
        return True
    except Exception:
        guard.release()
        raise


def run(database,guard):
    reader=ChromeReader()
    day=date.today()
    done=miss=0
    message='监测结束'
    try:
        with database() as db:
            todo=[json.loads(r['body']) for r in members(db) if not r['approved'] and
                  str(day) not in history(db,r['pid'],r['joined'])]
        if not todo:
            message='今日无待测商品'
            return
        for item in todo:
            with database() as db:
                if day!=date.today() or db.execute('SELECT running FROM watch_config').fetchone()[0]!=1:
                    message='已停止'
                    break
                db.execute('UPDATE watch_config SET message=?',(f'检查 {done+miss+1}/{len(todo)} · {item["id"]}',))
            pid=item['id']
            result=reader.detail(item,scope.hd())
            if date.today()!=day: raise ValueError('已跨日，停止监测')
            with database() as db:
                if record(db,pid,result,day): done+=1
                else: miss+=1
    except Exception as e:
        message=str(e)[:180] if isinstance(e,ValueError) else '监测中断，可补测'
    finally:
        try:
            with database() as db:
                db.execute('UPDATE watch_config SET running=0,message=?',(f'{message} · 有效 {done} · 缺测 {miss}',))
        finally:
            guard.release()
