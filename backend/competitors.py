"""Home Depot pilot collection from an already opened Ziniao page."""
import base64
import json
import os
import shutil
import subprocess
import threading
import time
from urllib.parse import urlparse
from pathlib import Path
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Integer, String, Text, select, inspect, text
from sqlalchemy.orm import Mapped, mapped_column

from backend.main import Base, SessionLocal, engine, Product

router = APIRouter(prefix='/api/competitors', tags=['竞品采集'])
lock = threading.Lock()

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

Base.metadata.create_all(engine)
with engine.begin() as conn:
    for table in ('competitor_captures', 'competitor_schedules'):
        if 'giga_category' not in {c['name'] for c in inspect(conn).get_columns(table)}:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN giga_category VARCHAR NOT NULL DEFAULT ''"))
    if 'checkpoint' not in {c['name'] for c in inspect(conn).get_columns('competitor_captures')}:
        conn.execute(text("ALTER TABLE competitor_captures ADD COLUMN checkpoint TEXT NOT NULL DEFAULT ''"))
with SessionLocal() as db:
    for interrupted in db.scalars(select(Capture).where(Capture.status == '运行中')).all():
        interrupted.status = '不完整'
        interrupted.error = '后端重启导致任务中断，已保留已采集数据，请重新启动采集'
    db.commit()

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
   const price = card.querySelector('#standard-price')?.innerText.replace(/\s/g,'').match(/\$([\d,]+)\.(\d{2})/);
   const title = card.querySelector('[data-testid="attribute-product-label"]')?.innerText.trim() || null;
   items.push({product_id:m[1], url:u.origin+u.pathname, title, brand:card.querySelector('[data-testid="attribute-brandname-inline"]')?.innerText.trim()||null, model:text.match(/Model#\s*([^\n]+)/)?.[1]||null, price:price ? Number((price[1]+'.'+price[2]).replace(/,/g,'')) : null, rating:rating ? Number(rating[1]) : null, reviews:rating ? Number(rating[2].replace(/,/g,'')) : null, sponsored:/\bSponsored\b/i.test(text), text:text.slice(0,3000), image_url:card.querySelector('[data-testid="product-image__wrapper"] img')?.src||null, position:Number(card.getAttribute('clickid')?.match(/ProductPod-_-([0-9]+)-_-/)?.[1])||items.length+1});
 }
 const range = document.body.innerText.match(/Viewing\s+([\d,]+)\s*[-–]\s*([\d,]+)\s+of\s+([\d,]+)/i);
 const next = document.querySelector('a[aria-label="Skip to Next Page"]');
 return {url:location.href,title:document.title,items, range:range ? range.slice(1).map(x=>Number(x.replace(/,/g,''))) : null, next:next?.href||null};
})()'''

CATEGORIES = {
    'bathroom-vanities': ('浴室柜', 'https://www.homedepot.com/b/Bath-Bathroom-Vanities-Bathroom-Vanities-with-Tops/N-5yc1vZcfw5'),
    'with-tops': ('浴室柜（带台面）', 'https://www.homedepot.com/b/Bath-Bathroom-Vanities-Bathroom-Vanities-with-Tops/N-5yc1vZcfw5'),
    'without-tops': ('浴室柜（不带台面）', 'https://www.homedepot.com/b/Bath-Bathroom-Vanities-Bathroom-Vanities-without-Tops/N-5yc1vZcfv9'),
}

class ScheduleRequest(BaseModel):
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
                 'remaining_days': r.remaining_days, 'enabled': bool(r.enabled), 'last_message': r.last_message} for r in rows]

@router.post('/schedules')
def create_schedule(req: ScheduleRequest):
    if req.platform != 'homedepot' or req.category not in CATEGORIES: raise HTTPException(400, '不支持该平台或类目')
    validate_category_mapping(req.category, req.giga_category)
    try: start = datetime.fromisoformat(req.start_at)
    except ValueError: raise HTTPException(400, '开始时间格式无效')
    if start.tzinfo is not None: raise HTTPException(400, '请使用本机时间')
    if start <= datetime.now(): raise HTTPException(400, '开始时间必须晚于当前时间')
    with SessionLocal() as db:
        row = CollectionSchedule(platform=req.platform, category=req.category, giga_category=req.giga_category, next_run=start.isoformat(timespec='seconds'), remaining_days=req.days, enabled=1, last_message='等待执行')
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
        rows = db.scalars(select(CollectionSchedule).where(CollectionSchedule.enabled == 1).order_by(CollectionSchedule.next_run)).all()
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
                result = create_category_run(CategoryRequest(category=row.category, giga_category=row.giga_category))
            except HTTPException as exc:
                if exc.status_code == 409: continue
                row.last_message = str(exc.detail); db.commit(); continue
            row.remaining_days -= 1
            row.next_run = (due + timedelta(days=1)).isoformat(timespec='seconds')
            row.last_message = f"已启动采集任务 #{result['id']}"
            if row.remaining_days == 0: row.enabled = 0
            db.commit()

def schedule_loop():
    while True:
        try: schedule_tick()
        except Exception: pass
        time.sleep(20)

def cli_command():
    cli = shutil.which('ziniao-cli.cmd') if os.name == 'nt' else shutil.which('ziniao-cli')
    if not cli: raise ValueError('未找到 ziniao-cli，请安装并加入 PATH')
    if os.name != 'nt': return [cli]
    entry = Path(cli).parent / 'node_modules' / '@ziniao-open' / 'cli' / 'scripts' / 'run.js'
    node = shutil.which('node')
    if not node or not entry.is_file(): raise ValueError('无法找到紫鸟 CLI 的 Node 入口')
    return [node, str(entry)]

def client_status():
    proc = subprocess.run(cli_command() + ['doctor'], capture_output=True, text=True,
                          encoding='utf-8', errors='replace', timeout=35)
    output = proc.stdout + proc.stderr
    if '紫鸟客户端未启动或本地服务未就绪' in output:
        return {'state': 'not_running', 'message': '紫鸟客户端未启动或本地服务未就绪'}
    if '客户端已启动，但尚未登录' in output or 'CLIENT_LOGGED_OUT' in output:
        return {'state': 'login_required', 'message': '请在紫鸟客户端选择企业登录并完成验证'}
    if '客户端登录用户:' in output and 'ZClaw Bridge 连通正常' in output and 'API Key 有效' in output:
        return {'state': 'ready', 'message': '紫鸟客户端已登录，连接正常'}
    return {'state': 'error', 'message': '紫鸟认证、终端绑定或连接检查未通过，请运行 ziniao-cli doctor 查看详情'}

def ensure_client():
    status = client_status()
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
    if status['state'] != 'ready': raise ValueError(status['message'])

@router.get('/client-status')
def get_client_status():
    try: return client_status()
    except (OSError, subprocess.SubprocessError, ValueError): return {'state': 'error', 'message': '无法检查紫鸟客户端，请检查 CLI 安装'}

def cli(*args, json_result=True, timeout=100):
    # Only repeat explicitly rejected read-only operations; never replay an uncertain store open or navigation.
    safe = args[:2] in (('session', 'start'), ('page', 'list'), ('page', 'exec'), ('page', 'wait-element'), ('page', 'scroll')) or (args[:2] == ('page', 'visit') and '--new-page' not in args)
    for attempt in range(4):
        proc = subprocess.run(cli_command() + list(args), capture_output=True, text=True,
                              encoding='utf-8', errors='replace', timeout=timeout)
        output = proc.stdout or proc.stderr or '紫鸟命令失败'
        dependency_failed = 'session_dependency_unavailable' in output
        if dependency_failed and safe and attempt < 3:
            time.sleep((2, 5, 10)[attempt]); continue
        break
    if proc.returncode or dependency_failed: raise ValueError(output[:2000])
    if not json_result: return None
    start = proc.stdout.find('{')
    if start < 0: raise ValueError('紫鸟 CLI 未返回 JSON：' + proc.stdout[:500])
    payload = json.loads(proc.stdout[start:])
    if payload.get('ok') is False: raise ValueError(json.dumps(payload.get('error'), ensure_ascii=False))
    return payload

def nested(payload, key):
    value = payload
    for _ in range(8):
        if not isinstance(value, dict): break
        if key in value: return value[key]
        value = value.get('data', value.get('result', value.get('value')))
    raise ValueError('紫鸟返回缺少 ' + key)

class CategoryRequest(BaseModel):
    category: str
    giga_category: str = Field(min_length=1)

def run_category(capture_id, category):
    session = None
    items = {}
    with SessionLocal() as db:
        row = db.get(Capture, capture_id)
        try:
            items = {item['product_id']: item for item in json.loads(row.data) if item.get('product_id')}
            checkpoint = json.loads(row.checkpoint)
            if checkpoint['category'] != category: raise ValueError('任务断点与类目不匹配')
            ensure_client()
            session = nested(cli('session', 'start', '--agent', 'other', '--model', 'other',
                                 '--summary', 'Home Depot 浴室柜类目采集'), 'cli_session_id')
            row.session_id = session; db.commit()
            store = row.store_id
            cli('store', 'open', '--id', store, '--expected-name', 'Homedepot-D28(+D59)-IDM',
                '--session', session, '--request-timeout', '90s', timeout=100)
            pages = nested(cli('page', 'list', '--store-id', store, '--session', session), 'pages')
            buyer = [p for p in pages if urlparse(p.get('url', '')).hostname in ('homedepot.com','www.homedepot.com')]
            if len(buyer) > 1: raise ValueError('存在多个 Home Depot 买家标签页，请保留一个后重试')
            target = buyer[0]['targetId'] if buyer else None
            if not target:
                # Do not replace a seller tab when the client cannot open a new page.
                cli('page', 'visit', '--store-id', store, '--session', session, '--new-page',
                    '--url', CATEGORIES[category][1], '--wait-until', 'domcontentloaded', json_result=False)
                pages = nested(cli('page', 'list', '--store-id', store, '--session', session), 'pages')
                buyer = [p for p in pages if urlparse(p.get('url', '')).hostname in ('homedepot.com','www.homedepot.com')]
                if len(buyer) != 1: raise ValueError('无法唯一定位新建的买家标签页')
                target = buyer[0]['targetId']
            row.target_id = target; db.commit()
            branches = ['with-tops', 'without-tops'] if category == 'bathroom-vanities' else [category]
            branch_index = checkpoint['branch_index']; branch = branches[branch_index]
            branch_ids = set(checkpoint['branch_ids']); count_mismatch = checkpoint['count_mismatch']
            url = checkpoint['url']; visited = set(checkpoint['visited']); page_number = checkpoint['page_number']
            expected_start = checkpoint['expected_start']; initial_total = checkpoint['initial_total']
            while url:
                parsed = urlparse(url)
                if parsed.scheme != 'https' or parsed.hostname not in ('homedepot.com','www.homedepot.com') or parsed.path != urlparse(CATEGORIES[branch][1]).path:
                    raise ValueError('分页链接超出指定类目，已停止')
                if url in visited: raise ValueError('分页链接重复，已停止')
                visited.add(url)
                cli('page', 'visit', '--store-id', store, '--session', session, '--target-id', target,
                    '--url', url, '--wait-until', 'domcontentloaded', '--timeout', '45000', json_result=False)
                cli('page', 'wait-element', '--store-id', store, '--session', session, '--target-id', target,
                    '--selector', '[data-testid="product-pod"][clickid*="ProductListing"]', '--timeout', '30000', json_result=False)
                encoded = base64.b64encode(SCRIPT.encode('utf-8')).decode('ascii')
                page_items = {}; result = None; page_range = None; next_url = None
                for step in range(13):
                    if step:
                        cli('page', 'scroll', '--store-id', store, '--session', session, '--target-id', target,
                            '--y', '900', json_result=False)
                        time.sleep(0.3)
                    result = nested(cli('page', 'exec', '--store-id', store, '--session', session,
                                        '--target-id', target, '--base64', encoded), 'result')
                    if not isinstance(result, dict): continue
                    page_range = result.get('range') or page_range
                    next_url = result.get('next') or next_url
                    for product in result.get('items', []): page_items[product['product_id']] = product
                if isinstance(result, dict):
                    result['items'] = sorted(page_items.values(), key=lambda item: item['position'])
                    result['range'] = page_range; result['next'] = next_url
                if not isinstance(result, dict) or not result.get('range'): raise ValueError('未找到分页范围，页面可能被拦截或结构已变化')
                start, end, total = result['range']
                if initial_total is None: initial_total = total
                elif total != initial_total: raise ValueError(f'网站结果总数从 {initial_total} 变化到 {total}，无法确认快照完整性')
                if start != expected_start or end < start: raise ValueError(f'分页范围异常：{start}-{end}，预期从 {expected_start} 开始')
                records = result.get('items', [])
                if len(records) < end-start+1:
                    for item in records:
                        item['position'] += start-1
                        item['captured_at'] = datetime.now(timezone.utc).isoformat()
                        item['source_category'] = branch
                        items.setdefault(item['product_id'], item)
                    row.data = json.dumps(list(items.values()), ensure_ascii=False); db.commit()
                    raise ValueError(f'第 {page_number+1} 页应有至少 {end-start+1} 条，实际识别 {len(records)} 条；已保存已读取商品，请检查紫鸟页面滚动能力')
                if len(records) != end-start+1: count_mismatch = True
                for item in records:
                    item['position'] += start-1
                    item['captured_at'] = datetime.now(timezone.utc).isoformat()
                    item['source_category'] = branch
                    branch_ids.add(item['product_id'])
                    items[item['product_id']] = item
                page_number += 1; expected_start = end+1
                row.url = CATEGORIES[category][1]; row.data = json.dumps(list(items.values()), ensure_ascii=False)
                row.status = '运行中'; row.error = f'{CATEGORIES[branch][0]}：第 {page_number} 页，页面范围 {start}-{end} / {total}，去重 {len(items)} 条'
                if end >= total:
                    if len(branch_ids) != total: raise ValueError(f'网站显示 {total} 条，但该分支去重后仅 {len(branch_ids)} 条，可能有重复或遗漏')
                    branch_index += 1
                    if branch_index < len(branches):
                        branch = branches[branch_index]; url = CATEGORIES[branch][1]
                        expected_start = 1; initial_total = None; branch_ids = set()
                    else: url = None
                else:
                    url = result.get('next')
                    if not url: raise ValueError(f'网站未提供下一页，已读取至 {end} / {total}，结果不完整')
                row.checkpoint = json.dumps({'category': category, 'branch_index': branch_index, 'branch_ids': list(branch_ids), 'count_mismatch': count_mismatch, 'url': url, 'visited': list(visited), 'page_number': page_number, 'expected_start': expected_start, 'initial_total': initial_total})
                db.commit()
                time.sleep(1)
            row.status = '不完整' if count_mismatch else '完成'; row.error = f'完成 {page_number} 页，去重 {len(items)} 条' + ('；页面卡片数与分页口径不同，需核实完整性' if count_mismatch else '')
        except Exception as exc:
            row.status = '不完整' if items else '失败'; row.error = str(exc)[:2000]
        finally:
            if session:
                try: cli('session', 'end', session, timeout=30)
                except Exception: pass
            db.commit(); lock.release()

@router.post('/category-runs')
def create_category_run(req: CategoryRequest):
    if req.category not in CATEGORIES: raise HTTPException(400, '请选择有效的浴室柜子类目')
    validate_category_mapping(req.category, req.giga_category)
    if not lock.acquire(blocking=False): raise HTTPException(409, '已有采集任务运行中')
    try:
        with SessionLocal() as db:
            initial = {'category': req.category, 'branch_index': 0, 'branch_ids': [], 'count_mismatch': False, 'url': CATEGORIES['with-tops' if req.category == 'bathroom-vanities' else req.category][1], 'visited': [], 'page_number': 0, 'expected_start': 1, 'initial_total': None}
            row = Capture(store_id='27090304716803', session_id='', target_id='', giga_category=req.giga_category, checkpoint=json.dumps(initial),
                          created_at=datetime.now(timezone.utc).isoformat(), status='运行中', url=CATEGORIES[req.category][1])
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
                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=90)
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
    if not lock.acquire(blocking=False): raise HTTPException(409, '已有采集任务运行中')
    try:
        with SessionLocal() as db:
            row = db.get(Capture, capture_id)
            if not row: raise HTTPException(404, '采集记录不存在')
            if row.status not in ('失败', '不完整'): raise HTTPException(409, '仅可续采失败或不完整的任务')
            if not row.checkpoint: raise HTTPException(409, '旧任务没有分页断点，无法安全续采；请新建任务')
            try: checkpoint = json.loads(row.checkpoint); category = checkpoint['category']
            except (ValueError, KeyError, TypeError): raise HTTPException(409, '任务断点损坏，无法续采')
            if category not in CATEGORIES or not checkpoint.get('url'): raise HTTPException(409, '任务没有可继续的分页断点')
            row.status = '运行中'; row.error = '正在从上次完成的页面继续'; db.commit()
        threading.Thread(target=run_category, args=(capture_id, category), daemon=True).start()
        return {'id': capture_id}
    except Exception:
        lock.release(); raise

@router.get('/captures')
def list_captures():
    with SessionLocal() as db:
        rows = db.scalars(select(Capture).order_by(Capture.id.desc()).limit(50)).all()
        result = []
        for r in rows:
            items = json.loads(r.data)
            result.append({'id': r.id, 'created_at': r.created_at, 'status': r.status, 'error': r.error,
                           'url': r.url, 'items': items[:100], 'count': len(items), 'store_id': r.store_id, 'giga_category': r.giga_category, 'can_resume': bool(r.checkpoint and json.loads(r.checkpoint).get('url'))})
        return result

@router.delete('/captures/{capture_id}')
def delete_capture(capture_id: int):
    with SessionLocal() as db:
        row = db.get(Capture, capture_id)
        if not row: raise HTTPException(404, '采集记录不存在')
        if row.status not in ('失败', '不完整'): raise HTTPException(409, '只能删除失败或不完整的采集记录')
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
        rows = db.scalars(select(Capture).where(Capture.giga_category == giga_category).order_by(Capture.id)).all()
        points = []
        for row in rows:
            item = next((x for x in json.loads(row.data) if x.get('product_id') == product_id), None)
            if item:
                points.append({'capture_id': row.id, 'captured_at': item.get('captured_at') or row.created_at,
                               'status': row.status, 'source': item.get('source_category') or row.url,
                               'price': item.get('price'), 'rating': item.get('rating'), 'reviews': item.get('reviews')})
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

threading.Thread(target=schedule_loop, daemon=True, name='competitor-scheduler').start()
