"""Snapshot of the GIGA detail used for every variant of a draft."""
from datetime import datetime
from pathlib import Path
import json
import os
import re
import html

from fastapi import HTTPException

CACHE=Path(os.getenv('LISTING_GIGA_SNAPSHOT','D:/bathroom vanity/.cab/probe.json'))


def text(value):
    raw=html.unescape(str(value or ''))
    raw=re.sub(r'(?is)<(script|style)\b.*?</\1>',' ',raw)
    raw=re.sub(r'<[^>]+>|https?://\S+',' ',raw)
    return ' '.join(raw.split())


def snapshot(row,origin,when):
    title=text(row.get('productName'))
    desc=text(row.get('description'))
    features=' '.join(text(v) for v in row.get('characteristics') or [])
    if not title or not (features or desc):
        return None
    specs={k:row[k] for k in ('mainColor','mainMaterial','assembledLength','assembledWidth','assembledHeight',
           'assembledWeight','assembledLengthUnit','assembledWeightUnit') if row.get(k) is not None}
    return dict(title=title[:500],details=desc[:8000],features=features[:6000],specs=specs,origin=origin,time=when)


def cached():
    try:
        data=json.loads(CACHE.read_text('utf-8-sig'))
        stamp=datetime.fromtimestamp(CACHE.stat().st_mtime).isoformat(timespec='seconds')
        out={}
        for index in data['rows']:
            row=data['probe'].get(str(index['pid']),{})
            if str(row.get('code'))!='200' or row.get('sku')!=index['sku']:
                continue
            doc=dict(productName=row.get('product_name'),description=row.get('features'))
            dims=row.get('dims') or {}
            for key in ('length','width','height','weight'):
                val=(dims.get('assemble_info') or {}).get(key+'_show')
                if val and re.fullmatch(r'\d+(?:\.\d+)?',str(val)):
                    doc['assembled'+key.title()]=float(val)
            doc.update(assembledLengthUnit=dims.get('unit_length'),assembledWeightUnit=dims.get('unit_weight'))
            detail=snapshot(doc,'GIGA 详情页快照',stamp)
            if detail:
                out[index['sku'].upper()]=detail
        return out
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        return {}


def fetch(giga_post,skus):
    found={}
    warning=''
    for start in range(0,len(skus),20):
        batch=skus[start:start+20]
        wanted={k.upper() for k in batch}
        try:
            data=giga_post('/buyer/product/detailInfo/v1',{'skus':batch}) or []
            for row in data if isinstance(data,list) else data.get('records',[]):
                key=str(row.get('sku') or '').upper()
                if key in wanted:
                    found[key]=dict(row)
        except HTTPException:
            warning='云仓详情请求失败，已停止查询。仅有可核对的快照时生成文案。'
            break
    backup=cached()
    now=datetime.now().isoformat(timespec='seconds')
    for sku in skus:
        key=sku.upper()
        row=found.setdefault(key,{})
        detail=snapshot(row,'GIGA 商品详情接口',now) or backup.get(key)
        if detail:
            row['_detail']=detail
            if detail['origin']=='GIGA 详情页快照':
                row.update(productName=detail['title'],description=detail['details'],characteristics=[])
    return found,warning


def evidence(d):
    if '_detail' in d:
        return d['_detail']
    # Pre-upgrade Excel characteristics may contain imported copy.
    if '_excel' in d:
        return cached().get(d['sku'].upper())
    return snapshot(d,'GIGA 商品详情接口',d.get('_time',''))


def require(d):
    detail=evidence(d)
    if not detail:
        raise HTTPException(409,'缺少同 SKU 的商品详情，已保留原稿。请补齐云仓详情后重新导入')
    return detail
