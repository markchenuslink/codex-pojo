"""Local peer ranking and daily Home Depot detail observations."""
from backend import hot as leaders
from backend.competition import competition
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from contextlib import closing
from functools import lru_cache
from pathlib import Path
import json
import sqlite3
import threading
import time
from urllib.parse import urlparse
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Text, select
from sqlalchemy.orm import Mapped, mapped_column
import backend.competitors as c
from backend.chrome_reader import cooling

CATEGORY = 'Bathroom Vanities'
SOURCE = '重点监测详情'
HOT = '热款榜单'
SUPPLEMENT = '名单补测'
MAC = 'Mac 定向'
BRIDGE = Path(__file__).resolve().parents[1]/'.team'/'bridge.db'
# 官网 "4 & Up"（bwo5o）筛选；bwo5q 是仅 5 星，会漏掉评论多的热款，再按宽度切分；每页一次更新 24 款，避免逐个打开详情。
_RATED = c.HOME + 'b/Bath-Bathroom-Vanities/Highly-Rated/'
HOT_PAGES = {
    _RATED + 'N-5yc1vZcfv3Zbwo5o': None,
    _RATED + '24-Inch-Vanities/N-5yc1vZcfv3Zbwo5oZ1z0ke71': 24,
    _RATED + '30-Inch-Vanities/N-5yc1vZcfv3Zbwo5oZ1z0ke6t': 30,
    _RATED + '36-Inch-Vanities/N-5yc1vZcfv3Zbwo5oZ1z0ke6o': 36,
}
guard = threading.RLock()


class Rules(BaseModel):
    capacity: int = Field(100, ge=1, le=200)
    rating: float = Field(4.2, ge=0, le=5)
    reviews: int = Field(10, ge=0, le=1000000)
    days: int = Field(5, ge=2, le=30)
    gaps: int = Field(2, ge=0, le=7)
    growth: int = Field(2, ge=0, le=100000)
    swing: float = Field(15, ge=0, le=500)
    rating_gain: float = Field(0, ge=0, le=5)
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


@lru_cache(maxsize=4096)
def mac_batch(path,ref):
    """One uploaded SKU batch. Batches never change after upload, so each is parsed once."""
    with closing(sqlite3.connect(Path(path).as_uri()+'?mode=ro',uri=True)) as db:
        raw,received = db.execute('SELECT payload,received FROM hd_trials WHERE ref=?',(ref,)).fetchone()
    batch = json.loads(raw.decode('utf-8-sig') if isinstance(raw,bytes) else raw)
    if batch.get('mode')!='sku' or batch.get('category')!='bathroom-vanities': return ()
    # The Mac clock may run ahead: a batch cannot have been read after it arrived.
    stamp = min(datetime.fromisoformat(batch['collected_at']).timestamp(),received)
    stamp = datetime.fromtimestamp(stamp).astimezone()
    out = []
    for row in batch['records']:
        item = {k:row.get(k) for k in ('url','title','brand','model',*c.METRICS)}
        item.update(product_id=str(row.get('id') or ''),image_url=row.get('image'),captured_at=stamp.isoformat(),source=MAC)
        numbers = all(isinstance(item[k],(int,float)) and not isinstance(item[k],bool) for k in c.METRICS)
        if numbers and valid(item) and item['rating']>0 and link_ok(item): out.append((item['product_id'],stamp,item))
    return tuple(out)


