"""Single-process HTTPS gateway for the two existing loopback services."""
import asyncio
import hashlib
import ipaddress
import re
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import requests
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / '.team'
DB = STATE / 'accounts.db'
COOKIE = '__Host-giga'
ROLES = ('admin', 'operator', 'viewer')


def connect():
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    return db


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def password_hash(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 600000)


def audit(db, name, ip, action, status):
    db.execute("INSERT INTO audit VALUES(datetime('now','localtime'),?,?,?,?)",
               (name, ip, action, status))


def current(request):
    with closing(connect()) as db:
        return db.execute("""SELECT name,role FROM accounts JOIN sessions USING(name)
            WHERE token=? AND expires>? AND enabled=1""",
            (digest(request.cookies.get(COOKIE, '')), time.time())).fetchone()


class Login(BaseModel):
    name: str = Field(pattern=r'^[a-zA-Z0-9_.\-一-龥]{1,32}$')
    password: str = Field(max_length=128)


class Member(Login):
    role: str
    enabled: bool
    create: bool


def allowed(role, method, path):
    if role == 'admin':
        return True
    if method == 'GET':
        return path != '/api/export/listings.csv' or role == 'operator'
    if role != 'operator':
        return False
    if method == 'POST':
        return bool(re.fullmatch(
            r'/api/(selection/run|agent/(decide|verdict)|listings(/\d+/(generate|review))?|'
            r'competitors/(category-runs|captures(/\d+/(pause|resume))?)|'
            r'sheets/(import|images|fields|xlsx|templates/(list|preview)|'
            r'review/(settings|queue|progress|export|generate|identify|ocr)))|'
            r'(/api/hd|/lowes)(/categories)?/(jobs(/\d+/(pause|resume))?|watch/(fill|run|stop))', path))
    return method == 'PUT' and bool(re.fullmatch(
        r'/api/listings/\d+|(/api/hd|/lowes)(/categories)?/(picks|watch/member)/[^/]+', path))


def forward(method, path, query, content_type, body):
    port = 8002 if path.startswith('/lowes/') else 8000
    route = path.removeprefix('/lowes')
    with requests.Session() as client:
        client.trust_env = False
        r = client.request(method, f'http://127.0.0.1:{port}{route}', params=query,
                           data=body, headers={'Content-Type': content_type},
                           allow_redirects=False, timeout=(3, 1250))
        headers = {k: v for k, v in r.headers.items()
                   if k.lower() in ('content-type', 'content-disposition')}
        return Response(r.content, r.status_code, headers)


