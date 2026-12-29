"""Store original HD trial bundles for review, separate from production."""
import hashlib
import json
import re
import time
from contextlib import closing

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

PATH = '/v1/hd-trials'
RESULT = '/v1/tasks/result'
LIMIT = 2 * 1024 * 1024
VERSION = 'pojo-hd-trial-v1'


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('Repeated JSON key')
    return obj


def invalid_number(value):
    raise ValueError('Non-finite number')


def index_records(db, key, rows):
    def values():
        seen = set()
        for n, row in enumerate(rows, 1):
            pid = next((str(row[k]).strip() for k in ('pid','product_id','productId','itemId','item_id','internet_number','id')
                        if isinstance(row.get(k),(str,int)) and str(row[k]).strip()), '')
            issue = 'missing_id' if not pid else 'duplicate_id' if pid in seen else ''
            seen.add(pid)
            yield key,n,pid,issue,json.dumps(row,ensure_ascii=True,allow_nan=False)
    db.executemany('INSERT INTO trial_items VALUES(?,?,?,?,?)',values())


def install(app, connect, state):
    with closing(connect()) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS hd_trials(
            ref TEXT PRIMARY KEY, sha TEXT UNIQUE NOT NULL, received REAL NOT NULL,
            total INTEGER NOT NULL, payload BLOB NOT NULL)""")

        db.execute("""CREATE TABLE IF NOT EXISTS trial_items(
            ref TEXT, seq INTEGER, pid TEXT, issue TEXT, body TEXT, PRIMARY KEY(ref,seq))""")
        db.execute("""CREATE TABLE IF NOT EXISTS pull_jobs(
            ref TEXT PRIMARY KEY, sha TEXT, size INTEGER, total INTEGER, claimed REAL)""")
        db.execute('BEGIN IMMEDIATE')
        for key,raw in db.execute('SELECT ref,payload FROM hd_trials t WHERE NOT EXISTS (SELECT 1 FROM trial_items i WHERE i.ref=t.ref)'):
            index_records(db,key,json.loads(raw.decode('utf-8-sig'))['records'])
        manifest = state/'expected-trials.json'
        if manifest.exists():
            for key,values in json.loads(manifest.read_text(encoding='utf-8-sig')).items():
                db.execute('INSERT OR IGNORE INTO pull_jobs VALUES(?,?,?,?,NULL)',(key,*values))

    @app.post('/v1/claim/cached-hd')
    def claim_cached():
        with closing(connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            job = db.execute("""SELECT ref,sha,size,total FROM pull_jobs j WHERE NOT EXISTS
                (SELECT 1 FROM hd_trials t WHERE t.ref=j.ref AND t.sha=j.sha) ORDER BY rowid LIMIT 1""").fetchone()
            if not job:
                return dict(task=None)
            db.execute('UPDATE pull_jobs SET claimed=? WHERE ref=?',(time.time(),job[0]))
            return dict(task='cached-hd',key=job[0],sha256=job[1],size=job[2],total=job[3])

    def receive(raw, key, claimed, schema, formal):
        if not re.fullmatch('[a-zA-Z0-9_-]{16,128}', key):
            raise HTTPException(400, 'Invalid Idempotency-Key')
        sha = hashlib.sha256(raw).hexdigest()
        if sha != claimed.lower():
            raise HTTPException(422, 'X-Content-SHA256 mismatch')
        try:
            obj = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique,
                             parse_constant=invalid_number)
        except (ValueError, RecursionError):
            raise HTTPException(422, 'Invalid JSON') from None
        rows = obj.get('records') if isinstance(obj,dict) else None
        if not isinstance(rows,list) or not 1 <= len(rows) <= 5000 or not all(
                isinstance(row,dict) and row for row in rows):
            raise HTTPException(422, 'Expected records array of nonempty objects')
        if (schema or obj.get('schema') or obj.get('schema_version') or obj.get('version')) != VERSION:
            raise HTTPException(422, 'Expected pojo-hd-trial-v1')
        if 'schema' in obj and obj['schema'] != VERSION:
            raise HTTPException(422, 'Conflicting schema')
        if formal:
            if not re.fullmatch(r'mac-hd-[0-9]{8}(?:-manual-[a-f0-9]{12})?-list',key):
                raise HTTPException(409,'Expected claimed task ref')
            required = dict(ref=key, node_id='mac-mini', platform='hd', category='bathroom-vanities',
                            mode='scheduled', schema=VERSION)
            if any(obj.get(k)!=v for k,v in required.items()):
                raise HTTPException(422,'Task metadata mismatch')
        manifest = state/'expected-trials.json'
        expected = json.loads(manifest.read_text(encoding='utf-8-sig')) if manifest.exists() else {}
        if key in expected and expected[key] != [sha,len(raw),len(rows)]:
            raise HTTPException(409, 'Expected bundle mismatch')
        with closing(connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            old = db.execute('SELECT ref,sha,received FROM hd_trials WHERE ref=? OR sha=?',
                             (key,sha)).fetchone()
            if old and old[:2] != (key,sha):
                raise HTTPException(409, 'Key or digest already bound to another upload')
            received = old[2] if old else time.time()
            if not old:
                if key.startswith('mac-hd-'):
                    if not db.execute("UPDATE mac_runs SET state='已回传' WHERE ref=? AND state='已领取' AND target>=?",(key,len(rows))).rowcount:
                        raise HTTPException(409,'No active plan job')
                index_records(db,key,rows)
                db.execute('INSERT INTO hd_trials VALUES(?,?,?,?,?)',
                           (key,sha,received,len(rows),raw))
        return dict(status='pending_review',idempotency_key=key,sha256=sha,
                    bytes=len(raw),record_count=len(rows),duplicate=bool(old),received=received)

    @app.post(RESULT)
    @app.post(PATH)
    async def upload(req: Request):
        h = req.headers
        if h.get('content-type','').split(';')[0].strip().lower() != 'application/json':
            raise HTTPException(415, 'Expected application/json')
        return await run_in_threadpool(receive, await req.body(), h.get('idempotency-key',''),
                                       h.get('x-content-sha256',''),h.get('x-pojo-schema',''),req.url.path==RESULT)
