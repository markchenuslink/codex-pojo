"""Read product rows as data. Never execute workbook formulas or follow links."""
import base64
import io
import json
import re
import sqlite3
import uuid
import zipfile
from contextlib import closing
from types import SimpleNamespace

from fastapi import HTTPException, UploadFile, Depends, Form
from openpyxl import load_workbook
from PIL import Image
from sqlalchemy import func
from backend import product_sheets as ps

IDS = ('sku','gigasku','item','itemno','itemnumber','itemcode','itemid','商品编码','产品编码','货号','商品sku','产品编号','itemsku')
UNKNOWN = ('','待核','待确认','待核实','未知','待核对')
COPY = ['上架标题','Highlight 1','Highlight 2','Highlight 3','总卖点',*[f'卖点{i}' for i in range(1,10)]]


def label(v):
    return re.sub(r'[.#/：:（）()]','',ps.normalize(str(v or '')))


def read(file, sheet='', header=0):
    try:
        with zipfile.ZipFile(file) as z:
            if len(z.infolist())>4000 or sum(x.file_size for x in z.infolist())>64000000:
                raise HTTPException(422,'工作簿过大，请拆分后导入')
        with closing(load_workbook(file,read_only=True,data_only=True,keep_links=False)) as book:
            names=book.sheetnames
            if sheet and sheet not in names:
                raise HTTPException(422,'找不到指定工作表')
            for ws in ([book[sheet]] if sheet else book.worksheets):
                for n,row in enumerate(ws.iter_rows(min_row=header or 1,max_row=header or 30,max_col=513,values_only=True),header or 1):
                    keys=list(map(label,row))
                    col=next((keys.index(k) for k in IDS if k in keys),None)
                    if col is None:
                        continue
                    headers=[str(v).strip() if v is not None else '' for v in row]
                    while not headers[-1]:
                        headers.pop()
                    if len(headers)>512 or (ws.max_column or 0)>512 or (ws.max_row or 0)>5000:
                        raise HTTPException(422,'请精简至 512 列、5000 行以内')
                    items={}
                    skipped=[]
                    for ix,vals in enumerate(ws.iter_rows(min_row=n+1,max_row=5000,max_col=len(headers),values_only=True),n+1):
                        if all(v is None for v in vals):
                            continue
                        sku=str(vals[col] if vals[col] is not None else '').strip()
                        if not sku or len(sku)>128 or sku.upper() in items:
                            skipped.append(ix)
                            continue
                        if len(items)>=200:
                            raise HTTPException(422,'每次最多 200 个 SKU，请拆分导入')
                        items[sku.upper()]=(ix,sku,list(vals))
                    if items:
                        return dict(sheets=names,sheet=ws.title,header=n,headers=headers,column=headers[col],
                                    skipped=skipped,items=items)
        raise HTTPException(422,'未找到有效 SKU / Item 数据，请检查工作表及表头行')
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(422,'无法读取文件，请使用未加密的 .xlsx') from e


def asset_links(file,sheet,headers,rows):
    """Keep Excel link targets even when the displayed value is just a label."""
    from backend.listing_assets import field_index, url
    cols=[i for i,h in enumerate(headers,1) if field_index(h) is not None]
    out={}
    if cols:
        with closing(load_workbook(file,keep_links=False)) as book:
            ws=book[sheet]
            for n,_,_ in rows.values():
                for i in cols:
                    cell=ws.cell(n,i)
                    match=re.match(r'^=(?:_xlfn\.)?HYPERLINK\(\s*"([^"]+)"',str(cell.value or ''),re.I)
                    target=url(cell.hyperlink.target if cell.hyperlink else match[1] if match else '')
                    if target:
                        out.setdefault(n,[]).append((headers[i-1],target))
    return out


