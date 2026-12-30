"""Directed SKU queue and size rotation settings for the Mac. The Mac syncs over the paired bridge."""
import json
import re
import sqlite3
import time
import uuid
from contextlib import closing
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

SIZES = (24, 30, 36, 48, 60, 72)
WAITING = '待领取'


class Settings(BaseModel):
    rotate: bool = True
    sizes: list[Literal[24, 30, 36, 48, 60, 72]] = Field(list(SIZES), min_length=1, max_length=6)
    pages: int = Field(3, ge=1, le=3)      # 每小时轮换页数，Mac 端总额度另有上限
    depth: int = Field(12, ge=1, le=12)    # 每个尺寸最多翻到第几页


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
        """)


def settings(db):
    row = db.execute('SELECT body FROM mac_collect WHERE id=1').fetchone()
    return Settings.model_validate_json(row[0]) if row else None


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
            return dict(saved=bool(saved), settings=saved or Settings(), status=json.loads(state[0]) if state else None,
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
        now, added = time.time(), 0
        with closing(connect()) as db, db:
            for pid in good:
                # 已在排队的不重复下单；采过的重新下单
                added += db.execute("""INSERT INTO mac_skus VALUES(?,?,?,'',?,?,?) ON CONFLICT(pid) DO UPDATE SET
                    ticket=excluded.ticket,state=excluded.state,why='',actor=excluded.actor,added=excluded.added,
                    updated=excluded.updated WHERE mac_skus.state NOT IN ('待领取','待采')""",
                    (pid, uuid.uuid4().hex, WAITING, actor, now, now)).rowcount
        return dict(added=added, skipped=len(good)-added)

    @app.post('/team/mac-collect/cancel')
    def cancel(req: Request, data: Cancel):
        admin(req)
        with closing(connect()) as db, db:
            if not db.execute('DELETE FROM mac_skus WHERE pid=? AND state=?', (data.pid, WAITING)).rowcount:
                raise HTTPException(409, 'Mac 已领取，不能撤回')
        return dict(ok=True)


def install_bridge(app, connect):
    setup(connect)

    @app.post('/v1/mac/sync')
    def sync(data: Sync):
        """Mac 上报 SKU 结果和进度，取回设置与新 SKU。回执丢失时重复下发，由 Mac 按 ticket 去重。"""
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
            fresh = db.execute('SELECT pid,ticket FROM mac_skus WHERE state=? ORDER BY added,rowid LIMIT 200', (WAITING,)).fetchall()
        return dict(settings=saved, skus=[dict(id=p, ticket=t) for p, t in fresh])
