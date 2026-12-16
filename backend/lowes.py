"""Lowe's buyer listings. No imports of the Home Depot app, DB or scheduler."""
import asyncio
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
from backend.ziniao_client import cli, nested

STORE = '27509020952222'
NAME = "LOWE'S1P-TOOLCAT"
ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / 'lowes.db'
CATEGORY = 'https://www.lowes.com/pl/bathroom-vanities-vanity-tops/bathroom-vanities/4294684461'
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
        db.execute('UPDATE plan SET quantity=pages*24 WHERE quantity IS NULL')
        if 'baseline' not in {r['name'] for r in db.execute('PRAGMA table_info(jobs)')}:
            db.execute('ALTER TABLE jobs ADD COLUMN baseline INTEGER DEFAULT 0')
        db.execute("UPDATE jobs SET state='中断',message='服务已重启，已保存完成页' WHERE state IN ('采集中','暂停中')")


def state(job, status, message):
    with database() as db:
        db.execute('UPDATE jobs SET state=?,message=? WHERE id=?',(status,message,job))


def paused(job):
    with database() as db:
        return db.execute('SELECT state FROM jobs WHERE id=?',(job,)).fetchone()[0] != '采集中'


def save(job, page, rows):
    with database() as db:
        db.executemany('INSERT OR REPLACE INTO observations VALUES(?,?,?)',
                       [(job,r['id'],json.dumps(r,ensure_ascii=False)) for r in rows])
        db.execute('UPDATE jobs SET done=? WHERE id=?',(page,job))


def today_ids(db, day):
    return {r[0] for r in db.execute("""SELECT DISTINCT pid FROM observations
        JOIN jobs ON jobs.id=observations.job WHERE substr(started,1,10)=?""",(day,))}


def collect(job, quantity, daily=False):
    session = None
    try:
        with database() as db:
            day = db.execute('SELECT started FROM jobs WHERE id=?',(job,)).fetchone()[0][:10]
            seen = today_ids(db,day) if daily else set()
            db.execute('UPDATE jobs SET baseline=? WHERE id=?',(len(seen),job))
        if len(seen)>=quantity:
            state(job,'完成','今日已达目标，无需重复采集')
            return
        session = nested(cli('session','start','--agent','codex','--model','gpt-6',
                             '--summary','Lowe’s 浴室柜买家页采集'),'cli_session_id')
        cli('store','open','--id',STORE,'--expected-name',NAME,'--session',session,
            '--request-timeout','90s',json_result=False)
        args = ('--store-id',STORE,'--session',session)
        target = None
        url = CATEGORY
        page = 0
        visited = set()
        while len(seen)<quantity:
            page += 1
            if paused(job): return
            if daily and str(datetime.now().date())!=day:
                raise ValueError('已跨日，停止本次采集')
            dest = ('--target-id',target) if target else ('--new-page',)
            # Reusing a tab can succeed with no JSON output. Verify the offset in the DOM below.
            visit = cli('page','visit',*args,*dest,'--url',url,'--wait-until','domcontentloaded',
                        '--timeout','45000',json_result=target is None)
            if target is None:
                target = nested(visit,'targetId')
            for attempt in range(5):
                if paused(job): return
                time.sleep(2)
                result = nested(cli('page','exec',*args,'--target-id',target,'--base64',SCRIPT),'result')
                if result.get('error'): raise ValueError(result['error'])
                if result.get('offset') != (page-1)*24: raise ValueError('分页位置不符，停止以免重复')
                fresh = {r['id'] for r in result['rows']} - seen
                if len(seen)+len(fresh)>=quantity or (len(result['rows'])>=24 and result.get('next')): break
            rows = result['rows']
            if not rows: raise ValueError('未读到商品，请检查买家页是否加载完成')
            fingerprint = frozenset(r['id'] for r in rows)
            if fingerprint in visited:
                raise ValueError('分页重复，已保留已采商品')
            visited.add(fingerprint)
            if paused(job): return
            if daily and str(datetime.now().date())!=day:
                raise ValueError('已跨日，停止本次采集')
            unique = {r['id']:r for r in rows if r['id'] not in seen}
            batch = list(unique.values())[:quantity-len(seen)]
            save(job,page,batch)
            seen.update(r['id'] for r in batch)
            if len(seen)>=quantity: break
            if not result.get('next'):
                state(job,'不完整',f'没有可确认的下一页，已达 {len(seen)}/{quantity}')
                return
            url = result['next']
            if url.split('?')[0]!=CATEGORY or parse_qs(urlsplit(url).query).get('offset')!=[str(page*24)]:
                raise ValueError('下一页超出浴室柜类目，已停止')
        state(job,'完成','')
    except Exception as exc:
        state(job,'中断',str(exc)[:280] if isinstance(exc,ValueError) else '紫鸟请求失败，请检查客户端和买家页面')
    finally:
        try:
            if paused(job):
                with database() as db:
                    db.execute("UPDATE jobs SET state='已暂停' WHERE id=? AND state='暂停中'",(job,))
            if session: cli('session','end',session,timeout=30,json_result=False)
        finally:
            guard.release()


