"""Lowe's buyer listings. No imports of the Home Depot app, DB or scheduler."""
import asyncio
import logging
from backend import store_cleanup
from backend import lowes_watch as watch
import base64
import json
import sqlite3
import threading
import time
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from backend.ziniao_client import cli, nested, access_blocked, ZiniaoFailure

STORE = '27509020952222'
NAME = "LOWE'S1P-TOOLCAT"
ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / 'lowes.db'
CATEGORY = 'https://www.lowes.com/pl/bathroom-vanities-vanity-tops/bathroom-vanities/4294684461'
WIDTHS = {24:'1222019142931',30:'1222018338574',36:'1222018159828',
          48:'1222017176725',60:'1222015568011',72:'1222014584908',
          18:'1222019947288',20:'1222019262095',28:'1222019023767'}
ROOTS = [('全类目',CATEGORY)] + [
    (f'{w} 英寸',f'{CATEGORY.rsplit("/",1)[0]}/{w}-in/4294684461-{key}') for w,key in WIDTHS.items()]


def page_url(root,page,newest):
    params = [f'offset={(page-1)*24}'] if page>1 else []
    if newest: params.append('sortMethod=sortBy_newestArrivals')
    return root + ('?'+'&'.join(params) if params else '')
SCRIPT = base64.b64encode(Path(__file__).with_name('lowes_listing.js').read_bytes()).decode()
guard = threading.Lock()


