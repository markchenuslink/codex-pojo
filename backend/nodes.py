"""Admin-only diagnostics for locally provisioned Tailscale peers."""
from datetime import datetime
import hashlib
import ipaddress
import json
import re
import secrets
import sqlite3
import subprocess
import time
from contextlib import closing
from pathlib import Path

from fastapi import HTTPException, Request
from backend.node_bridge import summary

SCHEMA = """
CREATE TABLE IF NOT EXISTS node_state(id TEXT PRIMARY KEY, enabled INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS node_events(
    seq INTEGER PRIMARY KEY, node TEXT, actor TEXT, started REAL,
    action TEXT, result TEXT, size INTEGER, ms INTEGER);
CREATE INDEX IF NOT EXISTS node_history ON node_events(node,seq);
"""


def peers(path):
    if not path.exists():
        return {}
    items = json.loads(path.read_text(encoding='utf-8-sig'))
    for key, item in items.items():
        if not (re.fullmatch('[a-z0-9-]{1,40}', key)
                and re.fullmatch('[A-Za-z_][A-Za-z0-9_.-]*', item['user'])
                and ipaddress.ip_address(item['ip']) in ipaddress.ip_network('100.64.0.0/10')):
            raise HTTPException(500, '请检查本机节点配置')
    return items


def verify(peer, data):
    identity = Path.home()/'.ssh'/'pojo-mac'/'bridge'
    if not identity.is_file():
        return '未配置专用密钥'
    args = ['ssh', '-F', 'none', '-T', '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes',
            '-o', 'StrictHostKeyChecking=yes', '-o', 'ConnectTimeout=6', '-i', str(identity),
            peer['user']+'@'+peer['ip'], '/usr/bin/shasum -a 256']
    try:
        proc = subprocess.run(args, input=data, capture_output=True, timeout=15)
    except subprocess.TimeoutExpired:
        return '连接超时'
    except OSError:
        return '无法启动 SSH'
    if proc.returncode:
        if b'Permission denied' in proc.stderr:
            return 'SSH 授权失败'
        if b'Host key verification failed' in proc.stderr:
            return '主机指纹未通过验证'
        return '连接失败，请检查 Tailscale 和 SSH'
    expected = hashlib.sha256(data).hexdigest().encode()
    return '通过' if proc.stdout.split() == [expected, b'-'] else '校验不一致'





def compare_trials(path, items):
    """Read-only comparison to latest HD observation per product, including monitoring."""
    if not path.is_file():
        return
    wanted = {i['pid'] for i in items}
    latest={}
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        for created,raw in db.execute("SELECT created_at,data FROM competitor_captures WHERE giga_category=? ORDER BY id",('Bathroom Vanities',)):
            for product in json.loads(raw):
                pid=str(product.get('product_id',''))
                if pid not in wanted:
                    continue
                stamp=datetime.fromisoformat(product.get('captured_at') or created).timestamp()
                if pid not in latest or stamp>=latest[pid][0]:
                    latest[pid]=(stamp,product)
    for item in items:
        current=json.loads(item['body'])
        old=latest.get(item['pid'])
        if item['issue']:
            item['comparison']='编号异常'
        elif not old:
            item['comparison']='库中未见'
        else:
            item['previous']=old[0]
            diff={}
            for k in ('price','reviews','rating'):
                a,b=old[1].get(k),current.get(k)
                if a!=b:
                    diff[k]=[a,b]
            item['changes']=diff
            item['comparison']='指标有差异' if diff else '指标一致'


