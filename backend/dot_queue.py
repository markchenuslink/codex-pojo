"""Local review queue. The website submits identifiers, only the local assistant writes verdicts."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Literal

import requests
from fastapi import HTTPException, Request
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT/'.team'/'dot.db'


class Pair(BaseModel):
    platform: Literal['hd','lowes']
    category: str = Field(min_length=1,max_length=220)
    pid: str = Field(min_length=1,max_length=100)
    sku: str = Field(min_length=1,max_length=120)


class Verdict(BaseModel):
    decision: Literal['建议试销','待补证','暂缓','排除']
    potential: Literal['高','中','低','证据不足']
    comparison: str = Field(min_length=10)
    images: str = Field(min_length=8)
    market: str = Field(min_length=10)
    readiness: str = Field(min_length=10)
    next_step: str = Field(min_length=5)
    sources: list[str] = Field(min_length=2)
    both_details: bool
    both_images: bool
    specs_verified: bool
    costs_verified: bool
    platform_verified: bool
    demand_verified: bool


def connect():
    db = sqlite3.connect(DB,timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript("""
    CREATE TABLE IF NOT EXISTS reviews(
      id INTEGER PRIMARY KEY, platform TEXT,category TEXT,pid TEXT,sku TEXT,
      owner TEXT,created TEXT DEFAULT(datetime('now','localtime')), snapshot TEXT,
      result TEXT,finished TEXT);
    CREATE UNIQUE INDEX IF NOT EXISTS queue_pair ON reviews(platform,category,pid,sku)
      WHERE result IS NULL;
    """)
    return db


def fetch(pair):
    base = 'http://127.0.0.1:8000/api/hd' if pair.platform=='hd' else 'http://127.0.0.1:8002'
    params = {} if pair.category=='Bathroom Vanities' else {'category':pair.category}
    with requests.Session() as client:
        client.trust_env = False
        r=client.get(base+('/categories' if params else '')+'/selection',params=params,timeout=45)
        r.raise_for_status()
        data=r.json()
    for row in data['items']:
        if str(row['id'])==pair.pid:
            for offer in row['market']['offers']:
                if offer['sku']==pair.sku:
                    return dict(item=row,offer=offer,rules=data['rules'])
    for entry in data['library']:
        if entry['sku']==pair.sku:
            for ref in entry['references']:
                if str(ref['item']['id'])==pair.pid:
                    return dict(item=ref['item'],offer=entry.get('product'),admission=ref)
    raise HTTPException(409,'此组合已变化，请刷新匹配数据')


def enqueue(pair,owner):
    snap=fetch(pair)
    with closing(connect()) as db,db:
        args=(pair.platform,pair.category,pair.pid,pair.sku)
        db.execute('INSERT OR IGNORE INTO reviews(platform,category,pid,sku,owner,snapshot) VALUES(?,?,?,?,?,?)',
                   (*args,owner,json.dumps(snap,ensure_ascii=False)))
        return db.execute('SELECT id FROM reviews WHERE platform=? AND category=? AND pid=? AND sku=? AND result IS NULL',args).fetchone()[0]


def jobs(platform=None,category=None):
    with closing(connect()) as db:
        rows=db.execute("""SELECT id,platform,category,pid,sku,owner,created,result,finished,
                        json_extract(snapshot,'$.item.title') as title FROM reviews WHERE """+
                        ('platform=? AND category=? ORDER BY id DESC' if platform else 'result IS NULL ORDER BY id'),
                        (platform,category) if platform else ())
        return [dict(dict(r),result=json.loads(r['result']) if r['result'] else None) for r in rows]


def finish(job,report):
    if report.decision=='建议试销' and not all([report.both_details,report.both_images,
            report.specs_verified,report.costs_verified,report.platform_verified,report.demand_verified]):
        raise ValueError('关键证据不完整，不能建议试销')
    if not report.demand_verified and report.potential!='证据不足':
        raise ValueError('缺少需求证据，请标注证据不足')
    with closing(connect()) as db,db:
        result=db.execute("""UPDATE reviews SET result=?,finished=datetime('now','localtime')
                             WHERE id=? AND result IS NULL""",(report.model_dump_json(),job))
        if not result.rowcount:
            raise ValueError('任务已完成或不存在')


def register(app,current,audit,connect_team):
    @app.get('/team/reviews')
    def listing(req:Request,platform:Literal['hd','lowes'],category:str):
        if not current(req):
            raise HTTPException(401)
        return jobs(platform,category)

    @app.post('/team/reviews')
    def submit(req:Request,pair:Pair):
        actor=current(req)
        if not actor or actor['role'] not in ('admin','operator'):
            raise HTTPException(403,'仅管理员和运营人员可提交')
        try:
            job=enqueue(pair,actor['name'])
        except requests.RequestException:
            raise HTTPException(502,'匹配服务暂不可用，请稍后重试')
        with closing(connect_team()) as db,db:
            audit(db,actor['name'],req.client.host,f'Dot 复核 #{job}',200)
        return {'id':job}