def mac_details():
    """Product pages read by the Mac. A damaged bridge file must not stop local monitoring."""
    if not BRIDGE.exists(): return
    try:
        with closing(sqlite3.connect(BRIDGE.as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='hd_trials'").fetchone(): return
            refs = [r for r, in db.execute("SELECT ref FROM hd_trials WHERE ref LIKE 'hd-sku-%' AND received>? ORDER BY received",
                                           (time.time()-180*86400,))]
    except sqlite3.Error:
        return
    for ref in refs:
        try: yield from mac_batch(str(BRIDGE),ref)
        except (sqlite3.Error,ValueError,KeyError,TypeError,AttributeError): continue


def catalog(db):
    latest,history = {},defaultdict(dict)
    for pid,stamp,item in c.observations(db,CATEGORY):
        if not link_ok(item): continue
        if pid not in latest or item['captured_at'] >= latest[pid]['captured_at']:
            latest[pid] = item
        if item['source'] in (SOURCE,HOT,SUPPLEMENT) and valid(item):
            old = history[pid].get(stamp.date())
            if not old or old['captured_at'] < item['captured_at']:
                history[pid][stamp.date()] = item
    # Mac pages only extend the daily trend of products already known here.
    for pid,stamp,item in mac_details():
        if pid not in latest: continue
        old = history[pid].get(stamp.date())
        if not old or datetime.fromisoformat(old['captured_at'])<stamp:
            history[pid][stamp.date()] = {**latest[pid],**{k:v for k,v in item.items() if v is not None}}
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
            result.append(dict(day=str(day),source=MAC if item.get('source')==MAC else SOURCE,status='有效' if item else '缺测',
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


def hot_todo(db,today):
    done = set()
    for raw in db.scalars(select(c.Capture.checkpoint).where(c.Capture.checkpoint.contains('hot_done'))):
        cp = json.loads(raw)
        if cp.get('day')==today: done.update(x['url'] for x in cp['hot_done'])
    return [url for url in HOT_PAGES if url not in done]


def last_hot_count(db,today):
    """Products on the most recent earlier day that read every page."""
    for raw in db.scalars(select(c.Capture.checkpoint).where(c.Capture.checkpoint.contains('hot_done')).order_by(c.Capture.id.desc())):
        cp = json.loads(raw)
        if cp.get('day','')<today and set(HOT_PAGES).issubset(x['url'] for x in cp['hot_done']): return cp.get('count',0)
    return 0


def historical_pages(db, missing, seen=()):
    """Use only IDs from the latest observation per listing, never historical prices."""
    remaining=set(missing)
    visited={c.listing_key(u) for u in seen}
    candidates={}
    pages=c.CapturePage
    for url,raw in db.execute(select(pages.url,pages.product_ids).where(
            (pages.url.startswith('https://www.homedepot.com/b/Bath-Bathroom-Vanities') |
             pages.url.startswith('https://www.homedepot.com/s/bathroom%20vanities',autoescape=True)),
            pages.branch!='focus').order_by(pages.id.desc())):
        key=c.listing_key(url)
        if key in visited: continue
        visited.add(key)
        hits=remaining.intersection(map(str,json.loads(raw or '[]')))
        if len(hits)>=2: candidates[url]=hits
    selected={}
    while candidates:
        url=max(candidates,key=lambda u:len(candidates[u]&remaining))
        hits=candidates.pop(url)&remaining
        if len(hits)<2: break
        selected[url]=sorted(hits)
        remaining-=hits
    return selected


def checkpoint_note(cp):
    return f" · 最后入库商品 {cp['last_item']}" if cp.get('last_item') else ' · 本任务尚无入库商品'


def collect_hot(db,row,cp,items,store,session,tab):
    """Read the rated leader pages once. False means stopped; never retry a denial."""
    while cp.get('hot'):
        db.refresh(row,['status'])
        if row.status=='暂停中':
            row.status='已暂停'
            row.error='重点监测已暂停'
            db.commit()
            return False
        url = cp['hot'][0]
        targets=cp.get('historical_targets',{}).get(url)
        if targets and sum(not valid(items.get(pid,{})) or not items[pid].get('rating')
                           for pid in targets)<2:
            cp['hot'].pop(0)
            continue
        try:
            result = c.read_listing(store,session,tab,url) or {}
            bounds,records = result.get('range'),result.get('items') or []
            if not bounds or not records: raise ValueError('未识别到商品')
        except (ValueError,TimeoutError) as exc:
            if c.access_blocked(str(exc)) or '访问受限' in str(exc):
                row.status='已暂停'
                row.error='热款榜单 · 访问受限，已停止，不自动重试 · '+str(exc)[:240]+checkpoint_note(cp)
                db.commit()
                return False
            cp.setdefault('hot_failed',[]).append(dict(url=url,reason=str(exc)[:160]))
        else:
            now = datetime.now(timezone.utc).isoformat()
            supplement=url in cp.get('supplement_urls',[])
            if supplement:
                pending=set(cp['pending'])
                records=[x for x in records if str(x['product_id']) in pending and valid(x)
                         and link_ok(x) and x['rating']>0 and
                         not (valid(items.get(str(x['product_id']),{})) and
                              items[str(x['product_id'])].get('rating'))]
            for item in records:
                item.update(captured_at=now,source_category=SUPPLEMENT if supplement else HOT)
                old = items.get(str(item['product_id']))
                if old:
                    if valid(old) and not valid(item): continue
                    item['position'] = min(old['position'],item['position'])
                items[str(item['product_id'])] = item
            c.save_page(db,row.id,'hot',url,*bounds,records)
            if records: cp['last_item']=str(records[-1]['product_id'])
            cp.setdefault('hot_done',[]).append(dict(url=url,total=bounds[2],count=len(records)))
        cp['hot'].pop(0)
        row.data = json.dumps(list(items.values()),ensure_ascii=False)
        row.checkpoint = json.dumps(cp)
        row.error = f"热款榜单 · 已读 {len(cp.get('hot_done',[]))} 页 · 剩 {len(cp['hot'])} 页 · {len(items)} 件"
        db.commit()
    return True


def first_reviews(db,before):
    """First recorded review count per product, to spot young listings that are growing."""
    first = {}
    for pid,stamp,item in c.observations(db,CATEGORY):
        if stamp.date()<before and item.get('reviews') is not None: first.setdefault(pid,item['reviews'])
    return first


def detail_log(db,today):
    """Newest status for today and most recent detail attempt for queue rotation."""
    notes, tried, last = {}, set(), {}
    records = db.execute(select(c.Capture.checkpoint,c.Capture.status,c.Capture.error).where(
        c.Capture.checkpoint.contains('"focus"')).order_by(c.Capture.id.desc()))
    for raw,status,error in records:
        cp = json.loads(raw)
        day = cp.get('day')
        if not cp.get('focus') or not day or day > today: continue
        failed = set(cp.get('failed',[]))
        # Older jobs stopped on the first bad product instead of filling failed[].
        if (status=='已暂停' and cp.get('pending') and
                '重启后仍未恢复 · 详情缺少有效' in (error or '')):
            failed.add(cp['pending'][0])
        for pid in failed.union(cp.get('opened',[])):
            last[pid] = max(day,last.get(pid,''))
        if day != today: continue
        tried.update(failed)
        for pid,reason in cp.get('detail_notes',{}).items():
            if reason in ('今日额度不足','今日额度已用完','首次读取失败，额度不足未重试'):
                reason='待补查'
            if reason=='等待补查' and status!='运行中':
                reason='任务暂停，尚未补查'
            notes.setdefault(pid,reason)
        for pid in failed:
            notes.setdefault(pid,'详情读取失败，今日不再重试')
    return notes,tried,last


def rotate_details(entries,last):
    from backend.funnel import READY
    def priority(entry):
        pid = entry['id']
        days = entry['days']
        recent = max(last.get(pid,''),str(max(days)) if days else '')
        return (entry['state'] not in (*READY,None), recent, not entry['manual'], pid)
    return sorted(entries,key=priority)


def plan_details(db,cp):
    """Queue today's detail pages by priority, without a daily cap."""
    from backend.hd_selection import product, rules as stored
    from backend import funnel
    plan = get_plan(db)
    rules = stored(plan)
    members = json.loads(plan.members)
    latest,history = catalog(db)
    today = date.today()
    pool = {p:product(p,x) for p,x in latest.items()}
    market = funnel.market_for(list(pool.values()),'hd')
    _,tried,last = detail_log(db,cp['day'])
    entries,measured = [],0
    for pid in members:
        if pid not in pool: continue
        days = history.get(pid,{})
        if today in days:
            measured += 1
            continue
        if pid in tried: continue
        state = None
        if market.stock:
            result = market.evaluate(pool[pid],rules,days[max(days)] if days else pool[pid])
            state = result['state']
            funnel.remember('hd',CATEGORY,pool[pid],result)
        entries.append(dict(id=pid,manual=members[pid]=='手动',state=state,days=set(days)))
    ids = [e['id'] for e in rotate_details(entries,last)]
    notes = dict.fromkeys(ids,'等待补查')
    cp.update(detail_notes=notes)
    cp.update(pending=ids,size=len(ids),skipped=0,idle=0,measured=measured,
              missing=[p for p in members if p not in pool])


def admit_hot(db,cp,items):
    """Add new leaders that have a workable GIGA source, then queue details for the rest of the pool."""
    from backend.hd_selection import settings, Pick, product, rules as stored
    from backend import funnel
    with guard:
        plan = get_plan(db)
        db.refresh(plan)
        rules = stored(plan)
        capacity = Rules.model_validate_json(plan.rules).capacity
        members = json.loads(plan.members)
        latest,_ = catalog(db)
        skip = set(members)|set(json.loads(plan.excluded))|set(db.scalars(select(Pick.pid)))
        known = [latest[p] for p in skip if p in latest]
        found_all = [x for x in items.values() if x.get('source_category')==HOT]
        found = [x for x in found_all if str(x['product_id']) not in skip]
        ok = lambda x:valid(x) and link_ok(x)
        new = leaders.candidates(found,known,rules.rating,rules.reviews,ok)
        young = leaders.rising(found,known+new,first_reviews(db,date.today()),rules,ok)
        kinds = {str(x['product_id']):'新品' for x in young}
        market = funnel.market_for([product(p,x) for p,x in latest.items()],'hd')
        shaped = [product(str(x['product_id']),dict(x,captured_at=x.get('captured_at',''))) for x in new+young]
        ready,rest = funnel.gate(shaped,market,rules,'hd',CATEGORY)
        ready = ready[:max(0,capacity-len(members))]
        cfg = settings(db)
        joined = json.loads(cfg.joined)
        for item in ready:
            members[item['id']] = kinds.get(item['id'],'热款')
            joined[item['id']] = str(date.today())
        plan.members = json.dumps(members,ensure_ascii=False)
        cfg.joined = json.dumps(joined)
        db.flush()
        previous = last_hot_count(db,cp['day'])
        cp.update(count=len(found_all),shrunk=bool(cp.get('hot_done')) and leaders.shrunk(len(found_all),previous),added=len(ready),nosource=len(rest))
        plan_details(db,cp)
        db.commit()


def late_members(db,plan,now):
    """Products added after today's run. Without this they stay unmeasured until tomorrow."""
    if getattr(late_members,'checked',0)>time.monotonic()-600: return False
    late_members.checked = time.monotonic()
    # Don't automatically recreate a stopped monitoring job as a late addition.
    last = db.execute(select(c.Capture.checkpoint,c.Capture.error).where(
        c.Capture.checkpoint.contains('"focus"')).order_by(c.Capture.id.desc()).limit(1)).first()
    if last and '访问受限' in (last.error or '') and json.loads(last.checkpoint).get('day') == str(now.date()):
        return False
    cp = dict(day=str(now.date()))
    plan_details(db,cp)
    return bool(cp['pending'])


def tick():
    """Queue after regular work and share its cross-process browser lock."""
    with guard,c.SessionLocal() as db:
        plan = db.get(Plan,1)
        if not plan: return
        rules = Rules.model_validate_json(plan.rules)
        now = datetime.now()
        today = str(now.date())
        due = rules.enabled and now.strftime('%H:%M')>=rules.at
        if cooling('hd'): return
        late = due and plan.last_day==today and not plan.queued and late_members(db,plan,now)
        if not plan.queued and not (due and (plan.last_day!=today or late)): return
        if not c.lock.acquire(blocking=False): return
        started = False
        try:
            db.refresh(plan)
            if not plan.queued and plan.last_day==today and not late: return
            latest,history = catalog(db)
            ids = [pid for pid in json.loads(plan.members) if pid in latest and
                   not history.get(pid,{}).get(now.date(),{}).get('rating')]
            hot = hot_todo(db,today)
            extra=[]
            targets={}
            from backend.chrome_reader import ziniao_monitor
            if ziniao_monitor() and ids:
                from backend import monitor_coverage as coverage
                routes={int(label.split()[0]):url for url,label in c.REVIEW_ROUTES.items()
                        if label.endswith(' 英寸') and label.split()[0].isdigit()}
                seen=set()
                read=set()
                for raw in db.scalars(select(c.Capture.checkpoint).where(c.Capture.checkpoint.contains('hot_done'))):
                    prev=json.loads(raw)
                    if prev.get('day')==today:
                        read.update(x['url'] for x in prev['hot_done'])
                        seen.update(x['url'] for x in prev['hot_done'] if x['url'] in routes.values())
                extra=coverage.by_width((latest[pid].get('title') for pid in ids),routes,
                                       coverage.PAGE_LIMIT-len(seen),seen)
                targets=historical_pages(db,ids,read.union(hot,extra))
                extra=list(targets)+extra
            plan.queued = False
            plan.last_day = today
            if not ids and not hot:
                plan.message=f'今日已全部采齐 · {len(json.loads(plan.members))} 款'
                db.commit()
                return
            cp = dict(provider='chrome',category='bathroom-vanities',focus=True,hot=hot+extra,supplement_urls=extra,historical_targets=targets,plan_pending=True,day=today,pending=ids,url=c.HOME,failed=[],size=len(ids))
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


def focus_detail(db,row,cp,store,session,tab,item):
    pid = str(item['product_id'])
    notes = cp.setdefault('detail_notes',{})
    for attempt in range(2):
        if pid not in cp.setdefault('opened',[]):
            cp['opened'].append(pid)
        try:
            detail=c.read_detail(store,session,tab,item)
            if detail and valid(detail) and detail['rating']>0:
                return detail
            # Ziniao already polls the same document before returning an incomplete result.
            from backend.chrome_reader import ZiniaoReader
            if isinstance(tab,ZiniaoReader):
                notes[pid]='原页补读后数据仍不完整，未重复打开'
                return None
            reason='详情缺少有效价格、评分或评论'
            if detail:
                checks = [('价格',lambda v:v>0),('评分',lambda v:0<v<=5),
                          ('评论数',lambda v:v>=0 and float(v).is_integer())]
                bad = [label for (label,check),key in zip(checks,('price','rating','reviews'))
                       if not isinstance(detail.get(key),(int,float)) or not check(detail[key])]
                if bad: reason='、'.join(bad)+'缺失或无效'
        except (ValueError,TimeoutError,c.subprocess.TimeoutExpired) as exc:
            if c.access_blocked(str(exc)) or '访问受限' in str(exc) or '验证' in str(exc):
                notes[pid]='站点受限，已暂停'
                row.checkpoint=json.dumps(cp)
                row.status='已暂停'
                row.error='重点监测 · 访问受限，已保留断点 · '+str(exc)[:240]+checkpoint_note(cp)
                db.commit()
                return None
            if not (isinstance(exc,(TimeoutError,c.subprocess.TimeoutExpired)) or
                    c.restartable_page(exc) or c.temporary_failure(exc) or
                    str(exc).startswith('商品详情页面加载失败')): raise
            reason = '详情加载超时' if isinstance(exc,(TimeoutError,c.subprocess.TimeoutExpired)) else '详情页面加载失败'
        db.refresh(row,['status'])
        if row.status=='暂停中':
            row.status='已暂停'
            row.error='重点监测已暂停'
            db.commit()
            return None
        if attempt:
            notes[pid]=reason+'，重试后仍失败'
            return None
        if isinstance(tab,c.ChromeReader):
            continue
        c.confirm_store_connection(store,session)
        cp['restarts']=cp.get('restarts',0)+1
        cp['events']=(cp.get('events',[])+[dict(time=datetime.now().strftime('%H:%M:%S'),
            page=cp['size']-len(cp['pending'])+1,action='重启店铺浏览器，重读当前商品',reason=reason)])[-30:]
        row.error='重点监测 · 重启店铺浏览器，重读当前商品'
        row.checkpoint=json.dumps(cp)
        db.commit()
        c.reconnect_store(store,session,tab,restart=True)


def collect(db,row,cp,items,store,session,tab):
    from backend.chrome_reader import ziniao_monitor, ZiniaoReader
    if isinstance(tab,c.ChromeReader) and ziniao_monitor():
        cp['monitor_browser']='ziniao'
        row.checkpoint=json.dumps(cp)
        row.error='重点监测 · 紫鸟店铺连接中'
        db.commit()
        with ZiniaoReader('hd') as reader:
            return collect_batch(db,row,cp,items,store,session,reader)
    return collect_batch(db,row,cp,items,store,session,tab)


def collect_batch(db,row,cp,items,store,session,tab):
    if cp.get('plan_pending'):
        if not collect_hot(db,row,cp,items,store,session,tab): return
        admit_hot(db,cp,items)
        cp['plan_pending'] = False
        row.checkpoint = json.dumps(cp)
        db.commit()
    if isinstance(tab, c.ChromeReader) and not getattr(tab,"listing_transport",None):
        from backend.chrome_reader import HeadlessFocusReader
        with HeadlessFocusReader() as reader:
            return collect_details(db,row,cp,items,store,session,reader)
    return collect_details(db,row,cp,items,store,session,tab)


def collect_details(db,row,cp,items,store,session,tab):
    latest,history = catalog(db)
    notes = cp.setdefault('detail_notes',{})
    prior = detail_log(db,str(date.today()))[1]
    while cp['pending']:
        db.refresh(row,['status'])
        if row.status=='暂停中':
            row.status='已暂停'
            row.error='重点监测已暂停'
            db.commit()
            return
        pid = cp['pending'][0]
        members = json.loads(db.scalar(select(Plan.members).where(Plan.id==1)) or '{}')
        if pid not in prior and pid in members and not history.get(pid,{}).get(date.today(),{}).get('rating'):
            detail = focus_detail(db,row,cp,store,session,tab,latest[pid]) if pid in latest else None
            if row.status == '已暂停': return
            if detail and valid(detail) and detail['rating']>0:
                notes[pid]='今日已更新'
                detail['source_category']=SOURCE
                items[pid]=detail
                c.save_page(db,row.id,'focus',detail['url'],1,1,1,[detail])
                cp['last_item']=pid
            else:
                cp['failed'].append(pid)
                if pid not in latest: notes[pid]='缺少有效商品链接'
        cp['pending'].pop(0)
        row.checkpoint=json.dumps(cp)
        row.data=json.dumps(list(items.values()),ensure_ascii=False)
        row.error=f"重点监测 · 已检查 {cp['size']-len(cp['pending'])}/{cp['size']} · 有效 {len(items)} · 缺测 {len(cp['failed'])}"
        db.commit()
    cp['url']=None
    row.checkpoint=json.dumps(cp)
    row.status='不完整' if cp['failed'] or cp.get('hot_failed') else '完成'
    if 'added' in cp:
        row.error=(f"热款榜单 {len(cp.get('hot_done',[]))} 页 · 读取失败 {len(cp.get('hot_failed',[]))} 页 · 新入围 {cp['added']} 款"
                   f" · 无货源或无利润 {cp['nosource']} 款 · 详情补查 {cp['size']} 款 · 缺测 {len(cp['failed'])+cp['skipped']} 款")
        if cp['skipped']: row.error+=f" · 其中 {cp['skipped']} 款未完成补查"
        if cp['idle']: row.error+=f" · {cp['idle']} 款未通过货源或利润筛选"
        if cp.get('shrunk'): row.error+=' · 商品数比上次少三成以上，数据可能不完整'
    if cp['failed']: row.error+=' · 失败商品今日不再重试'
    db.commit()
