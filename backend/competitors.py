"""Home Depot pilot collection from an already opened Ziniao page."""
import base64
import json
import logging
from backend import store_cleanup
from backend.chrome_reader import ChromeReader
import os
import re
import shutil
import subprocess
import threading
import time
from urllib.parse import urlparse, parse_qsl, urlencode
from pathlib import Path
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, HTTPException
from typing import Literal
from pydantic import BaseModel, Field
from sqlalchemy import Integer, String, Text, UniqueConstraint, select, inspect, text, delete
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Mapped, mapped_column

from backend.main import Base, SessionLocal, engine, Product, ROOT

router = APIRouter(prefix='/api/competitors', tags=['竞品采集'])
class ProcessLock:
    """An OS-held lock: released automatically if the owning process exits."""
    def __init__(self):
        self.local = threading.Lock()
        self.file = None

    def acquire(self, blocking=False):
        if not self.local.acquire(blocking=blocking): return False
        try:
            self.file = open(ROOT / '.competitor-capture.lock', 'a+b')
            self.file.seek(0)
            if os.name == 'nt':
                import msvcrt
                if os.path.getsize(self.file.name) == 0:
                    self.file.write(b'0'); self.file.flush()
                self.file.seek(0)
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            if self.file: self.file.close(); self.file = None
            self.local.release()
            return False

    def locked(self): return self.local.locked()

    def release(self):
        if self.file:
            if os.name == 'nt':
                import msvcrt
                self.file.seek(0); msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
            self.file.close(); self.file = None
        self.local.release()

lock = ProcessLock()

class Capture(Base):
    __tablename__ = 'competitor_captures'
    id: Mapped[int] = mapped_column(primary_key=True)
    store_id: Mapped[str] = mapped_column(String)
    session_id: Mapped[str] = mapped_column(String)
    target_id: Mapped[str] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    error: Mapped[str] = mapped_column(Text, default='')
    data: Mapped[str] = mapped_column(Text, default='[]')
    url: Mapped[str] = mapped_column(Text, default='')
    giga_category: Mapped[str] = mapped_column(String, default='')
    checkpoint: Mapped[str] = mapped_column(Text, default='')

