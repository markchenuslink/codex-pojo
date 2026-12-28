"""Store original HD trial bundles for review, separate from production."""
import hashlib
import json
import re
import time
from contextlib import closing

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

PATH = '/v1/hd-trials'
LIMIT = 2 * 1024 * 1024
VERSION = 'pojo-hd-trial-v1'


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('Repeated JSON key')
    return obj


def invalid_number(value):
    raise ValueError('Non-finite number')


def install(app, connect, state):
    with closing(connect()) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS hd_trials(
            ref TEXT PRIMARY KEY, sha TEXT UNIQUE NOT NULL, received REAL NOT NULL,
            total INTEGER NOT NULL, payload BLOB NOT NULL)""")

    def receive(raw, key, claimed, schema):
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
                db.execute('INSERT INTO hd_trials VALUES(?,?,?,?,?)',
                           (key,sha,received,len(rows),raw))
        return dict(status='pending_review',idempotency_key=key,sha256=sha,
                    bytes=len(raw),record_count=len(rows),duplicate=bool(old),received=received)

    @app.post(PATH)
    async def upload(req: Request):
        h = req.headers
        if h.get('content-type','').split(';')[0].strip().lower() != 'application/json':
            raise HTTPException(415, 'Expected application/json')
        return await run_in_threadpool(receive, await req.body(), h.get('idempotency-key',''),
                                       h.get('x-content-sha256',''),h.get('x-pojo-schema',''))
