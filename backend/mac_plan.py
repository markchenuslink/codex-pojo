"""One scheduled HD bathroom vanity list job per server day. A worker polls over pinned TLS."""
import uuid
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field


class Plan(BaseModel):
    enabled: bool = False
    at: str = Field('09:00', pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    quantity: int = Field(24, ge=1, le=1000)
    minutes: int = Field(30, ge=1, le=180)
    only_new: bool = True


class Outcome(BaseModel):
    ref: str
    state: Literal['未启动','受限停止','无数据','失败','已暂停']


class BlockReport(BaseModel):
    ref: str = Field(pattern=r'^mac-hd-[0-9]{8}(?:-manual-[a-f0-9]{12})?-list$')
    platform: Literal['hd']
    reason: Literal['403','429','captcha','verification','cooldown','restricted']


def limits():
    # Compatibility fields for older nodes. Only the Mac knows its own state.
    return dict(cooldown_seconds=0, detail_budget=None)


def setup(connect):
    with closing(connect()) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS mac_plan(id INTEGER PRIMARY KEY, body TEXT, actor TEXT, updated REAL);
        CREATE TABLE IF NOT EXISTS mac_once(id INTEGER PRIMARY KEY, body TEXT, expires REAL, actor TEXT);
        CREATE TABLE IF NOT EXISTS mac_runs(ref TEXT PRIMARY KEY, started REAL, target INTEGER, state TEXT);
        CREATE TABLE IF NOT EXISTS mac_blocks(ref TEXT PRIMARY KEY, reason TEXT, reported REAL);
        CREATE TABLE IF NOT EXISTS mac_worker(id INTEGER PRIMARY KEY, heartbeat REAL, note TEXT);
        """)


def plan(db):
    row = db.execute('SELECT body FROM mac_plan WHERE id=1').fetchone()
    return Plan.model_validate_json(row[0]) if row else Plan()


def pending(db):
    return db.execute('SELECT body FROM mac_once WHERE id=1 AND expires>?',(time.time(),)).fetchone()


def running(db):
    return bool(db.execute("SELECT 1 FROM mac_runs WHERE state='已领取' AND started>?",(time.time()-10800,)).fetchone())


def install_admin(app, folder, admin):
    def connect():
        return sqlite3.connect(folder/'bridge.db')
    setup(connect)

    @app.get('/team/mac-plan')
    def read(req: Request):
        admin(req)
        with closing(connect()) as db:
            worker = db.execute('SELECT heartbeat,note FROM mac_worker WHERE id=1').fetchone()
            return dict(pending=bool(pending(db)),running=running(db),plan=plan(db),beat=worker[0] if worker else None,note=worker[1] if worker else '',
                        runs=[dict(ref=r[0],started=r[1],target=r[2],state=r[3]) for r in
                              db.execute('SELECT * FROM mac_runs ORDER BY started DESC LIMIT 100')])

    @app.post('/team/mac-plan/start')
    def start(req: Request, data: Plan):
        actor=admin(req)
        with closing(connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if pending(db) or running(db):
                raise HTTPException(409,'Mac 已有待领取或执行中的任务')
            worker=db.execute('SELECT heartbeat FROM mac_worker WHERE id=1').fetchone()
            if not worker or time.time()-worker[0]>=150:
                raise HTTPException(409,'Mac 采集程序离线，请连接后再启动')
            db.execute('INSERT OR REPLACE INTO mac_once VALUES(1,?,?,?)',
                       (data.model_dump_json(),time.time()+300,actor))
        return dict(pending=True)

    @app.post('/team/mac-plan')
    def save(req: Request, data: Plan):
        actor = admin(req)
        with closing(connect()) as db, db:
            db.execute('INSERT OR REPLACE INTO mac_plan VALUES(1,?,?,?)',
                       (data.model_dump_json(),actor,time.time()))
        return data


def install_bridge(app, connect):
    setup(connect)

    @app.post('/v1/mac/beat')
    def active():
        with closing(connect()) as db, db:
            db.execute("UPDATE mac_worker SET heartbeat=?,note='采集中' WHERE id=1",(time.time(),))
        info=limits()
        return dict(ok=True,stop=False,**info)

    @app.post('/v1/tasks/claim')
    @app.post('/v1/mac/poll')
    def poll():
        with closing(connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            now=datetime.now()
            once=pending(db)
            cfg=Plan.model_validate_json(once[0]) if once else plan(db)
            ref='mac-hd-'+now.strftime('%Y%m%d')
            if once:
                ref+='-manual-'+uuid.uuid4().hex[:12]
            ref+='-list'
            note=''
            if running(db):
                note='已有执行中的任务'
            elif not once and not cfg.enabled:
                note='计划已停用'
            elif not once and now.strftime('%H:%M') < cfg.at:
                note='等待执行时间'
            elif not db.execute("INSERT OR IGNORE INTO mac_runs VALUES(?,?,?,'已领取')",
                                (ref,time.time(),cfg.quantity)).rowcount:
                note='今日任务已领取'
            elif once:
                db.execute('DELETE FROM mac_once')
            db.execute('INSERT OR REPLACE INTO mac_worker VALUES(1,?,?)',(time.time(),note or '已领取'))
            db.execute('UPDATE bridge SET beat=? WHERE id=1',(time.time(),))
        if note:
            return dict(task=None,note=note,list_allowance=0,**limits())
        return dict(task='hd-list',ref=ref,plan=cfg,platform='hd',category='bathroom-vanities',
                    list_allowance=cfg.quantity,**limits())

    @app.post('/v1/blocks')
    def report_block(event: BlockReport):
        with closing(connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            old=db.execute('SELECT reason FROM mac_blocks WHERE ref=?',(event.ref,)).fetchone()
            if not old:
                if not db.execute("UPDATE mac_runs SET state='受限停止' WHERE ref=? AND state='已领取'",
                                  (event.ref,)).rowcount:
                    raise HTTPException(409,'No active task')
                db.execute('INSERT INTO mac_blocks VALUES(?,?,?)',(event.ref,event.reason,time.time()))
        return dict(ok=True,duplicate=bool(old),**limits())

    @app.post('/v1/mac/outcome')
    def outcome(info: Outcome):
        if info.state=='受限停止':
            return report_block(BlockReport(ref=info.ref,platform='hd',reason='restricted'))
        with closing(connect()) as db, db:
            if db.execute("SELECT 1 FROM mac_runs WHERE ref=? AND state=?",(info.ref,info.state)).fetchone():
                return dict(ok=True)
            if not db.execute("UPDATE mac_runs SET state=? WHERE ref=? AND state='已领取'",
                              (info.state,info.ref)).rowcount:
                raise HTTPException(409,'Not pending')
        return dict(ok=True)
