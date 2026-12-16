"""Local peer ranking and daily Home Depot detail observations."""
from backend.competition import competition
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import json
import threading
import time
from urllib.parse import urlparse
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Text, select
from sqlalchemy.orm import Mapped, mapped_column
import backend.competitors as c

CATEGORY = 'Bathroom Vanities'
SOURCE = '重点监测详情'
guard = threading.RLock()


class Rules(BaseModel):
    capacity: int = Field(100, ge=1, le=200)
    rating: float = Field(4.2, ge=0, le=5)
    reviews: int = Field(10, ge=0, le=1000000)
    days: int = Field(5, ge=2, le=30)
    gaps: int = Field(2, ge=0, le=7)
    growth: int = Field(2, ge=0, le=100000)
    swing: float = Field(15, ge=0, le=500)
    rating_gain: float = Field(0.1, ge=0, le=5)
    max_similar: int = Field(5, ge=0, le=500)
    band: int = Field(25, ge=5, le=100)
    similarity: int = Field(65, ge=20, le=100)
    min_peers: int = Field(12, ge=3, le=500)
    enabled: bool = False
    at: str = Field('09:00', pattern=r'^([01]\d|2[0-3]):[0-5]\d$')


class Plan(c.Base):
    __tablename__ = 'competitor_focus_plans'
    id: Mapped[int] = mapped_column(primary_key=True)
    rules: Mapped[str] = mapped_column(Text)
    members: Mapped[str] = mapped_column(Text, default='{}')
    excluded: Mapped[str] = mapped_column(Text, default='[]')
    queued: Mapped[bool] = mapped_column(default=False)
    last_day: Mapped[str] = mapped_column(default='')
    message: Mapped[str] = mapped_column(Text, default='尚未发起详情采集')


Plan.__table__.create(c.engine, checkfirst=True)


def get_plan(db):
    plan = db.get(Plan,1)
    if not plan:
        plan = Plan(id=1,rules=Rules().model_dump_json())
        db.add(plan)
        db.flush()
    return plan


def link_ok(item):
    parsed = urlparse(item.get('url') or '')
    pid = str(item.get('product_id',''))
    return (pid.isdigit() and parsed.scheme == 'https' and parsed.netloc in ('www.homedepot.com','homedepot.com')
            and parsed.path.startswith('/p/') and parsed.path.rstrip('/').split('/')[-1] == pid)


def valid(item):
    return (c.complete(item) and item['price'] > 0 and 0 <= item['rating'] <= 5
            and item['reviews'] >= 0 and float(item['reviews']).is_integer())


def assess(history, rules, today):
    start = today - timedelta(days=rules.days + rules.gaps - 1)
    days = sorted(d for d,x in history.items() if start <= d <= today and valid(x))[-rules.days:]
    samples = [history[d] for d in days]
    enough = len(days) == rules.days
    delta = samples[-1]['reviews'] - samples[0]['reviews'] if len(days)>1 else None
    prices = [x['price'] for x in samples]
    swing = (max(prices)-min(prices))*100/prices[0] if len(prices)>1 else None
    gain = round(samples[-1]['rating']-samples[0]['rating'],3) if len(samples)>1 else None
    price_change = round(100*(prices[-1]-prices[0])/prices[0],2) if len(prices)>1 else None
    if swing is not None: swing=round(swing,6)
    reasons = []
    if not enough: reasons.append(f'还需 {rules.days-len(days)} 个有效日')
    if days and (today-days[-1]).days > 1: reasons.append('最近两天缺测')
    if samples and samples[-1]['rating'] < rules.rating: reasons.append('评分偏低')
    if samples and samples[-1]['reviews'] < rules.reviews: reasons.append('评论总数不足')
    if enough and delta < rules.growth: reasons.append('评论增量不足')
    if enough and gain < rules.rating_gain: reasons.append('评分增幅不足' if gain>=0 else '评分下降')
    if enough and swing > rules.swing: reasons.append('价格波动过大')
    if any(b['reviews'] < a['reviews'] for a,b in zip(samples,samples[1:])):
        reasons.append('评论数回落，需复核')
    return dict(days=len(days), delta=delta, rating_gain=gain, price_change=price_change, swing=round(swing,2) if swing is not None else None,
                recent=str(days[-1]) if days else None, today=today in days,
                approved=not reasons, verdict='、'.join(reasons) or '达到推荐标准')


