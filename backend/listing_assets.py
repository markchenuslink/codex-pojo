"""Per-SKU evidence for listing review and XLSX export. No link fetching."""
from datetime import datetime
from functools import lru_cache
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from openpyxl.styles import Font, Border, Side
from backend import listing_detail

CHECKS = ('RP 素材','说明书链接','证书链接')
FIELDS = ('material_document','certification_documents')
UNKNOWN = '未核实'


def url(value):
    value = str(value or '').strip()
    try:
        parts = urlsplit(value)
        if (parts.scheme in ('https','http') and parts.hostname and not parts.username
                and not parts.password and not re.search(r'[\s\\\x00-\x1f]',value)):
            return value
    except ValueError:
        pass
    return ''


@lru_cache(maxsize=4)
def snapshot(path, modified):
    raw = json.loads(path.read_text('utf-8-sig'))
    records = raw.get('probe',raw)
    out = {}
    for row in records.values():
        if not isinstance(row,dict) or str(row.get('code','200')) != '200':
            continue
        key = str(row.get('sku') or '').strip().upper()
        if not key or row.get('login',row.get('is_connected')) not in (True,1,'1'):
            continue
        out[key] = row if key not in out else None
    return out


def sources(d):
    if d.get('is_connected',d.get('login',True)) in (True,1,'1'):
        yield d, '云仓详情字段', d.get('_time','')
    default = Path('D:/bathroom vanity/.cab/live.json')
    paths = [Path(os.getenv('LISTING_ASSET_SNAPSHOT',str(default))),listing_detail.CACHE]
    for path in paths:
        try:
            mtime = path.stat().st_mtime_ns
            row = snapshot(path,mtime).get(d['sku'].strip().upper())
            if row:
                yield row, '历史快照 '+path.name, datetime.fromtimestamp(mtime/1e9).isoformat(timespec='seconds')
        except (OSError,ValueError,AttributeError,TypeError):
            continue


def field_index(label):
    key = re.sub(r'[\s_()（）-]','',str(label)).lower()
    if key in ('rp','rr','rp素材','rr素材','rp链接','retailready','retailreadyinfo','rp素材链接','是否有rp素材'):
        return 0
    if re.match(r'^(说明书?|安装说明书?|用户手册|安装手册|manual|usermanual|installationinstructions?|installationguide)(文件|链接|地址|url|link|pdf)?\d*$',key):
        return 1
    if re.match(r'^(证书|认证|认证证书|certificate|certification|cert)(文件|链接|地址|url|link|pdf)?\d*$',key):
        return 2


def audit(d, headers=None, values=None):
    result = [dict(label=k,status=UNKNOWN,origin='无可核对字段',time='',links=[],note='') for k in CHECKS]
    for row, origin, stamp in sources(d):
        if all(entry['status'] != UNKNOWN for entry in result):
            break
        rr = next((row[k] for k in ('retail_ready_info','retailReadyInfo','rr') if k in row),...)
        if rr is not ... and result[0]['status']==UNKNOWN:
            links = []
            parts = []
            if isinstance(rr,dict):
                for key,title in [('product_name','标题'),('description_copy','描述'),('feature_bullet','卖点'),('specification','规格')]:
                    if rr.get(key):
                        parts.append(title)
                images = rr.get('images')
                for img in images if isinstance(images,list) else []:
                    link = url(img.get('url') if isinstance(img,dict) else img)
                    if link:
                        links.append(('RP 图片',link))
            verified = row.get('login',row.get('is_connected')) in (True,1,'1')
            status = '有' if parts or links else '无' if verified and rr in (None,{},[]) else UNKNOWN
            result[0].update(status=status,origin=origin,time=stamp,links=links,note='、'.join(parts))
        docs = row.get('documents',row.get('docs'))
        if not isinstance(docs,dict):
            continue
        for index, key in enumerate(FIELDS,1):
            entry = result[index]
            files = docs.get(key,docs.get(('materialDocument','certificationDocuments')[index-1]))
            if not isinstance(files,list) or entry['status']!=UNKNOWN:
                continue
            links = []
            for doc in files:
                doc = doc if isinstance(doc,dict) else {'url':doc}
                link = url(doc.get('url'))
                if link and doc.get('is_blank') not in (True,1,'1'):
                    name = ' · '.join(str(doc.get(k)) for k in ('type_name','name') if doc.get(k))
                    links.append((name or CHECKS[index],link))
            status = '无' if not files else '有' if len(links)==len(files) else '链接不全' if links else '缺有效链接'
            entry.update(status=status,origin=origin,time=stamp,links=links)
    targets = d.get('_asset_links',[])
    for hs,vs in (([x[0] for x in targets],[x[1] for x in targets]),
                  (d.get('_headers',[]),d.get('_excel',[])),(headers or [],values or [])):
        for h,v in zip(hs,vs):
            idx = field_index(h)
            if idx is None or not v:
                continue
            if str(h).strip().lower() in ('rp','rr') and not url(v):
                continue
            entry = result[idx]
            for part in re.split(r'[\r\n]+',str(v)):
                link = url(part)
                if link and not any(pair[1]==link for pair in entry['links']):
                    if entry['status']==UNKNOWN:
                        entry.update(status='有链接待核',origin='产品表',time=d.get('_time',''))
                    elif entry['status']=='无':
                        entry.update(status='来源冲突',origin=entry['origin']+' / 产品表')
                    entry['links'].append(('产品表 · '+str(h),link))
                elif not link and entry['status']==UNKNOWN:
                    entry.update(origin='产品表',note='原表标注待核 '+str(v)[:80])
    for entry in result:
        entry['links']=list(dict.fromkeys(entry['links']))
    return result


def write_audit(wb, checks, append):
    summary=wb.create_sheet('素材核验')
    detail=wb.create_sheet('素材链接')
    append(summary,['SKU',*CHECKS,'RP 内容','RP 素材来源 / 时间','说明书来源 / 时间','证书来源 / 时间','核验提示'])
    append(detail,['SKU','资料类别','文件名 / 认证类型','原始链接（点击打开）','来源','资料时间','核验状态'])
    for sku, entries in checks:
        notes=[]
        for e in entries:
            if e['status']!='有':
                notes.append(e['label']+' '+e['status'])
            if e['label']!=CHECKS[0] and e['note']:
                notes.append(e['note'])
            for title,link in e['links']:
                source='产品表' if title.startswith('产品表 · ') else e['origin']
                append(detail,[sku,e['label'],title,link,source,e['time'] if source!='产品表' else '','未测试访问性'])
                cell=detail.cell(detail.max_row,4)
                cell.hyperlink=link
                cell.font=Font(color='155AC2',underline='single')
        append(summary,[sku,*[e['status']+(f"（{len(e['links'])} 链接）" if e['links'] else '') for e in entries],
                        entries[0]['note'],*[(e['origin']+' '+e['time']).strip() for e in entries],
                        '；'.join(notes+['链接见「'+detail.title+'」，签名可能过期，证书适用性待核'])])
    edge=Side(style='thin',color='DCE3EC')
    for sheet in (summary,detail):
        for row in sheet:
            for cell in row:
                cell.border=Border(top=edge,bottom=edge,left=edge,right=edge)
    return summary,detail