def cell_media(z):
    import posixpath
    from xml.etree import ElementTree as ET
    if not {'xl/cellimages.xml','xl/_rels/cellimages.xml.rels'} <= set(z.namelist()):
        return {}
    links={x.get('Id'):posixpath.normpath(posixpath.join('/xl',x.get('Target',''))).lstrip('/')
           for x in ET.fromstring(z.read('xl/_rels/cellimages.xml.rels'))
           if x.get('TargetMode')!='External' and x.get('Id')}
    media={}
    for pic in ET.fromstring(z.read('xl/cellimages.xml')).iterfind('.//{*}pic'):
        name=pic.find('.//{*}cNvPr')
        blip=pic.find('.//{*}blip')
        if name is None or blip is None:
            continue
        rid=blip.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed')
        path=links.get(rid,'')
        if path.startswith('xl/media/') and path in z.NameToInfo:
            media[name.get('name')]=path
    return media


def pictures(file, sheet, rows=None):
    result={}
    def add(row,data):
        with Image.open(io.BytesIO(data)) as im:
            if im.width*im.height>16000000:
                return
            im.thumbnail((240,240))
            out=io.BytesIO()
            im.convert('RGB').save(out,'JPEG',quality=78)
            result[row]='data:image/jpeg;base64,'+base64.b64encode(out.getvalue()).decode()
    with zipfile.ZipFile(file) as z:
        if not any(k.startswith('xl/media/') for k in z.namelist()):
            return {}
        media=cell_media(z)
        with closing(load_workbook(file,keep_links=False)) as book:
            ws=book[sheet]
            if media:
                for n in rows if rows is not None else range(1,ws.max_row+1):
                    for cell in ws[n]:
                        match=re.match(r'^=?\s*(?:_xlfn\.)?DISPIMG\(\s*"([^"]+)"',str(cell.value or ''),re.I)
                        if match and match[1] in media:
                            add(n,z.read(media[match[1]]))
                            break
            for pic in ws._images:
                pos=getattr(pic.anchor,'_from',None)
                if pos is not None and pos.row+1 not in result and (rows is None or pos.row+1 in rows):
                    add(pos.row+1,pic._data())
    return result