class CaptureProduct(Base):
    __tablename__ = 'competitor_capture_products'
    __table_args__ = (UniqueConstraint('capture_id', 'product_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    capture_id: Mapped[int] = mapped_column(Integer, index=True)
    product_id: Mapped[str] = mapped_column(String)
    data: Mapped[str] = mapped_column(Text)

class CapturePage(Base):
    __tablename__ = 'competitor_capture_pages'
    __table_args__ = (UniqueConstraint('capture_id', 'branch', 'url'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    capture_id: Mapped[int] = mapped_column(Integer, index=True)
    branch: Mapped[str] = mapped_column(String)
    url: Mapped[str] = mapped_column(Text)
    start: Mapped[int] = mapped_column(Integer)
    end: Mapped[int] = mapped_column(Integer)
    total: Mapped[int] = mapped_column(Integer)
    product_ids: Mapped[str] = mapped_column(Text)

def save_page(db, capture_id, branch, url, start, end, total, records):
    """Write page evidence and products in the caller's checkpoint transaction."""
    for item in records:
        values = dict(capture_id=capture_id, product_id=str(item['product_id']),
                      data=json.dumps(item, ensure_ascii=False))
        statement = sqlite_insert(CaptureProduct).values(**values)
        db.execute(statement.on_conflict_do_update(index_elements=['capture_id', 'product_id'],
                                                   set_={'data': statement.excluded.data}))
    values = dict(capture_id=capture_id, branch=branch, url=url, start=start, end=end,
                  total=total, product_ids=json.dumps([x['product_id'] for x in records]))
    statement = sqlite_insert(CapturePage).values(**values)
    db.execute(statement.on_conflict_do_update(index_elements=['capture_id', 'branch', 'url'],
        set_={key: getattr(statement.excluded, key) for key in ('start', 'end', 'total', 'product_ids')}))

class CollectionSchedule(Base):
    __tablename__ = 'competitor_schedules'
    id: Mapped[int] = mapped_column(primary_key=True)
    platform: Mapped[str] = mapped_column(String)
    category: Mapped[str] = mapped_column(String)
    next_run: Mapped[str] = mapped_column(String)
    remaining_days: Mapped[int] = mapped_column(Integer)
    enabled: Mapped[int] = mapped_column(Integer, default=1)
    last_message: Mapped[str] = mapped_column(Text, default='')
    giga_category: Mapped[str] = mapped_column(String, default='')

    daily_target: Mapped[int] = mapped_column(Integer, default=0, server_default='0')

Base.metadata.create_all(engine)
with engine.begin() as conn:
    if 'daily_target' not in {c['name'] for c in inspect(conn).get_columns('competitor_schedules')}:
        conn.execute(text("ALTER TABLE competitor_schedules ADD COLUMN daily_target INTEGER NOT NULL DEFAULT 0"))
    for table in ('competitor_captures', 'competitor_schedules'):
        if 'giga_category' not in {c['name'] for c in inspect(conn).get_columns(table)}:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN giga_category VARCHAR NOT NULL DEFAULT ''"))
    if 'checkpoint' not in {c['name'] for c in inspect(conn).get_columns('competitor_captures')}:
        conn.execute(text("ALTER TABLE competitor_captures ADD COLUMN checkpoint TEXT NOT NULL DEFAULT ''"))

class CaptureRequest(BaseModel):
    store_id: str = Field(min_length=1, max_length=100)
    session_id: str = Field(min_length=1, max_length=100)
    target_id: str = Field(min_length=1, max_length=200)

# Read only visible product links and surrounding card text. The DOM layout must be
# validated against the live page before the result can be treated as complete.
SCRIPT = r'''(() => {
 const host = location.hostname.toLowerCase();
 if (host !== 'homedepot.com' && host !== 'www.homedepot.com') throw new Error('当前页面不是 Home Depot');
 const items = [], seen = new Set();
 for (const card of document.querySelectorAll('[data-testid="product-pod"][clickid*="ProductListing"]')) {
   const a = card.querySelector('a[href*="/p/"]'); if (!a) continue;
   const u = new URL(a.href, location.href), m = u.pathname.match(/\/(\d{6,})(?:\/|$)/);
   if (!m || seen.has(m[1])) continue;
   if (!card || !card.innerText.trim()) continue;
   seen.add(m[1]);
   const text = card.innerText.trim(), rating = text.match(/\((\d(?:\.\d)?)\s*\/\s*([\d,]+)\)/);
   // Accept the first standalone currency line only, never a later list price.
   // The site renames its price element often. Find it by content: the first element holding exactly one current price.
   const exact = [...card.querySelectorAll('span,div,p')].filter(e=>e.childElementCount<8 &&
     /^\$[\d,]+\.\d{2}$/.test((e.innerText||'').replace(/\s/g,'')) && !e.closest('s,del,strike') &&
     !/line-through/.test(getComputedStyle(e).textDecorationLine||''))[0];
   const amount = e => e?.innerText.replace(/\s/g,'').match(/\$([\d,]+)\.(\d{2})/);
   const named = amount(card.querySelector('#standard-price')), found = amount(exact);
   const price = text.slice(text.indexOf('$')).match(/^\$[ \t\n\r]*([\d,]+)\s*\.\s*(\d{2})(?!\d)/);
   // "From $329" style ranges stay empty unless the named price element exists.
   const single = !text.split('$',1)[0].split('\n').pop().trim();
   const chosen = named || (single ? price || found : null);
   const priceConflict = !!(single && price && found && price[1]+price[2]!==found[1]+found[2]);
   const title = card.querySelector('[data-testid="attribute-product-label"]')?.innerText.trim() || null;
   items.push({priceFallback:!!(chosen && !named && !found),priceConflict,product_id:m[1], url:u.origin+u.pathname, title, brand:card.querySelector('[data-testid="attribute-brandname-inline"]')?.innerText.trim()||null, model:text.match(/Model#\s*([^\n]+)/)?.[1]||null, price:chosen ? Number((chosen[1]+'.'+chosen[2]).replace(/,/g,'')) : null, rating:rating ? Number(rating[1]) : null, reviews:rating ? Number(rating[2].replace(/,/g,'')) : null, sponsored:/\bSponsored\b/i.test(text), text:text.slice(0,3000), image_url:card.querySelector('[data-testid="product-image__wrapper"] img')?.src||null, position:Number(card.getAttribute('clickid')?.match(/ProductPod-_-([0-9]+)-_-/)?.[1])||items.length+1});
 }
 const range = document.body.innerText.match(/Viewing\s+([\d,]+)\s*[-–—]\s*([\d,]+)\s+of\s+([\d,]+)/i);
 const next = document.querySelector('a[aria-label="Skip to Next Page"]');
 const filters = [...document.querySelectorAll('a[href*="/N-"]')].filter(a=>a.getClientRects().length && /width|price|brand|color|inch|in\.|\$/i.test(a.innerText+' '+a.pathname)).map(a=>a.origin+a.pathname+a.search);
 return {url:location.href,title:document.title,items,filters, range:range ? range.slice(1).map(x=>Number(x.replace(/,/g,''))) : null, next:next?.href||null};
})()'''

CATEGORIES = {
    'bathroom-vanities': ('浴室柜', 'https://www.homedepot.com/b/Bath-Bathroom-Vanities-Bathroom-Vanities-with-Tops/N-5yc1vZcfw5'),
    'with-tops': ('浴室柜（带台面）', 'https://www.homedepot.com/b/Bath-Bathroom-Vanities-Bathroom-Vanities-with-Tops/N-5yc1vZcfw5'),
    'without-tops': ('浴室柜（不带台面）', 'https://www.homedepot.com/b/Bath-Bathroom-Vanities-Bathroom-Vanities-without-Tops/N-5yc1vZcfv9'),
}

class ScheduleRequest(BaseModel):
    daily_target: int = Field(default=0, ge=0, le=100000)
    platform: str = 'homedepot'
    category: str
    start_at: str
    days: int = Field(ge=1, le=365)
    giga_category: str = Field(min_length=1)

def validate_giga_category(name: str):
    with SessionLocal() as db:
        if not db.scalar(select(Product.id).where(Product.category == name).limit(1)):
            raise HTTPException(400, '请选择现有 GIGA 商品类目')

def validate_category_mapping(category: str, giga_category: str):
    validate_giga_category(giga_category)
    if category == 'bathroom-vanities' and giga_category != 'Bathroom Vanities':
        raise HTTPException(400, '目前仅支持将 Home Depot 浴室柜采集关联到 GIGA Bathroom Vanities')

@router.get('/schedules')
def list_schedules():
    with SessionLocal() as db:
        rows = db.scalars(select(CollectionSchedule).order_by(CollectionSchedule.id.desc())).all()
        return [{'id': r.id, 'platform': r.platform, 'category': r.category, 'giga_category': r.giga_category, 'next_run': r.next_run,
                 'daily_target': r.daily_target, 'remaining_days': r.remaining_days, 'enabled': bool(r.enabled), 'last_message': r.last_message} for r in rows]

@router.post('/schedules')
def create_schedule(req: ScheduleRequest):
    if req.daily_target and req.category != 'bathroom-vanities': raise HTTPException(400,'该类目暂不支持每日目标')
    if req.platform != 'homedepot' or req.category not in CATEGORIES: raise HTTPException(400, '不支持该平台或类目')
    validate_category_mapping(req.category, req.giga_category)
    try: start = datetime.now() if req.start_at == 'now' else datetime.fromisoformat(req.start_at)
    except ValueError: raise HTTPException(400, '开始时间格式无效')
    if start.tzinfo is not None: raise HTTPException(400, '请使用本机时间')
    if req.start_at != 'now' and start <= datetime.now(): raise HTTPException(400, '开始时间必须晚于当前时间')
    with SessionLocal() as db:
        row = CollectionSchedule(platform=req.platform, category=req.category, giga_category=req.giga_category, next_run=start.isoformat(timespec='seconds'), remaining_days=req.days, daily_target=req.daily_target, enabled=2 if req.daily_target else 1, last_message='等待执行')
        db.add(row); db.commit(); db.refresh(row); return {'id': row.id}

@router.post('/schedules/{schedule_id}/stop')
def stop_schedule(schedule_id: int):
    with SessionLocal() as db:
        row = db.get(CollectionSchedule, schedule_id)
        if not row: raise HTTPException(404, '计划不存在')
        row.enabled = 0; row.last_message = '已停止；运行中的采集不会中断'; db.commit()
        return {'ok': True}

def schedule_tick():
    with SessionLocal() as db:
        now = datetime.now()
        # Value 2 keeps quota jobs out of legacy schedulers sharing this database.
        rows = db.scalars(select(CollectionSchedule).where(CollectionSchedule.enabled.in_((1,2))).order_by(CollectionSchedule.next_run)).all()
        for row in rows:
            due = datetime.fromisoformat(row.next_run)
            if due > now: continue
            if now.date() > due.date():
                missed = min((now.date() - due.date()).days, row.remaining_days)
                row.remaining_days -= missed
                due += timedelta(days=missed)
                row.next_run = due.isoformat(timespec='seconds')
                row.last_message = f'错过 {missed} 天，未补跑'
                if row.remaining_days == 0: row.enabled = 0
                db.commit()
                if not row.enabled or due > now: continue
            try:
                if not row.giga_category:
                    row.enabled = 0; row.last_message = '旧计划未关联 GIGA 类目，请重新创建'; db.commit(); continue
                result = create_category_run(CategoryRequest(category=row.category, giga_category=row.giga_category, daily_target=row.daily_target))
            except HTTPException as exc:
                if exc.status_code == 409:
                    row.last_message = '等待当前采集结束后自动执行'
                    db.commit()
                    continue
                row.last_message = str(exc.detail); db.commit(); continue
            row.remaining_days -= 1
            row.next_run = (due + timedelta(days=1)).isoformat(timespec='seconds')
            row.last_message = f"已启动采集任务 #{result['id']}"
            if row.remaining_days == 0: row.enabled = 0
            db.commit()

def start_scheduler():
    # Importing the models (including from tests) must never start a live capture.
    stop=threading.Event()
    if os.getenv('HD_NO_SCHEDULER')!='1':
        threading.Thread(target=schedule_loop,args=(stop,),daemon=True,name='competitor-scheduler').start()
    return stop


def schedule_loop(stop):
    while not stop.is_set():
        tasks=(hd_selection.tick,) if os.getenv('HD_UPGRADE_ONLY')=='1' else (recover_interrupted,focus.tick,schedule_tick,hd_selection.tick)
        tasks=(hd_daily.tick,) if os.getenv('HD_DAILY_ONLY')=='1' else (*tasks,hd_daily.tick,category_tick)
        for task in tasks:
            if stop.is_set(): return
            try:
                task()
            except Exception as exc:
                logging.warning('采集调度 %s 异常 (%s)', task.__name__,type(exc).__name__)
        stop.wait(20)

def recover_interrupted():
    # The operating system lock proves no other local process owns the browser.
    if not lock.acquire(blocking=False): return
    started = False
    try:
        with SessionLocal() as db:
            row = db.scalars(select(Capture).where(Capture.status.in_(['运行中', '暂停中'])).order_by(Capture.id)).first()
            if not row: return
            if row.status == '暂停中':
                row.status = '已暂停'; row.error = '任务已暂停，可从已完成页面继续'; db.commit(); return
            try:
                checkpoint = json.loads(row.checkpoint)
                category = checkpoint['category']
                if category not in CATEGORIES: raise ValueError('无效类目')
                if not checkpoint.get('url'):
                    row.status = '不完整' if checkpoint.get('count_mismatch') else '完成'
                    row.error = '已恢复最后一页的提交结果；网站列表可能变化，不能保证严格快照'; db.commit(); return
            except (ValueError, KeyError, TypeError):
                row.status = '失败'; row.error = '任务中断且没有可用断点，请重新采集'; db.commit(); return
            row.error = '后端恢复中，正在从已完成页面继续'; db.commit()
            threading.Thread(target=run_category, args=(row.id, category), daemon=True).start()
            started = True
    finally:
        if not started: lock.release()

from backend.ziniao_client import (cli_command, cli_payload, ZiniaoFailure, access_blocked,
                                   nested, cli as transport_cli)


def cli(*args, **kwargs):
    return transport_cli(*args, command_factory=cli_command, **kwargs)


class ClientUnavailable(ValueError):
    """The local client could not be reached or diagnosed."""


class ClientAccessRequired(ValueError):
    """The client explicitly reported a login, key or binding problem."""


def client_status():
    try:
        proc = subprocess.run(cli_command() + ['doctor'], capture_output=True, text=True,
                              encoding='utf-8', errors='replace', timeout=35,
                              creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    except subprocess.TimeoutExpired:
        return {'state':'unavailable','message':'紫鸟本机连接检查超时'}
    output = re.sub(r'\x1b\[[0-9;]*m', '', (proc.stdout or '')+'\n'+(proc.stderr or ''))
    if re.search(r'API Key\s*(?:无效|已失效|未配置|已过期)|INVALID_API_KEY|API_KEY_INVALID',output,re.I):
        return {'state':'auth_required','message':'紫鸟明确报告 API Key 无效或未配置'}
    if re.search(r'终端(?:尚未绑定|未绑定|已解绑)|TERMINAL_NOT_BOUND',output,re.I):
        return {'state':'auth_required','message':'紫鸟明确报告终端未绑定'}
    if '客户端已启动，但尚未登录' in output or 'CLIENT_LOGGED_OUT' in output:
        return {'state':'login_required','message':'请在紫鸟客户端选择企业登录并完成验证'}
    if '紫鸟客户端未启动或本地服务未就绪' in output:
        return {'state':'not_running','message':'紫鸟客户端未启动或本地服务未就绪'}
    checks = {'账号':r'客户端登录用户\s*[:：]', '本地连接':r'ZClaw Bridge\s*连通正常', '密钥':r'API Key\s*有效'}
    missing = [name for name,pattern in checks.items() if not re.search(pattern,output,re.I)]
    if not missing:
        return {'state':'ready','message':'紫鸟客户端已登录，连接正常'}
    return {'state':'unavailable','message':'紫鸟检查未确认以下项目：'+'、'.join(missing)}


def ensure_client():
    for attempt in range(3):
        status = client_status()
        if status['state'] != 'unavailable': break
        if attempt < 2: time.sleep((3,8)[attempt])
    if status['state'] == 'not_running':
        executable = shutil.which('ziniao.exe' if os.name == 'nt' else 'ziniao')
        if not executable: raise ValueError('未找到紫鸟启动命令，请先手动启动客户端')
        proc = subprocess.run([executable, 'start'], capture_output=True, text=True,
                              encoding='utf-8', errors='replace', timeout=30,
                              creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        if proc.returncode: raise ValueError('紫鸟客户端启动失败，请手动启动并检查')
        for _ in range(6):
            time.sleep(3); status = client_status()
            if status['state'] != 'not_running': break
    if status['state'] in ('login_required','auth_required'):
        raise ClientAccessRequired(status['message'])
    if status['state'] != 'ready': raise ClientUnavailable(status['message'])

@router.get('/client-status')
def get_client_status():
    try: return client_status()
    except (OSError, subprocess.SubprocessError, ValueError): return {'state': 'error', 'message': '无法检查紫鸟客户端，请检查 CLI 安装'}

class CaptureTab:
    """Allocate a separate buyer tab on the first navigation of each run."""
    def __init__(self, row):
        self.row = row
        self.target = None

    def visit(self, store, session, url):
        args = ('--store-id',store,'--session',session)
        def pages():
            return nested(cli('page','list',*args),'pages')
        if not self.target:
            before = {p['targetId'] for p in pages()}
            cli('page','visit',*args,'--new-page','--url',url,'--wait-until','domcontentloaded',
                '--timeout','45000',json_result=False)
            created = [p['targetId'] for p in pages() if p['targetId'] not in before
                       and urlparse(p.get('url','')).hostname in ('www.homedepot.com','homedepot.com')]
            if len(created) != 1: raise ValueError('无法唯一确认采集专用标签页，已停止')
            self.target = self.row.target_id = created[0]
        else:
            cli('page','visit',*args,'--target-id',self.target,'--url',url,'--wait-until','domcontentloaded',
                '--timeout','45000',json_result=False)
        check_navigation(store, session, self.target, url)
        return self.target


NAVIGATION = r"""(() => ({
  challenge:/verify you are human|captcha|验证您是真人/i.test(document.body?.innerText||'') ||
    !!document.querySelector('iframe[src*="captcha"],iframe[src*="challenges.cloudflare.com"]'),
  status:performance.getEntriesByType('navigation')[0]?.responseStatus,
  url:location.href,
  denied:/access denied|verify you are human|captcha|something went wrong/i.test(
    document.title+' '+(document.body?.innerText||'').slice(0,500))
}))()"""


class RefreshablePage(ValueError):
    pass


def check_navigation(store, session, target, url):
    result = nested(cli('page','exec','--store-id',store,'--session',session,'--target-id',target,
                        '--base64',base64.b64encode(NAVIGATION.encode()).decode()),'result')
    if not isinstance(result,dict) or not result.get('url'):
        raise ValueError('无法确认页面状态，已停止')
    code = result.get('status') or 0
    if result.get('challenge'):
        raise ValueError('Home Depot 真人验证，请在紫鸟完成验证后续采')
    if code in (401,403,429) or result.get('denied'):
        reason = (f'HTTP {code}' if code >= 400 else '') + (' 错误或验证页' if result.get('denied') else '')
        error = RefreshablePage if code not in (401,429) else ValueError
        raise error(f'Home Depot 返回 {reason}，已保留断点。请确认能正常浏览再续采。')
    if code >= 400 and not (code in (404,410) and urlparse(url).path.startswith('/p/')):
        raise ValueError(f'Home Depot 返回 HTTP {code}，已保留断点')
    if url in (VANITY_SEARCH,popular_url(VANITY_SEARCH)) and search_page(result['url']): return
    actual, expected = urlparse(result['url']), urlparse(url)
    if (actual.hostname not in ('www.homedepot.com','homedepot.com')
        or actual.path.rstrip('/') != expected.path.rstrip('/')
        or not set(parse_qsl(expected.query)).issubset(parse_qsl(actual.query))):
        raise ValueError('页面跳转到首页或其他地址，已停止，未计入本页数据')


def wait_listing(store, session, target, url):
    try:
        cli('page','wait-element','--store-id',store,'--session',session,'--target-id',target,
            '--selector','[data-testid="product-pod"][clickid*="ProductListing"]',
            '--timeout','30000',json_result=False)
    except ValueError as exc:
        if 'TIMEOUT' not in str(exc).upper(): raise
        check_navigation(store,session,target,url)
        raise ValueError('等待商品列表超时，未自动刷新。请检查页面后续采。') from exc


# One browser round trip for the lazy-loaded list. No additional HTTP requests
# here: only inspect the current DOM and move the viewport down the page.
LISTING_BATCH = r"""(async () => {
 const read = () => """ + SCRIPT + r""";
 const navigation = () => """ + NAVIGATION + r""";
 const url=location.href, items=new Map(), filters=new Set();
 const sort=[...document.querySelectorAll('select')].find(s=>
   [...s.options].some(o=>/^most popular$/i.test(o.text.trim())));
 const requested=new URL(url).searchParams.get('sortby')?.toLowerCase();
 const labels={toprated:/^(top rated|highest rated|best rated)$/i,mostreviewed:/^most reviewed$/i};
 const expected=labels[requested] || /^most popular$/i;
 if((sort || labels[requested]) && !expected.test(sort?.selectedOptions[0]?.text.trim()||'')) return {wrongSort:true};
 const sortLinks=[];
 for(const option of [...(sort?.options||[]),...document.querySelectorAll('a[href*="sortby="]')]){
   const title=(option.text||option.innerText||'').trim();
   const value=option.href||option.value||'';
   if(!/sortby=/i.test(value)) continue;
   try {
     const q=new URL(value.startsWith('sortby=')?'?'+value:value,url);
     const key=q.searchParams.get('sortby')?.toLowerCase();
     const order=q.searchParams.get('sortorder');
     if(q.origin===location.origin && q.pathname===location.pathname && labels[key]?.test(title) &&
        /^(asc|desc)$/i.test(order)) sortLinks.push([key,order]);
   } catch {}
 }
 const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
 let rescanned=false, range=null, next=null, stable=0, previous=-1, bottom=0;
 const started=performance.now();
 for(let step=0;step<42 && performance.now()-started<18500;step++){
   const nav=navigation();
   if(nav.challenge || nav.denied || nav.status>=400 || location.href!==url) return {interrupted:true,nav};
   const page=read();
   if(range && page.range && (range[0]!==page.range[0] || range[1]!==page.range[1])){
     items.clear(); next=null; stable=0; previous=-1;
   }
   range=page.range||range;
   next=page.next||next;
   for(const href of page.filters) filters.add(href);
   for(const card of page.items){
     const old=items.get(card.product_id);
     if(old) for(const k of ['title','price','rating','reviews','image_url','model','brand'])
       if(card[k]==null) card[k]=old[k];
     items.set(card.product_id,card);
   }
   stable=previous===items.size ? stable+1 : 0;
   previous=items.size;
   const full=range && items.size>=range[1]-range[0]+1;
   const atEnd=window.scrollY+window.innerHeight>=document.documentElement.scrollHeight-5;
   bottom=atEnd ? bottom+1 : 0;
   if(full && (next || range[1]>=range[2]) && stable>=2 && step>=4 &&
      (atEnd || window.scrollY>=3600)) break;
   if(bottom>=4 && stable>=3 && step>=7){
     if(rescanned || !range || full) break;
     // Revisit virtualized cards once without navigating or losing earlier IDs.
     window.scrollBy({top:-window.scrollY,behavior:'instant'});
     rescanned=true; bottom=stable=0;
     await wait(700);
     continue;
   }
   window.scrollBy({top:Math.max(480,Math.min(900,window.innerHeight*0.85)),behavior:'instant'});
   await wait(atEnd?550:rescanned?520:320);
 }
 const attributes=[...new Set([...document.querySelectorAll('h2,h3,h4,button[aria-expanded]')]
   .map(node=>node.innerText?.trim()).filter(t=>t && t.length<55 &&
    /\b(widths?|height|depth|material|size|shape|seats|capacity|style|design|type|finish|color|brand|price|features|assembly|weight|dimensions|length|pattern|fabric|storage|mount|configuration|rating)\b/i.test(t)
    && !/[\n$]|shop by|ask magic|of the year/i.test(t)))].slice(0,24);
 return {url,range,next,sortLinks,attributes,rescanned,filters:[...filters],items:[...items.values()].sort((a,b)=>a.position-b.position)};
})()"""


def popular_url(url):
    parsed=urlparse(url)
    params=[(k,v) for k,v in parse_qsl(parsed.query,keep_blank_values=True)
            if k.lower() not in ('sortby','sortorder')]
    params.extend([('sortorder','asc'),('sortby','mostpopular')])
    return parsed._replace(query=urlencode(params)).geturl()


def listing_url(url):
    query=dict(parse_qsl(urlparse(url).query))
    if query.get('sortby') in ('toprated','mostreviewed') and query.get('sortorder') in ('asc','desc'):
        return url
    return popular_url(url)


def read_listing(store, session, target, url):
    from backend.public_browser import Reader
    if isinstance(target, Reader): return target.hd(url)
    url=listing_url(url)
    target = target.visit(store,session,url)
    wait_listing(store, session, target, url)
    args = ('--store-id',store,'--session',session,'--target-id',target)
    def execute(script):
        encoded=base64.b64encode(script.encode('utf-8')).decode('ascii')
        return nested(cli('page','exec',*args,'--timeout','25000','--base64',encoded),'result')
    result = execute(LISTING_BATCH)
    if not isinstance(result,dict): raise ListingProblem('页面批量读取未返回数据')
    if result.get('wrongSort') and listing_url(url)!=popular_url(url):
        raise ListingProblem('筛选入口发生跳转或排序未生效')
    if result.get('wrongSort'): raise ValueError('Home Depot Most Popular 排序未生效，已保留断点')
    if result.get('interrupted'):
        nav = result.get('nav') or {}
        if nav.get('challenge'): raise ValueError('Home Depot 真人验证，请在紫鸟完成验证后续采')
        if nav.get('denied') or (nav.get('status') or 0)>=400:
            raise ValueError(f"Home Depot 返回 HTTP {nav.get('status')} 错误或验证页，已停止")
        raise ListingProblem('采集过程中页面地址变化，未写入本页')
    bounds=result.get('range')
    if not bounds or len(bounds)!=3: return result
    # A short page can mean the browser stopped lazy loading. Read once more
    # after a native scroll, without reloading or starting another session.
    cards={str(x['product_id']):x for x in result.get('items',[])}
    if len(cards)<bounds[1]-bounds[0]+1 or (bounds[1]<bounds[2] and not result.get('next')):
        result['rescanned']=True
        cli('page','scroll',*args,'--y','650',json_result=False)
        time.sleep(0.6)
        extra=execute('(() => {const nav='+NAVIGATION+'; return nav.challenge || nav.denied || nav.status>=400 ? {blocked:true} : '+SCRIPT+';})()')
        if not isinstance(extra,dict) or extra.get('url')!=result.get('url') or not extra.get('range') or extra['range'][:2]!=bounds[:2]:
            check_navigation(store,session,target,url)
            raise ListingProblem('补读时分页范围变化，未写入本页')
        for item in extra.get('items',[]):
            cards.setdefault(str(item['product_id']),item)
        result['next']=extra.get('next') or result.get('next')
    result['items']=sorted(cards.values(),key=lambda item:item['position'])
    return result


from backend.collection_limits import Duration, reviewed

class CategoryRequest(Duration):
    provider: Literal["chrome","ziniao","playwright"] | None = None
    mode: Literal['daily','new','run'] = 'daily'
    daily_target: int = Field(default=0, ge=0, le=100000)
    category: str
    giga_category: str = Field(min_length=1)
    partition_url: str | None = None
    details_only: bool = False


def validate_partition_url(category, url):
    if category not in ('with-tops', 'without-tops'):
        raise ValueError('分区链接必须选择带台面或不带台面')
    parsed, base = urlparse(url), urlparse(CATEGORIES[category][1])
    prefix = base.path.rsplit('/N-', 1)[0]
    if (parsed.scheme != 'https' or parsed.netloc.lower() not in ('homedepot.com', 'www.homedepot.com')
        or not parsed.path.startswith(prefix + '/') or '/N-' not in parsed.path
        or parsed.username or parsed.password or parsed.fragment):
        raise ValueError('分区链接必须来自对应的 Home Depot 浴室柜类目')
    if any(k.lower() == 'nao' for k, _ in parse_qsl(parsed.query)):
        raise ValueError('请输入筛选结果第一页链接')
    return url


METRICS = ('price', 'reviews', 'rating')


def observations(db, category):
    query = select(Capture.id, Capture.created_at, Capture.status, Capture.data).where(
        Capture.giga_category == category).order_by(Capture.id)
    for cid, created, status, data in db.execute(query.execution_options(yield_per=1)):
        for item in json.loads(data):
            if not item.get('product_id'): continue
            stamp = datetime.fromisoformat(item.get('captured_at') or created).astimezone()
            yield str(item['product_id']), stamp, dict(item, capture_id=cid, captured_at=stamp.isoformat(),
                                                      status=status, source=item.get('source_category', '列表'))


def daily_pool(db, category, only=None):
    pool = {}
    for pid, stamp, item in observations(db, category):
        if only and pid != only: continue
        days = pool.setdefault(pid, {})
        day = stamp.date()
        if not only and days and day < max(days) - timedelta(days=1): continue
        if day not in days or item['captured_at'] >= days[day]['captured_at']:
            days[day] = item
        if not only and len(days) > 2: del days[min(days)]
    return pool


def complete(item):
    return all(item.get(k) is not None for k in METRICS)


@router.get('/monitor')
def monitor(page: int = 1, search: str = '', mode: str = 'all', sort: str = 'reviews', giga_category: str = 'Bathroom Vanities'):
    today = datetime.now().date()
    with SessionLocal() as db:
        pool = daily_pool(db, giga_category)
        last = latest_scan(db) if giga_category == 'Bathroom Vanities' else {}
    rows = []
    measured = fresh = 0
    for pid, days in pool.items():
        day = max(days)
        item = days[day]
        previous = days.get(today - timedelta(days=1), {})
        current = days.get(today, {})
        fresh += int(bool(current))
        measured += int(complete(current))
        delta = {k: round(current[k] - previous[k], 2) if current.get(k) is not None and previous.get(k) is not None else None for k in METRICS}
        if mode == 'missing' and complete(current): continue
        if mode == 'changed' and not any(delta.values()): continue
        if search.strip().lower() not in ' '.join(str(item.get(k) or '') for k in ('product_id','title','brand','model')).lower(): continue
        rows.append(dict(product_id=pid, day=str(day), delta=delta, **{k:item.get(k) for k in (*METRICS,'title','brand','url')}))
    rows.sort(key=lambda r: (r['delta'].get(sort) is None, -(r['delta'].get(sort) or 0), r['day'], r['product_id']))
    start = max(0, page-1)*25
    return dict(capped=last.get('capped',[]), known=len(pool), fresh=fresh, measured=measured, total=len(rows), items=rows[start:start+25])


DETAIL = r"""(() => {
 const id = location.pathname.split('/').filter(Boolean).pop()
 if (!['www.homedepot.com','homedepot.com'].includes(location.hostname) ||
     /access denied|verify you are human|captcha|something went wrong/i.test(document.title+' '+document.body.innerText.slice(0,500))) return {blocked:true}
 const num = v => v != null && String(v).trim() && Number.isFinite(Number(v)) ? Number(v) : null
 for (const node of document.querySelectorAll('script[type="application/ld+json"]')) {
   let obj
   try { obj = JSON.parse(node.textContent) } catch { continue }
   for (const p of [obj].flatMap(o => o?.['@graph'] || o).flat()) {
     if (p?.['@type'] !== 'Product' || ![p.sku,p.productID,p.url?.split?.('?')[0].split('/').filter(Boolean).pop()].some(x=>String(x)===id)) continue
     const offer = p.offers, a = p.aggregateRating
     return {id, price:offer?.priceCurrency==='USD'?num(offer.price):null,
       rating:num(a?.ratingValue), reviews:num(a?.reviewCount)}
   }
 }
 return {id}
})()"""


def read_detail(store, session, target, item, *, refreshed=False):
    url = item.get('url') or ''
    parsed = urlparse(url)
    pid = str(item['product_id'])
    if (parsed.scheme != 'https' or parsed.netloc not in ('www.homedepot.com','homedepot.com')
        or not parsed.path.startswith('/p/') or not pid.isdigit() or parsed.path.rstrip('/').split('/')[-1] != pid):
        return None
    if isinstance(target, ChromeReader):
        result = target.detail(item, True)
    else:
        target = target.target if refreshed else target.visit(store,session,url)
        args = ('--store-id', store, '--session', session, '--target-id', target)
        time.sleep(1)
        result = nested(cli('page','exec',*args,'--base64',base64.b64encode(DETAIL.encode()).decode()),'result')
    if not isinstance(result, dict) or result.get('blocked'): raise ValueError('详情页异常，请检查紫鸟页面后续采')
    if result.get('id') != pid or not any(result.get(k) is not None for k in METRICS): return None
    return {**{k:item.get(k) for k in ('product_id','url','brand','title','image_url','model')},
            **{k:result.get(k) for k in METRICS}, 'source_category':'详情页', 'captured_at':datetime.now(timezone.utc).isoformat()}


def branch_for(url):
    for key in ('with-tops','without-tops'):
        try:
            validate_partition_url(key,url)
            return key
        except ValueError: pass


def latest_scan(db):
    checkpoints = db.scalars(select(Capture.checkpoint).where(
        Capture.giga_category == 'Bathroom Vanities', Capture.checkpoint != ''
    ).order_by(Capture.id.desc()))
    for raw in checkpoints:
        try: cp = json.loads(raw)
        except ValueError: continue
        if cp.get('monitor') and cp.get('queue'): return cp
    return {}


def run_monitor(db, row, cp, items, store, session, target):
    pool = daily_pool(db, row.giga_category)
    if 'queue' not in cp:
        roots = [CATEGORIES[k][1] for k in ('with-tops','without-tops')]
        saved = db.scalars(select(Capture.url).where(Capture.giga_category == row.giga_category).distinct())
        cp.update(queue=[] if cp.get('details_only') else list(dict.fromkeys(roots+[u for u in saved if branch_for(u)]+latest_scan(db).get('queue',[]))),
                  index=0, offset=0, pages=0, seen=[], capped=[], failed=0, attempted=0)
    queue = cp['queue']
    def commit(message):
        row.error = message
        row.data = json.dumps(list(items.values()), ensure_ascii=False)
        row.checkpoint = json.dumps(cp)
        db.commit()
    while True:
        db.refresh(row, ['status'])
        if row.status == '暂停中':
            row.status = '已暂停'
            commit('已暂停，可继续采集')
            return
        if cp['index'] < len(queue):
            root = queue[cp['index']]
            branch = branch_for(root)
            url = cp.get('next') or root
            parsed = urlparse(url)
            base = urlparse(root)
            if (not branch or parsed.scheme != 'https' or parsed.netloc != base.netloc or parsed.path != base.path
                or not set(parse_qsl(base.query)).issubset(parse_qsl(parsed.query))):
                raise ValueError('分页地址偏离分区，已停止')
            result = read_listing(store, session, target, url)
            if not result or not result.get('range'): raise ValueError('无法识别列表，请检查紫鸟页面后续采')
            start,end,total = result['range']
            records = result['items']
            if start != cp['offset']+1 or end < start or len(records)<end-start+1:
                raise ValueError('分页范围或商品数异常，已保留断点')
            if start == 1:
                cp['ids'] = []
                cp['total'] = total
            cp['ids'].extend(str(x['product_id']) for x in records)
            for item in records:
                item.update(captured_at=datetime.now(timezone.utc).isoformat(), source_category=branch)
                item['position'] += start-1
                items[str(item['product_id'])] = item
            save_page(db,row.id,branch,url,start,end,total,records)
            cp['seen'].append(url)
            cp['pages'] += 1
            if start == 1 and total > end*PAGE_LIMIT:
                for link in result.get('filters', []):
                    if len(queue) >= 80: break
                    if branch_for(link)==branch and link not in queue and urlparse(link).path != base.path:
                        queue.append(link)
            nxt = result.get('next')
            if end < total and len(cp['seen']) < PAGE_LIMIT and nxt and nxt not in cp['seen']:
                cp.update(next=nxt, offset=end)
            else:
                if end < total or len(set(cp['ids'])) != total or cp['total'] != total:
                    cp['capped'].append(root)
                cp.update(index=cp['index']+1, next=None, offset=0, seen=[])
            commit(f"发现商品 · 已扫 {cp['index']}/{len(queue)} 分区 · {cp['pages']} 页 · 去重 {len(items)} 件")
        else:
            if isinstance(target, ChromeReader) and not cp.get('details_only'):
                break
            if 'pending' not in cp:
                today = datetime.now().date()
                cp['pending'] = [pid for pid,days in sorted(pool.items(),key=lambda pair:max(pair[1]))
                                 if not complete(items.get(pid, days.get(today,{})))]
                cp['pending'].extend(pid for pid,item in items.items() if pid not in pool and not complete(item))
            if not cp['pending']: break
            pid = cp['pending'][0]
            days = pool.get(pid)
            original = items.get(pid) or (days[max(days)] if days else None)
            detail = read_detail(store,session,target,original) if original else None
            if detail and datetime.fromisoformat(original['captured_at']).astimezone().date() == datetime.now().date():
                for key in METRICS:
                    if detail[key] is None: detail[key] = original.get(key)
                detail['source_category'] = '当日记录 + 详情页'
            if detail:
                items[pid] = detail
                save_page(db,row.id,'detail',detail['url'],1,1,1,[detail])
            else:
                cp['failed'] += 1
            cp['attempted'] += 1
            cp['pending'].pop(0)
            commit(f"详情补采 · 已查 {cp['attempted']} · 待查 {len(cp['pending'])} · 未识别 {cp['failed']}")
        time.sleep(10)
    cp['url'] = None
    cp['count_mismatch'] = bool(cp['capped'] or cp['failed'] or any(not complete(x) for x in items.values()))
    row.status = '不完整' if cp['count_mismatch'] else '完成'
    commit(f"{len(queue)} 分区 · {len(cp['capped'])} 覆盖未确认 · 补查 {cp['attempted']} 件 · 未识别 {cp['failed']} 件 · 去重 {len(items)} 件，非全站快照")




HOME = 'https://www.homedepot.com/'
PAGE_LIMIT = 29
VANITY_SEARCH = HOME + 's/bathroom%20vanities'


def search_page(url):
    from urllib.parse import unquote
    p = urlparse(url)
    path = unquote(p.path).lower().rstrip('/')
    return (p.scheme == 'https' and p.netloc in ('www.homedepot.com','homedepot.com')
            and (path == '/s/bathroom vanities' or
                 (path.startswith('/b/bath-bathroom-vanities') and '/n-' in path)))


def quota_state(db, row, cp):
    day = datetime.now().date()
    if cp.get('mode','daily')!='daily':
        seen={str(p['product_id']) for p in json.loads(row.data) if p.get('product_id')}
        cp['daily_count']=len(seen)
        if len(seen)>=cp['daily_target']:
            stop_quota(db,row,cp,'本次已达标','完成')
            return None
        return seen
    if cp.setdefault('day',str(day)) != str(day):
        stop_quota(db,row,cp,'已跨日，旧任务已结束，请使用当天计划','不完整')
        return None
    seen = {pid for pid, stamp, entry in observations(db,row.giga_category) if stamp.date() == day and entry.get('source')!=focus.SOURCE}
    cp['daily_count'] = len(seen)
    if len(seen) >= cp['daily_target']:
        stop_quota(db,row,cp,'今日已达标','完成')
        return None
    return seen


def stop_quota(db,row,cp,reason,status):
    if status != '已暂停': cp['url'] = None
    row.status = status
    row.error = f"{reason} · 目标进度 {cp.get('daily_count',0)}/{cp['daily_target']} · 本任务新增 {cp.get('added',0)}"
    row.checkpoint = json.dumps(cp)
    db.commit()


class ListingProblem(ValueError):
    """A recoverable mismatch between the listing and its checkpoint."""


def validate_batch_page(cp, result):
    if not isinstance(result,dict) or not result.get('items'):
        raise ListingProblem('商品列表为空')
    if not result.get('range'):
        raise ListingProblem('未识别分页范围')
    if result.get('url') and not search_page(result['url']):
        raise ListingProblem('搜索页跳转到其他页面')
    bounds = result['range']
    if len(bounds) != 3 or not all(isinstance(n,int) for n in bounds):
        raise ListingProblem('分页范围格式异常')
    start,end,total = bounds
    expected = cp['offset'] + 1
    if start != expected or end < start or total < end:
        raise ListingProblem(f'预期从 {expected} 开始，实际 {start}–{end}/{total}')
    count = sum(1 for x in result.get('items',[]) if x.get('product_id'))
    slots = end-start+1
    if not count:
        raise ListingProblem(f'{start}–{end} 未识别到商品')
    # Repeated product cards and advertisements do not each yield a new ID.
    # Retry sparse results, then keep real IDs without claiming full coverage.
    if count < slots and (cp.get('daily_new') or cp['retries'] == 0 or count*2 < slots):
        raise ListingProblem(f'{start}–{end} 共 {slots} 个位置，仅识别 {count} 个 ID')
    if count < slots:
        cp.setdefault('partial_pages',[]).append([cp['batch'],cp['index'],start,end,count])
    return start,end,total


def confirm_store_connection(store,session):
    try:
        ensure_client()
    except ClientUnavailable:
        pages = nested(cli('page','list','--store-id',store,'--session',session),'pages')
        if not isinstance(pages,list):
            raise ClientUnavailable('紫鸟本机连接及店铺页面均无法确认')


def reconnect_store(store,session,tab,restart=False):
    if not restart: confirm_store_connection(store,session)
    if restart:
        cli('store','close','--id',store,'--session',session,timeout=100,json_result=False)
        tab.target = None
        time.sleep(3)
    cli('store','open','--id',store,'--expected-name','Homedepot-D28(+D59)-IDM',
        '--session',session,'--request-timeout','90s',timeout=100)
    if tab.target:
        pages = nested(cli('page','list','--store-id',store,'--session',session),'pages')
        if not any(p['targetId']==tab.target for p in pages):
            tab.target = None


def restartable_page(exc):
    if isinstance(exc,(ClientAccessRequired,ZiniaoFailure)): return False
    reason=str(exc)
    if access_blocked(reason): return False
    if re.search(r'真人验证|验证码|captcha|challenge|登录|HTTP (401|429)',reason,re.I): return False
    return bool(re.search(r'商品列表为空|未识别到商品|等待商品列表超时|页面批量读取未返回数据',reason))


def temporary_failure(exc):
    if access_blocked(str(exc)): return False
    if isinstance(exc,ClientUnavailable): return True
    if isinstance(exc,ClientAccessRequired): return False
    if isinstance(exc, ZiniaoFailure): return exc.retryable
    if isinstance(exc, ListingProblem): return True
    if isinstance(exc, (TimeoutError,subprocess.TimeoutExpired)): return True
    message = str(exc).lower()
    if access_blocked(message): return False
    if message.startswith(('紫鸟返回缺少','无法确认页面状态','页面跳转到首页')) or 'target_not_found' in message: return True
    return any(k in message for k in ('timeout','超时','http 502','http 503','http 504','session_dependency_unavailable','connection reset'))


def measured_listing(stats, page, store, session, tab, url):
    """Count attempts before filtering out known items or enforcing a quota."""
    started=time.monotonic()
    result={}
    error=''
    try:
        result=read_listing(store,session,tab,url) or {}
        return result
    except Exception as exc:
        error=str(exc)[:160] or type(exc).__name__
        raise
    finally:
        cards={str(p['product_id']):p for p in result.get('items',[]) if p.get('product_id')}
        bounds=result.get('range')
        slots=0
        if isinstance(bounds,(list,tuple)) and len(bounds)==3 and all(isinstance(x,int) for x in bounds):
            slots=max(0,bounds[1]-bounds[0]+1)
        seconds=round(time.monotonic()-started,1)
        full=bool(slots and len(cards)==slots)
        counts=dict(attempts=1,full=int(full),ids=len(cards),slots=slots,
                    priced=sum(p.get('price') is not None for p in cards.values()),
                    fallback=sum(bool(p.get('priceFallback')) for p in cards.values()),
                    conflicts=sum(bool(p.get('priceConflict')) for p in cards.values()),
                    reread=int(bool(result.get('rescanned'))),errors=int(bool(error)),
                    seconds=seconds)
        for key,value in counts.items():
            stats[key]=stats.get(key,0)+value
        stats['attributes']=list(dict.fromkeys(stats.get('attributes',[])+result.get('attributes',[])))[:32]
        stats['recent']=(stats.get('recent',[])+[dict(page=page,error=error,**counts)])[-8:]


def listing_key(url):
    parsed=urlparse(listing_url(url))
    return parsed.path.rstrip('/'),tuple(sorted(parse_qsl(parsed.query)))


def scanned_today(db,row,cp):
    """Reuse only confirmed page transitions, including the last saved next link."""
    if cp.get('mode')!='new' or not cp.get('day'): return {}
    known={}
    for cid,raw in db.execute(select(Capture.id,Capture.checkpoint).where(
            Capture.giga_category==row.giga_category,Capture.id!=row.id,
            Capture.id>cp.get('after_id',0),Capture.checkpoint.contains(cp['day'])).order_by(Capture.id)):
        old=json.loads(raw)
        if old.get('mode')!='new' or old.get('day')!=cp['day']: continue
        links={}
        for cursor in [old,*old.get('deferred',[])]:
            if cursor.get('url') and cursor.get('offset'):
                links[cursor.get('index'),cursor['offset']]=cursor['url']
        pages=db.execute(select(CapturePage.branch,CapturePage.url,CapturePage.start,
            CapturePage.end,CapturePage.total).where(CapturePage.capture_id==cid,
            CapturePage.branch.like('search-%')).order_by(CapturePage.id.desc()))
        incomplete={(b,i,s) for b,i,s,*_ in old.get('partial_pages',[])}
        for branch,url,start,end,total in pages:
            _,batch,i=branch.split('-')
            i=int(i)
            nxt=links.get((i,end))
            if (int(batch),i,start) not in incomplete:
                if nxt and search_page(nxt) and urlparse(nxt).path==urlparse(url).path:
                    known[listing_key(url)]=(end,nxt)
                elif (end>=total or end>=PAGE_LIMIT*24) and old.get('daily_count',0)<old.get('daily_target',0):
                    known[listing_key(url)]=(end,None)
            links[i,start-1]=url
    return known


def skip_scanned(cp,known):
    while listing_key(cp['url']) in known:
        end,nxt=known[listing_key(cp['url'])]
        if end<=cp['offset']: break
        cp['skipped']=cp.get('skipped',0)+1
        cp['page']+=1
        if not advance_listing(cp,nxt if cp['page']<PAGE_LIMIT else None,end,None):
            return False
    return True


# Restrict automated partitions to Home Depot category links, never arbitrary URLs.
TOPS_BASE=CATEGORIES['with-tops'][1].rsplit('/N-',1)[0]
REVIEW_ROUTES={
    'https://www.homedepot.com/b/Bath-Bathroom-Vanities/Best-Rated/N-5yc1vZcfv3Zbwo5q':'高评分',
    TOPS_BASE+'/24-Inch-Vanities/N-5yc1vZcfw5Z1z0ke71':'24 英寸',
    TOPS_BASE+'/White/N-5yc1vZcfw5Z1z0ua6v':'白色',
    TOPS_BASE+'/36-Inch-Vanities/N-5yc1vZcfv3Z1z0ke6o':'36 英寸',
    TOPS_BASE+'/Gray/N-5yc1vZcfw5Z1z0pi7b':'灰色',
    TOPS_BASE+'/48-Inch-Vanities/N-5yc1vZcfw5Z1z0ke51':'48 英寸',
    TOPS_BASE+'/Blue/N-5yc1vZcfw5Z1z0ua5s':'蓝色',
    TOPS_BASE+'/30-Inch-Vanities/N-5yc1vZcfv3Z1z0ke6t':'30 英寸',
    TOPS_BASE+'/42-Inch-Vanities/N-5yc1vZcfv3Z1z18nwv':'42 英寸',
    TOPS_BASE+'/60-Inch-Vanities/N-5yc1vZcfw5Z1z0ke6n':'60 英寸',
    TOPS_BASE+'/Brown/N-5yc1vZcfw5Z1z0lg1e':'棕色',
    TOPS_BASE+'/72-Inch-Vanities/N-5yc1vZcfw5Z1z0kd5n':'72 英寸',
    TOPS_BASE+'/Green/N-5yc1vZcfw5Z1z0pi7l':'绿色',
    TOPS_BASE+'/Double-Sink/N-5yc1vZcfw5Z1z1pmr9':'双盆',
    TOPS_BASE+'/Black/N-5yc1vZcfw5Z1z0pi7y':'黑色',
    TOPS_BASE+'/Freestanding/N-5yc1vZcfw5Z1z18mig':'落地式',
}


def prepare_rotation(cp):
    if cp.get('rotation') or cp.get('mode') not in ('new','daily','run'): return
    roots=cp['roots']
    def first(i):
        return dict(index=i,url=roots[i],page=0,offset=0)
    pending=[] if cp.get('draining') else [first(i) for i in range(cp['index']+1,len(roots))]
    pending.extend(cp.get('deferred',[]))
    fresh=[]
    for url in REVIEW_ROUTES:
        if url not in roots:
            roots.append(url)
            fresh.append(first(len(roots)-1))
    previous=cp.pop('previous_roots',[])
    if previous:
        fresh.sort(key=lambda cursor:cursor['url'] in previous)
    if (cp['page'] or previous) and fresh:
        pending.append({k:cp[k] for k in ('index','url','page','offset')})
        cp.update(fresh.pop(0))
    cp.update(rotation=True,draining=True,deferred=fresh+pending,stale=0)


def add_site_sorts(cp,root,result):
    if root not in [VANITY_SEARCH,CATEGORIES['with-tops'][1],CATEGORIES['without-tops'][1]]: return
    for key,order in result.get('sortLinks',[]):
        if key not in ('toprated','mostreviewed') or order not in ('asc','desc'): continue
        url=root+'?'+urlencode(dict(sortby=key,sortorder=order))
        if url in cp['roots']: continue
        cp['roots'].append(url)
        cp['deferred'].insert(0,dict(index=len(cp['roots'])-1,page=0,offset=0,url=url))


def preferred(item):
    return (item.get('rating') or 0)>=4 and (item.get('reviews') or 0)>=20


def review_order(item, by_rating):
    rating,reviews=item.get('rating') or 0,item.get('reviews') or 0
    return (preferred(item),rating,reviews) if by_rating else (preferred(item),reviews,rating)


def prefer_unread(cp,visited):
    # Stable order within each group retains the site's rotation and paging.
    if visited and cp.get('rotation') and cp.get('deferred'):
        cp['deferred'].sort(key=lambda cursor: listing_key(cursor['url']) in visited)


def advance_listing(cp, nxt, end, added, visited=None):
    """Give unvisited roots priority over a stale tail, then drain saved tails."""
    if added is not None:
        low=added==0 or added*10<=end-cp.get('offset',0)
        cp['stale']=cp.get('stale',0)+1 if low else 0
    if nxt:
        cp.update(url=nxt,offset=end)
        if cp.get('rotation'):
            if not cp['deferred'] or (cp['page']%2 and not cp.get('stale')):
                return True
        elif (cp.get('mode')!='new' or cp.get('stale',0)<3 or cp.get('draining')
                or cp['index']+1>=len(cp['roots'])):
            return True
        cp.setdefault('deferred',[]).append({key:cp[key] for key in ('index','page','url','offset')})
    cp['stale']=0
    prefer_unread(cp,visited)
    if not cp.get('draining') and cp['index']+1<len(cp['roots']):
        i=cp['index']+1
        cp.update(index=i,page=0,offset=0,url=cp['roots'][i])
    elif cp.get('deferred'):
        cp.update(cp['deferred'].pop(0),draining=True)
    else:
        cp.pop('draining',None)
        return False
    return True


def wait_for_round(db,row,cp):
    db.refresh(row,['status'])
    due=datetime.now()+timedelta(minutes=2)
    cp.update(after_id=row.id,batch=cp.get('batch',1)+1,batch_added=0,
              next_round=due.isoformat(timespec='seconds'),url=VANITY_SEARCH)
    for key in ('roots','rotation','deferred','draining','stale','retried_url'):
        cp.pop(key,None)
    row.status='已暂停' if row.status=='暂停中' else '等待补采'
    row.error='手动暂停' if row.status=='已暂停' else f"进度 {cp['daily_count']}/{cp['daily_target']} · {due:%H:%M:%S} 开始下一轮"
    row.checkpoint=json.dumps(cp)
    db.commit()


def visited_pages(db,row):
    return {listing_key(url) for url in db.scalars(select(CapturePage.url).join(
        Capture,Capture.id==CapturePage.capture_id).where(Capture.giga_category==row.giga_category,
        CapturePage.branch.like('search-%')).distinct())}


def prioritize_unfinished(db,row,cp,visited):
    """Resume yesterday's remaining category pages before revisiting its shallow pages."""
    if (not cp.get('daily_new') or cp.get('cycle',1)!=1 or cp.get('carried_day')
            or not cp.get('rotation') or not cp.get('day')): return
    yesterday=str(datetime.fromisoformat(cp['day']).date()-timedelta(days=1))
    cp['carried_day']=yesterday
    records=db.scalars(select(Capture.checkpoint).where(
        Capture.giga_category==row.giga_category,Capture.id<row.id,
        Capture.checkpoint.contains(yesterday)).order_by(Capture.id.desc()))
    for raw in records:
        prior=json.loads(raw)
        if prior.get('day')!=yesterday or not prior.get('daily_new'): continue
        if prior.get('exhausted'): return
        roots=prior.get('roots',[])
        current={listing_key(root):i for i,root in enumerate(cp['roots'])}
        # Pin the active cursor. Only move pending entries ahead, retaining
        # today's queued URLs for later checks of changed merchandise.
        queued={listing_key(x['url']) for x in [cp,*cp['deferred']]}
        pending=[]
        for cursor in prior.get('deferred',[]):
            i=cursor.get('index',-1)
            if not 0<=i<len(roots) or not cursor.get('offset'): continue
            index=current.get(listing_key(roots[i]))
            url=cursor.get('url')
            if index is None or not url or not search_page(url): continue
            if urlparse(url).path!=urlparse(roots[i]).path or listing_key(url) in queued or listing_key(url) in visited: continue
            pending.append(dict(index=index,url=url,page=cursor['page'],offset=cursor['offset']))
            queued.add(listing_key(url))
        cp['deferred']=pending+cp['deferred']
        return


def run_quota(db,row,cp,items,store,session,tab,seen):
    past={pid for pid,_,_ in observations(db,row.giga_category)} if cp.get('mode')=='new' else set()
    if cp.get('mode')=='new':
        past.update(db.scalars(select(hd_daily.FirstSeen.pid)))
    label={'new':'新品','run':'本次'}.get(cp.get('mode'),'今日')
    if 'roots' not in cp:
        roots = [VANITY_SEARCH, CATEGORIES['with-tops'][1], CATEGORIES['without-tops'][1]]
        saved = db.scalars(select(Capture.url).where(Capture.giga_category==row.giga_category).distinct())
        roots.extend(url for url in saved if branch_for(url))
        roots.extend(url for url in latest_scan(db).get('queue',[]) if branch_for(url))
        cp.update(roots=list(dict.fromkeys(roots)), index=0, url=VANITY_SEARCH, offset=0, pages=cp.get('pages',0),
                  batch=cp.get('batch',1), batch_added=0, added=cp.get('added',0), empty_batches=0, retries=0, page=0)
    known=scanned_today(db,row,cp)
    # Prefer an untouched category to a long previously scanned search or category.
    if known and not cp.get('rotation') and not cp.get('page') and not cp.get('pages') and not cp.get('index') and not cp.get('deferred'):
        cp['roots'].sort(key=lambda root:listing_key(root) in known)
        cp['url']=cp['roots'][0]
    elif (known and not cp.get('pages') and cp.get('page',0)>=3 and not cp.get('draining')
          and cp['index']+1<len(cp['roots']) and listing_key(cp['roots'][cp['index']+1]) not in known):
        cp.setdefault('deferred',[]).append({k:cp[k] for k in ('index','page','url','offset')})
        cp['index']+=1
        cp.update(page=0,offset=0,stale=0,url=cp['roots'][cp['index']])
    prepare_rotation(cp)
    visited=visited_pages(db,row) if cp.get('daily_new') else None
    prioritize_unfinished(db,row,cp,visited)
    prefer_unread(cp,visited)
    def progress(message):
        if cp.get('skipped'):
            message+=f" · 已跳过今日扫描页 {cp['skipped']} 页"
        if cp.get('pace'):
            pace=cp['pace']
            seconds=sum(p[0] for p in pace)
            message+=f" · 近 {len(pace)} 页均 {seconds/len(pace):.0f} 秒 · 每分钟新增 {60*sum(p[1] for p in pace)/max(1,seconds):.1f}"
        row.error = f"{label} {len(seen)}/{cp['daily_target']} · 第 {cp['batch']} 轮 · {cp['pages']} 页 · {message}"
        row.checkpoint = json.dumps(cp)
        db.commit()
    def interrupted():
        db.refresh(row, ['status'])
        if row.status == '暂停中':
            stop_quota(db,row,cp,'手动暂停','已暂停')
            return True
        if (cp.get('daily_new') or cp.get('mode','daily')=='daily') and cp['day'] != str(datetime.now().date()):
            stop_quota(db,row,cp,'已跨日，停止本次采集','不完整')
            return True
        return False
    def delay(seconds):
        for _ in range(seconds):
            if interrupted(): return True
            time.sleep(1)
        return False
    def event(action,exc=None):
        entry = dict(time=datetime.now().strftime('%H:%M:%S'),page=cp['page']+1,action=action,
                     reason=str(exc)[:320] if exc else '',request_id=getattr(exc,'request_id',''))
        cp['events'] = (cp.get('events',[])+[entry])[-30:]
    reconnect = True if cp.pop('restart_pending',False) else None
    home_required = reconnect is None
    if reconnect: cp['retried_url']=cp['url']
    page_started = time.monotonic()
    while not interrupted():
        if cp.get('deadline') and datetime.now()>=datetime.fromisoformat(cp['deadline']):
            if cp.get('daily_new'):
                hd_daily.finish_batch(db,row,cp)
            else:
                stop_quota(db,row,cp,'已到单次时长上限','已暂停')
            return
        if known and not skip_scanned(cp,known):
            if cp.get('daily_new'):
                hd_daily.finish_batch(db,row,cp,exhausted=True)
            else:
                wait_for_round(db,row,cp)
            return
        url = cp['url']
        root = cp['roots'][cp['index']]
        if cp.get('rotation'):
            site_sort=dict(parse_qsl(urlparse(root).query)).get('sortby')
            by_rating=site_sort=='toprated' if site_sort else cp['index']%2==1
            cp['route']=REVIEW_ROUTES.get(root,{'with-tops':'带台面','without-tops':'不带台面'}.get(branch_for(root),'热门搜索'))
            if site_sort in ('toprated','mostreviewed'):
                cp['route']='网站高评分排序' if by_rating else '网站评论数排序'
            cp['order']='评分优先' if by_rating else '评论数优先'
        if not search_page(url): raise ValueError('链接超出浴室柜搜索范围')
        try:
            if cp.get('provider') in ('playwright','chrome'):
                reconnect, home_required = None, False
            if reconnect is not None:
                restart, reconnect = reconnect, None
                if restart:
                    confirm_store_connection(store,session)
                    if interrupted(): return
                    cp['restarts'] = cp.get('restarts',0)+1
                    event('开始重启店铺')
                    progress('正在重启紫鸟店铺浏览器，保留当前页断点')
                reconnect_store(store,session,tab,restart)
                event('店铺已重启' if restart else '店铺已重连')
            if home_required:
                progress('正在从紫鸟首页进入搜索结果')
                tab.visit(store,session,HOME)
                if interrupted(): return
                home_required = False
            progress(f"入口 {cp['index']+1}/{len(cp['roots'])} · 第 {cp['page']+1}/{PAGE_LIMIT} 页 · 预期从 {cp['offset']+1} 开始")
            if cp.get('mode')=='new':
                result=measured_listing(cp.setdefault('quality',{}),cp['page']+1,store,session,tab,url)
            else:
                result=read_listing(store,session,tab,url)
            if cp.get('rotation') and result.get('url') and urlparse(result['url']).path!=urlparse(root).path:
                raise ListingProblem('筛选入口发生跳转')
            start,end,total = validate_batch_page(cp,result)
        except (ValueError,TimeoutError,subprocess.TimeoutExpired) as exc:
            if interrupted(): return
            reason = str(exc)[:320] or '等待紫鸟超时'
            event('读取或重连失败',exc)
            cp['last_issue'] = reason
            cp['transient_failure'] = temporary_failure(exc)
            if access_blocked(reason) or '访问受限' in reason:
                stop_quota(db,row,cp,f"第 {cp['page']+1} 页 · 访问受限，已保留断点 · {reason}",'已暂停')
                return
            if (cp.get('rotation') and cp['deferred'] and
                    (reason.startswith(('Home Depot 返回 HTTP 404','Home Depot 返回 HTTP 410','页面跳转到首页','筛选入口发生跳转'))
                     or (root in REVIEW_ROUTES and reason.startswith(('未识别分页范围','等待商品列表超时','商品列表为空'))))):
                event('入口不可用，切换下一分区',exc)
                advance_listing(cp,None,cp['offset'],None)
                progress('筛选入口暂不可用，已切换')
                if delay(5): return
                continue
            if restartable_page(exc):
                if cp.get('retried_url')==url:
                    stop_quota(db,row,cp,f"第 {cp['page']+1} 页 · 重启后仍未恢复 · {reason}",'已暂停')
                    return
                cp['retried_url']=url
                cp['retries']+=1
                reconnect=True
                home_required=False
                event('保留当前页，重启店铺浏览器',exc)
                progress('正在重启店铺浏览器，随后重读当前页')
                continue
            if not cp.get('rotation') and url == VANITY_SEARCH and cp['index']+1<len(cp['roots']) and reason.startswith(('Home Depot 返回 HTTP 404，','未识别分页范围')):
                cp.update(index=cp['index']+1,url=cp['roots'][cp['index']+1],retries=0,offset=0,page=0)
                progress('搜索入口没有可用分页，转入浴室柜分类')
                home_required = True
                if delay(10): return
                continue
            if cp.get('retried_url')==url:
                stop_quota(db,row,cp,f'重启后仍未恢复 · {reason}','已暂停')
                return
            if cp.get('daily_new') and isinstance(exc,ListingProblem):
                stop_quota(db,row,cp,f"本页数据不完整，已保留断点 · {reason}",'已暂停')
                return
            if not temporary_failure(exc) or cp['retries'] >= 3:
                why = ('紫鸟账号或终端需处理' if isinstance(exc,ClientAccessRequired) else
                       '本机连接重试已用尽' if isinstance(exc,ClientUnavailable) else
                       '重试已用尽' if cp['retries'] >= 3 else
                       '访问受限，未重启' if access_blocked(reason) else '无法自动恢复，未重启')
                event(why)
                stop_quota(db,row,cp,f"第 {cp['page']+1} 页 · {why} · {reason}",'已暂停')
                return
            cp['retries'] += 1
            restart = cp['retries'] == 3
            if restart and cp.get('restarts',0) >= 1:
                stop_quota(db,row,cp,f"已重启过店铺，仍未恢复 · {reason}",'已暂停')
                return
            wait = (15,30,60)[cp['retries']-1]
            action = '重启紫鸟店铺浏览器' if restart else '回首页重试'
            progress(f"第 {cp['page']+1} 页 · {reason} · {wait} 秒后{action}")
            if delay(wait): return
            # A short listing is not evidence of a broken browser connection.
            if isinstance(exc,ListingProblem) and cp['retries'] == 1:
                event('复用采集标签页回首页重读')
                reconnect = None
            else:
                reconnect = restart
            home_required = True
            continue
        if interrupted(): return
        cp.pop('retried_url',None)
        new = []
        stamp = datetime.now().astimezone()
        if (cp.get('daily_new') or cp.get('mode','daily')=='daily') and str(stamp.date()) != cp['day']:
            stop_quota(db,row,cp,'已跨日，停止本次采集','不完整')
            return
        candidates=result['items']
        if cp.get('rotation'):
            add_site_sorts(cp,root,result)
            candidates=sorted(candidates,key=lambda item:review_order(item,by_rating),reverse=True)
        for item in candidates:
            pid = str(item.get('product_id') or '')
            if not pid or pid in seen or pid in past or not reviewed(item): continue
            item.update(captured_at=stamp.isoformat(),source_category=branch_for(root) or '浴室柜搜索')
            item['position'] += start-1
            items[pid] = item
            new.append(item)
            seen.add(pid)
            if len(seen) >= cp['daily_target']: break
        now=time.monotonic()
        cp['pace']=(cp.get('pace',[])+[[round(now-page_started,2),len(new)]])[-5:]
        page_started=now
        cp['daily_count'] = len(seen)
        if cp.get('rotation'):
            cp['preferred']=cp.get('preferred',0)+sum(map(preferred,new))
        cp['added'] += len(new)
        cp['batch_added'] += len(new)
        if cp['retries']: event('本页恢复成功')
        cp['pages'] += 1
        cp.pop('runtime_retries',None)
        cp.pop('page_retries',None)
        cp.pop('transient_failure',None)
        cp.pop('last_issue',None)
        if cp['pages']>=3: cp.pop('backoffs',None)
        cp['page'] += 1
        cp['retries'] = 0
        if cp.get('daily_new') and new:
            db.execute(sqlite_insert(hd_daily.FirstSeen).on_conflict_do_nothing(index_elements=['pid']),
                       [dict(pid=str(p['product_id']),day=cp['day']) for p in new])
        save_page(db,row.id,f"search-{cp['batch']}-{cp['index']}",url,start,end,total,new)
        if new: row.data = json.dumps(list(items.values()),ensure_ascii=False)
        if len(seen) >= cp['daily_target']:
            stop_quota(db,row,cp,label+'已达标','完成')
            return
        nxt = result.get('next')
        actual = urlparse(result.get('url') or url)
        valid_next = (nxt and nxt != url and search_page(nxt) and urlparse(nxt).path == actual.path
                      and set(parse_qsl(urlparse(root).query)).issubset(parse_qsl(urlparse(nxt).query)))
        if cp.get('daily_new') and end<total and cp['page']<PAGE_LIMIT and not valid_next:
            stop_quota(db,row,cp,'未找到有效下一页，需检查分页','已暂停')
            return
        next_url = nxt if valid_next and end<total and cp['page']<PAGE_LIMIT else None
        if visited is not None: visited.add(listing_key(url))
        if not advance_listing(cp,next_url,end,len(new),visited):
            if cp.get('daily_new'):
                hd_daily.finish_batch(db,row,cp,exhausted=True)
                return
            if cp.get('daily_target') and cp.get('mode') in ('new','run','daily'):
                wait_for_round(db,row,cp)
                return
            cp['empty_batches'] = 0 if cp['batch_added'] else cp['empty_batches']+1
            if cp['empty_batches'] >= 2 or cp['batch'] >= 10:
                reason = '连续两轮没有新增' if cp['empty_batches'] >= 2 else '达到本次 10 轮上限'
                cp.update(index=0,page=0,offset=0,url=cp['roots'][0],batch=1,batch_added=0,empty_batches=0)
                stop_quota(db,row,cp,reason,'已暂停')
                return
            cp.update(index=0,batch=cp['batch']+1,batch_added=0)
            home_required = True
            cp.update(url=cp['roots'][cp['index']],offset=0,page=0)
        if cp.get('daily_new') and (cp['pages']>=hd_daily.PAGE_BATCH or cp['added']>=hd_daily.ITEM_BATCH):
            hd_daily.finish_batch(db,row,cp)
            return
        progress(f"本页新增 {len(new)} · 本任务新增 {cp['added']}")
        # Only reduce idle time on clean, complete reads.
        wait=5 if cp.get('mode')=='new' and not result.get('rescanned') and not cp.get('last_issue') else 10
        if delay(wait): return



def run_category(capture_id, category):
    checkpoint={}
    session = None
    items = {}
    with SessionLocal() as db:
        row = db.get(Capture, capture_id)
        try:
            items = {item['product_id']: item for item in json.loads(row.data) if item.get('product_id')}
            checkpoint = json.loads(row.checkpoint)
            if checkpoint['category'] != category: raise ValueError('任务断点与类目不匹配')
            if checkpoint.get('daily_target'):
                if checkpoint.get('daily_new') and checkpoint['day']!=str(datetime.now().date()):
                    stop_quota(db,row,checkpoint,'已跨日，停止本次采集','不完整')
                    return
                seen = quota_state(db,row,checkpoint)
                if seen is None: return
                checkpoint['retries'] = 0
            if checkpoint.get("provider") == "playwright":
                from backend.public_browser import Reader
                return run_quota(db,row,checkpoint,items,None,None,Reader(),seen)
            if checkpoint.get("provider") in ("chrome","topapi"):
                checkpoint["provider"]="chrome"
                store=None
                target=ChromeReader()
            else:
                ensure_client()
                session = nested(cli('session', 'start', '--agent', 'codex', '--model', 'gpt-6',
                                     '--summary', 'Home Depot 浴室柜类目采集'), 'cli_session_id')
                row.session_id = session; db.commit()
                store = row.store_id
                store_cleanup.barrier()
                cli('store', 'open', '--id', store, '--expected-name', 'Homedepot-D28(+D59)-IDM',
                    '--session', session, '--request-timeout', '90s', timeout=100)
                if checkpoint.get('focus') or checkpoint.get('monitor') or checkpoint.get('daily_target'):
                    store_cleanup.remember(store)
                target = CaptureTab(row)
            if checkpoint.get('focus'):
                focus.collect(db,row,checkpoint,items,store,session,target)
                return
            if checkpoint.get('daily_target'):
                run_quota(db,row,checkpoint,items,store,session,target,seen)
                return
            if checkpoint.get('monitor'):
                run_monitor(db,row,checkpoint,items,store,session,target)
                return
            branches = ['with-tops', 'without-tops'] if category == 'bathroom-vanities' else [category]
            branch_index = checkpoint['branch_index']; branch = branches[branch_index]
            partition_url = checkpoint.get('partition_url')
            if partition_url: validate_partition_url(category, partition_url)
            branch_ids = set(checkpoint['branch_ids']); count_mismatch = checkpoint['count_mismatch']
            url = checkpoint['url']; visited = set(checkpoint['visited']); page_number = checkpoint['page_number']
            expected_start = checkpoint['expected_start']; initial_total = checkpoint['initial_total']
            round_no = checkpoint.get('round_no', 1)
            round_sets = checkpoint.get('round_sets', {})
            prior_sets = checkpoint.get('prior_sets')
            round_unstable = checkpoint.get('round_unstable', False)
            round_full = checkpoint.get('round_full', expected_start == 1)
            # A resumed offset can have shifted while the job was stopped. Compare
            # the previous committed page before accepting any further results.
            previous = db.scalars(select(CapturePage).where(
                CapturePage.capture_id == capture_id, CapturePage.branch == branch,
                CapturePage.end == expected_start - 1
            ).order_by(CapturePage.id.desc())).first()
            if previous and url and expected_start > 1:
                parsed_previous = urlparse(previous.url)
                if (parsed_previous.scheme != 'https' or parsed_previous.hostname not in ('homedepot.com', 'www.homedepot.com')
                    or parsed_previous.path != urlparse(partition_url or CATEGORIES[branch][1]).path):
                    raise ValueError('上一页地址不属于指定类目，无法安全续采')
                check = read_listing(store, session, target, previous.url)
                if (not isinstance(check, dict) or check.get('range') != [previous.start, previous.end, previous.total]
                    or {str(x['product_id']) for x in check.get('items', [])} != set(json.loads(previous.product_ids))):
                    url = previous.url
                    visited.discard(url)
                    expected_start = previous.start
                    initial_total = None
                    round_unstable = True
                    round_full = False
            paused = False
            while url:
                db.refresh(row)
                if row.status == '暂停中':
                    row.status = '已暂停'; row.error = '任务已暂停，可从已完成页面继续'; db.commit()
                    paused = True; break
                current_url, current_branch = url, branch
                parsed = urlparse(url)
                if parsed.scheme != 'https' or parsed.hostname not in ('homedepot.com','www.homedepot.com') or parsed.path != urlparse(partition_url or CATEGORIES[branch][1]).path:
                    raise ValueError('分页链接超出指定类目，已停止')
                if partition_url:
                    initial_query = [(k, v) for k, v in parse_qsl(urlparse(partition_url).query) if k.lower() != 'nao']
                    page_query = [(k, v) for k, v in parse_qsl(parsed.query) if k.lower() != 'nao']
                    if any(pair not in page_query for pair in initial_query):
                        raise ValueError('分页链接缺少分区筛选条件，已保留断点')
                if url in visited: raise ValueError('分页链接重复，已停止')
                visited.add(url)
                result = read_listing(store, session, target, url)
                if not isinstance(result, dict) or not result.get('range'): raise ValueError('未找到分页范围，页面可能被拦截或结构已变化')
                start, end, total = result['range']
                if initial_total is None: initial_total = total
                elif total != initial_total:
                    round_unstable = True
                    initial_total = total
                if start != expected_start or end < start: raise ValueError(f'分页范围异常：{start}-{end}，预期从 {expected_start} 开始')
                records = result.get('items', [])
                if len(records) < end-start+1:
                    raise ValueError(f'第 {page_number+1} 页应有至少 {end-start+1} 条，实际识别 {len(records)} 条；本页未提交，请检查紫鸟页面滚动能力')
                if len(records) != end-start+1: count_mismatch = True
                for item in records:
                    item['position'] += start-1
                    item['captured_at'] = datetime.now(timezone.utc).isoformat()
                    item['source_category'] = branch
                    branch_ids.add(item['product_id'])
                    round_sets.setdefault(current_branch, [])
                    if str(item['product_id']) not in round_sets[current_branch]: round_sets[current_branch].append(str(item['product_id']))
                    items[item['product_id']] = item
                page_number += 1; expected_start = end+1
                row.url = partition_url or CATEGORIES[category][1]; row.data = json.dumps(list(items.values()), ensure_ascii=False)
                row.error = f'第 {round_no}/3 轮；{CATEGORIES[branch][0]}：第 {page_number} 页，范围 {start}-{end} / {total}，累计 {len(items)} 条'
                branch_pages = sum(urlparse(link).path == parsed.path for link in visited)
                if end >= total or branch_pages >= PAGE_LIMIT:
                    if end < total: round_unstable = True
                    if len(round_sets.get(current_branch, [])) != total: round_unstable = True
                    branch_index += 1
                    if branch_index < len(branches):
                        branch = branches[branch_index]; url = CATEGORIES[branch][1]
                        expected_start = 1; initial_total = None; branch_ids = set()
                    else:
                        current_sets = {k: sorted(v) for k, v in round_sets.items()}
                        verified = bool(round_full and not round_unstable and prior_sets is not None and current_sets == prior_sets)
                        if verified or round_no >= 3:
                            url = None
                        else:
                            prior_sets = current_sets if round_full and not round_unstable else None
                            round_no += 1; round_sets = {}; round_unstable = False; round_full = True
                            branch_index = 0; branch = branches[0]; branch_ids = set()
                            expected_start = 1; initial_total = None; visited = set()
                            url = partition_url or CATEGORIES[branch][1]
                else:
                    url = result.get('next')
                    if not url: raise ValueError(f'网站未提供下一页，已读取至 {end} / {total}，结果不完整')
                save_page(db, capture_id, current_branch, current_url, start, end, total, records)
                row.checkpoint = json.dumps({'category': category, 'branch_index': branch_index, 'branch_ids': list(branch_ids), 'count_mismatch': count_mismatch, 'url': url, 'visited': list(visited), 'page_number': page_number, 'expected_start': expected_start, 'initial_total': initial_total, 'round_no': round_no, 'round_sets': round_sets, 'prior_sets': prior_sets, 'round_unstable': round_unstable, 'round_full': round_full, 'partition_url': partition_url})
                db.commit()
                time.sleep(10)
            if not paused:
                row.status = '完成' if verified and not count_mismatch else '不完整'
                row.error = f'完成 {round_no} 轮、{page_number} 页，累计 {len(items)} 条；' + ('两轮商品集合一致，动态网站仍非严格快照' if verified and not count_mismatch else '三轮内未确认稳定，仍可能遗漏')
        except Exception as exc:
            # Discard every uncommitted change from the current page before recording
            # the error. Products and the checkpoint must advance together.
            db.rollback()
            row = db.get(Capture, capture_id)
            items = {item['product_id']: item for item in json.loads(row.data) if item.get('product_id')}
            saved=json.loads(row.checkpoint or '{}')
            if row.status=='暂停中':
                row.status='已暂停'
                row.error='手动暂停'
            else:
                row.status = '不完整' if items else '失败'
                row.error = str(exc)[:2000]
                if saved.get('daily_new') and saved.get('url') and temporary_failure(exc):
                    saved['runtime_failed_at']=datetime.now().isoformat(timespec='seconds')
                    row.checkpoint=json.dumps(saved)
        finally:
            if session:
                try: cli('session', 'end', session, timeout=30)
                except Exception: pass
            if checkpoint.get('daily_new'):
                saved=json.loads(row.checkpoint)
                saved['ended_at']=datetime.now().isoformat(timespec='seconds')
                row.checkpoint=json.dumps(saved)
            db.commit(); lock.release()

@router.post('/category-runs')
def create_category_run(req: CategoryRequest):
    provider = req.provider or "chrome"
    if provider=="playwright" and (req.category!="bathroom-vanities" or not req.daily_target or req.details_only):
        raise HTTPException(400,"Playwright 仅用于前台列表任务")
    if req.daily_target and (req.category != 'bathroom-vanities' or req.details_only): raise HTTPException(400,'每日目标仅适用于浴室柜批量搜索')
    if req.category not in CATEGORIES: raise HTTPException(400, '请选择有效的浴室柜子类目')
    validate_category_mapping(req.category, req.giga_category)
    try: partition_url = validate_partition_url(req.category, req.partition_url) if req.partition_url else None
    except ValueError as exc: raise HTTPException(400, str(exc))
    if not lock.acquire(blocking=False): raise HTTPException(409, '已有采集任务运行中')
    try:
        with SessionLocal() as db:
            initial = {'provider': provider, 'category': req.category, 'branch_index': 0, 'branch_ids': [], 'count_mismatch': False, 'url': partition_url or CATEGORIES['with-tops' if req.category == 'bathroom-vanities' else req.category][1], 'partition_url': partition_url, 'visited': [], 'page_number': 0, 'expected_start': 1, 'initial_total': None}
            if req.category == 'bathroom-vanities':
                initial.update(monitor=True, details_only=req.details_only)
                if req.daily_target and not req.details_only:
                    initial['max_minutes']=req.max_minutes
                    if req.max_minutes:
                        initial['deadline']=(datetime.now()+timedelta(minutes=req.max_minutes)).isoformat()
                    initial.update(daily_target=req.daily_target, mode=req.mode, day=str(datetime.now().date()),url=VANITY_SEARCH)
            row = Capture(store_id='27090304716803', session_id='', target_id='', giga_category=req.giga_category, checkpoint=json.dumps(initial),
                          created_at=datetime.now(timezone.utc).isoformat(), status='运行中', url=partition_url or CATEGORIES[req.category][1])
            db.add(row); db.commit(); db.refresh(row); capture_id = row.id
        threading.Thread(target=run_category, args=(capture_id, req.category), daemon=True).start()
        return {'id': capture_id}
    except Exception:
        lock.release(); raise

def run_capture(capture_id: int, req: CaptureRequest):
    with SessionLocal() as db:
        row = db.get(Capture, capture_id)
        try:
            script = base64.b64encode(SCRIPT.encode('utf-8')).decode('ascii')
            cli = shutil.which('ziniao-cli.cmd') if os.name == 'nt' else shutil.which('ziniao-cli')
            if not cli:
                raise ValueError('未找到 ziniao-cli，请安装并加入 PATH')
            if os.name == 'nt':
                entry = Path(cli).parent / 'node_modules' / '@ziniao-open' / 'cli' / 'scripts' / 'run.js'
                node = shutil.which('node')
                if not node or not entry.is_file():
                    raise ValueError('无法找到紫鸟 CLI 的 Node 入口')
                command = [node, str(entry)]
            else:
                command = [cli]
            proc = subprocess.run(command + ['page', 'exec', '--session', req.session_id,
                '--store-id', req.store_id, '--target-id', req.target_id, '--base64', script],
                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=90,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            if proc.returncode:
                raise ValueError((proc.stdout or proc.stderr or '紫鸟命令失败')[:2000])
            payload = json.loads(proc.stdout)
            if payload.get('ok') is False:
                raise ValueError(json.dumps(payload.get('error'), ensure_ascii=False))
            # CLI versions wrap Runtime.evaluate differently; unwrap only explicit result/value containers.
            value = payload
            for _ in range(6):
                if isinstance(value, dict) and isinstance(value.get('items'), list): break
                if not isinstance(value, dict): break
                value = value.get('data', value.get('result', value.get('value')))
            if not isinstance(value, dict) or not isinstance(value.get('items'), list):
                raise ValueError('无法识别紫鸟返回格式，请核对 CLI 版本和页面状态')
            if not value['items']:
                raise ValueError('未识别到商品卡片：页面可能未加载、受限或结构已变化')
            row.url = value.get('url', '')
            row.data = json.dumps(value['items'], ensure_ascii=False)
            row.status = '试采完成'
        except (OSError, subprocess.TimeoutExpired, ValueError, json.JSONDecodeError) as exc:
            row.status = '失败'
            row.error = str(exc)[:2000]
        finally:
            db.commit()
            lock.release()

@router.post('/captures')
def create_capture(req: CaptureRequest):
    if not lock.acquire(blocking=False):
        raise HTTPException(409, '已有采集任务运行中')
    try:
        with SessionLocal() as db:
            row = Capture(store_id=req.store_id.strip(), session_id=req.session_id.strip(),
                          target_id=req.target_id.strip(), created_at=datetime.now(timezone.utc).isoformat(), status='运行中')
            db.add(row); db.commit(); db.refresh(row); capture_id = row.id
        threading.Thread(target=run_capture, args=(capture_id, req), daemon=True).start()
        return {'id': capture_id}
    except Exception:
        lock.release()
        raise

@router.post('/captures/{capture_id}/resume')
def resume_capture(capture_id: int):
    return restart_capture(capture_id)


def restart_capture(capture_id,automatic=False):
    if not lock.acquire(blocking=False): raise HTTPException(409, '已有采集任务运行中')
    try:
        with SessionLocal() as db:
            row = db.get(Capture, capture_id)
            if not row: raise HTTPException(404, '采集记录不存在')
            if row.status not in (('等待补采',) if automatic else ('失败', '不完整', '已暂停')): raise HTTPException(409, '仅可续采失败、不完整或已暂停的任务')
            if not row.checkpoint: raise HTTPException(409, '旧任务没有分页断点，无法安全续采；请新建任务')
            try: checkpoint = json.loads(row.checkpoint); category = checkpoint['category']
            except (ValueError, KeyError, TypeError): raise HTTPException(409, '任务断点损坏，无法续采')
            if checkpoint.get('daily_new'): raise HTTPException(409,'请在每日新品计划中恢复')
            if checkpoint.get('daily_target') and checkpoint.get('mode','daily')=='daily' and checkpoint.get('day') != str(datetime.now().date()):
                raise HTTPException(409,'此任务已跨日，请新建今日采集')
            if category not in CATEGORIES or not checkpoint.get('url'): raise HTTPException(409, '任务没有可继续的分页断点')
            if checkpoint.get('max_minutes'):
                if automatic and datetime.now().isoformat()>=checkpoint.get('deadline',''):
                    row.status='已暂停'
                    row.error='已到单次时长上限'
                    db.commit()
                    lock.release()
                    return {'id':capture_id}
                if not automatic:
                    checkpoint['deadline']=(datetime.now()+timedelta(minutes=checkpoint['max_minutes'])).isoformat()
            checkpoint.pop('retried_url',None)
            row.checkpoint=json.dumps(checkpoint)
            row.status = '运行中'; row.error = '正在从上次完成的页面继续'; db.commit()
        threading.Thread(target=run_category, args=(capture_id, category), daemon=True).start()
        return {'id': capture_id}
    except Exception:
        lock.release(); raise

@router.post('/captures/{capture_id}/pause')
def pause_capture(capture_id: int):
    with SessionLocal() as db:
        row = db.get(Capture, capture_id)
        if not row: raise HTTPException(404, '采集记录不存在')
        if row.status=='等待补采':
            row.status='已暂停'; row.error='手动暂停'; db.commit()
            return {'ok':True}
        if row.status != '运行中' or not row.checkpoint: raise HTTPException(409, '仅可暂停运行中的类目采集')
        row.status = '暂停中'; row.error = '正在完成当前页后暂停'; db.commit()
        return {'ok': True}

@router.get('/captures')
def list_captures():
    with SessionLocal() as db:
        rows = db.scalars(select(Capture).order_by(Capture.id.desc()).limit(50)).all()
        result = []
        for r in rows:
            items = json.loads(r.data)
            cp = json.loads(r.checkpoint or '{}')
            result.append({'id': r.id, 'created_at': r.created_at, 'status': r.status, 'error': r.error,
                           'url': r.url, 'items': items[:100], 'count': len(items), 'daily_target':cp.get('daily_target'), 'daily_count':cp.get('daily_count',0), 'focus':cp.get('focus',False), 'events':cp.get('events',[]), 'retries':cp.get('retries',0), 'restarts':cp.get('restarts',0), 'store_id': r.store_id, 'giga_category': r.giga_category, 'can_resume': bool(r.checkpoint and json.loads(r.checkpoint).get('url'))})
        return result

@router.delete('/captures/{capture_id}')
def delete_capture(capture_id: int):
    with SessionLocal() as db:
        row = db.get(Capture, capture_id)
        if not row: raise HTTPException(404, '采集记录不存在')
        if row.status not in ('失败', '不完整'): raise HTTPException(409, '只能删除失败或不完整的采集记录')
        db.execute(delete(CaptureProduct).where(CaptureProduct.capture_id == capture_id))
        db.execute(delete(CapturePage).where(CapturePage.capture_id == capture_id))
        db.delete(row); db.commit()
        return {'ok': True}

class CaptureCategoryUpdate(BaseModel):
    giga_category: str = Field(min_length=1)

@router.put('/captures/{capture_id}/category')
def set_capture_category(capture_id: int, req: CaptureCategoryUpdate):
    validate_giga_category(req.giga_category)
    with SessionLocal() as db:
        row = db.get(Capture, capture_id)
        if not row: raise HTTPException(404, '任务不存在')
        if row.status == '运行中': raise HTTPException(409, '运行中的采集不能更改类目')
        row.giga_category = req.giga_category; db.commit()
        return {'ok': True}

@router.get('/items')
def category_items(giga_category: str, page: int = 1, size: int = 100, min_price: float | None = None, max_price: float | None = None, min_rating: float | None = None, min_reviews: int | None = None):
    if page < 1 or size < 1 or size > 200: raise HTTPException(400, '分页参数无效')
    validate_giga_category(giga_category)
    with SessionLocal() as db:
        if giga_category == 'Bathroom Vanities':
            pool = daily_pool(db, giga_category)
            latest = [days[max(days)] for days in pool.values()]
            latest.sort(key=lambda x:x['captured_at'], reverse=True)
            items = [dict(item, capture_status=item['status']) for item in latest
                     if item_matches(item, min_price, max_price, min_rating, min_reviews)]
            ids = {item['capture_id'] for item in latest}
            sources = [dict(r._mapping) for r in db.execute(select(
                Capture.id, Capture.status, Capture.url, Capture.created_at
            ).where(Capture.id.in_(ids)).order_by(Capture.id.desc()))]
            return {'total': len(items), 'items': items[(page-1)*size:page*size], 'sources': sources}
        rows = db.scalars(select(Capture).where(Capture.giga_category == giga_category).order_by(Capture.id.desc())).all()
        seen_sources, seen_products, items, sources = set(), set(), [], []
        for row in rows:
            if row.url in seen_sources: continue
            records = json.loads(row.data)
            if not records: continue
            seen_sources.add(row.url)
            sources.append({'id': row.id, 'status': row.status, 'url': row.url, 'created_at': row.created_at})
            for item in records:
                if item.get('product_id') in seen_products: continue
                seen_products.add(item.get('product_id'))
                item['capture_id'] = row.id
                item.setdefault('captured_at', row.created_at)
                item['capture_status'] = row.status
                items.append(item)
        items = [item for item in items if item_matches(item, min_price, max_price, min_rating, min_reviews)]
        return {'total': len(items), 'items': items[(page-1)*size:page*size], 'sources': sources}

@router.get('/history/{product_id}')
def product_history(product_id: str, giga_category: str):
    validate_giga_category(giga_category)
    with SessionLocal() as db:
        days = daily_pool(db, giga_category, product_id).get(product_id, {})
        points = []
        if days:
            today = datetime.now().date()
            day = min(days)
            while day <= today:
                item = days.get(day, {})
                points.append(dict(day=str(day), status=item.get('status','缺测'), source=item.get('source','—'),
                                   **{k:item.get(k) for k in (*METRICS,'capture_id','captured_at')}))
                day += timedelta(days=1)
        return {'product_id': product_id, 'points': points}


def item_matches(item, min_price, max_price, min_rating, min_reviews):
    for field, threshold, op in [('price', min_price, 'min'), ('price', max_price, 'max'), ('rating', min_rating, 'min'), ('reviews', min_reviews, 'min')]:
        if threshold is None: continue
        value = item.get(field)
        if not isinstance(value, (int, float)) or (op == 'min' and value < threshold) or (op == 'max' and value > threshold): return False
    return True

@router.get('/captures/{capture_id}/items')
def capture_items(capture_id: int, page: int = 1, size: int = 100, min_price: float | None = None, max_price: float | None = None, min_rating: float | None = None, min_reviews: int | None = None):
    if page < 1 or size < 1 or size > 200: raise HTTPException(400, '分页参数无效')
    with SessionLocal() as db:
        row = db.get(Capture, capture_id)
        if not row: raise HTTPException(404, '任务不存在')
        items = json.loads(row.data)
        for item in items:
            item.setdefault('captured_at', row.created_at)
        items = [item for item in items if item_matches(item, min_price, max_price, min_rating, min_reviews)]
        return {'total': len(items), 'items': items[(page-1)*size:page*size]}

import backend.focus as focus

def category_tick():
    from backend.market_scope import scheduled
    scheduled('hd')
    if lock.locked(): return
    now=datetime.now()
    with SessionLocal() as db:
        pending=db.scalars(select(Capture).where(Capture.status=='等待补采').order_by(Capture.id)).all()
        for row in sorted(pending,key=lambda r:json.loads(r.checkpoint)['next_round']):
            cp=json.loads(row.checkpoint)
            if cp.get('mode')=='daily' and cp.get('day')!=str(now.date()):
                row.status='不完整'; row.error='当日累计已跨日'; db.commit()
                continue
            if cp['next_round']<=now.isoformat():
                restart_capture(row.id,automatic=True)
            break


from backend import hd_selection, hd_daily
hd_daily.Daily.__table__.create(engine,checkfirst=True)
hd_daily.FirstSeen.__table__.create(engine,checkfirst=True)
hd_selection.Settings.__table__.create(engine,checkfirst=True)
hd_selection.Pick.__table__.create(engine,checkfirst=True)
