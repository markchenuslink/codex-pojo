"""Daily selection agent: plans the day, runs collection, matches sources, asks AI for judgement and reports."""
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta
import json
import logging
import os
import re
import sqlite3
import threading
import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
import requests
from sqlalchemy import select
from typing import Literal

from backend import (agent_llm as llm, agent_store as store, agent_tasks as tasks, competitors as c, focus, funnel, hd_selection as hd,
                     hot, lowes, lowes_selection as selection, lowes_watch as watch, market_scope as scope, pacing, profit)
from backend.chrome_reader import cooling

router = APIRouter(prefix='/api/agent')
VANITY = profit.VANITY
STEPS = [('sync','同步云仓库存'),('collect','采集与监测'),('match','云仓匹配与利润核算'),('image','AI 看图核对'),
         ('rescue','AI 找货源'),('advise','AI 投入建议'),('report','AI 日报')]
PORTS = dict(hd='http://127.0.0.1:'+os.getenv('HD_PORT','8000')+'/api/hd',lowes='http://127.0.0.1:'+os.getenv('LOWES_PORT','8002'))
NAMES = dict(hd='Home Depot',lowes='Lowe’s')
running = threading.Lock()
stopping = threading.Event()


class Config(BaseModel):
    enabled: bool = False
    at: str = Field('08:30',pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    provider: Literal['auto','claude','codex'] = 'auto'
    model: str = Field('',pattern=r'^[A-Za-z0-9._-]{0,80}$')
    ai_limit: int = Field(40,ge=0,le=500)


def config(): return Config(**store.load('agent',{}))


# ---------- data access ----------

class Source:
    """One platform and category, read through the same reports the pages use."""
    def __init__(self,platform,category):
        self.platform,self.category = platform,category

    @contextmanager
    def scoped(self):
        token = scope.current.set(None if self.category==VANITY else scope.Scope(self.platform,self.category))
        try: yield self
        finally: scope.current.reset(token)

    def load(self):
        """Call inside scoped()."""
        if self.platform=='hd' and self.category==VANITY:
            with c.SessionLocal() as db:
                latest,_ = focus.catalog(db)
                self.listings = [hd.product(p,x) for p,x in latest.items()]
                self.rules = hd.rules(focus.get_plan(db))
                rows = hd.report(db)['items']
                self.first = focus.first_reviews(db,date.today())
                self.picks = db.query(hd.Pick).count()
        else:
            with lowes.database() as db:
                self.listings = selection.catalog(db)
                info = watch.report(db)
                self.rules = watch.Rules(**info['rules'])
                rows = info['items']
                self.first = {r[0]:json.loads(r[1]).get('reviews') for r in db.execute('SELECT pid,body,min(job) FROM observations GROUP BY pid')}
                self.picks = db.execute('SELECT count(*) FROM giga_picks').fetchone()[0]
        self.market = funnel.market_for(self.listings,self.platform)
        self.items = [r for r in rows if not r['admitted']]
        self.admitted = [r for r in rows if r['admitted']]
        for row in rows:
            row['market'] = self.market.evaluate(row,self.rules,row['samples'][0] if row['samples'] else row)
        return self

    def workable(self):
        return [r for r in self.items if r['market']['state'] in funnel.READY and r['market']['offers']]


def sources():
    """Default category on both platforms plus every category that already has its own database."""
    found = [Source('hd',VANITY)]
    if lowes.DB.exists(): found.append(Source('lowes',VANITY))
    for path in sorted((scope.ROOT/'market_categories').glob('*.db')):
        platform = path.name.split('-')[0]
        if platform not in PORTS: continue
        try:
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
                name = db.execute('SELECT name FROM source').fetchone()[0]
                db.execute('SELECT 1 FROM watch_config').fetchone()
        except (sqlite3.Error,TypeError): continue
        if scope.Scope(platform,name).path==path and scope.in_use(path): found.append(Source(platform,name))
    return found


def last_job(source):
    if source.platform=='hd' and source.category==VANITY:
        with c.SessionLocal() as db:
            rows = [r for r in hd.jobs(db).fetchmany(12)]
            row = next((r for r in rows if not json.loads(r.checkpoint or '{}').get('focus')),None)
            focus_row = next((r for r in rows if json.loads(r.checkpoint or '{}').get('focus')),None)
            info = hd.job_info(row) if row else None
            return (dict(state=info['state'],message=info['message'],count=info['count'],quantity=info['quantity'],quality=info['quality']) if info else None,
                    focus_row.error if focus_row else '')
    with lowes.database() as db:
        row = db.execute("SELECT *,(SELECT count(*) FROM observations WHERE job=j.id) AS count FROM jobs j WHERE quantity IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
        message = db.execute('SELECT message FROM watch_config').fetchone()[0]
        return (dict(state=row['state'],message=row['message'],count=row['count'],quantity=row['quantity'],
                     quality=json.loads(row['quality'] or 'null')) if row else None,message)


def snapshot_day():
    try:
        with closing(sqlite3.connect(selection.GIGA.as_uri()+'?mode=ro',uri=True)) as db:
            return (db.execute('SELECT max(captured_at) FROM inventory_snapshots').fetchone()[0] or '')[:10]
    except sqlite3.Error: return ''


# ---------- supervision by rules ----------

def inspect(source):
    today = str(date.today())
    items = source.items
    measured = sum(bool(r['samples'] and r['samples'][0]['day']==today) for r in items)
    ready = [r for r in items if r['market']['state'] in funnel.READY or not source.market.stock]
    job,message = last_job(source)
    stages,states = {},{}
    for r in items:
        stages[r['metrics']['stage']] = stages.get(r['metrics']['stage'],0)+1
        states[r['market']['state']] = states.get(r['market']['state'],0)+1
    info = dict(platform=source.platform,category=source.category,listings=len(source.listings),members=len(items),measured=measured,
                workable=len(ready),stages=stages,states=states,stock=len(source.market.stock),picks=source.picks,
                costs_confirmed=source.market.costs.confirmed,job=job and {k:job[k] for k in ('state','message','count','quantity')},message=message,
                drop=[dict(id=r['id'],title=r['title'],reason=r['metrics']['reason']) for r in items if r['metrics'].get('drop')][:50],
                idle=len(items)-len(ready))
    issues = []
    def issue(level,text,action=''): issues.append(dict(level=level,text=f"{NAMES[source.platform]} · {source.category}：{text}",action=action,
                                                       platform=source.platform,category=source.category))
    unread = sum(1 for r in ready if not (r['samples'] and r['samples'][0]['day']==today))
    if items and unread: issue('提醒',f'今日还有 {unread} 款有货源的商品没有采到（已采 {measured}/{len(items)}）','collect')
    if info['idle']: issue('提醒',f"{info['idle']} 款没有可用货源或算下来不赚钱，已降低监测优先级",'review')
    if not source.market.stock: issue('严重','云仓没有同步到这个类目的库存，无法匹配货源','sync')
    if not info['costs_confirmed']: issue('提醒','运费、扣点和退货比例仍是默认估算，确认前不会给出“投入”结论','costs')
    if job:
        if '访问受限' in (job['message'] or ''): issue('严重','上次采集因网站访问受限停止，请检查访问权限','wait')
        elif job['quantity'] and job['count']<job['quantity']*.5 and job['state'] not in ('采集中','暂停中'):
            issue('提醒',f"列表只采到 {job['count']}/{job['quantity']} 件，可按品牌、价格段添加拆分入口",'split')
        q = job['quality'] or {}
        if q.get('ids') and q.get('priced',0)<q['ids']*.9: issue('严重',f"价格缺失偏多（{q.get('priced',0)}/{q['ids']}），解析可能失效",'parser')
        elif q.get('priced') and q.get('fallback',0)>q['priced']*.5:
            issue('提醒',f"{q['fallback']}/{q['priced']} 条价格靠文字补取，主解析需要检查",'parser')
        if q.get('conflicts'): issue('严重',f"{q['conflicts']} 条价格的两种读法不一致，已按卡片文字记录，请抽查",'parser')
    if info['drop']: issue('提醒',f"{len(info['drop'])} 款观察满期但增长太慢，建议移出",'drop')
    return info,issues


def sales_summary():
    """Compare actual returns with the assumption, once sales are imported."""
    with store.connect() as db:
        row = db.execute('SELECT count(DISTINCT sku),sum(units),sum(revenue),sum(returns) FROM sales').fetchone()
        rows = db.execute("""SELECT a.decision,count(DISTINCT a.sku) n,sum(s.units) units FROM advice a
            LEFT JOIN (SELECT sku,sum(units) units FROM sales GROUP BY sku) s USING(sku) WHERE a.status='采纳' GROUP BY 1""").fetchall()
    units = row[1] or 0
    return dict(skus=row[0],units=units,revenue=round(row[2] or 0,2),return_rate=round(100*(row[3] or 0)/units,1) if units else None,
                adopted=[dict(r) for r in rows])


_cache = {}


def overview(fresh=False):
    if not fresh and _cache.get('at',0)>time.monotonic()-45: data = dict(_cache['data'])
    else:
        infos,issues,decisions = [],[],{}
        for source in sources():
            try:
                with source.scoped(): info,found = inspect(source.load())
                infos.append(info)
                issues += found
            except Exception as exc:
                logging.exception('督导读取失败 %s %s',source.platform,source.category)
                issues.append(dict(level='严重',text=f'{NAMES[source.platform]} · {source.category}：读取失败（{type(exc).__name__}）',action='check',
                                   platform=source.platform,category=source.category))
        snap = snapshot_day()
        if snap!=str(date.today()): issues.insert(0,dict(level='严重' if not snap or snap<str(date.today()-timedelta(days=2)) else '提醒',
                                                 text=f"云仓库存最近一次同步是 {snap or '从未同步'}",action='sync'))
        for site in PORTS:
            left = cooling(site)
            if left: issues.insert(0,dict(level='严重',text=f'{NAMES[site]} 访问受限冷却中，约 {left//60+1} 分钟内不会打开网页',action='wait'))
        for r in tasks.advice_rows(): decisions[r['decision']] = decisions.get(r['decision'],0)+1
        sales = sales_summary()
        assumed = profit.costs(VANITY).returns
        if sales['units']>=30 and sales['return_rate']>assumed: issues.append(dict(level='严重',
            text=f"实际退货率 {sales['return_rate']}%，高于利润核算用的 {assumed}%，请调整费用参数",action='costs'))
        issues.sort(key=lambda x:x['level']!='严重')
        data = dict(day=str(date.today()),sources=infos,issues=issues,decisions=decisions,sales=sales,snapshot=snap,
                    budget={site:pacing.status(site) for site in PORTS})
        _cache.update(at=time.monotonic(),data=data)
    cfg = config()
    name,_ = llm.provider(cfg.provider)
    today = store.load('today',{})
    steps = today.get('steps',{}) if today.get('day')==str(date.today()) else {}
    with store.connect() as db:
        report = db.execute('SELECT * FROM reports ORDER BY day DESC LIMIT 1').fetchone()
        runs = [dict(r) for r in db.execute('SELECT * FROM runs ORDER BY id DESC LIMIT 30')]
    return dict(data,config=cfg.model_dump(),provider=name,running=running.locked(),ai_used=ai_used(),
                steps=[dict(key=k,name=n,**steps.get(k,dict(state='待执行',message='',at=''))) for k,n in STEPS],
                report=report and dict(json.loads(report['body']),day=report['day'],at=report['at']),runs=runs)


# ---------- running the day ----------

def mark(key,state,message=''):
    today = store.load('today',{})
    if today.get('day')!=str(date.today()): today = dict(day=str(date.today()),steps={})
    today['steps'][key] = dict(state=state,message=message[:400],at=store.now()[11:16])
    store.store('today',today)
    if state!='进行中': store.log(dict(STEPS)[key],state,message)


def call(method,platform,path,category=VANITY,**kw):
    with requests.Session() as client:
        client.trust_env = False
        extra = {} if category==VANITY else {'category':category}
        r = client.request(method,PORTS[platform]+('' if category==VANITY else '/categories')+path,params=extra,timeout=60,**kw)
    if r.status_code>=400:
        try: detail = r.json().get('detail')
        except ValueError: detail = ''
        raise ValueError(str(detail or f'HTTP {r.status_code}')[:200])
    return r.json() if r.content else None


def sync():
    if snapshot_day()==str(date.today()): return '完成','今天已同步'
    from backend.main import giga_status
    if not giga_status()['configured']: return '跳过','未配置 GIGA 接口，沿用已有库存'
    from backend.supplier_daily import run
    run()
    return '完成','已同步今日库存和价格'


def collect_site(platform,found,notes):
    """Work through one site's categories, one after another. The other site runs at the same time."""
    for source in [s for s in found if s.platform==platform]:
        label = f'{NAMES[platform]} {source.category}'
        try:
            for attempt in range(3):
                if stopping.is_set(): return
                left = cooling(platform)
                if left:
                    notes.append(f'{label} 受限冷却中，剩余商品今天不再强采')
                    return
                before = pacing.status(platform)['used']
                call('POST',platform,'/watch/run',source.category)
                message = wait_idle(platform,source.category)
                if re.search(r'403|429|访问受限|需要验证',message or ''):
                    notes.append(f'{label} 未完成：{message}')
                    return
                used = pacing.status(platform)['used']-before
                if used<=0 or '缺测 0' in message: break
            if re.search(r'不完整|连接失败|中断|等待超时|读取失败|已暂停|缺测 [1-9]',message or ''):
                notes.append(f'{label} 未完成：{message}')
            else:
                notes.append(f'{label} {message}')
        except (requests.RequestException,ValueError) as exc:
            text = '服务未启动' if isinstance(exc,requests.RequestException) else str(exc)
            notes.append(f'{label} 未完成：{text}')


def wait_idle(platform,category,limit=24*3600):
    start = time.monotonic()
    while time.monotonic()-start<limit and not stopping.is_set():
        state = call('GET',platform,'/status',category)['watch']
        if not state['running'] and (not state['queued'] or cooling(platform)): return state['message']
        stopping.wait(10)
    return '等待超时'


def collect():
    found = [s for s in sources() if s.category==VANITY or has_members(s)]
    notes = []
    threads = [threading.Thread(target=collect_site,args=(p,found,notes),daemon=True) for p in PORTS]
    for t in threads: t.start()
    for t in threads: t.join()
    bad = [n for n in notes if '未完成' in n or '冷却' in n]
    return '部分完成' if bad else '完成','；'.join(notes)


def has_members(source):
    """Something to read today: monitored products, or search entries that bring in new ones."""
    with source.scoped(),lowes.database() as db:
        return bool(lowes.splits(db) or db.execute('SELECT 1 FROM watchlist WHERE approved IS NULL LIMIT 1').fetchone())


def match():
    """Rate every collected product, not only monitored ones, so AI can look for missing sources."""
    count = {}
    for source in sources():
        with source.scoped():
            source.load()
            pool = [x for x in source.listings if watch.valid(x)]
            picked = hot.candidates(pool,[],source.rules.rating,source.rules.reviews,watch.valid)[:800]
            picked += hot.rising(pool,picked,source.first,source.rules,watch.valid)
            for item in picked:
                result = source.market.evaluate(item,source.rules,item)
                funnel.remember(source.platform,source.category,item,result)
                count[result['state']] = count.get(result['state'],0)+1
    return '完成','、'.join(f'{k} {v} 款' for k,v in sorted(count.items(),key=lambda x:-x[1])) or '还没有采集数据'


def ai_used():
    today = store.load('ai',{})
    return today.get('count',0) if today.get('day')==str(date.today()) else 0


def spend_ai(): store.store('ai',dict(day=str(date.today()),count=ai_used()+1))


def pending_tasks(kind,limit):
    """AI work that is still open, spread over all categories."""
    builder = dict(image=tasks.image_tasks,rescue=tasks.rescue_tasks,advise=tasks.advice_tasks)[kind]
    out = []
    for source in sources():
        if len(out)>=limit: break
        with source.scoped(): out += builder(source.load(),limit-len(out))
    return out


def finish(task,answer):
    """Store an answer, and start monitoring a product once AI has found it a source."""
    result = tasks.apply(task,answer)
    if task['kind']=='找货源' and result:
        source,pid = task['source'],task['item']['id']
        try: call('PUT',source.platform,f'/watch/member/{pid}?selected=true',source.category)
        except (requests.RequestException,ValueError) as exc: logging.warning('加入监测失败 %s %s',pid,str(exc)[:100])
    return result


SHARE = dict(image=.45,rescue=.7,advise=.97)


def think(kind):
    """Each kind may use the daily AI allowance up to its share, leaving room for advice and the report."""
    cfg = config()
    allowed = int(cfg.ai_limit*SHARE[kind])-ai_used()
    if allowed<=0: return '跳过',f'今日 AI 次数已用完（{ai_used()}/{cfg.ai_limit}）'
    done,failed,counts = 0,'',{}
    for task in pending_tasks(kind,allowed):
        if stopping.is_set(): break
        spend_ai()
        try:
            result = finish(task,llm.ask(task['prompt'],task['images'],cfg.provider,cfg.model))
            done += 1
            label = result if isinstance(result,str) else '找到可用货源' if result else '没有合适货源'
            counts[label] = counts.get(label,0)+1
        except llm.Unavailable as exc: return '失败',f'已完成 {done} 项 · {exc}'
        except ValueError as exc: failed = str(exc)
    text = f'处理 {done} 款'+(' · '+'、'.join(f'{k} {v}' for k,v in counts.items()) if counts else '')
    return ('部分完成' if failed else '完成'),text+(f' · 有结果未采用：{failed}' if failed else '')


def plain_report(view):
    """Rule-based text used when AI is unavailable."""
    total = sum(s['members'] for s in view['sources'])
    seen = sum(s['measured'] for s in view['sources'])
    return dict(summary=f"监测 {total} 款，今日采到 {seen} 款。"+('有严重问题需要处理。' if any(i['level']=='严重' for i in view['issues']) else '系统运行正常。'),
                todo=[i['text'] for i in view['issues']][:5],risks=[],tomorrow=[],source='规则')


def report():
    view = overview(True)
    cfg = config()
    message = '已生成'
    try:
        if ai_used()>=cfg.ai_limit: raise llm.Unavailable('今日 AI 次数已用完')
        spend_ai()
        body = tasks.clean_report(llm.ask(tasks.report_task(view)['prompt'],(),cfg.provider,cfg.model))
    except (llm.Unavailable,ValueError) as exc:
        body = plain_report(view)
        message = f'AI 不可用，已用规则生成 · {exc}'
    save_report(body)
    return '完成',message


def save_report(body):
    with store.connect() as db:
        db.execute('INSERT OR REPLACE INTO reports VALUES(?,?,?)',(str(date.today()),json.dumps(body,ensure_ascii=False),store.now()))


ACTIONS = dict(sync=sync,collect=collect,match=match,image=lambda:think('image'),rescue=lambda:think('rescue'),
               advise=lambda:think('advise'),report=report)


def run_day(keys):
    try:
        for key in keys:
            if stopping.is_set():
                mark(key,'已停止')
                break
            mark(key,'进行中')
            start = time.monotonic()
            try: state,message = ACTIONS[key]()
            except Exception as exc:
                logging.exception('每日计划步骤失败 %s',key)
                state,message = '失败',str(getattr(exc,'detail','') or exc)[:200] or type(exc).__name__
            mark(key,state,message+(f' · 用时 {round((time.monotonic()-start)/60)} 分钟' if time.monotonic()-start>90 else ''))
            _cache.clear()
    finally:
        running.release()


def begin(keys):
    if not running.acquire(False): raise HTTPException(409,'每日计划正在执行')
    stopping.clear()
    threading.Thread(target=run_day,args=(keys,),daemon=True,name='selection-agent').start()


def due(now):
    """Steps left for today. An interrupted step runs again; finished and failed ones do not loop."""
    today = store.load('today',{})
    steps = today.get('steps',{}) if today.get('day')==str(now.date()) else {}
    return [k for k,_ in STEPS if steps.get(k,{}).get('state') in (None,'进行中')]


def tick():
    cfg = config()
    now = datetime.now()
    if not cfg.enabled or now.strftime('%H:%M')<cfg.at or running.locked(): return
    keys = due(now)
    if keys: begin(keys)


def start(stop):
    def loop():
        while not stop.wait(20):
            try: tick()
            except Exception: logging.exception('每日计划检查失败')
    if os.getenv('HD_NO_SCHEDULER')!='1': threading.Thread(target=loop,daemon=True,name='agent-scheduler').start()


# ---------- API ----------

@router.get('/overview')
def read_overview(fresh:bool=False): return overview(fresh)


@router.put('/config')
def save_config(req:Config): store.store('agent',req.model_dump())


@router.post('/run')
def run_now(step:str=''):
    names = [k for k,_ in STEPS]
    if step and step not in names: raise HTTPException(400,'没有这个步骤')
    begin([step] if step else names)


@router.post('/stop')
def stop_now(): stopping.set()


@router.get('/advice')
def read_advice():
    now = {}
    for r in tasks.advice_rows():
        key = (r['platform'],r['category'])
        if key not in now: now[key] = {x['id']:x['state'] for x in funnel.leads(*key,('可做','待核图','无货源','无利润','库存不足','规格不足'))}
    # 建议写出后，库存或利润可能已经变了
    rows = [dict(r,body=json.loads(r['body']),current=now[(r['platform'],r['category'])].get(r['pid'])) for r in tasks.advice_rows()]
    return sorted(rows,key=lambda r:(r['status']!='待确认',-tasks.LEVELS.index(r['decision']),-r['body']['facts']['单件利润']['profit']))


class Decision(BaseModel):
    platform: Literal['hd','lowes']
    category: str = Field(max_length=250)
    pid: str = Field(max_length=40)
    sku: str = Field(max_length=80)
    status: Literal['采纳','否决','待确认']


@router.post('/decide')
def decide(req:Decision):
    """Human confirmation. Only this can mark advice as adopted."""
    with store.connect() as db:
        if not db.execute('UPDATE advice SET status=? WHERE platform=? AND category=? AND pid=? AND sku=?',
                          (req.status,req.platform,req.category,req.pid,req.sku)).rowcount: raise HTTPException(404,'没有这条建议')


@router.get('/leads')
def read_leads():
    out = []
    verdicts = {p:store.verdicts(p) for p in PORTS}
    for source in sources():
        for row in funnel.leads(source.platform,source.category,('无货源','待核图','无利润','库存不足','规格不足')):
            seen = [dict(sku=sku,verdict=v['verdict'],reason=v['reason'],source=v['source']) for (pid,sku),v in verdicts[source.platform].items() if pid==row['id']]
            out.append(dict(row,platform=source.platform,category=source.category,verdicts=seen))
    return out


class Verdict(BaseModel):
    platform: Literal['hd','lowes']
    pid: str = Field(max_length=40)
    sku: str = Field(max_length=80)
    verdict: Literal['同款','相似款','不同款']


@router.post('/verdict')
def human_verdict(req:Verdict):
    store.judge(req.platform,req.pid,req.sku,req.verdict,'人工核对','','人工')
    _cache.clear()


@router.get('/costs')
def read_costs(category:str=VANITY): return profit.costs(category)


@router.put('/costs')
def save_costs(req:profit.Costs,category:str=VANITY):
    profit.save(category,req)
    _cache.clear()


class Sale(BaseModel):
    day: str = Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    sku: str = Field(min_length=1,max_length=80)
    units: int = Field(ge=0)
    revenue: float = Field(0,ge=0)
    returns: int = Field(0,ge=0)


@router.post('/sales')
def import_sales(rows:list[Sale]):
    with store.connect() as db:
        db.executemany('INSERT OR REPLACE INTO sales VALUES(?,?,?,?,?)',[(r.day,r.sku.strip(),r.units,r.revenue,r.returns) for r in rows])
    _cache.clear()
    return dict(saved=len(rows))


_open = {}


@router.get('/tasks')
def list_tasks(kind:Literal['image','rescue','advise','report'],limit:int=5):
    """For an interactive local agent that answers the questions itself."""
    found = [tasks.report_task(overview(True))] if kind=='report' else pending_tasks(kind,max(1,min(limit,20)))
    for t in found: _open[t['kind']+'|'+t['key']] = t
    return [dict(id=t['kind']+'|'+t['key'],prompt=t['prompt'],images=[dict(name=n,path=str(p)) for n,p in t['images']]) for t in found]


class Answer(BaseModel):
    id: str
    answer: dict


@router.post('/tasks')
def answer_task(req:Answer):
    task = _open.get(req.id)
    if not task: raise HTTPException(404,'任务已失效，请重新获取')
    try:
        if task['kind']=='日报': save_report(tasks.clean_report(req.answer)); result = '已保存日报'
        else: result = finish(task,req.answer)
    except ValueError as exc: raise HTTPException(422,str(exc))
    del _open[req.id]
    _cache.clear()
    return dict(result=result)