def create(file,info,rows,s,Product,giga_post,name='',sheet='',header_row=0,headers=None,arrange=None,requirement=''):
    """Turn product rows into drafts. With arrange, rows are laid out in the columns of another template."""
    from backend.listing_review import copy_key
    products={p.sku.upper():p for p in s.query(Product).filter(func.upper(Product.sku).in_(list(rows)))}
    given=info['headers']
    headers=list(headers or given)
    roles=[copy_key(ps.normalize(h)) for h in headers]
    try:
        assets=asset_links(file,info['sheet'],given,rows)
        photos=pictures(file,info['sheet'],{r[0] for r in rows.values()})
    except Exception as e:
        raise HTTPException(422,'内嵌图片读取失败，请检查工作簿') from e
    if not arrange:
        for h in COPY:
            if copy_key(ps.normalize(h)) not in roles:
                headers.append(h)
                roles.append(copy_key(ps.normalize(h)))
    if not arrange and photos and not any(label(h) in ('图片','产品图片','主图','image') for h in headers):
        headers.append('图片')
    from backend.listing_detail import fetch
    keys=[products[k].sku if k in products else row[1] for k,row in rows.items()]
    details,warning=fetch(giga_post,keys) if giga_post else ({},'')
    uid=uuid.uuid4().hex
    category='Excel · '+(name or info['sheet'])+' · '+uid[:8]
    layout=ps.Layout(name=category,category=category,sheet=sheet or info['sheet'],header_row=header_row or info['header'],headers=headers)
    items=[]
    with closing(sqlite3.connect(ps.DB)) as conn,conn:
        conn.execute('CREATE TABLE IF NOT EXISTS drafts (id TEXT PRIMARY KEY, source TEXT)')
        conn.execute('INSERT INTO layouts VALUES (?,?,?,?)',(uid,category,category,layout.model_dump_json()))
        for k,(n,sku,vals) in rows.items():
            fields={label(h):v for h,v in zip(given,vals) if h and v is not None and str(v).strip() not in UNKNOWN}
            if arrange:
                vals=arrange(vals)
            for i,h in enumerate(headers[:len(vals)]):
                if label(h) in ('图片','产品图片','主图','image') and re.match(r'^=?(?:_xlfn\.)?DISPIMG\(',str(vals[i]),re.I):
                    vals[i]=None
            d=dict(details.get(k,{}))
            p=products.get(k)
            text={role:str(v) for role,v in zip(roles,vals) if role and v is not None and str(v).strip() not in UNKNOWN}
            title=text.get('title') or fields.get('产品名') or fields.get('名称') or fields.get('name') or ''
            proxy=SimpleNamespace(sku=sku,category=category,name=str(title or getattr(p,'name','')),
                **{a:getattr(p,a,None) for a in ('seller','price','discounted_price','updated','image_url')})
            if not d.get('_detail'):
                d['characteristics']=[str(v) for h,v in fields.items() if h in ('产品详情','商品描述','features','产品特性')]
            item=ps.draft(proxy,d)
            if n in photos:
                item['images'].insert(0,photos[n])
            item['notes']=[f"Excel · {info['sheet']} 第 {n} 行。公式仅读取缓存值，空白费用须人工核对。"]
            if k not in products:
                item['notes'].append('本地收藏夹未匹配，请核对商品身份')
            if len(text.get('title',''))>120:
                item['notes'].append('原标题超过 120 字符，请核对 AI 标题与原表')
            item['title']=text.get('title',item['title'])[:120]
            item['summary']=text.get('summary','')[:4000]
            item['highlights']=[text.get('h'+str(j),'') for j in range(1,4)]
            item['bullets']=[text.get('bullet'+str(j),'') for j in range(1,10)]
            source=dict(d,sku=sku,_category=category,_seller=item['seller'],_images=item['images'],
                _original=item['original'],_price=item['price'],_sale=item['sale'],_notes=item['notes'],
                _time=item['generated'],_updated=item['updated'],_initial={a:item[a] for a in ("title","highlights","summary","bullets")},_excel=vals,_headers=headers,_requirement=requirement,_asset_links=assets.get(n,[]),
                _kind=getattr(p,'category',None) or str(fields.get('产品名') or ('Storage Furniture' if '储物柜' in category else 'Product')))
            conn.execute('INSERT INTO drafts VALUES (?,?)',(item['key'],json.dumps(source,default=str,ensure_ascii=False)))
            items.append(item)
    return dict(items=items,layout=dict(layout.model_dump(),id=uid),missing=[],warning=warning)


def register(app,db,Product,giga_post,load):
    @app.post('/api/sheets/excel')
    def excel(file:UploadFile,sheet:str='',header:int=0,commit:bool=False,exclude:str=Form('[]'),s=Depends(db)):
        from backend.listing_review import copy_key
        if not 0<=header<=1000:
            raise HTTPException(422,'表头行无效')
        info=read(file.file,sheet,header)
        rows=info.pop('items')
        products={p.sku.upper():p for p in s.query(Product).filter(func.upper(Product.sku).in_(list(rows)))}
        headers=info['headers']
        roles=[copy_key(ps.normalize(h)) for h in headers]
        simple=sum(bool(h) for h in headers)==1
        if not commit:
            generation=headers+[h for h in COPY if copy_key(ps.normalize(h)) not in roles]
            if not simple and not any(label(h) in ('图片','产品图片','主图','image') for h in headers):
                with zipfile.ZipFile(file.file) as z:
                    if any(k.startswith('xl/media/') for k in z.namelist()):
                        generation.append('图片')
            return dict(info,skus=list(rows),matched=len(products),simple=simple,generation=generation)
        try:
            skip={v.upper() for v in json.loads(exclude)}
        except (ValueError,TypeError,AttributeError):
            raise HTTPException(422,'请检查排除列表')
        rows={k:v for k,v in rows.items() if k not in skip}
        if not rows:
            raise HTTPException(422,'这些 SKU 已有草稿')
        if simple:
            ids=[products[k].sku for k in rows if k in products]
            if not ids:
                raise HTTPException(422,'仅有编号且未匹配云仓，请补充商品资料')
            result=load(ps.Batch(skus=ids),s)
            result['missing']=[k for k in rows if k not in products]
            return result
        return create(file.file,info,rows,s,Product,giga_post)
