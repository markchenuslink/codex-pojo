"""Lowe's buyer listings. No imports of the Home Depot app, DB or scheduler."""
import asyncio
import logging
from backend import store_cleanup
from backend.chrome_reader import ChromeReader, cooling
from backend import lowes_watch as watch
import base64
import json
import sqlite3
import threading
import time
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime,timedelta
from backend.collection_limits import Duration, ScheduleLimits, reviewed
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, unquote

from fastapi import FastAPI, HTTPException, APIRouter, Depends
from backend import market_scope as scope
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


def page_url(root,page):
    if page==1: return root
    return root+('&' if '?' in root else '?')+f'offset={(page-1)*24}'


SCRIPT = Path(__file__).with_name('lowes_listing.js').read_bytes()
guard = threading.Lock()

def mutex():
    if scope.hd():
        from backend import competitors
        return competitors.lock
    return guard

def store_info():
    if scope.hd(): return store_cleanup.HD,'Homedepot-D28(+D59)-IDM'
    return STORE,NAME


def source(db):
    active=scope.current.get()
    if not active: return CATEGORY
    return db.execute('SELECT url FROM source WHERE id=1').fetchone()[0] or active.search


def splits(db,enabled=1):
    """Extra entries by brand or price band. enabled=0 lists filters seen on the page but not chosen yet."""
    if not scope.current.get(): return []
    return [r[0] for r in db.execute('SELECT url FROM entries WHERE enabled=? ORDER BY rowid',(enabled,))]


def suggest(db,urls):
    active=scope.current.get()
    for url in list(dict.fromkeys(urls or []))[:60]:
        try: active.validate(url)
        except HTTPException: continue
        if url!=source(db): db.execute('INSERT OR IGNORE INTO entries VALUES(?,0)',(url,))


def split_label(url):
    parts=urlsplit(url)
    if parts.path=='/search': return parse_qs(parts.query)['searchTerm'][0][:60]
    if parts.path.startswith('/s/'): return unquote(parts.path[3:])[:60]
    return parts.path.split('/')[-2].replace('-',' ')[:60]


@contextmanager
def database():
    active=scope.current.get()
    db = sqlite3.connect(active.path if active else DB, timeout=10)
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
        if 'quality' not in {r['name'] for r in db.execute('PRAGMA table_info(jobs)')}:
            db.execute('ALTER TABLE jobs ADD COLUMN quality TEXT')
        if 'provider' not in {r['name'] for r in db.execute('PRAGMA table_info(plan)')}:
            db.execute('ALTER TABLE plan ADD COLUMN provider TEXT')
        for table in ('jobs','plan'):
            columns = {r['name'] for r in db.execute(f'PRAGMA table_info({table})')}
            for field,default in [('max_minutes',0),('max_runs',0),('interval_minutes',2),('runs',1),('deadline',0)]:
                if field not in columns:
                    db.execute(f'ALTER TABLE {table} ADD COLUMN {field} INTEGER DEFAULT {default}')
            if 'quantity' not in columns:
                db.execute(f'ALTER TABLE {table} ADD COLUMN quantity INTEGER')
            if 'daily' not in columns:
                db.execute(f'ALTER TABLE {table} ADD COLUMN daily INTEGER DEFAULT 0')
            if 'only_new' not in columns:
                db.execute(f'ALTER TABLE {table} ADD COLUMN only_new INTEGER DEFAULT 0')
        db.execute("UPDATE plan SET provider='chrome' WHERE provider IS NOT 'chrome'")
        db.execute('UPDATE plan SET quantity=pages*24 WHERE quantity IS NULL')
        if 'baseline' not in {r['name'] for r in db.execute('PRAGMA table_info(jobs)')}:
            db.execute('ALTER TABLE jobs ADD COLUMN baseline INTEGER DEFAULT 0')
        if 'branch' not in {r['name'] for r in db.execute('PRAGMA table_info(jobs)')}:
            db.execute('ALTER TABLE jobs ADD COLUMN branch INTEGER DEFAULT 0')
            db.execute('ALTER TABLE jobs ADD COLUMN cursor_page INTEGER')
        if 'cursor_url' not in {r['name'] for r in db.execute('PRAGMA table_info(jobs)')}:
            db.execute('ALTER TABLE jobs ADD COLUMN cursor_url TEXT')
        fields={r['name'] for r in db.execute('PRAGMA table_info(jobs)')}
        if 'next_round' not in fields:
            db.execute("ALTER TABLE jobs ADD COLUMN next_round TEXT DEFAULT ''")
        if 'plan_day' not in fields:
            db.execute("ALTER TABLE jobs ADD COLUMN plan_day TEXT DEFAULT ''")
        watch.init(db)
        db.execute('CREATE TABLE IF NOT EXISTS entries(url TEXT PRIMARY KEY, enabled INTEGER DEFAULT 1)')
        db.execute("UPDATE jobs SET state='已暂停' WHERE state='暂停中'")
        db.execute("UPDATE jobs SET state='待续采',message='等待从断点恢复' WHERE state='采集中'")
        db.execute("UPDATE jobs SET state='中断',message='累计任务已跨日' WHERE state='待续采' AND daily=1 AND substr(started,1,10)<>?",(str(datetime.now().date()),))


