"""Home Depot daily first-seen quota, with a durable cursor between batches."""
from datetime import datetime, timedelta, timezone
import json
import threading

from sqlalchemy import select
from sqlalchemy.orm import Mapped, mapped_column

from backend import competitors as c, focus

PAGE_BATCH = 20
ITEM_BATCH = 250
BREAK_MINUTES = 2
ACCESS_RETRY_MINUTES = (4, 4, 10, 30, 60, 120)
ROUND_HOURS = 4


class Daily(c.Base):
    __tablename__ = 'hd_daily_new'
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[str] = mapped_column(default='')
    target: Mapped[int] = mapped_column(default=3000)
    acknowledged: Mapped[int] = mapped_column(default=0)
    current: Mapped[int] = mapped_column(default=0)


class FirstSeen(c.Base):
    __tablename__ = 'hd_first_seen'
    pid: Mapped[str] = mapped_column(primary_key=True)
    day: Mapped[str]


def first_dates(db):
    first=dict(db.execute(select(FirstSeen.pid,FirstSeen.day)).all())
    changes={}
    for pid,stamp,item in c.observations(db,focus.CATEGORY):
        day=str(stamp.date())
        if item['source']!=focus.SOURCE and (pid not in first or day<first[pid]):
            first[pid]=changes[pid]=day
    if changes:
        ins=c.sqlite_insert(FirstSeen)
        db.execute(ins.on_conflict_do_update(index_elements=['pid'],set_={'day':ins.excluded.day},
                   where=ins.excluded.day<FirstSeen.day),[dict(pid=k,day=v) for k,v in changes.items()])
    return first


def latest_denial(db):
    rows=db.execute(select(c.Capture.id,c.Capture.error).where(
        c.Capture.giga_category==focus.CATEGORY,c.Capture.status.in_(['已暂停','不完整','失败'])
    ).order_by(c.Capture.id.desc()))
    return next((i for i,e in rows if '访问受限' in e or c.access_blocked(e.split(' · 目标进度')[0])),0)


def retry_schedule(row):
    """Bound automatic retries to ordinary list failures with a dated checkpoint."""
    if not row or '手动暂停' in row.error: return None
    cp=json.loads(row.checkpoint or '{}')
    if cp.get('provider')=='topapi': return None
    if not cp.get('url') or cp.get('mode')!='new': return None
    if (row.status in ('失败','不完整') and cp.get('daily_new')
            and (cp.get('runtime_failed_at') or '[PAGE_RUNTIME_CHANGED]' in row.error)
            and not c.access_blocked(row.error)):
        delays=(1,3,10)
        attempt=cp.get('runtime_retries',0)
        if not 0<=attempt<len(delays): return None
        started=datetime.fromisoformat(cp.get('runtime_failed_at') or row.created_at).astimezone().replace(tzinfo=None)
        return started+timedelta(minutes=delays[attempt]),delays[attempt]
    if row.status!='已暂停': return None
    events=cp.get('events') or []
    if not events: return None
    reason=cp.get('last_issue','')
    if not reason or reason not in row.error: return None
    if any(t in reason.lower() for t in ('真人','captcha','challenge','验证码','登录','401','权限','认证','access denied','login','forbidden','拒绝访问','verify you')): return None
    attempt=cp.get('backoffs',0)
    if reason.startswith('Home Depot 返回 HTTP 403'):
        minutes=ACCESS_RETRY_MINUTES
    elif reason.startswith('Home Depot 返回 HTTP 429'):
        minutes=ACCESS_RETRY_MINUTES[:2]
    elif not c.access_blocked(reason) and (cp.get('transient_failure') or any(
            t in reason.lower() for t in ('超时','timeout','仅识别','商品列表为空','target_not_found','page_runtime_changed'))):
        minutes=(BREAK_MINUTES,5,15)
        attempt=cp.get('page_retries',0)
    else: return None
    if not isinstance(attempt,int) or attempt<0: return None
    try: failed=datetime.fromisoformat(cp['day']+'T'+events[-1]['time'])
    except (ValueError,KeyError): return None
    if attempt>=len(minutes):
        # Keep the daily plan enabled without an endless same-day retry loop.
        if not cp.get('daily_new'): return None
        return max((failed+timedelta(days=1)).replace(hour=0,minute=0,second=0),
                   failed+timedelta(minutes=minutes[-1])),minutes[-1]
    return failed+timedelta(minutes=minutes[attempt]), minutes[attempt]


