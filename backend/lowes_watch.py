"""Independent daily detail observations for Lowe's. No listing quota writes."""
import base64
import json
from urllib.parse import parse_qs, urlsplit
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
from pydantic import BaseModel, Field, model_validator
from backend import funnel, monitor_coverage as coverage


PAGES_A_DAY = 3      # 每个自选类目每天读几个搜索入口，轮流进行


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
    growth: int = Field(2,ge=0)                       # 初筛：近 7 天评论净增
    pace: float = Field(0.4,ge=0,le=1000)             # 定品：日均新增评论
    decide_days: int = Field(14,ge=7,le=30)           # 定品至少观察的天数
    swing: float = Field(15,ge=0,le=500)
    daily_limit: float = Field(10,ge=0,le=500)
    growth_pct: float = Field(0,ge=0,le=10000)
    min_peers: int = Field(8,ge=3,le=500)
    max_similar: int = Field(10,ge=0,le=500)
    min_stock: int = Field(20,ge=0,le=100000)
    new_reviews: int = Field(3,ge=1,le=1000)          # 新品通道的最少评论
    new_slots: int = Field(10,ge=0,le=200)            # 新品通道每次最多入围
    v: int = 2

    @model_validator(mode='before')
    @classmethod
    def upgrade(cls,raw):
        """v1 used a 4.0 rating gate, counted similar products differently and capped details at 6."""
        if isinstance(raw,dict) and 'v' not in raw and ('gain' in raw or 'rating_gain' in raw):
            raw={k:x for k,x in raw.items() if k not in ('max_similar','detail_limit','min_peers','rating')}
        return raw