def state(job, status, message):
    with database() as db:
        db.execute('UPDATE jobs SET state=?,message=? WHERE id=?',(status,message,job))


def paused(job):
    with database() as db:
        return db.execute('SELECT state FROM jobs WHERE id=?',(job,)).fetchone()[0] != '采集中'


def save(job, page, rows, cursor=None, link=None):
    with database() as db:
        db.executemany('INSERT OR REPLACE INTO observations VALUES(?,?,?)',
                       [(job,r['id'],json.dumps(r,ensure_ascii=False)) for r in rows])
        if cursor:
            db.execute("UPDATE jobs SET done=?,branch=?,cursor_page=?,message=?,cursor_url=? WHERE id=?",
                       (page,*cursor,link,job))
        else:
            db.execute("UPDATE jobs SET done=?,message='' WHERE id=?",(page,job))


def today_ids(db, day):
    return {r[0] for r in db.execute("""SELECT DISTINCT pid FROM observations
        JOIN jobs ON jobs.id=observations.job WHERE substr(started,1,10)=?""",(day,))}


def listing(job,args,target,url,page,seen,remaining):
    script=base64.b64encode(SCRIPT.replace(b'/*requested*/0',str((page-1)*24).encode())).decode()
    for retry in range(3):
        if paused(job): return None,target
        try:
            # Keep the site's client-side sort state between adjacent pages.
            if not target or page==1 or retry:
                dest = ('--target-id',target) if target else ('--new-page',)
                visit = cli('page','visit',*args,*dest,'--url',url,'--wait-until','domcontentloaded',
                            '--timeout','45000',json_result=target is None)
                if target is None:
                    target = nested(visit,'targetId')
            # A resumed sort may reset the page to 1. Allow extra probes only
            # for distinct forward hops through the site's pagination window.
            probes=10
            furthest=0
            while probes:
                probes-=1
                if paused(job): return None,target
                time.sleep(2)
                result = nested(cli('page','exec',*args,'--target-id',target,'--base64',script),'result')
                if not isinstance(result,dict): raise ValueError('页面未就绪')
                if result.get('error'): raise ValueError(result['error'])
                if result.get('root',url.split('?')[0])!=url.split('?')[0]:
                    raise ValueError('返回类目与目标分区不符')
                if urlsplit(url).path=='/search' and result.get('term')!=parse_qs(urlsplit(url).query).get('searchTerm',[''])[0]:
                    raise ValueError('搜索词与目标类目不一致')
                if result.get('popular') is not True:
                    hop=result.get('turnTo') or 0
                    if furthest<hop<=(page-1)*24 and hop%24==0:
                        furthest=hop
                        probes=max(probes,8)
                    if probes: continue
                    raise ValueError(f"第 {page} 页 · {result.get('waiting','Most Popular 未确认或列表仍在刷新')}，已保留断点")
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
    native = False
    try:
        with database() as db:
            task = db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone()
            root_url=source(db)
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
        provider=json.loads(task["quality"] or "{}").get("provider")
        native=provider in ("chrome","playwright","topapi")
        if native:
            from backend.public_browser import Reader
            target=Reader() if provider=="playwright" else ChromeReader()
            store=args=None
        else:
            store,name=store_info()
            session = nested(cli('session','start','--agent','codex','--model','gpt-6',
                                 '--summary',name+' '+scope.category()+' 买家页采集'),'cli_session_id')
            store_cleanup.barrier()
            cli('store','open','--id',store,'--expected-name',name,'--session',session,
                '--request-timeout','90s',json_result=False)
            store_cleanup.remember(store)
            args = ('--store-id',store,'--session',session)
            target = None
        only_new=bool(task['only_new'])
        roots=ROOTS if only_new or task['next_round'] else ROOTS[:1]
        if scope.current.get():
            with database() as db: roots=[(scope.category(),root_url)]+[(split_label(u),u) for u in splits(db)]
        if scope.hd() and not native:
            from backend import competitors
            from types import SimpleNamespace
            target=competitors.CaptureTab(SimpleNamespace())
        branch=task['branch']
        page=task['cursor_page'] or (1 if only_new and not own else max(1,task['done']))
        scanned=task['done']
        visited = set()
        stale=0
        while remaining>0:
            if task['deadline'] and time.time()>=task['deadline']:
                schedule_next(job,task,'已到单次时长上限')
                return
            label,root=roots[branch]
            url=page_url(root,page)
            if paused(job): return
            if daily and str(datetime.now().date())!=day:
                raise ValueError('已跨日，停止本次采集')
            if scope.hd():
                result=scope.hd_listing(job,root,page,seen,remaining,store,session,target)
            else:
                if native:
                    script=SCRIPT.decode().replace('/*requested*/0',str((page-1)*24))
                    result=target.lowes(url,script,lambda: paused(job))
                    if result and (result.get('offset')!=(page-1)*24 or result.get('root')!=url.split('?')[0]
                            or result.get('term')!=parse_qs(urlsplit(url).query).get('searchTerm',[None])[0]):
                        raise ValueError('商品页类目、搜索词或分页位置不符')
                else:
                    result,target=listing(job,args,target,url,page,seen,remaining)
            if result is None: return
            rows = result['rows']
            if not rows: raise ValueError('未读到商品，请检查买家页是否加载完成')
            fingerprint = frozenset(r['id'] for r in rows)
            repeated=(branch,fingerprint) in visited
            if repeated and not scope.hd() and result.get('clicked'):
                raise ValueError(f'第 {page} 页商品列表未切换，已保留断点')
            visited.add((branch,fingerprint))
            if paused(job): return
            if daily and str(datetime.now().date())!=day:
                raise ValueError('已跨日，停止本次采集')
            unique = {r['id']:r for r in rows if r['id'] not in seen and reviewed(r)}
            batch = list(unique.values())[:remaining]
            seen.update(r['id'] for r in batch)
            remaining -= len(batch)
            scanned+=1
            stale=0 if batch else stale+1
            link=result.get('next')
            if not scope.hd() and link and (link.split('?')[0]!=root.split('?')[0] or parse_qs(urlsplit(link).query).get('offset')!=[str(page*24)]):
                save(job,scanned,batch,(branch,page,'分页异常'))
                raise ValueError('下一页超出当前类目，已停止')
            advance = bool(link or result.get('last',0)>=page*24 or (result.get('total') or 0)>page*24)
            # When lazy loading hides pagination, probe only the adjacent page
            # inside the confirmed 25-page window, checking the returned offset.
            if not scope.hd() and only_new and page<25 and result.get('cards',0)>=24 and not result.get('last') and not result.get('total'):
                advance=True
            next_branch,next_page=branch,page+1
            if repeated or not advance or page>=(29 if scope.hd() else 25) or (only_new and stale>=4 and branch+1<len(roots)):
                next_branch,next_page=branch+1,1
                stale=0
            exhausted=next_branch>=len(roots)
            if result.get('filters') and page==1 and branch==0:
                with database() as db: suggest(db,result['filters'])
            progress=f'{label} · 第 {page} 页 · 识别 {len(rows)} 件 · 跳过 {len(rows)-len(batch)} 件 · 新增 {len(batch)} 件'
            if not scope.hd(): progress+=' · Most Popular 已确认'
            if result.get('filled'): progress+=f" · 清单补齐 {result['filled']} 件"
            cursor=link if next_branch==branch or not scope.hd() else None
            if scope.hd() and only_new and len(unique)>len(batch):
                # A target reached mid-page must not discard the remaining unseen IDs.
                next_page=page
                with database() as db:
                    cursor=db.execute('SELECT cursor_url FROM jobs WHERE id=?',(job,)).fetchone()[0] or root
            elif scope.hd() and exhausted:
                with database() as db:
                    cursor=db.execute('SELECT cursor_url FROM jobs WHERE id=?',(job,)).fetchone()[0] or root
            save(job,scanned,batch,(branch if exhausted else next_branch,page if exhausted else next_page,progress),cursor)
            if not remaining: break
            if exhausted:
                schedule_next(job,task,'本轮完成',True)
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
        if (scope.hd() or native) and (access_blocked(str(exc)) or '访问受限' in str(exc)):
            state(job,'已暂停','访问受限，保留当前页断点 · '+str(exc)[:240])
            return
        state(job,'中断',str(exc)[:280] if isinstance(exc,ValueError) else '紫鸟请求失败，请检查客户端和买家页面')
    finally:
        try:
            if paused(job):
                with database() as db:
                    db.execute("UPDATE jobs SET state='已暂停' WHERE id=? AND state='暂停中'",(job,))
            if session: cli('session','end',session,timeout=30,json_result=False)
        finally:
            if not attempt: mutex().release()