def retry_time(row):
    schedule=retry_schedule(row)
    return schedule[0] if schedule else None


def limits(db):
    from backend.hd_selection import Settings, Plan
    cfg=db.get(Settings,1)
    return Plan.model_validate_json(cfg.schedule if cfg else '{}')


def starts_today(db,day):
    rows=db.scalars(select(c.Capture.checkpoint).where(
        c.Capture.giga_category==focus.CATEGORY,c.Capture.checkpoint.contains(day)))
    return sum(1 for raw in rows if (cp:=json.loads(raw)).get('daily_new') and cp.get('day')==day)


def progress(db,plan,now):
    day=str(now.date())
    count=sum(d==day for d in first_dates(db).values())
    left=max(0,plan.target-count)
    blocked=latest_denial(db)
    row=db.get(c.Capture,plan.current) if plan.current else None
    cp=json.loads(row.checkpoint) if row else {}
    same=cp.get('day')==day
    due=day+'T'+plan.at
    pending=blocked if blocked>plan.acknowledged else (
        row.id if same and row.status in ('已暂停','失败','不完整') and row.id>plan.acknowledged else 0)
    failed=db.get(c.Capture,pending) if pending else None
    retry,delay=retry_schedule(failed) or (None,ACCESS_RETRY_MINUTES[0])
    if not plan.at: state='未启用'
    elif not left: state='今日已达标'
    elif retry and not (row and row.status in ('运行中','暂停中')):
        due=max(due,retry.isoformat(),str(retry.date())+'T'+plan.at)
        state='冷却中' if due>now.isoformat() else '待执行'
    elif blocked>plan.acknowledged: state='访问受限'
    elif row and row.status in ('运行中','暂停中'): state='采集中'
    elif same and row.status in ('已暂停','失败','不完整') and row.id>plan.acknowledged: state='等待确认'
    else:
        if same:
            # Legacy exhausted batches used a four-hour hold.
            ready=cp.get('next_batch','')
            if cp.get('exhausted') and ready and 'cycle' not in cp:
                ready=(datetime.fromisoformat(ready)-timedelta(hours=ROUND_HOURS)+timedelta(minutes=BREAK_MINUTES)).isoformat()
            due=max(due,ready)
        state='等待下一批' if due>now.isoformat() else '待执行'
    config=limits(db)
    starts=starts_today(db,day)
    if state in ('待执行','等待下一批','冷却中'):
        if config.max_runs and starts>=config.max_runs:
            state='今日次数已满'
        elif same and cp.get('ended_at'):
            earliest=datetime.fromisoformat(cp['ended_at'])+timedelta(minutes=config.interval_minutes)
            due=max(due,earliest.isoformat())
            if due>now.isoformat(): state='冷却中' if retry else '等待下一批'
    return dict(recovery_version=2,starts_today=starts,state=state,count=count,target=plan.target,left=left,at=plan.at,
                next=due.replace('T',' ')[:16] if state in ('等待下一批','冷却中') else '',
                automatic=pending if retry and state in ('冷却中','待执行') else 0,
                hold=blocked if state=='访问受限' else plan.current if state=='等待确认' else 0,
                access_retry_minutes=delay,page_batch=PAGE_BATCH,item_batch=ITEM_BATCH,minutes=BREAK_MINUTES,round_hours=ROUND_HOURS)


def finish_batch(db,row,cp,exhausted=False):
    db.refresh(row,['status'])
    cp['exhausted']=exhausted
    cp.setdefault('cycle',1)
    pause=timedelta(minutes=limits(db).interval_minutes)
    cp['next_batch']=(datetime.now()+pause).isoformat(timespec='seconds')
    row.status='已暂停' if row.status=='暂停中' else '完成'
    reason='手动暂停' if row.status=='已暂停' else f"第 {cp['cycle']} 轮结束，计划将继续补采" if exhausted else '本批结束，已保存下一页'
    row.error=f"{reason} · 扫描 {cp['pages']} 页 · 新增 {cp['added']} 件"
    row.checkpoint=json.dumps(cp)
    db.commit()