def init(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS watchlist(pid TEXT PRIMARY KEY, joined TEXT, approved TEXT);
        CREATE TABLE IF NOT EXISTS dismissed(pid TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS hot_reads(day TEXT, url TEXT, count INTEGER, PRIMARY KEY(day,url));
        CREATE TABLE IF NOT EXISTS watch_checkpoint(day TEXT PRIMARY KEY, last_item TEXT NOT NULL);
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


WINDOW = 30


def assess(history,rules,today):
    """Two steps. Screening: 5 valid days within 7. Decision: 14 to 30 days of steady new reviews."""
    points=sorted((date.fromisoformat(d),x) for d,x in history.items() if valid(x))
    points=[(d,x) for d,x in points if today-timedelta(days=WINDOW-1)<=d<=today]
    recent=[(d,x) for d,x in points if d>today-timedelta(days=7)]
    reasons,later=[],[]
    if len(recent)<5: reasons.append(f'近 7 天有效 {len(recent)}/5 天')
    if not points or (today-points[-1][0]).days>1: reasons.append('最近两天缺测')
    out=dict(days=len(recent),total=len(points),span=0,delta=None,recent_delta=None,daily=None,weekly=None,gain=None,swing=None,
             growth_pct=None,daily_max=None,trend=None)
    if points:
        first,last=points[0][1],points[-1][1]
        span=(points[-1][0]-points[0][0]).days
        out['span']=span+1
        if last['rating']<rules.rating: reasons.append('评分不足')
        if last['reviews']<rules.reviews: reasons.append('评论总数不足')
        if span:
            delta=last['reviews']-first['reviews']
            out.update(delta=delta,daily=round(delta/span,2),weekly=round(delta*7/span,1),gain=round(last['rating']-first['rating'],4))
            if first['reviews']>0: out['growth_pct']=round(100*delta/first['reviews'],2)
            if out['gain']<0: reasons.append('评分下跌')
            prices=[x['price'] for _,x in points]
            out['daily_max']=round(max(abs(b-a)*100/a for a,b in zip(prices,prices[1:])),2)
            out['swing']=round(100*(max(prices)-min(prices))/prices[0],2)
            if out['daily_max']>rules.daily_limit: reasons.append('单日价格波动过大')
            if out['swing']>rules.swing: reasons.append('价格波动过大')
            # 平台偶尔删除个别评论，小幅回落不算异常
            if any(a['reviews']-b['reviews']>max(2,a['reviews']*.02) for (_,a),(_,b) in zip(points,points[1:])):
                reasons.append('评论数明显回落')
        if len(recent)>1:
            out['recent_delta']=recent[-1][1]['reviews']-recent[0][1]['reviews']
            if out['recent_delta']<rules.growth: reasons.append('近 7 天评论增量不足')
            if rules.growth_pct and (out['growth_pct'] is None or out['growth_pct']<rules.growth_pct):
                reasons.append('评论增幅不足或基数为零')
            before=[p for p in points if p[0]<=recent[0][0]]
            if len(before)>2:
                gap=(before[-1][0]-before[0][0]).days
                old=(before[-1][1]['reviews']-before[0][1]['reviews'])/max(1,gap)
                new=out['recent_delta']/max(1,(recent[-1][0]-recent[0][0]).days)
                out['trend']='加速' if new>old*1.3 else '放缓' if new<old*.7 else '平稳'
    if out['span']<rules.decide_days: later.append(f"已观察 {out['span']}/{rules.decide_days} 天")
    elif out['total']<out['span']*5/7: later.append(f"有效 {out['total']}/{out['span']} 天，缺测偏多")
    if out['daily'] is not None and out['span']>=rules.decide_days and out['daily']<rules.pace: later.append(f"日均新增评论 {out['daily']}，低于 {rules.pace}")
    screened=not reasons
    approved=screened and not later
    stage='已确认' if approved else '初筛通过' if screened else '积累中' if len(recent)<5 else '初筛未过'
    return dict(out,screened=screened,approved=approved,stage=stage,
                drop=out['span']>=rules.decide_days and not approved and (out['daily'] or 0)<rules.pace/2,
                reason='、'.join(reasons+later) or '达标')


def history(db,pid,joined):
    since=str(date.today()-timedelta(days=WINDOW-1))
    return {r['day']:json.loads(r['body']) for r in db.execute(
        'SELECT * FROM samples WHERE pid=? AND day>=? AND day>=? ORDER BY day DESC',(pid,joined,since))}


def record(db,pid,data,today):
    member=db.execute('SELECT * FROM watchlist WHERE pid=? AND approved IS NULL',(pid,)).fetchone()
    if not member or not valid(data) or data.get('id')!=pid: return False
    inserted=db.execute('INSERT OR IGNORE INTO samples VALUES(?,?,?)',(pid,str(today),json.dumps(data)))
    if inserted.rowcount:
        db.execute('INSERT OR REPLACE INTO watch_checkpoint(day,last_item) VALUES(?,?)',(str(today),pid))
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


def category_pages(database,day):
    """Entries of one category, least recently read first. A few pages a day per category keeps the site load low."""
    from backend import lowes
    with database() as db:
        urls=lowes.splits(db)
        if not urls and not db.execute('SELECT 1 FROM entries LIMIT 1').fetchone() and db.execute(
                'SELECT 1 FROM watchlist WHERE approved IS NULL LIMIT 1').fetchone():
            urls=[lowes.source(db)]
        if urls and lowes.source(db) not in urls and lowes.source(db)!=scope.current.get().search: urls=[lowes.source(db),*urls]
        last={r[0]:r[1] for r in db.execute('SELECT url,max(day) FROM hot_reads GROUP BY url')}
    read=[u for u in urls if last.get(u)==str(day)]
    rest=sorted((u for u in urls if u not in read),key=lambda u:last.get(u,''))
    return read+rest[:max(0,PAGES_A_DAY-len(read))]


def read_page(reader,url,*,with_next=False):
    """One popularity-ordered page as product rows, checked against the address that was asked for."""
    if not scope.hd():
        result=reader.lowes(url,'',lambda:False)
        same=(result.get('term')==parse_qs(urlsplit(url).query)['searchTerm'][0] if urlsplit(url).path=='/search' else
              filters(result.get('root'))==filters(url))
        offset=int(parse_qs(urlsplit(url).query).get('offset',['0'])[0])
        if not same or result.get('offset')!=offset: raise ValueError('热款榜单页面不符')
        if with_next:
            link=urlsplit(result.get('next') or '')
            more=(link.scheme=='https' and link.netloc=='www.lowes.com'
                  and link.path.startswith('/pl/') and filters(link.path)==filters(url)
                  and parse_qs(link.query).get('offset')==[str(offset+24)])
            return result['rows'],more
        return result['rows']
    from backend import hd_selection
    result=reader.hd(url)
    if not isinstance(result,dict) or not result.get('items'): raise ValueError('商品列表为空')
    stamp=datetime.now().isoformat(timespec='seconds')
    return [hd_selection.product(str(x['product_id']),dict(x,captured_at=stamp)) for x in result['items'] if x.get('product_id')]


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
    pages=category_pages(database,day) if scope.current.get() else hot_pages()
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
                rows=read_page(reader,url)
            except AccessBlocked: raise
            except ValueError as exc:
                failed.append(f'第 {i+1} 页 {str(exc)[:70]}')
                continue
            for row in rows:
                if reviewed(row) and (valid(row) or not valid(found.get(row['id'],{}))):
                    found[row['id']]=dict(row,pace=leaders.monthly_reviews(row,datetime.now().timestamp()))
            with database() as db:
                db.execute('INSERT OR REPLACE INTO hot_reads VALUES(?,?,?)',(str(day),url,len(rows)))
    finally:
        # Pages already read stay useful even when a later page is denied.
        added=store_hot(database,found,day) if found else 0
    return added,failed


def supplement(database,reader,day):
    """Only fill absent samples. Never add candidates or change the watchlist."""
    from backend import lowes
    if scope.current.get(): return 0
    with database() as db:
        done={r[0] for r in db.execute('SELECT url FROM hot_reads WHERE day=?',(str(day),))}
        extra={u for u in done-set(hot_pages()) if 'offset' not in parse_qs(urlsplit(u).query)}
        remaining=coverage.PAGE_LIMIT-len(extra)
        if remaining<=0: return 0
        missing={r['pid']:json.loads(r['body']) for r in members(db)
                 if not r['approved'] and r['body'] and str(day) not in history(db,r['pid'],r['joined'])}
    if not missing: return 0
    routes={int(name.split()[0]):url for name,url in lowes.ROOTS[1:]}
    urls=[] if lowes.CATEGORY in done else [lowes.CATEGORY]
    urls+=coverage.by_width((x.get('title') for x in missing.values()),routes,remaining-len(urls),done)
    added=0
    # Only follow productive lists. Build each URL from our own known root.
    queue=[(root,1) for root in urls]
    while queue and missing:
        root,page=queue.pop(0)
        url=lowes.page_url(root,page)
        if url in done: continue
        with database() as db:
            if db.execute('SELECT running FROM watch_config').fetchone()[0]!=1: break
            db.execute("UPDATE watch_config SET message=?", (f'紫鸟 · 名单补测，已补 {added} 款',))
        before=added
        try:
            rows,more=read_page(reader,url,with_next=True)
        except AccessBlocked:
            raise
        except ValueError as exc:
            if page==1 or str(exc)!="热款榜单页面不符": raise
            continue
        if date.today()!=day: raise ValueError('已跨日，停止监测')
        with database() as db:
            for row in rows:
                pid=str(row.get('id',''))
                if pid not in missing or not valid(row): continue
                if urlsplit(row.get('url') or '').path.rstrip('/').split('/')[-1]!=pid: continue
                data={k:row[k] for k in ('id','price','rating','reviews')}
                if record(db,pid,data,day):
                    missing.pop(pid)
                    added+=1
            db.execute('INSERT INTO hot_reads VALUES(?,?,?)',(str(day),url,len(rows)))
        done.add(url)
        if more and added-before>=2 and page<25:
            queue.append((root,page+1))
    return added


def earlier(db,job):
    """First recorded review count per product, to spot young listings that are growing."""
    return {r[0]:json.loads(r[1]).get('reviews') for r in db.execute(
        'SELECT pid,body,min(job) FROM observations WHERE job<? GROUP BY pid',(job,))}


def plan_details(db,rows,day):
    """Today's detail pages in priority order, without a daily cap."""
    rules=Rules.model_validate_json(db.execute('SELECT rules FROM watch_config').fetchone()[0])
    platform=selection.platform_key()
    market=funnel.market_for(selection.catalog(db),platform)
    entries,todo=[],{}
    for r in rows:
        samples=history(db,r['pid'],r['joined'])
        if str(day) in samples: continue
        item=json.loads(r['body'])
        state=None
        if market.stock:
            result=market.evaluate(item,rules,samples[max(samples)] if samples else item)
            state=result['state']
            funnel.remember(platform,scope.category(),item,result)
        todo[r['pid']]=item
        entries.append(dict(id=r['pid'],manual=False,state=state,days={date.fromisoformat(d) for d in samples}))
    ids,waiting,idle=funnel.schedule(entries,day)
    return [todo[i] for i in ids],waiting,idle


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
        fresh=[v for k,v in found.items() if k not in skip]
        new=leaders.candidates(fresh,list(known.values())+gone,rules.rating,rules.reviews,valid)
        new+=leaders.rising(fresh,list(known.values())+gone+new,earlier(db,job),rules,valid)
        market=funnel.market_for(selection.catalog(db),selection.platform_key())
        new,_=funnel.gate(new,market,rules,selection.platform_key(),scope.category())
        for item in new: add(db,item['id'])
    for pid,row in found.items():
        with database() as db:
            record(db,pid,{k:row[k] for k in ('id','price','rating','reviews')},day)
    return len(new)


def run(database,guard):
    from backend.chrome_reader import ziniao_monitor, ZiniaoReader
    reader=ZiniaoReader('hd' if scope.hd() else 'lowes') if ziniao_monitor() else ChromeReader()
    day=date.today()
    done=miss=0
    message='监测结束'
    try:
        if isinstance(reader,ZiniaoReader): reader.open()
        if not scope.current.get() or category_pages(database,day):
            added,failed=read_hot(database,reader,day)
            message=f'热款新入围 {added} 款'+(f' · 榜单读取失败 {len(failed)} 页（{failed[0]}）' if failed else '')
        if isinstance(reader,ZiniaoReader) and not scope.current.get():
            message+=f' · 名单补测 {supplement(database,reader,day)} 款'
        with database() as db:
            rows=[r for r in members(db) if not r['approved']]
            pending=sum(str(day) not in history(db,r['pid'],r['joined']) for r in rows)
            done=len(rows)-pending
            todo,miss,idle=plan_details(db,rows,day)
        if not todo:
            if not pending: message+=' · 今日已全部采齐'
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
                if isinstance(reader,ZiniaoReader):
                    message='紫鸟 · '+message
                # Recount even when denial occurred before the detail queue was built.
                total,done=db.execute("""SELECT count(*),count(s.pid) FROM watchlist w
                    LEFT JOIN samples s ON s.pid=w.pid AND s.day=? AND s.day>=w.joined
                    WHERE w.approved IS NULL""",(str(day),)).fetchone()
                miss=total-done
                last=db.execute('SELECT last_item FROM watch_checkpoint WHERE day=?',(str(day),)).fetchone()
                message+=f' · 今日最后入库商品 {last[0]}' if last else ' · 今日尚无监测样本'
                db.execute('UPDATE watch_config SET running=0,message=?',(f'{message} · 有效 {done} · 缺测 {miss}',))
        finally:
            try:
                if isinstance(reader,ZiniaoReader): reader.close()
            finally: guard.release()