def install(app, config, connect, admin, audit):
    with closing(connect()) as db:
        db.executescript(SCHEMA)

    def expire(db):
        db.execute("UPDATE node_events SET result='执行中断' WHERE result='执行中' AND started<?",
                   (time.time()-45,))

    @app.get('/team/hd-trials')
    def trial_records(req: Request, ref: str='', page: int=1, all_rows: bool=False):
        admin(req)
        path = config.parent/'bridge.db'
        if not path.is_file():
            return dict(batches=[],items=[])
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            db.row_factory = sqlite3.Row
            batches = db.execute("""
                SELECT ref, total, claimed, received, sha,
                  (SELECT count(*) FROM trial_items i WHERE i.ref=b.ref) indexed_count,
                  (SELECT count(*) FROM trial_items i WHERE i.ref=b.ref AND i.issue!='') flagged
                FROM (
                  SELECT j.ref,j.total,j.claimed,t.received,j.sha FROM pull_jobs j
                  LEFT JOIN hd_trials t ON t.ref=j.ref AND t.sha=j.sha
                  UNION ALL SELECT ref,total,NULL,received,sha FROM hd_trials
                  WHERE ref NOT IN (SELECT ref FROM pull_jobs)
                ) b ORDER BY received IS NULL DESC,received DESC LIMIT 100
            """).fetchall()
            selected = ref or (batches[0]['ref'] if batches else '')
            items = db.execute("""SELECT seq,pid,issue,body FROM trial_items
                                  WHERE ref=? ORDER BY seq LIMIT ? OFFSET ?""",
                               (selected,5000 if all_rows else 20,20*max(0,min(249,page-1)))).fetchall()
            result=[]
            for batch in batches:
                row=db.execute('SELECT payload FROM hd_trials WHERE ref=?',(batch['ref'],)).fetchone()
                try:
                    data=json.loads(row[0]) if row else {}
                except (ValueError,TypeError):
                    data={}
                def picks(name):
                    return [str(x.get('product_id')) for x in (data.get(name) or []) if isinstance(x,dict)] if isinstance(data.get(name),list) else []
                result.append(dict(batch,category=data.get('category'),collected=data.get('collected_at'),
                                   young=picks('young_picks'),hot=picks('hot_picks'),blocked=data.get('blocked')))
            records=[dict(i) for i in items]
            if all_rows and records:
                try:
                    compare_trials(config.parent.parent/'data.db',records)
                except (sqlite3.Error,ValueError,TypeError,AttributeError):
                    records=[dict(i) for i in items]
            return dict(batches=result,items=records)

    @app.get('/team/nodes')
    def nodes(req: Request):
        admin(req)
        items = peers(config)
        with closing(connect()) as db, db:
            expire(db)
            states = dict(db.execute('SELECT id,enabled FROM node_state'))
            output = []
            for key, peer in items.items():
                last = db.execute("SELECT * FROM node_events WHERE node=? AND action IN ('ping','verify') ORDER BY seq DESC LIMIT 1", (key,)).fetchone()
                output.append(dict(id=key, bridge=summary(config.parent) if key=='mac-mini' else {}, name=peer['name'], ip=peer['ip'],
                                   enabled=bool(states.get(key, 1)), last=dict(last) if last else None))
            logs = [dict(row) for row in db.execute('SELECT * FROM node_events ORDER BY seq DESC LIMIT 100')]
        return dict(nodes=output, logs=logs)

    @app.post('/team/nodes/{key}/{action}')
    def dispatch(req: Request, key: str, action: str):
        actor = admin(req)
        peer = peers(config).get(key)
        if not peer or action not in ('enable','disable','ping','verify'):
            raise HTTPException(404, '节点或任务不存在')
        toggle = action in ('enable','disable')
        size = 0 if toggle else (32 if action == 'ping' else 65536)
        with closing(connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            expire(db)
            if db.execute("SELECT 1 FROM node_events WHERE node=? AND result='执行中'", (key,)).fetchone():
                raise HTTPException(409, '节点正在执行检测，请稍后再试')
            if toggle:
                db.execute('INSERT OR REPLACE INTO node_state VALUES(?,?)', (key, action == 'enable'))
            elif db.execute('SELECT 1 FROM node_state WHERE id=? AND enabled=0', (key,)).fetchone():
                raise HTTPException(409, '节点已停用')
            result = '完成' if toggle else '执行中'
            seq = db.execute('INSERT INTO node_events(node,actor,started,action,result,size) VALUES(?,?,?,?,?,?)',
                             (key,actor,time.time(),action,result,size)).lastrowid
            audit(db,actor,req.client.host,'节点 '+key+' '+action,200 if toggle else 202)
        if not toggle:
            start = time.monotonic()
            result = verify(peer, secrets.token_bytes(size))
            with closing(connect()) as db, db:
                db.execute('UPDATE node_events SET result=?,ms=? WHERE seq=?',
                           (result,round(1000*(time.monotonic()-start)),seq))
        return dict(result=result)