def tick(recover_id=None):
    # Recheck the schedule under the same cross-process lock as manual captures.
    with c.SessionLocal() as db:
        plan=db.get(Daily,1)
        if not plan or not plan.at: return
        state=progress(db,plan,datetime.now())
        db.commit()
        if state['state']!='待执行' and not (recover_id and state['hold']==recover_id): return
    if not c.lock.acquire(blocking=False): return
    started=False
    try:
        with c.SessionLocal() as db:
            plan=db.get(Daily,1)
            if not plan or not plan.at: return
            now=datetime.now()
            state=progress(db,plan,now)
            if recover_id:
                if state['hold']!=recover_id or plan.current!=recover_id: return
                old_row=db.get(c.Capture,recover_id)
                if not c.restartable_page(ValueError(old_row.error)) or '重启后仍未恢复' in old_row.error: return
                plan.acknowledged=recover_id
            elif state['state']!='待执行': return
            if db.scalar(select(c.Capture.id).where(c.Capture.status.in_(['运行中','暂停中']))): return
            monitor=db.get(focus.Plan,1)
            if monitor and monitor.queued: return
            cp=dict(provider=c.hd_topapi.provider(),category='bathroom-vanities',mode='new',daily_new=True,day=str(now.date()),
                    daily_target=state['left'],monitor=True,url=c.VANITY_SEARCH)
            config=limits(db)
            cp['max_minutes']=config.max_minutes
            if config.max_minutes:
                cp['deadline']=(now+timedelta(minutes=config.max_minutes)).isoformat()
            prev=db.get(c.Capture,plan.current) if plan.current else None
            if state['automatic']:
                failed=db.get(c.Capture,state['automatic'])
                plan.acknowledged=max(plan.acknowledged,failed.id)
                prior=json.loads(failed.checkpoint)
                cp['provider']=prior.get('provider','ziniao')
                cp['resumed_from']=failed.id
                cp['backoffs']=prior.get('backoffs',0)
                cp['page_retries']=prior.get('page_retries',0)
                if failed.status in ('失败','不完整'):
                    cp['runtime_retries']=prior.get('runtime_retries',0)+1
                elif prior.get('last_issue','').startswith(('Home Depot 返回 HTTP 403','Home Depot 返回 HTTP 429')):
                    cp['backoffs']+=1
                else:
                    cp['page_retries']+=1
                if prior.get('day')!=cp['day'] and prior.get('daily_new'):
                    for key in ('backoffs','page_retries','runtime_retries'): cp.pop(key,None)
                if prior.get('daily_new') or not prev: prev=failed
            if prev:
                old=json.loads(prev.checkpoint)
                if old.get('day')==cp['day']:
                    cp['cycle']=old.get('cycle',1)+int(bool(old.get('exhausted')))
                    cp['after_id']=prev.id if old.get('exhausted') else old.get('after_id',0)
                    if old.get('exhausted'):
                        cp['previous_roots']=old.get('roots',[])
                if old.get('day')==cp['day'] and not old.get('exhausted') and old.get('url') and old.get('roots'):
                    for key in ('url','roots','index','offset','page'):
                        cp[key]=old[key]
                    for key in ('stale','deferred','draining','rotation','carried_day'):
                        if key in old: cp[key]=old[key]
                    if not state['automatic'] and prev.status=='完成' and old.get('backoffs'):
                        cp['backoffs']=old['backoffs']
                    cp.update(batch=1,pages=0,batch_added=0,added=0,empty_batches=0,retries=0)
            cp.setdefault('cycle',1)
            if recover_id:
                cp['provider']=json.loads(old_row.checkpoint).get('provider','ziniao')
                cp['restart_pending']=True
            row=c.Capture(store_id='27090304716803',session_id='',target_id='',giga_category=focus.CATEGORY,
                checkpoint=json.dumps(cp),created_at=datetime.now(timezone.utc).isoformat(),
                status='运行中',url=cp['url'],error='每日新品 · 正在启动')
            db.add(row)
            db.flush()
            plan.current=row.id
            db.commit()
            threading.Thread(target=c.run_category,args=(row.id,cp['category']),daemon=True).start()
            started=True
    finally:
        if not started: c.lock.release()