def schedule_next(job,task,message,reset=False):
    with database() as db:
        task=db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone()
    planned=bool(task['plan_day'])
    due=datetime.now()+timedelta(minutes=task['interval_minutes'])
    limited=planned and task['max_runs'] and task['runs']>=task['max_runs']
    status='今日次数已满' if limited else '等待补采' if planned or (reset and not task['max_minutes']) else '已暂停'
    with database() as db:
        extra=',branch=0,cursor_page=1,cursor_url=NULL' if reset else ''
        db.execute(f"UPDATE jobs SET state=?,message=?,next_round=?{extra} WHERE id=? AND state='采集中'",
                   (status,message,due.isoformat(timespec='seconds'),job))


class Run(Duration):
    provider: str | None = Field(None,pattern="^(chrome|ziniao|playwright)$")
    quantity: int = Field(ge=1,le=100000)
    daily: bool = False
    only_new: bool = False


class Plan(Run,ScheduleLimits):
    at: str = Field(pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$|^$')


def start(quantity, daily=False, day=None, only_new=False, max_minutes=0, provider=None):
    if daily and only_new: raise HTTPException(400,'新品任务请按本次新增数量执行')
    if not mutex().acquire(False): raise HTTPException(409,'当前店铺已有采集任务')
    try:
        with database() as db:
            previous=None
            if scope.hd() and only_new:
                previous=db.execute("SELECT cursor_page,cursor_url FROM jobs WHERE only_new=1 AND started>=? AND state!='入口已变更' AND cursor_url IS NOT NULL ORDER BY id DESC LIMIT 1",
                                    (str(datetime.now().date()),)).fetchone()
                if previous and urlsplit(previous['cursor_url'])._replace(query='').geturl()!=source(db):
                    previous=None
            if day:
                db.execute('UPDATE plan SET last=? WHERE id=1',(day,))
            job = db.execute("INSERT INTO jobs(started,quantity,daily,only_new,state) VALUES(?,?,?,?,'采集中')",
                             (datetime.now().isoformat(timespec='seconds'),quantity,daily,only_new)).lastrowid
            selected=provider or "chrome"
            db.execute("UPDATE jobs SET quality=? WHERE id=?",(json.dumps(dict(provider=selected)),job))
            if day:
                config=db.execute('SELECT * FROM plan WHERE id=1').fetchone()
                max_minutes=config['max_minutes']
                db.execute('UPDATE jobs SET plan_day=?,max_runs=?,interval_minutes=? WHERE id=?',
                           (day,config['max_runs'],config['interval_minutes'],job))
            db.execute('UPDATE jobs SET max_minutes=?,deadline=? WHERE id=?',
                       (max_minutes,time.time()+60*max_minutes if max_minutes else 0,job))
            if previous:
                db.execute('UPDATE jobs SET cursor_page=?,cursor_url=? WHERE id=?',
                           (previous['cursor_page'],previous['cursor_url'],job))
        threading.Thread(target=scope.worker(collect),args=(job,quantity,daily),daemon=True).start()
        return {'id':job}
    except Exception:
        mutex().release()
        raise


def tick():
    now = datetime.now()
    with database() as db:
        plan = db.execute('SELECT * FROM plan').fetchone()
        db.execute("UPDATE jobs SET state='不完整',message='当日计划已跨日' WHERE state IN ('等待补采','待续采') AND ((daily=1 AND substr(started,1,10)<>?) OR (plan_day<>'' AND plan_day<>?))",(str(now.date()),str(now.date())))
        pending=db.execute("SELECT id FROM jobs WHERE state='待续采' OR (state='等待补采' AND next_round<=?) ORDER BY next_round,id LIMIT 1",(now.isoformat(),)).fetchone()
    if pending and not mutex().locked():
        restart_job(pending[0],True)
        return
    if watch.tick(database,mutex()): return
    if plan['at'] and now.strftime('%H:%M')>=plan['at'] and plan['last']!=str(now.date()):
        try: start(plan['quantity'],bool(plan['daily']),str(now.date()),bool(plan['only_new']),provider=plan['provider'])
        except HTTPException as e:
            if e.status_code!=409: raise


@asynccontextmanager
async def lifespan(app):
    init()
    store_cleanup.start()
    async def scheduler():
        while True:
            await asyncio.sleep(15)
            try:
                await asyncio.to_thread(tick)
                await asyncio.to_thread(scope.scheduled,'lowes')
            except Exception: logging.exception('Lowe’s 调度失败')
    task = asyncio.create_task(scheduler())
    yield
    task.cancel()


app = FastAPI(title='Lowe’s 买家页采集与选品',lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=['http://127.0.0.1:5173','http://localhost:5173'],
                   allow_methods=['GET','POST','PUT'],allow_headers=['Content-Type'])


routes=APIRouter()


@routes.post('/jobs')
def launch(req:Run):
    return start(req.quantity,req.daily,only_new=req.only_new,max_minutes=req.max_minutes,provider=req.provider)


@routes.post('/jobs/{job}/resume')
def resume(job:int):
    return restart_job(job,False)


def restart_job(job,automatic):
    if not mutex().acquire(False): raise HTTPException(409,'店铺有任务执行中')
    try:
        with database() as db:
            row=db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone()
            allowed=('等待补采','待续采') if automatic else ('中断','不完整','已暂停','待续采')
            if not row or not row['quantity'] or row['state'] not in allowed:
                raise HTTPException(409,'此任务不可续采')
            if row['plan_day'] and row['max_runs'] and row['runs']>=row['max_runs'] and not automatic:
                raise HTTPException(409,'今日计划启动次数已满')
            if row['daily'] and row['started'][:10]!=str(datetime.now().date()):
                raise HTTPException(409,'今日累计任务已跨日，请新建')
            if automatic and row['plan_day'] and row['max_runs'] and row['runs']>=row['max_runs']:
                db.execute("UPDATE jobs SET state='今日次数已满' WHERE id=?",(job,))
                mutex().release()
                return {'id':job}
            db.execute("UPDATE jobs SET runs=runs+1,deadline=? WHERE id=?",
                       (time.time()+row['max_minutes']*60 if row['max_minutes'] else 0,job))
            if not db.execute("UPDATE jobs SET state='采集中',message='正在恢复断点' WHERE id=? AND state=?",(job,row['state'])).rowcount:
                raise HTTPException(409,'任务状态已变化')
        threading.Thread(target=scope.worker(collect),args=(job,row['quantity'],row['daily']),daemon=True).start()
        return {'id':job}
    except Exception:
        mutex().release()
        raise


@routes.post('/jobs/{job}/pause')
def pause(job:int):
    with database() as db:
        if db.execute("UPDATE jobs SET state='已暂停',message='手动暂停' WHERE state IN ('等待补采','待续采') AND id=?",(job,)).rowcount:
            return
        if not db.execute("UPDATE jobs SET state='暂停中' WHERE id=? AND state='采集中'",(job,)).rowcount:
            raise HTTPException(409,'任务已结束')


@routes.put('/plan')
def plan(req:Plan):
    if req.daily and req.only_new: raise HTTPException(400,'新品任务请按本次新增数量执行')
    with database() as db:
        if not req.at:
            db.execute("UPDATE jobs SET state='已暂停',message='计划已停用' WHERE plan_day<>'' AND state IN ('待续采','等待补采')")
            db.execute("UPDATE jobs SET plan_day='' WHERE plan_day<>'' AND state='已暂停'")
        db.execute('UPDATE plan SET provider=?,at=?,quantity=?,daily=?,only_new=?,max_minutes=?,max_runs=?,interval_minutes=? WHERE id=1',
                   ('chrome',req.at,req.quantity,req.daily,req.only_new,req.max_minutes,req.max_runs,req.interval_minutes))
        if req.at:
            db.execute("UPDATE jobs SET max_minutes=?,max_runs=?,interval_minutes=? WHERE plan_day=? AND state IN ('采集中','等待补采','待续采')",
                       (req.max_minutes,req.max_runs,req.interval_minutes,str(datetime.now().date())))


@routes.put('/picks/{pid}')
def pick(pid:str, selected:bool):
    with database() as db:
        if not db.execute('SELECT 1 FROM observations WHERE pid=?',(pid,)).fetchone():
            raise HTTPException(404,'Lowe’s 商品不存在')
        db.execute('INSERT OR IGNORE INTO picks VALUES(?)' if selected else 'DELETE FROM picks WHERE pid=?',(pid,))


@routes.get('/status')
def status():
    with database() as db:
        return dict(hd_provider="chrome",cooldown=cooling('hd' if scope.hd() else 'lowes'),collection_limits=True,category=scope.category(),entry=source(db),splits=splits(db),split_ideas=splits(db,0),plan=dict(db.execute('SELECT * FROM plan').fetchone()),
                    watch=dict(db.execute('SELECT running,queued,message FROM watch_config').fetchone()),
                    watching=[r[0] for r in db.execute('SELECT pid FROM watchlist')],
                    today=len(today_ids(db,str(datetime.now().date()))),
                    jobs=[dict(r,quality=json.loads(r['quality'] or 'null')) if scope.hd() else dict(r) for r in db.execute("""SELECT j.*,
                      (SELECT count(*) FROM observations WHERE job=j.id) AS count
                      FROM jobs j ORDER BY id DESC LIMIT 50""")],
                    count=db.execute('SELECT count(DISTINCT pid) FROM observations').fetchone()[0],
                    picks=db.execute('SELECT count(DISTINCT sku) FROM giga_picks').fetchone()[0],
                    bookmarks=db.execute('SELECT count(*) FROM picks').fetchone()[0])


@routes.get('/selection')
def selection_report():
    from backend import lowes_selection as selection
    try:
        stock=selection.supply()
    except sqlite3.Error:
        raise HTTPException(503,'无法读取 GIGA 云仓库存，请检查本地同步数据')
    with database() as db:
        focus=watch.report(db)
        rules=watch.Rules(**focus['rules'])
        market=selection.Market(selection.catalog(db),stock,selection.platform_key())
        for item in focus['items']:
            sample=item['samples'][0] if item['samples'] else item
            item['market']=market.evaluate(item,rules,sample)
        return dict(peer_metrics=True,items=focus['items'],rules=focus['rules'],stock=len(stock),
                    library=selection.library(db,stock))


@routes.get('/watch')
def watch_status():
    with database() as db: return watch.report(db)


@routes.put('/watch/rules')
def watch_rules(req:watch.Rules):
    with database() as db:
        db.execute('UPDATE watch_config SET rules=?',(req.model_dump_json(),))


@routes.put('/watch/member/{pid}')
def watch_member(pid:str, selected:bool):
    with database() as db:
        if selected: watch.add(db,pid)
        else: db.execute('DELETE FROM watchlist WHERE pid=?',(pid,))
        # 手动移出的商品不再由热款榜单自动加回
        db.execute('DELETE FROM dismissed WHERE pid=?' if selected else 'INSERT OR IGNORE INTO dismissed VALUES(?)',(pid,))


@routes.post('/watch/fill')
def fill(limit:int=100):
    if not 1<=limit<=500: raise HTTPException(400,'范围为 1 至 500 件')
    candidates = [p for p in items() if watch.valid(p) and not p['picked']]
    with database() as db:
        rules=watch.Rules.model_validate_json(db.execute('SELECT rules FROM watch_config').fetchone()[0])
        current={r[0] for r in db.execute('SELECT pid FROM watchlist')}
        def rank(p):
            return (p['reviews']>=rules.reviews and p['rating']>=rules.rating,
                    p['reviews']>=rules.reviews,p['rating'],p['reviews'])
        ranked=sorted((p for p in candidates if p['id'] not in current),key=rank,reverse=True)
        platform=watch.selection.platform_key()
        market=watch.funnel.market_for(watch.selection.catalog(db),platform)
        chosen=watch.funnel.first_ready(ranked,market,rules,platform,scope.category(),limit)
        for p in chosen: watch.add(db,p['id'])
        added=len(chosen)
        return {'added':added}


@routes.post('/watch/run')
def run_watch():
    left=cooling('hd' if scope.hd() else 'lowes')
    if left: raise HTTPException(409,f'访问受限冷却中，约 {left//60+1} 分钟后再试')
    with database() as db:
        if not db.execute('UPDATE watch_config SET queued=1 WHERE running=0 AND queued=0').rowcount:
            raise HTTPException(409,'已在排队或监测中')
    watch.tick(database,mutex())


@routes.post('/watch/stop')
def stop_watch():
    with database() as db:
        db.execute("UPDATE watch_config SET queued=0,running=CASE WHEN running=1 THEN 2 ELSE running END,message='已请求停止'")


@routes.get('/items')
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


class Entry(BaseModel):
    url: str = Field('',max_length=1500)
    splits: list[str] | None = Field(None,max_length=60)


@routes.put('/entry')
def save_entry(req:Entry):
    active=scope.current.get()
    if not active: raise HTTPException(400,'浴室柜沿用原有类目入口')
    url=req.url.strip()
    if url==active.search: url=''
    active.validate(url)
    extra=None if req.splits is None else list(dict.fromkeys(u.strip() for u in req.splits if u.strip()))
    for u in extra or []: active.validate(u)
    with database() as db:
        if db.execute("SELECT 1 FROM jobs WHERE state IN ('采集中','暂停中','待续采','等待补采')").fetchone():
            raise HTTPException(409,'请先等待当前采集结束')
        if (url or active.search)!=source(db):
            db.execute("UPDATE jobs SET state='入口已变更' WHERE state IN ('已暂停','中断','不完整')")
            db.execute('UPDATE source SET url=? WHERE id=1',(url,))
        if extra is not None and extra!=splits(db):
            db.execute("UPDATE jobs SET state='入口已变更' WHERE state IN ('已暂停','中断','不完整')")
            db.execute('UPDATE entries SET enabled=0')
            for u in extra: db.execute('INSERT OR REPLACE INTO entries VALUES(?,1)',(u,))


app.include_router(routes)
app.include_router(routes,prefix='/categories',dependencies=[Depends(scope.dependency('lowes'))])