def catalog(db):
    latest,history = {},defaultdict(dict)
    for pid,stamp,item in c.observations(db,CATEGORY):
        if not link_ok(item): continue
        if pid not in latest or item['captured_at'] >= latest[pid]['captured_at']:
            latest[pid] = item
        if item['source'] == SOURCE and valid(item):
            old = history[pid].get(stamp.date())
            if not old or old['captured_at'] < item['captured_at']:
                history[pid][stamp.date()] = item
    return latest,history


def opportunity(item,stats,market,rules):
    # Admission prior only. Do not treat a large lifetime review count as velocity.
    if not valid(item): return None
    quality = (item['rating']*item['reviews']+4*20)/(item['reviews']+20)/5
    scarcity = 1/(1+(market['similar']+market['uncertain'])/max(1,rules.max_similar)) if market['covered'] else 0
    if stats['days']<2:
        return round(100*(.55*quality+.45*scarcity),1)
    reviews = max(0,min(1,stats['delta']/max(1,2*rules.growth)))
    rating = max(0,min(1,stats['rating_gain']/max(.2,rules.rating_gain)))
    stable = max(0,1-stats['swing']/max(.01,rules.swing))
    return round(100*(.35*reviews+.20*rating+.15*stable+.30*scarcity),1)


def snapshot(db,plan,fill=False):
    rules = Rules.model_validate_json(plan.rules)
    latest,history = catalog(db)
    members,excluded = json.loads(plan.members),set(json.loads(plan.excluded))
    today = date.today()
    # Compare each monitored item at its most recent verified detail price.
    reference = dict(latest)
    for pid in members:
        if history.get(pid): reference[pid]=history[pid][max(history[pid])]
    compare = competition(reference,rules)
    rows = {}
    for pid in set(latest) | set(members) | excluded:
        item = latest.get(pid,{})
        if item and history.get(pid): item=history[pid][max(history[pid])]
        if pid not in members and pid not in excluded and (not valid(item) or item['rating']<rules.rating or item['reviews']<rules.reviews):
            continue
        stats = assess(history.get(pid,{}),rules,today)
        market = compare(pid)
        score = opportunity(item,stats,market,rules)
        if not item: stats.update(approved=False,verdict='原商品记录缺失')
        trend_ok = stats['approved']
        if market['pressure']!='相似款少':
            stats['approved']=False
            stats['verdict']=('' if trend_ok else stats['verdict']+'、')+market['pressure']
        width = str(market['width'])+' 英寸' if market['width'] else '宽度未知'
        why = f"{width} · {market['peers']} 件可比 · {market['brands']} 个品牌 · {market['similar']} 件相似"
        rows[pid] = dict(product_id=pid,score=score,why=why,trend_ok=trend_ok,**market,**stats,
                         **{k:item.get(k) for k in ('url','title','brand','image_url','reviews','rating','price')})
    ranked = sorted((pid for pid in rows if pid not in excluded and pid not in members),
                    key=lambda pid:(-(rows[pid]['score'] or 0),-rows[pid]['reviews'],pid))
    if fill:
        # Spread new places across brands and sizes before adding close variants.
        taken = {(rows[p]['width'],rows[p]['brand']) for p in members}
        for scarce in (True,False):
            for diversify in (True,False):
                for pid in ranked:
                    if len(members)>=rules.capacity: break
                    if (rows[pid]['pressure']=='相似款少') != scarce: continue
                    key=(rows[pid]['width'],rows[pid]['brand'])
                    if diversify and key in taken: continue
                    taken.add(key)
                    members[pid]='自动'
        plan.members = json.dumps(members,ensure_ascii=False)
    def describe(pid):
        return dict(rows[pid],kind=members.get(pid,'候选'))
    watched = [describe(pid) for pid in members]
    watched.sort(key=lambda x:(not x['approved'],-x['days'],-(x['score'] or 0)))
    remaining = [pid for pid in ranked if pid not in members and pid not in excluded]
    return dict(rules=rules.model_dump(),watched=watched, candidates=[describe(pid) for pid in remaining[:50]],
                excluded=[describe(pid) for pid in sorted(excluded)], eligible=len(remaining),total=len(latest),
                queued=plan.queued, message=plan.message),latest,history


