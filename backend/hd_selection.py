"""Home Depot selection over the original capture and focus records."""
import json
import re
from collections import defaultdict
from datetime import date, datetime
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, Text
from sqlalchemy.orm import Mapped, mapped_column
from backend.chrome_reader import cooling
from backend import funnel, competitors as c, focus, hd_daily, lowes_watch as watch, lowes_selection as selection

router = APIRouter(prefix='/api/hd')


class Settings(c.Base):
    __tablename__ = 'hd_selection_settings'
    id: Mapped[int] = mapped_column(primary_key=True)
    schedule: Mapped[str] = mapped_column(Text,default='{}')
    last: Mapped[str] = mapped_column(default='')
    favorites: Mapped[str] = mapped_column(Text,default='[]')
    joined: Mapped[str] = mapped_column(Text,default='{}')


class Pick(c.Base):
    __tablename__ = 'hd_giga_picks'
    sku: Mapped[str] = mapped_column(primary_key=True)
    pid: Mapped[str] = mapped_column(primary_key=True)
    day: Mapped[str]
    evidence: Mapped[str] = mapped_column(Text)


from backend.collection_limits import Duration, ScheduleLimits

class Run(Duration):
    provider: str | None = Field(None,pattern="^(chrome|ziniao|playwright)$")
    quantity: int = Field(24,ge=1,le=100000)
    daily: bool = False
    only_new: bool = False


