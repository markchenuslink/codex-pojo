"""Independent daily detail observations for Lowe's. No listing quota writes."""
import base64
import json
import math
import sqlite3
from backend import market_scope as scope
from backend.chrome_reader import AccessBlocked, ChromeReader, cooling
from backend import hot as leaders
from backend.collection_limits import reviewed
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
    detail_limit: int = Field(leaders.DETAIL_LIMIT,ge=0,le=200)


def init(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS watchlist(pid TEXT PRIMARY KEY, joined TEXT, approved TEXT);
        CREATE TABLE IF NOT EXISTS dismissed(pid TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS hot_reads(day TEXT, url TEXT, count INTEGER, PRIMARY KEY(day,url));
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
    delta=gain=swing=growth_pct=daily_max=weekly=None
    if samples:
        last=samples[-1]
        if last['rating']<rules.rating: reasons.append('评分不足')
        if last['reviews']<rules.reviews: reasons.append('评论总数不足')
        if len(samples)>1:
            delta=last['reviews']-samples[0]['reviews']
            weekly=round(delta*7/(len(samples)-1),1)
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
    return dict(days=len(samples),delta=delta,weekly=weekly,gain=gain,swing=round(swing,2) if swing is not None else None,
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
        if cooling('hd' if scope.hd() else 'lowes'): return False
        if not guard.acquire(False): return False
    try:
        with database() as db:
            db.execute("UPDATE watch_config SET running=1,queued=0,last=?,message='开始检查'",(str(date.today()),))
        threading.Thread(target=scope.worker(run),args=(database,guard),daemon=True).start()
        return True
    except Exception:
        guard.release()
        raise


def hot_pages():
    """第三方卖家（筛选码 56）+ Most Popular，再按 GIGA 货源最多的宽度切分。"""
    from backend.lowes import CATEGORY,WIDTHS
    order='?sortMethod=sortBy_bestSellers'
    return [f'{CATEGORY}-56{order}']+[f'{CATEGORY}-56-{WIDTHS[w]}{order}' for w in (24,30,36)]


def filters(url):
    """Category and filter codes. The site rewrites the path and reorders these codes."""
    return set((url or '').split('?')[0].rstrip('/').rsplit('/',1)[-1].split('-'))


def read_hot(database,reader,day):
    """Read today's remaining leader pages, sample members on them and admit new leaders."""
    pages=hot_pages()
    found,failed={},[]
    with database() as db:
        done={r[0] for r in db.execute('SELECT url FROM hot_reads WHERE day=?',(str(day),))}
    try:
        for i,url in enumerate(pages):
            if url in done: continue
            with database() as db:
                if db.execute('SELECT running FROM watch_config').fetchone()[0]!=1: break
                db.execute('UPDATE watch_config SET message=?',(f'热款榜单 {i+1}/{len(pages)}',))
            try:
                result=reader.lowes(url,'',lambda:False)
                if filters(result.get('root'))!=filters(url) or result.get('offset')!=0: raise ValueError('热款榜单页面不符')
            except AccessBlocked: raise
            except ValueError as exc:
                failed.append(f'第 {i+1} 页 {str(exc)[:70]}')
                continue
            for row in result['rows']:
                if reviewed(row): found[row['id']]=dict(row,pace=leaders.monthly_reviews(row,datetime.now().timestamp()))
            with database() as db:
                db.execute('INSERT OR REPLACE INTO hot_reads VALUES(?,?,?)',(str(day),url,len(result['rows'])))
    finally:
        # Pages already read stay useful even when a later page is denied.
        added=store_hot(database,found,day) if found else 0
    return added,failed


def store_hot(database,found,day):
    with database() as db:
        job=db.execute("INSERT INTO jobs(started,done,state,message) VALUES(?,?,'完成','热款榜单')",
                       (datetime.now().isoformat(timespec='seconds'),0)).lastrowid
        db.executemany('INSERT OR REPLACE INTO observations VALUES(?,?,?)',
                       [(job,k,json.dumps(v,ensure_ascii=False)) for k,v in found.items()])
        rules=Rules.model_validate_json(db.execute('SELECT rules FROM watch_config').fetchone()[0])
        known={r['pid']:json.loads(r['body']) for r in members(db) if r['body']}
        skip=set(known)|{r[0] for r in db.execute('SELECT pid FROM dismissed')}
        gone=[json.loads(r[0]) for r in db.execute("""SELECT body FROM observations JOIN dismissed USING(pid)
            GROUP BY pid HAVING job=max(job)""")]
        new=leaders.candidates([v for k,v in found.items() if k not in skip],list(known.values())+gone,
                               rules.rating,rules.reviews,valid)
        for item in new: add(db,item['id'])
    for pid,row in found.items():
        with database() as db:
            record(db,pid,{k:row[k] for k in ('id','price','rating','reviews')},day)
    return len(new)


def run(database,guard):
    reader=ChromeReader()
    day=date.today()
    done=miss=0
    message='监测结束'
    try:
        hot=not scope.current.get()
        if hot:
            added,failed=read_hot(database,reader,day)
            message=f'热款新入围 {added} 款'+(f' · 榜单读取失败 {len(failed)} 页（{failed[0]}）' if failed else '')
        with database() as db:
            rows=[r for r in members(db) if not r['approved']]
            todo=[json.loads(r['body']) for r in rows if str(day) not in history(db,r['pid'],r['joined'])]
            limit=Rules.model_validate_json(db.execute('SELECT rules FROM watch_config').fetchone()[0]).detail_limit
            done=len(rows)-len(todo) if hot else 0
            if hot:
                # 榜单已覆盖大部分商品，只补查最久没有数据的几件
                last={r[0]:r[1] for r in db.execute('SELECT pid,max(day) FROM samples GROUP BY pid')}
                todo.sort(key=lambda p:last.get(p['id'],''))
                miss=max(0,len(todo)-limit)
                todo=todo[:limit]
        if not todo:
            if not hot: message='今日无待测商品'
            return
        for n,item in enumerate(todo,1):
            with database() as db:
                if day!=date.today() or db.execute('SELECT running FROM watch_config').fetchone()[0]!=1:
                    message='已停止'
                    break
                db.execute('UPDATE watch_config SET message=?',(f'详情 {n}/{len(todo)} · {item["id"]}',))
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