@contextmanager
def database():
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def init():
    with database() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, started TEXT, pages INTEGER,
          done INTEGER DEFAULT 0, state TEXT, message TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS observations(job INTEGER, pid TEXT, body TEXT, PRIMARY KEY(job,pid));
        CREATE INDEX IF NOT EXISTS product_history ON observations(pid,job);
        CREATE TABLE IF NOT EXISTS picks(pid TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS plan(id INTEGER PRIMARY KEY, at TEXT, pages INTEGER, last TEXT);
        INSERT OR IGNORE INTO plan(id,at,pages,last) VALUES(1,'',1,'');
        """)
        for table in ('jobs','plan'):
            columns = {r['name'] for r in db.execute(f'PRAGMA table_info({table})')}
            if 'quantity' not in columns:
                db.execute(f'ALTER TABLE {table} ADD COLUMN quantity INTEGER')
            if 'daily' not in columns:
                db.execute(f'ALTER TABLE {table} ADD COLUMN daily INTEGER DEFAULT 0')
            if 'only_new' not in columns:
                db.execute(f'ALTER TABLE {table} ADD COLUMN only_new INTEGER DEFAULT 0')
        db.execute('UPDATE plan SET quantity=pages*24 WHERE quantity IS NULL')
        if 'baseline' not in {r['name'] for r in db.execute('PRAGMA table_info(jobs)')}:
            db.execute('ALTER TABLE jobs ADD COLUMN baseline INTEGER DEFAULT 0')
        if 'branch' not in {r['name'] for r in db.execute('PRAGMA table_info(jobs)')}:
            db.execute('ALTER TABLE jobs ADD COLUMN branch INTEGER DEFAULT 0')
            db.execute('ALTER TABLE jobs ADD COLUMN cursor_page INTEGER')
        watch.init(db)
        db.execute("UPDATE jobs SET state='已暂停' WHERE state='暂停中'")
        db.execute("UPDATE jobs SET state='待续采',message='等待从断点恢复' WHERE state='采集中'")
        db.execute("UPDATE jobs SET state='中断',message='累计任务已跨日' WHERE state='待续采' AND daily=1 AND substr(started,1,10)<>?",(str(datetime.now().date()),))


def state(job, status, message):
    with database() as db:
        db.execute('UPDATE jobs SET state=?,message=? WHERE id=?',(status,message,job))


def paused(job):
    with database() as db:
        return db.execute('SELECT state FROM jobs WHERE id=?',(job,)).fetchone()[0] != '采集中'


def save(job, page, rows, cursor=None):
    with database() as db:
        db.executemany('INSERT OR REPLACE INTO observations VALUES(?,?,?)',
                       [(job,r['id'],json.dumps(r,ensure_ascii=False)) for r in rows])
        if cursor:
            db.execute("UPDATE jobs SET done=?,branch=?,cursor_page=?,message=? WHERE id=?",
                       (page,*cursor,job))
        else:
            db.execute("UPDATE jobs SET done=?,message='' WHERE id=?",(page,job))


def today_ids(db, day):
    return {r[0] for r in db.execute("""SELECT DISTINCT pid FROM observations
        JOIN jobs ON jobs.id=observations.job WHERE substr(started,1,10)=?""",(day,))}


def listing(job,args,target,url,page,seen,remaining):
    for retry in range(3):
        if paused(job): return None,target
        try:
            dest = ('--target-id',target) if target else ('--new-page',)
            visit = cli('page','visit',*args,*dest,'--url',url,'--wait-until','domcontentloaded',
                        '--timeout','45000',json_result=target is None)
            if target is None:
                target = nested(visit,'targetId')
            for probe in range(7):
                if paused(job): return None,target
                time.sleep(2)
                result = nested(cli('page','exec',*args,'--target-id',target,'--base64',SCRIPT),'result')
                if not isinstance(result,dict): raise ValueError('页面未就绪')
                if result.get('error'): raise ValueError(result['error'])
                if result.get('root',url.split('?')[0])!=url.split('?')[0]:
                    raise ValueError('返回类目与目标分区不符')
                if 'sortBy_newestArrivals' in url and result.get('newest') is False:
                    if not probe: continue
                    raise ValueError('最新上架排序未生效')
                if result.get('offset') != (page-1)*24: raise ValueError('分页位置不符')
                fresh = {r['id'] for r in result['rows']} - seen
                if len(fresh)>=remaining or (result.get('cards',len(result['rows']))>=24 and
                        (result.get('next') or result.get('last',0)>=page*24 or page==25
                         or (result.get('total') or 0)>page*24)):
                    return result,target
            if retry==2 and result['rows']: return result,target
            raise ValueError('商品或分页未加载完整')
        except (ValueError,TimeoutError) as exc:
            if (retry==2 or access_blocked(str(exc)) or '访问受限' in str(exc)
                    or isinstance(exc,ZiniaoFailure) and not exc.retryable): raise
            if 'target_not_found' in str(exc).lower(): target=None
            with database() as db:
                db.execute("UPDATE jobs SET message=? WHERE id=? AND state='采集中'",
                           (f'第 {page} 页加载异常，刷新重试 {retry+1}/2',job))
            time.sleep(3*(retry+1))


def collect(job, quantity, daily=False, attempt=0):
    session = None
    try:
        with database() as db:
            task = db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone()
            day = task['started'][:10]
            own = {r[0] for r in db.execute('SELECT pid FROM observations WHERE job=?',(job,))}
            seen = today_ids(db,day) if daily else own.copy()
            baseline = len(seen-own)
            if task['only_new']:
                seen.update(r[0] for r in db.execute('SELECT DISTINCT pid FROM observations'))
            db.execute('UPDATE jobs SET baseline=? WHERE id=?',(baseline,job))
        remaining = quantity-baseline-len(own)
        if remaining<=0:
            state(job,'完成','今日已达目标，无需重复采集')
            return
        session = nested(cli('session','start','--agent','codex','--model','gpt-6',
                             '--summary','Lowe’s 浴室柜买家页采集'),'cli_session_id')
        store_cleanup.barrier()
        cli('store','open','--id',STORE,'--expected-name',NAME,'--session',session,
            '--request-timeout','90s',json_result=False)
        store_cleanup.remember(STORE)
        args = ('--store-id',STORE,'--session',session)
        target = None
        newest=bool(task['only_new'])
        roots=ROOTS if newest else ROOTS[:1]
        branch=task['branch']
        # Old top-seller offsets cannot be carried over to New Arrivals.
        page=task['cursor_page'] or (1 if newest and not own else max(1,task['done']))
        scanned=task['done']
        visited = set()
        stale=0
        while remaining>0:
            label,root=roots[branch]
            url=page_url(root,page,newest)
            if paused(job): return
            if daily and str(datetime.now().date())!=day:
                raise ValueError('已跨日，停止本次采集')
            result,target=listing(job,args,target,url,page,seen,remaining)
            if result is None: return
            rows = result['rows']
            if not rows: raise ValueError('未读到商品，请检查买家页是否加载完成')
            fingerprint = frozenset(r['id'] for r in rows)
            repeated=(branch,fingerprint) in visited
            visited.add((branch,fingerprint))
            if paused(job): return
            if daily and str(datetime.now().date())!=day:
                raise ValueError('已跨日，停止本次采集')
            unique = {r['id']:r for r in rows if r['id'] not in seen}
            batch = list(unique.values())[:remaining]
            seen.update(r['id'] for r in batch)
            remaining -= len(batch)
            scanned+=1
            stale=0 if batch else stale+1
            link=result.get('next')
            if link and (link.split('?')[0]!=root or parse_qs(urlsplit(link).query).get('offset')!=[str(page*24)]):
                save(job,scanned,batch,(branch,page,'分页异常'))
                raise ValueError('下一页超出浴室柜类目，已停止')
            advance = bool(link or result.get('last',0)>=page*24 or (result.get('total') or 0)>page*24)
            # When lazy loading hides pagination, probe only the adjacent page
            # inside the confirmed 25-page window, checking the returned offset.
            if newest and page<25 and result.get('cards',0)>=24 and not result.get('last') and not result.get('total'):
                advance=True
            next_branch,next_page=branch,page+1
            if repeated or not advance or page>=25 or (newest and stale>=4):
                next_branch,next_page=branch+1,1
                stale=0
            exhausted=next_branch>=len(roots)
            progress=f'{label} · 第 {page} 页 · 识别 {len(rows)} 件 · 跳过 {len(rows)-len(batch)} 件 · 新增 {len(batch)} 件'
            if result.get('filled'): progress+=f" · 清单补齐 {result['filled']} 件"
            save(job,scanned,batch,(branch if exhausted else next_branch,page if exhausted else next_page,progress))
            if not remaining: break
            if exhausted:
                state(job,'不完整',f'可用分页已扫描，已达 {quantity-remaining}/{quantity}')
                return
            branch,page=next_branch,next_page
        state(job,'完成','')
    except Exception as exc:
        if (attempt==0 and not paused(job) and not access_blocked(str(exc))
                and (isinstance(exc,TimeoutError) or isinstance(exc,ZiniaoFailure) and exc.retryable
                     or 'session_dependency_unavailable' in str(exc).lower())):
            if session:
                try: cli('session','end',session,timeout=30,json_result=False)
                except Exception: pass
                session=None
            time.sleep(8)
            if not paused(job):
                return collect(job,quantity,daily,1)
            return
        state(job,'中断',str(exc)[:280] if isinstance(exc,ValueError) else '紫鸟请求失败，请检查客户端和买家页面')
    finally:
        try:
            if paused(job):
                with database() as db:
                    db.execute("UPDATE jobs SET state='已暂停' WHERE id=? AND state='暂停中'",(job,))
            if session: cli('session','end',session,timeout=30,json_result=False)
        finally:
            if not attempt: guard.release()


class Run(BaseModel):
    quantity: int = Field(ge=1,le=100000)
    daily: bool = False
    only_new: bool = False


class Plan(Run):
    at: str = Field(pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$|^$')


def start(quantity, daily=False, day=None, only_new=False):
    if daily and only_new: raise HTTPException(400,'新品任务请按本次新增数量执行')
    if not guard.acquire(False): raise HTTPException(409,'Lowe’s 已有采集任务')
    try:
        with database() as db:
            if day:
                db.execute('UPDATE plan SET last=? WHERE id=1',(day,))
            job = db.execute("INSERT INTO jobs(started,quantity,daily,only_new,state) VALUES(?,?,?,?,'采集中')",
                             (datetime.now().isoformat(timespec='seconds'),quantity,daily,only_new)).lastrowid
        threading.Thread(target=collect,args=(job,quantity,daily),daemon=True).start()
        return {'id':job}
    except Exception:
        guard.release()
        raise


def tick():
    now = datetime.now()
    with database() as db:
        plan = db.execute('SELECT * FROM plan').fetchone()
        pending = db.execute("SELECT id FROM jobs WHERE state='待续采' LIMIT 1").fetchone()
    if pending and not guard.locked():
        resume(pending[0])
        return
    if watch.tick(database,guard): return
    if plan['at'] and now.strftime('%H:%M')>=plan['at'] and plan['last']!=str(now.date()):
        try: start(plan['quantity'],bool(plan['daily']),str(now.date()),bool(plan['only_new']))
        except HTTPException as e:
            if e.status_code!=409: raise


@asynccontextmanager
async def lifespan(app):
    init()
    store_cleanup.start()
    async def scheduler():
        while True:
            await asyncio.sleep(15)
            try: await asyncio.to_thread(tick)
            except Exception: logging.exception('Lowe’s 调度失败')
    task = asyncio.create_task(scheduler())
    yield
    task.cancel()


app = FastAPI(title='Lowe’s 买家页采集与选品',lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=['http://127.0.0.1:5173','http://localhost:5173'],
                   allow_methods=['GET','POST','PUT'],allow_headers=['Content-Type'])


@app.post('/jobs')
def launch(req:Run):
    return start(req.quantity,req.daily,only_new=req.only_new)


@app.post('/jobs/{job}/resume')
def resume(job:int):
    if not guard.acquire(False): raise HTTPException(409,'店铺有任务执行中')
    try:
        with database() as db:
            row=db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone()
            if not row or not row['quantity'] or row['state'] not in ('中断','不完整','已暂停','待续采'):
                raise HTTPException(409,'此任务不可续采')
            if row['daily'] and row['started'][:10]!=str(datetime.now().date()):
                raise HTTPException(409,'今日累计任务已跨日，请新建')
            db.execute("UPDATE jobs SET state='采集中',message='正在恢复断点' WHERE id=?",(job,))
        threading.Thread(target=collect,args=(job,row['quantity'],row['daily']),daemon=True).start()
        return {'id':job}
    except Exception:
        guard.release()
        raise


@app.post('/jobs/{job}/pause')
def pause(job:int):
    with database() as db:
        if not db.execute("UPDATE jobs SET state='暂停中' WHERE id=? AND state='采集中'",(job,)).rowcount:
            raise HTTPException(409,'任务已结束')


@app.put('/plan')
def plan(req:Plan):
    if req.daily and req.only_new: raise HTTPException(400,'新品任务请按本次新增数量执行')
    with database() as db:
        db.execute('UPDATE plan SET at=?,quantity=?,daily=?,only_new=? WHERE id=1',(req.at,req.quantity,req.daily,req.only_new))


@app.put('/picks/{pid}')
def pick(pid:str, selected:bool):
    with database() as db:
        if not db.execute('SELECT 1 FROM observations WHERE pid=?',(pid,)).fetchone():
            raise HTTPException(404,'Lowe’s 商品不存在')
        db.execute('INSERT OR IGNORE INTO picks VALUES(?)' if selected else 'DELETE FROM picks WHERE pid=?',(pid,))


@app.get('/status')
def status():
    with database() as db:
        return dict(plan=dict(db.execute('SELECT * FROM plan').fetchone()),
                    watch=dict(db.execute('SELECT running,queued,message FROM watch_config').fetchone()),
                    watching=[r[0] for r in db.execute('SELECT pid FROM watchlist')],
                    today=len(today_ids(db,str(datetime.now().date()))),
                    jobs=[dict(r) for r in db.execute("""SELECT j.*,
                      (SELECT count(*) FROM observations WHERE job=j.id) AS count
                      FROM jobs j ORDER BY id DESC LIMIT 50""")],
                    count=db.execute('SELECT count(DISTINCT pid) FROM observations').fetchone()[0],
                    picks=db.execute('SELECT count(DISTINCT sku) FROM giga_picks').fetchone()[0],
                    bookmarks=db.execute('SELECT count(*) FROM picks').fetchone()[0])


@app.get('/selection')
def selection_report():
    from backend import lowes_selection as selection
    try:
        stock=selection.supply()
    except sqlite3.Error:
        raise HTTPException(503,'无法读取 GIGA 云仓库存，请检查本地同步数据')
    with database() as db:
        focus=watch.report(db)
        rules=watch.Rules(**focus['rules'])
        market=selection.Market(selection.catalog(db),stock)
        for item in focus['items']:
            sample=item['samples'][0] if item['samples'] else item
            item['market']=market.evaluate(item,rules,sample.get('price'))
        return dict(items=focus['items'],rules=focus['rules'],stock=len(stock),
                    library=selection.library(db,stock))


@app.get('/watch')
def watch_status():
    with database() as db: return watch.report(db)


@app.put('/watch/rules')
def watch_rules(req:watch.Rules):
    with database() as db:
        db.execute('UPDATE watch_config SET rules=?',(req.model_dump_json(),))


@app.put('/watch/member/{pid}')
def watch_member(pid:str, selected:bool):
    with database() as db:
        if selected: watch.add(db,pid)
        else: db.execute('DELETE FROM watchlist WHERE pid=?',(pid,))


@app.post('/watch/fill')
def fill(limit:int=100):
    if not 1<=limit<=500: raise HTTPException(400,'范围为 1 至 500 件')
    candidates = [p for p in items() if watch.valid(p) and not p['picked']]
    with database() as db:
        rules=watch.Rules.model_validate_json(db.execute('SELECT rules FROM watch_config').fetchone()[0])
        current={r[0] for r in db.execute('SELECT pid FROM watchlist')}
        added=0
        def rank(p):
            return (p['reviews']>=rules.reviews and p['rating']>=rules.rating,
                    p['reviews']>=rules.reviews,p['rating'],p['reviews'])
        for p in sorted(candidates,key=rank,reverse=True):
            if p['id'] not in current:
                watch.add(db,p['id'])
                added+=1
                if added==limit: break
        return {'added':added}


@app.post('/watch/run')
def run_watch():
    with database() as db:
        if not db.execute('UPDATE watch_config SET queued=1 WHERE running=0 AND queued=0').rowcount:
            raise HTTPException(409,'已在排队或监测中')
    watch.tick(database,guard)


@app.post('/watch/stop')
def stop_watch():
    with database() as db:
        db.execute("UPDATE watch_config SET queued=0,running=CASE WHEN running=1 THEN 2 ELSE running END,message='已请求停止'")


@app.get('/items')
def items(job:int=0):
    with database() as db:
        records=db.execute("""WITH latest AS (SELECT pid,max(job) AS job FROM observations
                       WHERE ?=0 OR job=? GROUP BY pid)
            SELECT o.body,j.started,p.pid IS NOT NULL AS picked,
              (SELECT body FROM observations b WHERE b.pid=o.pid AND b.job<o.job ORDER BY b.job DESC LIMIT 1) AS prev
            FROM latest l JOIN observations o USING(pid,job) JOIN jobs j ON j.id=o.job
            LEFT JOIN picks p ON p.pid=o.pid""",(job,job))
        out=[]
        for r in records:
            item=json.loads(r['body'])
            prev=json.loads(r['prev'] or '{}')
            delta={k:item[k]-prev[k] if item.get(k) is not None and prev.get(k) is not None else None for k in ('reviews','price')}
            out.append(dict(item,started=r['started'],picked=bool(r['picked']),delta=delta))
        return out
