"""Read-through catalog. Committed observations are the only source of truth."""
import json
import re
import math
from collections import Counter
from . import matching
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from functools import lru_cache
from typing import Literal

from fastapi import HTTPException, Query, Request
from .market_scope import DEFAULT, Scope

WINDOW = 60 * 86400


def observations(root, site, category):
    hd = site == 'hd' and category == DEFAULT
    path = root / ('data.db' if hd else 'lowes.db') if category == DEFAULT else Scope(site, category).path
    if path.exists():
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
            if hd:
                yield from db.execute("""SELECT '',p.data,c.created_at,'Windows'
                    FROM competitor_capture_products p JOIN competitor_captures c ON c.id=p.capture_id
                    WHERE c.giga_category=? ORDER BY p.id""", (category,))
            else:
                yield from db.execute("""SELECT o.pid,o.body,j.started,'Windows'
                    FROM observations o JOIN jobs j ON j.id=o.job ORDER BY o.rowid""")
    bridge = root/'.team'/'bridge.db'
    if hd and bridge.exists():
        with closing(sqlite3.connect(bridge.as_uri()+'?mode=ro', uri=True)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='trial_items'").fetchone():
                return
            for key, payload in db.execute('SELECT ref,payload FROM hd_trials ORDER BY received'):
                batch = json.loads(payload)
                if batch.get('category') not in (None, '', DEFAULT, 'bathroom-vanities'):
                    continue
                for pid, body in db.execute("SELECT pid,body FROM trial_items WHERE ref=? AND issue='' ORDER BY seq", (key,)):
                    yield pid, body, batch.get('collected_at'), 'Mac'


@lru_cache(maxsize=24000)
def product(pid, raw, fallback, source):
    item = json.loads(raw)
    if not isinstance(item, dict):
        return
    pid = str(pid or item.get('product_id') or item.get('id') or '').strip()
    if not pid.isascii() or not pid.isdecimal():
        return
    try:
        seen = datetime.fromisoformat(item.get('captured_at') or item.get('started') or fallback).timestamp()
    except (ValueError, TypeError, OverflowError, OSError):
        return
    image = item.get('image_url') or item.get('image') or ''
    if not str(image).startswith(('https://images.thdstatic.com/', 'https://mobileimages.lowes.com/')):
        image = ''
    return dict(pid=pid, seen=seen, source=source, image=image,
                **{k:item.get(k) for k in ('brand','title','model','price','rating','reviews')})


LABELS = dict(single='单盆', double='双盆', floor='落地式', wall='壁挂式',
              yes='带台面', no='不带台面', oak='橡木 / 原木色', walnut='棕色 / 胡桃木',
              black='黑色', white='白色', gray='灰色', blue='蓝色', green='绿色',
              beige='米色', red='红色', shaker='夏克式', farmhouse='农舍风', rustic='乡村',
              traditional='传统', fluted='竖纹', transitional='过渡风', french='法式', modern='现代')
VANITY = ('width','color','sink','mount','top','material','style')
WIDTH = re.compile(r'(?<![\d.])(\d{2,3}(?:\.\d+)?)\s*(?:-?in(?:ch(?:es)?)?\b|["″]|[x×]\s*\d)')


@lru_cache(maxsize=24000)
def specs(title):
    title = matching.clean(title)
    attrs = matching.attributes(title)
    if re.search(r'\bsingle\b',title) and re.search(r'\b(double|dual)\b',title):
        if re.search(r'\b(single|double|dual)\s*(?:and|or|[&/])\s*(single|double|dual)\b',title):
            attrs.pop('sink',None)
    match = WIDTH.search(title)
    if match and 12 <= float(match[1]) <= 120:
        attrs['width'] = f'{float(match[1]):g}″'
    return {k:LABELS.get(attrs.get(k),attrs.get(k,'未识别')) for k in VANITY}


def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError, OverflowError):
        return None


def narrow(rows, vanity, selected, low, high, stars, order):
    keys = ('brand',) + (VANITY if vanity else ())
    counts = {k:Counter() for k in keys}
    matches = []
    for row in rows:
        price = number(row['price'])
        rating = number(row['rating'])
        if ((low is not None and (price is None or price < low))
                or (high is not None and (price is None or price > high))
                or (stars and (rating is None or rating < stars))):
            continue
        fields = dict(brand=str(row['brand'] or '未识别').strip())
        if vanity:
            fields.update(specs(str(row['title'] or '')))
        # Count alternatives within each group while retaining all other filters.
        missed = [k for k in keys if selected.get(k) and fields[k] not in selected[k]]
        if not missed:
            matches.append(dict(row, specs=fields))
            for k in keys:
                counts[k][fields[k]] += 1
        elif len(missed)==1:
            k = missed[0]
            counts[k][fields[k]] += 1
    matches.sort(key=lambda r:(r['seen'],r['pid']), reverse=True)
    if order != 'latest':
        field = 'price' if order in ('cheap','expensive') else order
        def key(row):
            n = number(row[field])
            return (n is None, (n or 0) * (1 if order=='cheap' else -1))
        matches.sort(key=key)
    return matches, {k:v.most_common() for k,v in counts.items()}


def catalog(records, now, q='', source='', page=1, *, vanity=True, selected=None, low=None, high=None, stars=0, order='latest'):
    latest = {}
    for record in records:
        row = product(*record)
        if not row or not now-WINDOW <= row['seen'] <= now:
            continue
        pid = row['pid']
        if pid not in latest or latest[pid]['seen'] <= row['seen']:
            latest[pid] = row
    term = q.strip().casefold()
    rows = [r for r in latest.values() if (not source or r['source']==source)
            and (not term or any(term in str(r[k] or '').casefold() for k in ('pid','brand','title','model')))]
    rows, facets = narrow(rows, vanity, selected or {}, low, high, stars, order)
    return dict(facets=facets, total=len(rows), active=len(latest), mac=sum(r['source']=='Mac' for r in latest.values()),
                items=rows[(page-1)*40:page*40])


def install(app, root, current):
    @app.get('/team/catalog')
    def read(req:Request, site:Literal['hd','lowes'], category:str=Query(DEFAULT,max_length=250),
             q:str=Query('',max_length=160), source:Literal['','Mac','Windows']='', page:int=Query(1,ge=1),
             filters:str=Query('{}', max_length=6000), low:float|None=Query(None,ge=0),
             high:float|None=Query(None,ge=0), stars:float=Query(0,ge=0,le=5),
             order:Literal['latest','cheap','expensive','rating','reviews']='latest'):
        if not current(req):
            raise HTTPException(401,'请先登录')
        try:
            selected = json.loads(filters)
            if not isinstance(selected,dict) or any(not isinstance(v,list) or
                    any(not isinstance(x,str) for x in v) for v in selected.values()):
                raise ValueError
            selected = {k:set(v) for k,v in selected.items()}
        except (ValueError, RecursionError):
            raise HTTPException(422,'筛选条件格式不正确')
        if low is not None and high is not None and low>high:
            raise HTTPException(422,'最低价不能高于最高价')
        return catalog(observations(root, site, category), time.time(), q, source, page,
                       vanity=category==DEFAULT, selected=selected, low=low, high=high, stars=stars, order=order)