@c.router.get('/focus')
def report():
    with guard,c.SessionLocal() as db:
        result,_,_ = snapshot(db,get_plan(db))
        last = db.scalars(select(c.Capture).where(c.Capture.url==c.HOME,c.Capture.giga_category==CATEGORY)
                          .order_by(c.Capture.id.desc())).first()
        if last and not result['queued'] and result['message']==f'已创建重点任务 #{last.id}':
            result['message']=f'#{last.id} {last.status} · {last.error}'
        return result


@c.router.get('/focus/history/{pid}')
def focus_history(pid:str):
    with c.SessionLocal() as db:
        _,history = catalog(db)
        points = history.get(pid,{})
        if not points: return []
        result = []
        day = min(points)
        while day <= date.today():
            item = points.get(day,{})
            result.append(dict(day=str(day),source=SOURCE,status='有效' if item else '缺测',
                               **{k:item.get(k) for k in (*c.METRICS,'captured_at')}))
            day += timedelta(days=1)
        return result


@c.router.put('/focus/rules')
def save_rules(rules:Rules):
    with guard,c.SessionLocal() as db:
        plan = get_plan(db)
        if rules.capacity<len(json.loads(plan.members)):
            raise HTTPException(400,'请先移出多余商品，避免监测中断')
        plan.rules = rules.model_dump_json()
        db.commit()
    return {'ok':True}


@c.router.post('/focus/{action}')
def update(action:Literal['fill','add','remove','restore','queue','cancel'],pid:str=''):
    with guard,c.SessionLocal() as db:
        plan = get_plan(db)
        members,excluded = json.loads(plan.members),set(json.loads(plan.excluded))
        if action in ('fill','queue'):
            result,_,_ = snapshot(db,plan,fill=True)
            if action=='queue':
                if not any(x['url'] and not x['today'] for x in result['watched']):
                    raise HTTPException(400,'没有待采商品，请先检查入池条件或今日数据')
                plan.queued = True
                plan.message = '已排队，等待紫鸟空闲'
        elif action=='cancel':
            plan.queued = False
            plan.message = '已取消本次排队'
        else:
            if action=='add':
                if pid not in catalog(db)[0]: raise HTTPException(400,'采集库没有该商品的有效详情链接')
                if pid not in members and len(members)>=Rules.model_validate_json(plan.rules).capacity:
                    raise HTTPException(400,'监测池已满，请调整容量或先移出商品')
                members[pid]='手动'
                excluded.discard(pid)
            elif action=='remove':
                members.pop(pid,None)
                excluded.add(pid)
            else: excluded.discard(pid)
            plan.members,plan.excluded = json.dumps(members,ensure_ascii=False),json.dumps(sorted(excluded))
        db.commit()
    return {'ok':True}


def tick():
    """Queue after regular work and share its cross-process browser lock."""
    with guard,c.SessionLocal() as db:
        plan = db.get(Plan,1)
        if not plan: return
        rules = Rules.model_validate_json(plan.rules)
        now = datetime.now()
        today = str(now.date())
        if not plan.queued and not (rules.enabled and plan.last_day!=today and now.strftime('%H:%M')>=rules.at): return
        if not c.lock.acquire(blocking=False): return
        started = False
        try:
            result,_,_ = snapshot(db,plan,fill=True)
            ids = [x['product_id'] for x in result['watched'] if x['url'] and not x['today']]
            plan.queued = False
            plan.last_day = today
            if not ids:
                plan.message='今日无待采商品'
                db.commit()
                return
            cp = dict(category='bathroom-vanities',focus=True,pending=ids,url=c.HOME,failed=[],size=len(ids))
            row = c.Capture(store_id='27090304716803',session_id='',target_id='',giga_category=CATEGORY,
                            checkpoint=json.dumps(cp),created_at=datetime.now(timezone.utc).isoformat(),
                            status='运行中',url=c.HOME,error='重点监测 · 正在启动')
            db.add(row)
            db.flush()
            plan.message = f'已创建重点任务 #{row.id}'
            db.commit()
            threading.Thread(target=c.run_category,args=(row.id,'bathroom-vanities'),daemon=True).start()
            started = True
        finally:
            if not started: c.lock.release()


