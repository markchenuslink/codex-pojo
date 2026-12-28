"""One HD bathroom vanity list job per server day. A worker polls over pinned TLS."""
import json
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from typing import Literal

import requests
from fastapi import HTTPException, Request
from pydantic import BaseModel, Field


class Plan(BaseModel):
    enabled: bool = False
    at: str = Field('09:00', pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    quantity: int = Field(24, ge=1, le=500)
    minutes: int = Field(30, ge=1, le=180)
    only_new: bool = True


class Outcome(BaseModel):
    ref: str
    state: Literal['未启动','受限停止','无数据','失败','已暂停']


def setup(connect):
    with closing(connect()) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS mac_plan(id INTEGER PRIMARY KEY, body TEXT, actor TEXT, updated REAL);
        CREATE TABLE IF NOT EXISTS mac_runs(ref TEXT PRIMARY KEY, started REAL, target INTEGER, state TEXT);
        CREATE TABLE IF NOT EXISTS mac_worker(id INTEGER PRIMARY KEY, heartbeat REAL, note TEXT);
        """)


def plan(db):
    row = db.execute('SELECT body FROM mac_plan WHERE id=1').fetchone()
    return Plan.model_validate_json(row[0]) if row else Plan()


def install_admin(app, folder, admin):
    def connect():
        return sqlite3.connect(folder/'bridge.db')
    setup(connect)

    @app.get('/team/mac-plan')
    def read(req: Request):
        admin(req)
        with closing(connect()) as db:
            worker = db.execute('SELECT heartbeat,note FROM mac_worker WHERE id=1').fetchone()
            return dict(plan=plan(db),beat=worker[0] if worker else None,note=worker[1] if worker else '',
                        runs=[dict(ref=r[0],started=r[1],target=r[2],state=r[3]) for r in
                              db.execute('SELECT * FROM mac_runs ORDER BY started DESC LIMIT 100')])

    @app.post('/team/mac-plan')
    def save(req: Request, data: Plan):
        actor = admin(req)
        with closing(connect()) as db, db:
            db.execute('INSERT OR REPLACE INTO mac_plan VALUES(1,?,?,?)',
                       (data.model_dump_json(),actor,time.time()))
        return data


def central_gate():
    from backend import pacing
    from backend.chrome_reader import cooling
    if cooling('hd') or pacing.status('hd')['blocked']:
        return 'HD 访问受限，等待恢复'
    try:
        with requests.Session() as client:
            client.trust_env=False
            res=client.get('http://127.0.0.1:8000/api/hd/status',timeout=10)
            res.raise_for_status()
            s=res.json()
            if s['plan'].get('at'):
                return 'Windows 同类计划已启用'
            if s.get('cooldown') or (s.get('daily_new') or {}).get('hold'):
                return 'HD 冷却或等待人工确认'
            if s['watch']['running'] or any(j['state'] in ('采集中','暂停中') for j in s['jobs']):
                return 'Windows 正在采集'
    except (requests.RequestException,ValueError,KeyError,TypeError):
        return '无法核实 Windows 采集状态'
    return ''


def install_bridge(app, connect):
    setup(connect)

    @app.post('/v1/mac/beat')
    def active():
        with closing(connect()) as db, db:
            db.execute("UPDATE mac_worker SET heartbeat=?,note='采集中' WHERE id=1",(time.time(),))
        return dict(ok=True)

    @app.post('/v1/mac/poll')
    def poll():
        now=datetime.now()
        ref='mac-hd-'+now.strftime('%Y%m%d')+'-list'
        with closing(connect()) as db:
            cfg=plan(db)
            exists=db.execute('SELECT 1 FROM mac_runs WHERE ref=?',(ref,)).fetchone()
        if not cfg.enabled:
            note='计划已停用'
        elif exists:
            note='今日任务已领取'
        elif now.strftime('%H:%M') < cfg.at:
            note='等待执行时间'
        else:
            note=central_gate()
        with closing(connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if plan(db)!=cfg or datetime.now().date()!=now.date():
                note='计划已变化，等待下次检查'
            if not note:
                if not db.execute("INSERT OR IGNORE INTO mac_runs VALUES(?,?,?,'已领取')",
                                  (ref,time.time(),cfg.quantity)).rowcount:
                    note='今日任务已领取'
            db.execute('INSERT OR REPLACE INTO mac_worker VALUES(1,?,?)',(time.time(),note or '已领取'))
            db.execute('UPDATE bridge SET beat=? WHERE id=1',(time.time(),))
        return dict(task=None,note=note) if note else dict(task='hd-list',ref=ref,plan=cfg)

    @app.post('/v1/mac/outcome')
    def outcome(info: Outcome):
        with closing(connect()) as db, db:
            if db.execute("SELECT 1 FROM mac_runs WHERE ref=? AND state=?",(info.ref,info.state)).fetchone():
                return dict(ok=True)
            if not db.execute("UPDATE mac_runs SET state=? WHERE ref=? AND state='已领取'",
                              (info.state,info.ref)).rowcount:
                raise HTTPException(409,'Not pending')
        if info.state=='受限停止':
            from backend.chrome_reader import block, cooling
            from backend import pacing
            if not cooling('hd'):
                block('hd')
            pacing.denied('hd')
        return dict(ok=True)