class Run(BaseModel):
    quantity: int = Field(ge=1,le=100000)
    daily: bool = False


class Plan(Run):
    at: str = Field(pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$|^$')


def start(quantity, daily=False, day=None):
    if not guard.acquire(False): raise HTTPException(409,'Lowe’s 已有采集任务')
    try:
        with database() as db:
            if day:
                db.execute('UPDATE plan SET last=? WHERE id=1',(day,))
            job = db.execute("INSERT INTO jobs(started,quantity,daily,state) VALUES(?,?,?,'采集中')",
                             (datetime.now().isoformat(timespec='seconds'),quantity,daily)).lastrowid
        threading.Thread(target=collect,args=(job,quantity,daily),daemon=True).start()
        return {'id':job}
    except Exception:
        guard.release()
        raise


def tick():
    now = datetime.now()
    with database() as db:
        plan = db.execute('SELECT * FROM plan').fetchone()
    if plan['at'] and now.strftime('%H:%M')>=plan['at'] and plan['last']!=str(now.date()):
        try: start(plan['quantity'],bool(plan['daily']),str(now.date()))
        except HTTPException as e:
            if e.status_code!=409: raise


@asynccontextmanager
async def lifespan(app):
    init()
    async def scheduler():
        while True:
            await asyncio.sleep(15)
            await asyncio.to_thread(tick)
    task = asyncio.create_task(scheduler())
    yield
    task.cancel()


app = FastAPI(title='Lowe’s 买家页采集与选品',lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=['http://127.0.0.1:5173','http://localhost:5173'],
                   allow_methods=['GET','POST','PUT'],allow_headers=['Content-Type'])


@app.post('/jobs')
def launch(req:Run):
    return start(req.quantity,req.daily)


@app.post('/jobs/{job}/pause')
def pause(job:int):
    with database() as db:
        if not db.execute("UPDATE jobs SET state='暂停中' WHERE id=? AND state='采集中'",(job,)).rowcount:
            raise HTTPException(409,'任务已结束')


@app.put('/plan')
def plan(req:Plan):
    with database() as db:
        db.execute('UPDATE plan SET at=?,quantity=?,daily=? WHERE id=1',(req.at,req.quantity,req.daily))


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
                    today=len(today_ids(db,str(datetime.now().date()))),
                    jobs=[dict(r) for r in db.execute("""SELECT j.*,
                      (SELECT count(*) FROM observations WHERE job=j.id) AS count
                      FROM jobs j ORDER BY id DESC LIMIT 50""")],
                    count=db.execute('SELECT count(DISTINCT pid) FROM observations').fetchone()[0],
                    picks=db.execute('SELECT count(*) FROM picks').fetchone()[0])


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