REFRESH = r"""(() => {
  if (location.protocol !== 'https:' || !['www.homedepot.com','homedepot.com'].includes(location.hostname)) return false;
  const buttons = [...document.querySelectorAll('button,a,[role="button"],input[type="button"]')]
    .filter(b => b.getClientRects().length && !b.disabled &&
      /^refresh$/i.test((b.innerText || b.value || b.getAttribute('aria-label') || '').trim()));
  if (buttons.length !== 1) return false;
  buttons[0].click();
  return true;
})()"""


def focus_detail(db,row,cp,store,session,tab,item):
    try:
        return c.read_detail(store,session,tab,item)
    except c.RefreshablePage:
        if not tab.target: raise

    def progress(action):
        db.refresh(row,['status'])
        if row.status == '暂停中':
            row.status = '已暂停'
            row.error = '重点监测已暂停'
            db.commit()
            return False
        row.error = '重点监测 · ' + action
        cp['events'] = (cp.get('events',[]) + [dict(time=datetime.now().strftime('%H:%M:%S'),
            page=cp['size']-len(cp['pending'])+1, action=action, reason='Home Depot 页面访问受限')])[-30:]
        row.checkpoint = json.dumps(cp)
        db.commit()
        return True

    if not progress('尝试点击页面 Refresh'): return None
    try:
        clicked = c.nested(c.cli('page','exec','--store-id',store,'--session',session,
            '--target-id',tab.target,'--base64',c.base64.b64encode(REFRESH.encode()).decode()),'result')
        if clicked is True:
            for delay in (3, 5):
                time.sleep(delay)
                try:
                    c.check_navigation(store,session,tab.target,item['url'])
                except c.RefreshablePage:
                    continue
                return c.read_detail(store,session,tab,item,refreshed=True)
    except Exception as exc:
        if not c.temporary_failure(exc): raise
    if cp.get('restarts'):
        raise ValueError('Refresh 未恢复，重点监测本任务已重启过一次，请检查店铺后续采')
    c.confirm_store_connection(store,session)
    cp['restarts'] = 1
    if not progress('Refresh 未恢复，重启紫鸟店铺并重试当前商品'): return None
    c.reconnect_store(store,session,tab,restart=True)
    return c.read_detail(store,session,tab,item)


def collect(db,row,cp,items,store,session,tab):
    latest,history = catalog(db)
    while cp['pending']:
        db.refresh(row,['status'])
        if row.status=='暂停中':
            row.status='已暂停'
            row.error='重点监测已暂停'
            db.commit()
            return
        pid = cp['pending'][0]
        members = json.loads(db.scalar(select(Plan.members).where(Plan.id==1)) or '{}')
        if pid in members and date.today() not in history.get(pid,{}):
            detail = focus_detail(db,row,cp,store,session,tab,latest[pid]) if pid in latest else None
            if row.status == '已暂停': return
            if detail and valid(detail):
                detail['source_category']=SOURCE
                items[pid]=detail
                c.save_page(db,row.id,'focus',detail['url'],1,1,1,[detail])
            else: cp['failed'].append(pid)
        cp['pending'].pop(0)
        row.checkpoint=json.dumps(cp)
        row.data=json.dumps(list(items.values()),ensure_ascii=False)
        row.error=f"重点监测 · 已检查 {cp['size']-len(cp['pending'])}/{cp['size']} · 有效 {len(items)} · 缺测 {len(cp['failed'])}"
        db.commit()
        if cp['pending']: time.sleep(10)
    cp['url']=None
    row.checkpoint=json.dumps(cp)
    row.status='不完整' if cp['failed'] else '完成'
    if cp['failed']: row.error+=' · 可重新排队补采'
    db.commit()