def create_app(address, dist=None):
    network = ipaddress.ip_interface(address).network
    hosts = {f'{ip}:8443' for ip in ('127.0.0.1', str(ipaddress.ip_interface(address).ip))}
    app = FastAPI(openapi_url=None)
    writes = asyncio.Lock()
    DB.parent.mkdir(exist_ok=True)
    with closing(connect()) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS accounts(name TEXT PRIMARY KEY, role TEXT, enabled INTEGER,
                                            salt BLOB, hash BLOB);
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, name TEXT, expires REAL);
        CREATE TABLE IF NOT EXISTS audit(at TEXT, name TEXT, ip TEXT, action TEXT, status INTEGER);
        CREATE INDEX IF NOT EXISTS failed ON audit(ip,action,status,at);
        """)

    @app.middleware('http')
    async def guard(req: Request, call_next):
        ip = ipaddress.ip_address(req.client.host)
        host = req.headers.get('host')
        if (not ip.is_loopback and ip not in network) or host not in hosts:
            return Response(status_code=403)
        if req.method != 'GET' and req.headers.get('origin') != 'https://' + host:
            return Response(status_code=403)
        result = await call_next(req)
        result.headers['Cache-Control'] = 'no-store'
        result.headers['X-Content-Type-Options'] = 'nosniff'
        result.headers['Content-Security-Policy'] = "frame-ancestors 'none'; base-uri 'none'; script-src 'self'; connect-src 'self'"
        return result

    @app.get('/team/me')
    def me(req: Request):
        with closing(connect()) as db:
            empty = not db.execute('SELECT 1 FROM accounts').fetchone()
        return dict(user=current(req), empty=empty, local=req.client.host == '127.0.0.1')

    @app.post('/team/login')
    def login(req: Request, info: Login, response: Response):
        ip = req.client.host
        with closing(connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute("""SELECT count(*) FROM audit WHERE ip=? AND action='登录' AND status=401
                    AND at>=datetime('now','localtime','-5 minutes')""", (ip,)).fetchone()[0] >= 10:
                raise HTTPException(429, '请在 5 分钟后重试')
            if not db.execute('SELECT 1 FROM accounts').fetchone():
                if ip != '127.0.0.1' or len(info.password) < 12:
                    raise HTTPException(403, '请在服务器本机设置管理员，密码至少 12 位')
                salt = secrets.token_bytes(16)
                db.execute("INSERT INTO accounts VALUES(?,'admin',1,?,?)",
                           (info.name, salt, password_hash(info.password, salt)))
                audit(db, info.name, ip, '初始化管理员', 200)
            row = db.execute('SELECT * FROM accounts WHERE name=?', (info.name,)).fetchone()
            check = password_hash(info.password, row['salt'] if row else bytes(16))
            if not row or not row['enabled'] or not secrets.compare_digest(row['hash'], check):
                audit(db, info.name, ip, '登录', 401)
                db.commit()
                raise HTTPException(401, '账号或密码不正确，或账号已停用')
            token = secrets.token_urlsafe(32)
            db.execute('DELETE FROM sessions WHERE expires<=? OR token=?',
                       (time.time(), digest(req.cookies.get(COOKIE, ''))))
            db.execute('INSERT INTO sessions VALUES(?,?,?)', (digest(token), info.name, time.time()+28800))
            audit(db, info.name, ip, '登录', 200)
            response.set_cookie(COOKIE, token, secure=True, httponly=True, samesite='strict', max_age=28800)
            return dict(name=info.name, role=row['role'])

    @app.post('/team/logout')
    def logout(req: Request, response: Response):
        user = current(req)
        with closing(connect()) as db, db:
            db.execute('DELETE FROM sessions WHERE token=?', (digest(req.cookies.get(COOKIE, '')),))
            if user:
                audit(db, user['name'], req.client.host, '退出', 200)
        response.delete_cookie(COOKIE, secure=True, httponly=True)

    def admin(req):
        user = current(req)
        if not user or user['role'] != 'admin':
            raise HTTPException(403, '仅管理员可用')
        return user['name']

    @app.get('/team/manage')
    def manage(req: Request):
        admin(req)
        with closing(connect()) as db:
            return dict(members=db.execute('SELECT name,role,enabled FROM accounts').fetchall(),
                        logs=db.execute('SELECT * FROM audit ORDER BY rowid DESC LIMIT 200').fetchall())

    @app.post('/team/member')
    def member(req: Request, info: Member):
        with closing(connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            actor = admin(req)
            if info.role not in ROLES or (actor == info.name and (info.role != 'admin' or not info.enabled)):
                raise HTTPException(400, '不能停用自己或更改自己的权限')
            exists = db.execute('SELECT 1 FROM accounts WHERE name=?', (info.name,)).fetchone()
            if bool(exists) == info.create:
                raise HTTPException(409, '账号已存在或列表已变动，请刷新')
            if (info.create or info.password) and len(info.password) < 12:
                raise HTTPException(400, '密码至少 12 位')
            if info.create:
                db.execute('INSERT INTO accounts(name) VALUES(?)', (info.name,))
            db.execute('UPDATE accounts SET role=?,enabled=? WHERE name=?', (info.role, info.enabled, info.name))
            if info.password:
                salt = secrets.token_bytes(16)
                db.execute('UPDATE accounts SET salt=?,hash=? WHERE name=?',
                           (salt, password_hash(info.password, salt), info.name))
            db.execute('DELETE FROM sessions WHERE name=?', (info.name,))
            audit(db, actor, req.client.host, f'账号 {info.name} {info.role} enabled={info.enabled}', 200)

    if dist:
        app.mount('/assets', StaticFiles(directory=dist/'assets'))
        from fastapi.responses import FileResponse

        @app.get('/')
        def index():
            return FileResponse(dist/'index.html')

        @app.get('/favicon.svg')
        def favicon():
            return FileResponse(dist/'favicon.svg')

    @app.api_route('/{service}/{route:path}', methods=['GET','POST','PUT','DELETE','PATCH'])
    async def proxy(service: str, route: str, req: Request):
        if service not in ('api','lowes'):
            raise HTTPException(404)
        if any(x in route for x in ('%', '?', '#', '\\')) or any(x in ('','.','..') for x in route.split('/')):
            raise HTTPException(400)
        path = '/' + service + '/' + route
        body = await req.body()
        async def execute():
            user = current(req)
            if not user:
                raise HTTPException(401, '请重新登录')
            status = 403
            try:
                if not allowed(user['role'], req.method, path):
                    raise HTTPException(403, '当前账号没有此操作权限')
                status = 502
                result = await run_in_threadpool(forward, req.method, path, req.url.query,
                                                 req.headers.get('content-type',''), body)
                status = result.status_code
                return result
            except requests.RequestException:
                raise HTTPException(502, '业务服务暂不可用')
            finally:
                if req.method != 'GET' or status == 403:
                    with closing(connect()) as db, db:
                        audit(db, user['name'], req.client.host, req.method+' '+path, status)
        if req.method == 'GET':
            return await execute()
        async with writes:
            return await execute()

    return app
