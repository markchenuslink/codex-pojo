"""Category-specific competitor storage and buyer-page mapping."""
import asyncio
import hashlib
import json
import logging
import re
import sqlite3
import threading
from contextlib import closing
from contextvars import ContextVar, copy_context
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit,quote,parse_qs
from fastapi import HTTPException

ROOT=Path(__file__).resolve().parent.parent
DEFAULT='Bathroom Vanities'
current=ContextVar('market_category',default=None)
lock=threading.RLock()
ready=set()


@dataclass(frozen=True)
class Scope:
    platform: str
    name: str

    @property
    def path(self):
        key=hashlib.sha256(self.name.encode()).hexdigest()
        return ROOT/'market_categories'/f'{self.platform}-{key}.db'

    @property
    def hd(self):
        return self.platform=='hd'

    @property
    def search(self):
        base='https://www.homedepot.com/s/' if self.hd else 'https://www.lowes.com/search?searchTerm='
        return base+quote(self.name,safe='')

    def validate(self,url):
        if not url: return
        parts=urlsplit(url)
        if not self.hd and parts.scheme=='https' and parts.netloc=='www.lowes.com' and parts.path=='/search' and not parts.fragment:
            query=parse_qs(parts.query)
            if set(query)=={'searchTerm'} and len(query['searchTerm'])==1: return
        pattern=r'/(?:b|s)/[a-zA-Z0-9%_./+~-]+' if self.hd else r'/pl/[a-zA-Z0-9%_./+~-]+/[0-9-]+'
        if (parts.scheme!='https' or parts.netloc!=urlsplit(self.search).netloc or parts.query or parts.fragment
                or '..' in parts.path or not re.fullmatch(pattern,parts.path)):
            raise HTTPException(400,'请填写对应平台的类目首页链接，不含筛选参数或页码')


def category():
    scope=current.get()
    return scope.name if scope else DEFAULT


def hd():
    scope=current.get()
    return bool(scope and scope.hd)


def worker(fn):
    ctx=copy_context()
    return lambda *args:ctx.run(fn,*args)


def prepare(scope):
    from backend import lowes
    with lock:
        if scope.path in ready: return
        scope.path.parent.mkdir(exist_ok=True)
        lowes.init()
        with lowes.database() as db:
            db.execute('CREATE TABLE IF NOT EXISTS source(id INTEGER PRIMARY KEY,name TEXT,url TEXT)')
            db.execute("INSERT OR IGNORE INTO source VALUES(1,?,'')",(scope.name,))
        ready.add(scope.path)


def dependency(platform):
    async def use_scope(category:str):
        if not category or category==DEFAULT or len(category)>250:
            raise HTTPException(400,'请选择有效的 GIGA 类目')
        scope=Scope(platform,category)
        token=current.set(scope)
        try:
            def check():
                with closing(sqlite3.connect((ROOT/'data.db').as_uri()+'?mode=ro',uri=True)) as db:
                    if not db.execute('SELECT 1 FROM products WHERE category=? LIMIT 1',(category,)).fetchone():
                        raise HTTPException(404,'GIGA 类目不存在')
                prepare(scope)
            await asyncio.to_thread(check)
            yield
        finally:
            current.reset(token)
    return use_scope


def in_use(path):
    """Opening a category page creates its file. Only those with data, entries or members count as active."""
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            return any(db.execute(q).fetchone() for q in ('SELECT 1 FROM entries WHERE enabled=1 LIMIT 1','SELECT 1 FROM observations LIMIT 1','SELECT 1 FROM watchlist LIMIT 1'))
    except sqlite3.Error: return False


def count(platform): return sum(in_use(p) for p in (ROOT/'market_categories').glob(platform+'-*.db'))


def scheduled(platform):
    from backend import lowes
    for path in (ROOT/'market_categories').glob(platform+'-*.db'):
        try:
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
                name=db.execute('SELECT name FROM source').fetchone()[0]
            scope=Scope(platform,name)
            if path!=scope.path: continue
            token=current.set(scope)
            try:
                prepare(scope)
                lowes.tick()
            finally:
                current.reset(token)
        except Exception:
            logging.exception('类目计划检查失败 %s',path.name)


def hd_listing(job,root,page,seen,remaining,store,session,tab):
    from backend import competitors as c,lowes,hd_selection
    with lowes.database() as db:
        task=db.execute('SELECT cursor_url,only_new,quality FROM jobs WHERE id=?',(job,)).fetchone()
        url=task['cursor_url'] or root
        quality=json.loads(task['quality'] or '{}')
    for attempt in range(2):
        if lowes.paused(job): return None
        try:
            if task['only_new']:
                try:
                    result=c.measured_listing(quality,page,store,session,tab,url)
                finally:
                    with lowes.database() as db:
                        db.execute('UPDATE jobs SET quality=? WHERE id=?',(json.dumps(quality),job))
            else:
                result=c.read_listing(store,session,tab,url)
            if not isinstance(result,dict): raise c.ListingProblem('商品列表为空')
            if urlsplit(result.get('url') or url).path!=urlsplit(url).path:
                raise ValueError('商品页与目标类目不符')
            data=dict(result,url=None)
            if not data.get('range') and page==1 and data.get('items') and not data.get('next'):
                n=len(data['items'])
                data['range']=[1,n,n]
            offset=int(parse_qs(urlsplit(url).query).get('Nao',['0'])[0])
            start,end,total=c.validate_batch_page(dict(offset=offset,retries=0),data)
            break
        except (ValueError,TimeoutError) as exc:
            if quality.get("provider") in ("chrome","topapi","playwright") or attempt or not c.restartable_page(exc): raise
            c.confirm_store_connection(store,session)
            c.reconnect_store(store,session,tab,True)
    stamp=lowes.datetime.now().isoformat(timespec='seconds')
    rows=[hd_selection.product(str(x['product_id']),dict(x,captured_at=stamp)) for x in data['items']]
    link=data.get('next') if end<total else None
    if link:
        dest=urlsplit(link)
        if (dest.scheme!='https' or dest.netloc!='www.homedepot.com' or dest.path!=urlsplit(root).path
                or parse_qs(dest.query).get('Nao')!=[str(end)]):
            raise ValueError('下一页与当前类目或分页位置不符')
    return dict(rows=rows,next=link,filters=data.get('filters'))


def hd_detail(store,session,tab,item):
    from backend import competitors as c,lowes_watch
    for attempt in range(2):
        try:
            result=c.read_detail(store,session,tab,dict(item,product_id=item['id']))
            if result and lowes_watch.valid(result): return dict(result,id=item['id'])
            if attempt: raise ValueError('重启后详情仍不完整')
        except (ValueError,TimeoutError) as exc:
            if attempt or not (c.restartable_page(exc) or c.temporary_failure(exc)): raise
        c.confirm_store_connection(store,session)
        c.reconnect_store(store,session,tab,True)