class Plan(Run,ScheduleLimits):
    provider: str = Field("chrome",pattern="^(chrome|ziniao|playwright)$")
    @classmethod
    def stored(cls, raw):
        return cls.model_validate({**json.loads(raw or '{}'), 'provider':'chrome'})

    at: str = Field('',pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$|^$')


def settings(db):
    cfg=db.get(Settings,1)
    if not cfg:
        cfg=Settings(id=1)
        db.add(cfg)
        db.flush()
    return cfg


def rules(plan):
    return watch.Rules(**json.loads(plan.rules))


def product(pid,item):
    price=item.get('price')
    if price is None:
        m=re.search(r'(?:^|\n)\$\s*([\d,]+)\s*\.\s*(\d{2})(?=\n|$)',item.get('text') or '')
        if m: price=float(m[1].replace(',','')+'.'+m[2])
    return dict(id=pid,title=item.get('title') or pid,url=item.get('url'),image=item.get('image_url'),
                price=price,rating=item.get('rating'),reviews=item.get('reviews'),started=item['captured_at'],
                brand=item.get('brand'),model=item.get('model'))


def jobs(db):
    return db.scalars(select(c.Capture).where(c.Capture.giga_category==focus.CATEGORY).order_by(c.Capture.id.desc()))


def job_info(row):
    cp=json.loads(row.checkpoint or '{}')
    count=len(json.loads(row.data))
    mode=cp.get('mode','daily')
    return dict(id=row.id,route=cp.get('route'),order=cp.get('order'),preferred=cp.get('preferred'),skipped=cp.get('skipped',0),quality=cp.get('quality'),pace=cp.get('pace',[]),started=datetime.fromisoformat(row.created_at).astimezone().strftime('%Y-%m-%d %H:%M:%S'),
                state='采集中' if row.status=='运行中' else row.status,message=row.error,
                quantity=cp.get('daily_target'),daily=mode=='daily',only_new=mode=='new',
                baseline=max(0,cp.get('daily_count',0)-count) if mode=='daily' else 0,count=count,
                daily_new=bool(cp.get('daily_new')),can_resume=bool(not cp.get('daily_new') and cp.get('url') and (mode!='daily' or cp.get('day')==str(date.today()))),
                focus=bool(cp.get('focus')),done=cp.get('pages',0),pages=cp.get('page_number') or '—')


def active_focus(db):
    return next((r for r in jobs(db) if r.status in ('运行中','暂停中') and json.loads(r.checkpoint or '{}').get('focus')),None)


def watch_message(db,plan,running):
    message=running.error if running else plan.message
    created=re.fullmatch(r'已创建重点任务 #(\d+)',message or '')
    if not running and not plan.queued and created:
        finished=db.get(c.Capture,int(created[1]))
        if finished:
            message=f'#{finished.id} {finished.status} · {finished.error or ""}'
    return message


@router.get('/status')
def status():
    with c.SessionLocal() as db:
        cfg=settings(db)
        plan=focus.get_plan(db)
        running=active_focus(db)
        ids,today=set(),set()
        for pid,stamp,item in c.observations(db,focus.CATEGORY):
            ids.add(pid)
            if stamp.date()==date.today() and item['source']!=focus.SOURCE: today.add(pid)
        rows=[job_info(r) for r in jobs(db) if not json.loads(r.checkpoint or '{}').get('focus')]
        daily=db.get(hd_daily.Daily,1)
        schedule=Plan.stored(cfg.schedule)
        daily_status=None
        if daily and daily.at:
            daily_status=hd_daily.progress(db,daily,datetime.now())
            schedule=schedule.model_copy(update=dict(at=daily.at,quantity=daily.target,only_new=True))
        result=dict(hd_provider="chrome",cooldown=cooling('hd'),collection_limits=True,daily_new=daily_status,count=len(ids),today=len(today),jobs=rows[:50],plan=schedule.model_dump(),
                    watching=list(set(json.loads(plan.members))|set(db.scalars(select(Pick.pid)))),bookmarks=len(json.loads(cfg.favorites)),
                    picks=len(set(db.scalars(select(Pick.sku)))),
                    watch=dict(running=bool(running),queued=plan.queued,message=watch_message(db,plan,running)))
        db.commit()
        return result


def listings(db,job=0):
    favorites=set(json.loads(settings(db).favorites))
    previous,rows={},{}
    for pid,stamp,item in c.observations(db,focus.CATEGORY):
        if item['source']==focus.SOURCE or (job and item['capture_id']>job): continue
        p=product(pid,item)
        old=previous.get(pid,{})
        if not job or item['capture_id']==job:
            delta={k:p[k]-old[k] if p[k] is not None and old.get(k) is not None else None for k in ('price','reviews')}
            rows[pid]=dict(p,picked=pid in favorites,delta=delta)
        previous[pid]=p
    return list(rows.values())


@router.get('/items')
def items(job:int=0):
    with c.SessionLocal() as db: return listings(db,job)


@router.put('/picks/{pid}')
def favorite(pid:str,selected:bool):
    with focus.guard,c.SessionLocal() as db:
        cfg=settings(db)
        ids=set(json.loads(cfg.favorites))
        if selected and not any(p['id']==pid for p in listings(db)): raise HTTPException(404,'商品不存在')
        (ids.add if selected else ids.discard)(pid)
        cfg.favorites=json.dumps(sorted(ids))
        db.commit()


def report(db,market=False,admit=False):
    plan=focus.get_plan(db)
    rule=rules(plan)
    latest,history=focus.catalog(db)
    members=json.loads(plan.members)
    joined=json.loads(settings(db).joined)
    admitted=dict(db.execute(select(Pick.pid,Pick.day)).all())
    stock=selection.supply() if market else {}
    pool={pid:product(pid,p) for pid,p in latest.items()}
    engine=selection.Market(pool.values(),stock,'hd') if market else None
    rows=[]
    notes = focus.detail_log(db,str(date.today()))[0] if not admit else {}
    for pid in members:
        if pid not in pool: continue
        days=sorted((d for d in history[pid] if str(d)>=joined.get(pid,'') and watch.valid(history[pid][d])),reverse=True)[:watch.WINDOW]
        samples={str(d):{k:history[pid][d][k] for k in ('price','rating','reviews')} for d in days}
        metrics=watch.assess(samples,rule,date.today())
        item=pool[pid]
        row=dict(item,metrics=metrics,admitted=None,samples=[dict(day=d,**s) for d,s in samples.items()])
        row['update_note'] = ('今日已更新' if days and days[0]==date.today()
                              else notes.get(pid,'暂无今日补查明细'))
        if engine:
            result=engine.evaluate(item,rule,row['samples'][0] if days else item)
            row['market']=result
            offers=selection.admissible(result) if admit and pid not in admitted and metrics['approved'] else []
            if offers:
                day=str(date.today())
                result['offers']=offers
                evidence=dict(item=item,day=day,samples=samples,metrics=metrics,market=result,rules=rule.model_dump())
                for offer in offers:
                    db.add(Pick(pid=pid,sku=offer['sku'],day=day,evidence=json.dumps(evidence,ensure_ascii=False)))
                admitted[pid]=day
        rows.append(row)
    if admit:
        done=set(members)&set(admitted)
        if done:
            plan.members=json.dumps({k:v for k,v in members.items() if k not in done})
            plan.excluded=json.dumps(sorted(set(json.loads(plan.excluded))|done))
        return
    groups=defaultdict(list)
    for pick in db.scalars(select(Pick).order_by(Pick.day.desc())):
        ref=json.loads(pick.evidence)
        if market:
            offers=ref['market'].pop('offers')
            ref['match']=next(o for o in offers if o['sku']==pick.sku)
            groups[pick.sku].append(ref)
        elif pick.pid in admitted:
            rows.append(dict(ref['item'],admitted=pick.day,metrics=ref['metrics'],
                             samples=[dict(day=d,**s) for d,s in ref['samples'].items()]))
            del admitted[pick.pid]
    running=active_focus(db)
    return dict(items=rows,peer_metrics=True,rules=rule.model_dump(),stock=len(stock),
                library=[dict(sku=k,product=stock.get(k),references=v) for k,v in groups.items()],
                running=bool(running),queued=plan.queued,message=watch_message(db,plan,running))


@router.get('/watch')
def monitoring():
    with c.SessionLocal() as db: return report(db)


@router.get('/selection')
def matching():
    with c.SessionLocal() as db: return report(db,market=True)


@router.put('/watch/rules')
def save_rules(req:watch.Rules):
    with focus.guard,c.SessionLocal() as db:
        plan=focus.get_plan(db)
        plan.rules=json.dumps({**json.loads(plan.rules),**req.model_dump(),'rating_gain':0,'days':5,'gaps':0})
        db.commit()


def change_members(db,ids,selected):
    cfg=settings(db)
    plan=focus.get_plan(db)
    members=json.loads(plan.members)
    excluded=set(json.loads(plan.excluded))
    joined=json.loads(cfg.joined)
    for pid in ids:
        if selected:
            if pid not in members: joined[pid]=str(date.today())
            members[pid]='手动'
            excluded.discard(pid)
        else:
            members.pop(pid,None)
            excluded.add(pid)
    cfg.joined=json.dumps(joined)
    plan.members=json.dumps(members)
    plan.excluded=json.dumps(sorted(excluded))
    db.commit()


@router.put('/watch/member/{pid}')
def member(pid:str,selected:bool):
    with focus.guard,c.SessionLocal() as db:
        if selected and (pid not in focus.catalog(db)[0] or db.scalar(select(Pick.sku).where(Pick.pid==pid))):
            raise HTTPException(400,'商品已入库或缺少有效的 Home Depot 详情链接')
        change_members(db,[pid],selected)


@router.post('/watch/fill')
def fill(limit:int=100):
    if not 1<=limit<=500: raise HTTPException(400,'范围为 1 至 500 件')
    with focus.guard,c.SessionLocal() as db:
        plan=focus.get_plan(db)
        rule=rules(plan)
        avoid=set(json.loads(plan.members))|set(json.loads(plan.excluded))|set(db.scalars(select(Pick.pid)))
        valid=focus.catalog(db)[0]
        pool=[p for p in listings(db) if p['id'] in valid and p['id'] not in avoid and watch.valid(p) and not p['picked']]
        def rank(p):
            return (p['reviews']>=rule.reviews and p['rating']>=rule.rating,p['reviews']>=rule.reviews,p['rating'],p['reviews'])
        market=funnel.market_for([product(k,v) for k,v in valid.items()],'hd')
        ids=[p['id'] for p in funnel.first_ready(sorted(pool,key=rank,reverse=True),market,rule,'hd',focus.CATEGORY,limit)]
        change_members(db,ids,True)
        return dict(added=len(ids))


@router.post('/watch/run')
def queue():
    with focus.guard,c.SessionLocal() as db:
        plan=focus.get_plan(db)
        left=cooling('hd')
        if left: raise HTTPException(409,f'Home Depot 访问受限冷却中，约 {left//60+1} 分钟后再试')
        if plan.queued or active_focus(db): raise HTTPException(409,'已在排队或监测中')
        plan.queued=True
        plan.message='等待店铺空闲'
        db.commit()
    focus.tick()


@router.post('/watch/stop')
def stop():
    with focus.guard,c.SessionLocal() as db:
        plan=focus.get_plan(db)
        plan.queued=False
        plan.message='已请求停止'
        row=active_focus(db)
        if row: row.status='暂停中'
        db.commit()


@router.post('/jobs')
def launch(req:Run):
    if req.daily and req.only_new: raise HTTPException(400,'只采新品不能与今日累计同时启用')
    return c.create_category_run(c.CategoryRequest(category='bathroom-vanities',giga_category=focus.CATEGORY,
        provider=req.provider,daily_target=req.quantity,max_minutes=req.max_minutes,mode='new' if req.only_new else 'daily' if req.daily else 'run'))


router.post('/jobs/{capture_id}/pause')(c.pause_capture)
router.post('/jobs/{capture_id}/resume')(c.resume_capture)


@router.put('/plan')
def schedule(req:Plan):
    req=req.model_copy(update={'provider':'chrome'})
    if req.daily and req.only_new: raise HTTPException(400,'只采新品不能与今日累计同时启用')
    with c.SessionLocal() as db:
        daily=db.get(hd_daily.Daily,1)
        if daily: daily.at=''
        if req.only_new and req.at:
            if not daily:
                daily=hd_daily.Daily(id=1)
                db.add(daily)
            daily.at=req.at
            daily.target=req.quantity
            settings(db).schedule=req.model_copy(update={'at':''}).model_dump_json()
        else:
            settings(db).schedule=req.model_dump_json()
        db.commit()


@router.post('/daily-new/confirm')
def confirm_access(job:int):
    with c.SessionLocal() as db:
        plan=db.get(hd_daily.Daily,1)
        if not plan or not job or hd_daily.progress(db,plan,datetime.now())['hold']!=job:
            raise HTTPException(409,'任务状态已变化，请刷新')
        plan.acknowledged=max(plan.acknowledged,job)
        if not plan.current:
            old=db.get(c.Capture,job)
            cp=json.loads(old.checkpoint or '{}')
            if cp.get('mode')=='new' and cp.get('url'): plan.current=job
        db.commit()


def tick():
    with focus.guard,c.SessionLocal() as db:
        cfg=db.get(Settings,1)
        if not cfg: return
        now=datetime.now()
        day=str(now.date())
        req=Plan.stored(cfg.schedule)
        if req.at and req.at<=now.strftime('%H:%M') and cfg.last!=day:
            changed=db.query(Settings).filter(Settings.id==1,Settings.last!=day).update({'last':day})
            db.commit()
            if changed:
                try: launch(req)
                except Exception:
                    cfg.last=''
                    db.commit()
                    raise
        if db.scalar(select(c.Capture.id).where(c.Capture.status.in_(['运行中','暂停中']))): return
        plan=db.get(focus.Plan,1)
        if not plan or not json.loads(plan.members): return
        # Re-evaluate only when a new detail run or rules change.
        latest=db.scalar(select(c.Capture.id).where(c.Capture.checkpoint.like('%"focus": true%')).order_by(c.Capture.id.desc()))
        if not latest: return
        key=(latest,day,plan.rules,plan.members,db.get(c.Capture,latest).status,len(db.get(c.Capture,latest).data))
        if getattr(tick,'last',None)==key: return
        # Serialize admission against other workers and membership changes.
        db.query(Settings).filter_by(id=1).update({Settings.last:Settings.last})
        db.refresh(plan)
        report(db,market=True,admit=True)
        db.commit()
        tick.last=key
