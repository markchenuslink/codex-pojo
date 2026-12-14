"""Home Depot pilot collection from an already opened Ziniao page."""
import base64
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Integer, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from backend.main import Base, SessionLocal, engine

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

Base.metadata.create_all(engine)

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
 for (const card of document.querySelectorAll('[data-testid="product-pod"]')) {
   const a = card.querySelector('a[href*="/p/"]'); if (!a) continue;
   const u = new URL(a.href, location.href), m = u.pathname.match(/\/(\d{6,})(?:\/|$)/);
   if (!m || seen.has(m[1])) continue;
   if (!card || !card.innerText.trim()) continue;
   seen.add(m[1]);
   const text = card.innerText.trim(), rating = text.match(/\((\d(?:\.\d)?)\s*\/\s*([\d,]+)\)/);
   const price = card.querySelector('#standard-price')?.innerText.replace(/\s/g,'').match(/\$([\d,]+)\.(\d{2})/);
   const title = card.querySelector('[data-testid="attribute-product-label"]')?.innerText.trim() || null;
   items.push({product_id:m[1], url:u.origin+u.pathname, title, brand:card.querySelector('[data-testid="attribute-brandname-inline"]')?.innerText.trim()||null, model:text.match(/Model#\s*([^\n]+)/)?.[1]||null, price:price ? Number((price[1]+'.'+price[2]).replace(/,/g,'')) : null, rating:rating ? Number(rating[1]) : null, reviews:rating ? Number(rating[2].replace(/,/g,'')) : null, sponsored:/\bSponsored\b/i.test(text), text:text.slice(0,3000), image_url:card.querySelector('[data-testid="product-image__wrapper"] img')?.src||null, position:items.length+1});
 }
 return {url:location.href,title:document.title,items};
})()'''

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

@router.get('/captures')
def list_captures():
    with SessionLocal() as db:
        rows = db.scalars(select(Capture).order_by(Capture.id.desc()).limit(50)).all()
        return [{'id': r.id, 'created_at': r.created_at, 'status': r.status, 'error': r.error,
                 'url': r.url, 'items': json.loads(r.data), 'store_id': r.store_id} for r in rows]
