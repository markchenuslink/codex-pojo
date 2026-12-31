"""Paired HTTPS bridge for HD list jobs and staged results."""
import hashlib
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

from backend.team_start import certificate
from backend import hd_trials

STATE = Path(__file__).resolve().parents[1]/'.team'
PORT = 8743
TASK = 'acceptance-v1'


class Sample(BaseModel):
    model_config = ConfigDict(extra='forbid')
    task: Literal['acceptance-v1']
    pid: Literal['MOCK-001']
    price_cents: Literal[1234]
    receipt: str = Field(pattern='^[a-f0-9]{32}$')


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def summary(state):
    path = state/'bridge.db'
    if not path.exists():
        return {}
    with closing(sqlite3.connect(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bridge'").fetchone():
            return {}
        row = db.execute('SELECT token IS NOT NULL,beat,done FROM bridge WHERE id=1').fetchone()
        return dict(paired=bool(row[0]),beat=row[1],done=row[2])


def create(state, peer):
    app = FastAPI(openapi_url=None)
    with closing(sqlite3.connect(state/'accounts.db')) as accounts:
        accounts.execute('CREATE TABLE IF NOT EXISTS node_state(id TEXT PRIMARY KEY, enabled INTEGER DEFAULT 1)')

    def connect():
        return sqlite3.connect(state/'bridge.db', timeout=5)
    with closing(connect()) as db, db:
        db.execute('''CREATE TABLE IF NOT EXISTS bridge(
            id INTEGER PRIMARY KEY, token TEXT, expires REAL, beat REAL,
            receipt TEXT, done REAL, sample TEXT)''')
        db.execute('INSERT OR IGNORE INTO bridge(id,expires) VALUES(1,?)',(time.time()+86400,))

    from backend import mac_collect, mac_plan
    mac_plan.install_bridge(app,connect)
    mac_collect.install_bridge(app,connect,state)
    hd_trials.install(app,connect,state)

    def enabled():
        with closing(sqlite3.connect((state/'accounts.db').as_uri()+'?mode=ro',uri=True)) as db:
            row = db.execute("SELECT enabled FROM node_state WHERE id='mac-mini'").fetchone()
            return row is None or bool(row[0])

    @app.middleware('http')
    async def guard(req: Request, call_next):
        if req.client.host != peer or req.method != 'POST':
            return Response(status_code=403)
        length = req.headers.get('content-length','')
        limit = hd_trials.LIMIT if req.url.path in (hd_trials.PATH, hd_trials.RESULT) else 4096
        if 'transfer-encoding' in req.headers or not length.isdigit() or len(length)>10 or int(length)>limit:
            return Response(status_code=413)
        if not enabled():
            return Response(status_code=403)
        if req.url.path != '/v1/pair':
            with closing(connect()) as db:
                token = db.execute('SELECT token FROM bridge WHERE id=1').fetchone()[0]
            auth = req.headers.get('authorization','')
            if not token or not auth.startswith('Bearer ') or not secrets.compare_digest(token,digest(auth[7:])):
                return Response(status_code=401)
        res = await call_next(req)
        res.headers['Cache-Control']='no-store'
        return res

    @app.post('/v1/pair')
    def pair():
        token = secrets.token_urlsafe(32)
        with closing(connect()) as db, db:
            if not db.execute('UPDATE bridge SET token=? WHERE id=1 AND token IS NULL AND expires>?',
                              (digest(token),time.time())).rowcount:
                raise HTTPException(409,'Already paired or enrollment expired')
        return dict(POJO_NODE_TOKEN=token)

    @app.post('/v1/heartbeat')
    def heartbeat():
        now = time.time()
        with closing(connect()) as db, db:
            db.execute('UPDATE bridge SET beat=? WHERE id=1',(now,))
        return dict(node='mac-mini',mode='simulation',beat=now)

    @app.post('/v1/claim/{scenario}')
    def claim(scenario: Literal['disabled','cooldown','mock']):
        if not enabled() or scenario=='disabled':
            raise HTTPException(403,'simulated disabled')
        if scenario=='cooldown':
            raise HTTPException(423,'simulated cooldown')
        with closing(connect()) as db, db:
            db.execute('UPDATE bridge SET receipt=COALESCE(receipt,?) WHERE id=1',(secrets.token_hex(16),))
            receipt = db.execute('SELECT receipt FROM bridge WHERE id=1').fetchone()[0]
        return dict(task=TASK,receipt=receipt,prompt='仅回传模拟商品 MOCK-001，价格 1234 美分，禁止访问网站。')

    @app.post('/v1/result')
    def result(sample: Sample):
        with closing(connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            receipt,done = db.execute('SELECT receipt,done FROM bridge WHERE id=1').fetchone()
            if sample.receipt != receipt:
                raise HTTPException(409,'Invalid receipt')
            if not done:
                db.execute('UPDATE bridge SET done=?,sample=? WHERE id=1',(time.time(),sample.model_dump_json()))
        return dict(duplicate=bool(done),count=1)

    @app.post('/v1/status')
    def status():
        return summary(state)
    return app


def background_log():
    """由计划任务用 pythonw 启动时没有窗口，输出写到 .team/bridge.log。"""
    import sys
    if sys.stdout is None:
        path = STATE/'bridge.log'
        big = path.exists() and path.stat().st_size > 1_000_000
        sys.stdout = sys.stderr = path.open('w' if big else 'a', encoding='utf8', buffering=1)


def occupied(host, port=PORT):
    import socket
    with socket.socket() as sock:
        sock.settimeout(2)
        return sock.connect_ex((host, port)) == 0


if __name__=='__main__':
    import json
    background_log()
    host = (STATE/'bridge-host.txt').read_text().strip()
    if occupied(host):    # 计划任务每分钟检查一次，已在运行就直接结束
        raise SystemExit(0)
    print(time.strftime('%m-%d %H:%M:%S'), 'node_bridge 启动', flush=True)
    peer = json.loads((STATE/'nodes.json').read_text(encoding='utf-8-sig'))['mac-mini']['ip']
    cert,key = certificate(host)
    uvicorn.run(create(STATE,peer),host=host,port=PORT,ssl_certfile=cert,ssl_keyfile=key,
                proxy_headers=False,access_log=False)
