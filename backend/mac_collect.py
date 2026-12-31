"""Directed SKU queue and size rotation settings for the Mac. The Mac syncs over the paired bridge."""
import json
import re
import sqlite3
import time
import uuid
from contextlib import closing
from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend import product_catalog
from backend.market_scope import DEFAULT

SIZES = (24, 30, 36, 48, 60, 72)
WAITING = '待领取'
RETRIES, RETRY_AFTER = 2, 1800     # 每轮里没采到的商品隔半小时补采，最多补两次


class Settings(BaseModel):
    rotate: bool = True
    sizes: list[Literal[24, 30, 36, 48, 60, 72]] = Field(list(SIZES), min_length=1, max_length=6)
    pages: int = Field(3, ge=1, le=3)      # 每小时轮换页数，Mac 端总额度另有上限
    depth: int = Field(12, ge=1, le=12)    # 每个尺寸最多翻到第几页


class Directed(BaseModel):
    """定时定向采集：指定编号每次都采，其余名额按标准从监测列表或商品库里挑。"""
    enabled: bool = False
    full: bool = True                                 # 每天把重点监测列表全部跑一轮；关掉才按下面的标准挑
    at: str = Field('09:00', pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    every: Literal[1, 2, 3, 7] = 1                    # 隔几天采一次
    limit: int = Field(12, ge=1, le=60)
    source: Literal['watch', 'catalog', 'none'] = 'watch'
    rating: float = Field(0, ge=0, le=5)
    reviews: int = Field(0, ge=0, le=1000000)
    low: float | None = Field(None, ge=0)
    high: float | None = Field(None, ge=0)
    widths: list[Literal[24, 30, 36, 48, 60, 72]] = Field([], max_length=6)
    fixed: list[str] = Field([], max_length=60)

    @model_validator(mode='after')
    def check(self):
        if self.low is not None and self.high is not None and self.low > self.high:
            raise ValueError('最低价不能高于最高价')
        if any(not re.fullmatch(r'\d{6,12}', p) for p in self.fixed):
            raise ValueError('指定编号须为 6 到 12 位数字')
        self.fixed = list(dict.fromkeys(self.fixed))
        self.widths = sorted(set(self.widths))
        return self


class Skus(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


class Cancel(BaseModel):
    pid: str


class Row(BaseModel):
    id: str = Field(pattern=r'^\d{6,12}$')
    ticket: str = Field(min_length=1, max_length=64)
    state: Literal['待采', '完成', '采不到']
    why: str = Field('', max_length=60)


class Status(BaseModel):
    model_config = ConfigDict(extra='ignore')
    left: int = 0
    hourly: int = 0
    waiting: int = 0
    next: str = Field('', max_length=60)
    progress: str = Field('', max_length=40)
    hold: str = Field('', max_length=60)
    pause_until: float = 0
    last: str = Field('', max_length=160)
    rest_until: float = 0
    rest_why: str = Field('', max_length=40)


class Sync(BaseModel):
    rows: list[Row] = Field([], max_length=20)
    status: Status


def parse(text):
    """每行或逗号、空格分隔的商品编号，也接受 HD 商品页网址。返回 (编号, 无法识别)。"""
    good, bad = [], []
    for part in re.split(r'[\s,，;；、]+', text.strip()):
        if not part:
            continue
        m = re.fullmatch(r'(?:https://www\.homedepot\.com/p/(?:[^/?#]+/)?)?(\d{6,12})/?(?:[?#].*)?', part)
        (good if m else bad).append(m[1] if m else part[:60])
    return list(dict.fromkeys(good)), bad


def setup(connect):
    with closing(connect()) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS mac_collect(id INTEGER PRIMARY KEY, body TEXT, actor TEXT, updated REAL);
        CREATE TABLE IF NOT EXISTS mac_collect_state(id INTEGER PRIMARY KEY, body TEXT, synced REAL);
        CREATE TABLE IF NOT EXISTS mac_skus(pid TEXT PRIMARY KEY, ticket TEXT, state TEXT, why TEXT,
            actor TEXT, added REAL, updated REAL);
        CREATE TABLE IF NOT EXISTS mac_directed(id INTEGER PRIMARY KEY, body TEXT, actor TEXT, updated REAL,
            last_day TEXT DEFAULT '', note TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS mac_round(id INTEGER PRIMARY KEY, started REAL, since REAL, manual INTEGER);
        CREATE TABLE IF NOT EXISTS mac_round_tries(pid TEXT PRIMARY KEY, n INTEGER);
        """)


def settings(db):
    row = db.execute('SELECT body FROM mac_collect WHERE id=1').fetchone()
    return Settings.model_validate_json(row[0]) if row else None


def directed(db):
    row = db.execute('SELECT body,last_day,note FROM mac_directed WHERE id=1').fetchone()
    return (Directed.model_validate_json(row[0]), row[1], row[2]) if row else (Directed(), '', '')


def due(cfg, last_day, now):
    """到点后当天可补采；隔天数按上次执行的日期算。"""
    return (cfg.enabled and now.strftime('%H:%M') >= cfg.at
            and (not last_day or (now.date()-date.fromisoformat(last_day)).days >= cfg.every))


def watched(root):
    """重点监测列表里的商品编号。"""
    if not (root/'data.db').exists():
        return set()
    with closing(sqlite3.connect((root/'data.db').as_uri()+'?mode=ro', uri=True)) as main:
        if not main.execute("SELECT 1 FROM sqlite_master WHERE name='competitor_focus_plans'").fetchone():
            return set()
        row = main.execute('SELECT members FROM competitor_focus_plans WHERE id=1').fetchone()
    return {p for p in json.loads(row[0]) if re.fullmatch(r'\d{6,12}', p)} if row else set()


def start_round(db, now, manual):
    """定时开始的一轮，当天已采过的算完成；手动开始的一轮全部重采。"""
    since = now if manual else datetime.combine(now.date(), datetime.min.time())
    db.execute('INSERT OR REPLACE INTO mac_round VALUES(1,?,?,?)', (now.timestamp(), since.timestamp(), int(manual)))
    db.execute('DELETE FROM mac_round_tries')


def round_state(root, db, cfg, now):
    """这一轮每个商品的去向。按当前监测列表算，所以中途加入的商品也会补上，移出的不再计入。"""
    row = db.execute('SELECT started,since,manual FROM mac_round WHERE id=1').fetchone()
    if not row:
        return None
    started, since, manual = row
    known = {p: (s, w, u) for p, s, w, u in db.execute('SELECT pid,state,why,updated FROM mac_skus')}
    tries = dict(db.execute('SELECT pid,n FROM mac_round_tries'))
    out = dict(started=started, manual=bool(manual), done=[], waiting=[], gone=[], failed=[], retry=[], todo=[], fresh=0)
    for pid in sorted(watched(root) | set(cfg.fixed), key=lambda p: (known[p][2] if p in known else 0, p)):
        state, why, updated = known.get(pid, ('', '', 0))
        if state in (WAITING, '待采'):
            kind = 'waiting'
        elif updated < since or not state:
            kind = 'todo'
        elif state == '完成':
            kind = 'done'
            out['fresh'] += updated >= started
        elif why == '商品不存在':
            kind = 'gone'
        elif tries.get(pid, 0) >= RETRIES:
            kind = 'failed'
        else:
            kind = 'retry'
        out[kind].append(pid)
    out['ready'] = [p for p in out['retry'] if now.timestamp()-known[p][2] >= RETRY_AFTER]
    return out


def round_summary(state, now):
    """页面显示用：各项数量和按本轮实际速度估算的完成时间。"""
    if not state:
        return None
    sizes = {k: len(state[k]) for k in ('done', 'gone', 'failed')}
    left = len(state['waiting'])+len(state['todo'])+len(state['retry'])
    passed = now.timestamp()-state['started']
    eta = now.timestamp()+passed/state['fresh']*left if left and state['fresh'] >= 10 else 0
    return dict(sizes, started=state['started'], left=left, total=left+sum(sizes.values()), eta=eta,
                missed=state['failed']+state['gone'], late=eta > state['started']+86400)


def advance(root, db, cfg, now):
    """把这一轮还没下单和该补采的商品排进队列。"""
    state = round_state(root, db, cfg, now)
    if not state or not cfg.full or not (cfg.enabled or state['manual']) or now.timestamp()-state['started'] > 86400:
        return 0
    for pid in state['ready']:
        db.execute('INSERT INTO mac_round_tries VALUES(?,1) ON CONFLICT(pid) DO UPDATE SET n=n+1', (pid,))
    return enqueue(db, state['todo']+state['ready'], '定时')


def choose(root, db, cfg):
    """返回 (本次要采的编号, 符合标准的总数)。久未定向采集的优先，其次评论多的。"""
    history = {p: (s, w, u) for p, s, w, u in db.execute('SELECT pid,state,why,updated FROM mac_skus')}
    pool = []
    if cfg.source != 'none':
        members = None
        if cfg.source == 'watch':
            members = watched(root)
        latest = {}
        for record in product_catalog.observations(root, 'hd', DEFAULT):
            item = product_catalog.product(*record)
            if item and (members is None or item['pid'] in members) and (
                    item['pid'] not in latest or latest[item['pid']]['seen'] <= item['seen']):
                latest[item['pid']] = item
        # 还没有观测记录的监测商品，只有没设标准时才会入选
        for pid in members or ():
            latest.setdefault(pid, dict(pid=pid, title='', price=None, rating=None, reviews=None))
        rows, _ = product_catalog.narrow([dict(r, brand=r.get('brand'), seen=r.get('seen', 0)) for r in latest.values()],
                                         True, {'width': {f'{w}″' for w in cfg.widths}} if cfg.widths else {},
                                         cfg.low, cfg.high, cfg.rating, 'reviews')
        pool = [r['pid'] for r in rows if (product_catalog.number(r['reviews']) or 0) >= cfg.reviews
                and re.fullmatch(r'\d{6,12}', r['pid']) and history.get(r['pid'], ('', ''))[1] != '商品不存在'
                and r['pid'] not in cfg.fixed]
        pool.sort(key=lambda p: history[p][2] if p in history else 0)
    every = cfg.fixed+pool
    return every[:cfg.limit], len(every)


def enqueue(db, pids, actor):
    """已在排队的不重复下单；采过的重新下单。返回新下单数。"""
    now = time.time()
    return sum(db.execute("""INSERT INTO mac_skus VALUES(?,?,?,'',?,?,?) ON CONFLICT(pid) DO UPDATE SET
        ticket=excluded.ticket,state=excluded.state,why='',actor=excluded.actor,added=excluded.added,
        updated=excluded.updated WHERE mac_skus.state NOT IN ('待领取','待采')""",
        (pid, uuid.uuid4().hex, WAITING, actor, now, now)).rowcount for pid in pids)


def run_due(connect, root, now):
    """Mac 来同步时顺带检查定时。筛选失败只记说明，下次同步再试，不影响同步本身。"""
    with closing(connect()) as db, db:
        cfg, last_day, _ = directed(db)
        if cfg.full:
            try:
                if due(cfg.model_copy(update=dict(every=1)), last_day, now) and db.execute(
                        'UPDATE mac_directed SET last_day=? WHERE id=1 AND last_day=?', (str(now.date()), last_day)).rowcount:
                    start_round(db, now, False)
                advance(root, db, cfg, now)
            except (sqlite3.Error, ValueError, TypeError) as exc:
                db.rollback()
                db.execute('UPDATE mac_directed SET note=? WHERE id=1', (f'{now:%m-%d %H:%M} 读取监测列表失败，稍后重试：{type(exc).__name__}',))
            else:
                db.execute("UPDATE mac_directed SET note='' WHERE id=1 AND note<>''")
            return
        if not due(cfg, last_day, now):
            return
        try:
            pids, total = choose(root, db, cfg)
        except (sqlite3.Error, ValueError, KeyError, TypeError) as exc:
            db.execute('UPDATE mac_directed SET note=? WHERE id=1', (f'{now:%m-%d %H:%M} 筛选失败，稍后重试：{type(exc).__name__}',))
            return
        # 先占住当天，再下单，两个请求同时到也只执行一次
        if db.execute('UPDATE mac_directed SET last_day=? WHERE id=1 AND last_day=?', (str(now.date()), last_day)).rowcount:
            n = enqueue(db, pids, '定时')
            db.execute('UPDATE mac_directed SET note=? WHERE id=1', (f'{now:%m-%d %H:%M} 定时下单 {n} 个，符合标准 {total} 个',))


def install_admin(app, folder, admin):
    def connect():
        return sqlite3.connect(folder/'bridge.db', timeout=5)
    setup(connect)

    @app.get('/team/mac-collect')
    def read(req: Request):
        admin(req)
        with closing(connect()) as db:
            state = db.execute('SELECT body,synced FROM mac_collect_state WHERE id=1').fetchone()
            rows = db.execute("""SELECT pid,state,why,actor,added,updated FROM mac_skus
                ORDER BY state NOT IN ('待领取','待采'),updated DESC,rowid LIMIT 300""").fetchall()
            saved = settings(db)
            cfg, _, note = directed(db)
            now = datetime.now()
            try:
                lap = round_summary(round_state(folder.parent, db, cfg, now), now) if cfg.full else None
            except (sqlite3.Error, ValueError, TypeError):
                lap = None
            return dict(round=lap, directed=cfg, directed_note=note, saved=bool(saved), settings=saved or Settings(), status=json.loads(state[0]) if state else None,
                        synced=state[1] if state else None,
                        skus=[dict(zip(('pid','state','why','actor','added','updated'), r)) for r in rows])

    @app.post('/team/mac-collect')
    def save(req: Request, data: Settings):
        actor = admin(req)
        data.sizes = sorted(set(data.sizes))
        with closing(connect()) as db, db:
            db.execute('INSERT OR REPLACE INTO mac_collect VALUES(1,?,?,?)', (data.model_dump_json(), actor, time.time()))
        return data

    @app.post('/team/mac-collect/skus')
    def add(req: Request, data: Skus):
        actor = admin(req)
        good, bad = parse(data.text)
        if bad:
            raise HTTPException(400, '无法识别的编号：'+'、'.join(bad[:5]))
        if not 1 <= len(good) <= 200:
            raise HTTPException(400, '每次请提交 1 到 200 个编号')
        with closing(connect()) as db, db:
            added = enqueue(db, good, actor)
        return dict(added=added, skipped=len(good)-added)

    @app.post('/team/mac-collect/directed')
    def save_directed(req: Request, data: Directed):
        actor = admin(req)
        if data.enabled and not data.full and data.source == 'none' and not data.fixed:
            raise HTTPException(400, '只采指定编号时，请先填写编号')
        with closing(connect()) as db, db:
            db.execute("""INSERT INTO mac_directed(id,body,actor,updated) VALUES(1,?,?,?)
                ON CONFLICT(id) DO UPDATE SET body=excluded.body,actor=excluded.actor,updated=excluded.updated""",
                (data.model_dump_json(), actor, time.time()))
        return data

    @app.post('/team/mac-collect/preview')
    def preview(req: Request, data: Directed):
        admin(req)
        if data.full:
            n = len(watched(folder.parent) | set(data.fixed))
            return dict(total=n, count=n)
        with closing(connect()) as db:
            pids, total = choose(folder.parent, db, data)
        return dict(total=total, count=len(pids))

    @app.post('/team/mac-collect/run')
    def run_now(req: Request, data: Directed):
        """按页面上的标准立即下单一次，不改定时。"""
        actor = admin(req)
        if data.full:
            if not watched(folder.parent) | set(data.fixed):
                raise HTTPException(400, '重点监测列表里还没有商品')
            now = datetime.now()
            with closing(connect()) as db, db:
                db.execute('BEGIN IMMEDIATE')
                start_round(db, now, True)
                added = advance(folder.parent, db, data, now)
                left = round_summary(round_state(folder.parent, db, data, now), now)['left']
            return dict(added=added, skipped=left-added)
        with closing(connect()) as db, db:
            pids, _ = choose(folder.parent, db, data)
            if not pids:
                raise HTTPException(400, '没有符合标准的商品')
            added = enqueue(db, pids, actor)
        return dict(added=added, skipped=len(pids)-added)

    @app.post('/team/mac-collect/cancel')
    def cancel(req: Request, data: Cancel):
        admin(req)
        with closing(connect()) as db, db:
            if not db.execute('DELETE FROM mac_skus WHERE pid=? AND state=?', (data.pid, WAITING)).rowcount:
                raise HTTPException(409, 'Mac 已领取，不能撤回')
        return dict(ok=True)


def install_bridge(app, connect, folder):
    setup(connect)

    @app.post('/v1/mac/sync')
    def sync(data: Sync):
        """Mac 上报 SKU 结果和进度，取回设置与新 SKU。回执丢失时重复下发，由 Mac 按 ticket 去重。"""
        run_due(connect, folder.parent, datetime.now())
        now = time.time()
        with closing(connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            for r in data.rows:
                if not db.execute('UPDATE mac_skus SET state=?,why=?,updated=? WHERE pid=? AND ticket=?',
                                  (r.state, r.why, now, r.id, r.ticket)).rowcount:
                    # 在 Mac 上直接加的 SKU 也显示出来；主机已有同编号的新单时不覆盖
                    db.execute("INSERT OR IGNORE INTO mac_skus VALUES(?,?,?,?,'Mac',?,?)",
                               (r.id, r.ticket, r.state, r.why, now, now))
            db.execute('INSERT OR REPLACE INTO mac_collect_state VALUES(1,?,?)', (data.status.model_dump_json(), now))
            saved = settings(db)
            fresh = db.execute('SELECT pid,ticket,actor FROM mac_skus WHERE state=? ORDER BY added,rowid LIMIT 200', (WAITING,)).fetchall()
        return dict(settings=saved, skus=[dict(id=p, ticket=t, first=a != '定时') for p, t, a in fresh])
