"""GIGA listing review drafts. Source snapshots stay server-side."""
import hashlib
import io
import json
import re
import sqlite3
import tempfile
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import requests
from fastapi import HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.drawing.image import Image
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from PIL import Image as Photo
from pydantic import BaseModel, Field

HEADERS = json.loads(Path(__file__).with_name('listing_headers.json').read_text('utf8'))
VANITY = 'Bathroom Vanities'
DOOR = 'Shower Doors'
GENERIC = ['SKU','Category','图片','Product Name','Main Color','Main Material','UPC',
           'Length (in)','Width (in)','Height (in)','Weight (lb)','Unit Price','Discounted Price',
           'H1','H2','H3','总卖点',*[f'卖点{i}' for i in range(1,9)]]
DB = Path(__file__).resolve().parents[1] / 'listing-drafts.db'


class Batch(BaseModel):
    skus: list[str] = Field(min_length=1, max_length=200)


class Edit(BaseModel):
    specs: dict[int,str] = Field(default_factory=dict)
    template_id: str = ""
    overrides: dict[int,str] = Field(default_factory=dict)
    key: str
    title: str = Field(max_length=120)
    highlights: list[str] = Field(min_length=3, max_length=3)
    summary: str = Field(max_length=4000)
    bullets: list[str] = Field(min_length=8, max_length=9)


def clean(value):
    return ' '.join(re.sub(r'<[^>]*>', ' ', str(value or '')).split())


def specs(d):
    values = []
    for field in ['Length','Width','Height','Weight']:
        unit = d.get('assembled' + ('Weight' if field=='Weight' else 'Length') + 'Unit')
        accepted = ('lb','lbs','pounds') if field=='Weight' else ('in','inch','inches')
        val = str(d.get('assembled'+field))
        values.append(float(val) if unit in accepted and re.fullmatch(r'\d+(?:\.\d+)?',val) else None)
    return values


def gallery(d):
    urls = [d.get('mainImageUrl'), *(d.get('imageUrls') or [])]
    return list(dict.fromkeys(u for u in urls if isinstance(u,str) and u.startswith('https://')))


def draft(p,d):
    name = clean(d.get('productName') or p.name)
    color, material = clean(d.get('mainColor')), clean(d.get('mainMaterial'))
    dims = specs(d)
    facts = []
    if all(dims[:3]):
        facts.append('Assembled size (L × W × H): ' + ' × '.join(f'{x:g}' for x in dims[:3]) + ' in.')
    if color:
        facts.append('Main color: '+color)
    if material:
        facts.append('Main material: '+material)
    if dims[3]:
        facts.append(f'Assembled weight: {dims[3]:g} lb')
    features = list(dict.fromkeys(clean(x) for x in d.get('characteristics') or [] if clean(x)))
    limit = 100 if p.category==DOOR else 110
    phrases = [s.strip() for f in features for s in re.split(r'(?<=[.!?])\s+',f)]
    bullets = list(dict.fromkeys(s for s in phrases+facts if 10<=len(s)<=limit))[:8]
    highlights = [s for s in facts+phrases if 8<=len(s)<=62]
    title = re.sub(r',?\s*KD[- ]Packing\b','',name,flags=re.I)
    while len(title)>120 and ',' in title and title.rfind(',')>=45:
        title = title.rsplit(',',1)[0]
    if len(title)>120:
        title = title[:121].rsplit(' ',1)[0].rstrip(',;- ')
    notes = []
    if not d:
        notes.append('仅本地收藏夹，未取得云仓详情')
    if not all(dims[:3]):
        notes.append('缺组装尺寸')
    if p.category==VANITY:
        notes.append('核对柜色、台盆内径、龙头孔位、真假抽屉与排水配件')
    if p.category==DOOR:
        notes.append('核对尺寸图中的安装宽度、开口与玻璃厚度')
    images = gallery(d) or ([p.image_url] if p.image_url else [])
    return dict(sku=p.sku,category=p.category,original=name,title=title,images=images,
                highlights=(list(dict.fromkeys(highlights))+['']*3)[:3],facts=facts,
                summary=' '.join(features[:2] or facts)[:4000],bullets=(bullets+['']*8)[:8],
                notes=notes,limit=limit,key=uuid.uuid4().hex,price=p.price,sale=p.discounted_price,
                seller=p.seller,updated=p.updated,generated=datetime.now().isoformat(timespec='seconds'))


def download(url):
    if url.startswith('data:image/jpeg;base64,'):
        import base64
        return base64.b64decode(url.split(',',1)[1]),'jpeg'
    host = urlsplit(url).hostname or ''
    if not host.endswith(('.gigab2b.cn','.gigab2b.com','.giga-cloud.com')):
        return
    url = re.sub(r'([?&])x-oss-process=[^&]*',r'\1',url).replace('?&','?').rstrip('&?')
    try:
        with requests.get(url,stream=True,timeout=15,allow_redirects=False) as r:
            if r.status_code!=200:
                return
            data = bytearray()
            for part in r.iter_content(65536):
                data.extend(part)
                if len(data)>30000000:
                    return
            with Photo.open(io.BytesIO(data)) as im:
                if im.format in ('JPEG','PNG','WEBP') and im.width*im.height<=50000000:
                    im.verify()
                    return data,im.format.lower()
    except (requests.RequestException,OSError,ValueError,Photo.DecompressionBombError,SyntaxError):
        return


def row_values(r,d):
    dims = specs(d)
    common = [d.get('mainColor'),d.get('mainMaterial')]
    copy = [*r.highlights,r.summary,*r.bullets[:8]]
    prices = [d['_price'],d['_sale']]
    pack = [None]*5
    if d.get('comboFlag') is False and d.get('lengthUnit')=='in' and d.get('weightUnit')=='lb':
        pack = [1,*[d.get(k) for k in ('length','width','height','weight')]]
    if d['_category']==VANITY:
        row = [None]*56
        row[5:7] = [d['sku'],r.title]
        row[27:36] = dims+pack
        row[40:54] = copy+prices
        if prices[0] and prices[1] is not None:
            row[54] = 1-prices[1]/prices[0]
    elif d['_category']==DOOR:
        row = [None]*60
        row[0] = d['_seller']
        row[6:13] = [d['sku'],d.get('upc'),r.title,*common,d.get('placeOfOrigin'),d.get('productVideoUrl')]
        row[25:47] = copy+dims+[d.get('comboFlag')]+pack
        row[51:53] = prices
    else:
        row = [d['sku'],d['_category'],None,r.title,*common,d.get('upc'),*dims,*prices,*copy]
    allowed = {VANITY:[2, *range(8,28)], DOOR:range(14,26)}.get(d['_category'],[])
    for col,value in r.specs.items():
        if col in allowed:
            row[col-1] = value.strip()
    return row


def append(ws,values):
    ws.append(values)
    for c in ws[ws.max_row]:
        if c.data_type=='f':
            c.data_type='s'
        c.alignment=Alignment(vertical='center',wrap_text=True)



class Layout(BaseModel):
    name: str = Field(max_length=80)
    category: str
    sheet: str = Field(max_length=31)
    headers: list[str] = Field(min_length=1,max_length=1024)
    header_row: int = Field(ge=1,le=1000)


def parse_headers(file: UploadFile, sheet: str='', header_row: int=1):
    if not 1<=header_row<=1000:
        raise HTTPException(422,'表头行应在 1 到 1000 之间')
    try:
        with zipfile.ZipFile(file.file) as z:
            if sum(x.file_size for x in z.infolist() if not x.filename.startswith('xl/media/'))>64000000:
                raise HTTPException(422,'工作簿过大，请上传仅含表头的副本')
        with closing(load_workbook(file.file,read_only=True,data_only=True,keep_links=False)) as wb:
            ws=wb[sheet] if sheet else wb.worksheets[0]
            row=next(ws.iter_rows(min_row=header_row,max_row=header_row,max_col=1025,values_only=True),())
            headers=['' if v is None else str(v) for v in row]
            while headers and not headers[-1].strip():
                headers.pop()
            return dict(sheets=[w.title for w in wb.worksheets],sheet=ws.title,headers=headers)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422,'无法读取工作簿，请使用未加密的 .xlsx 文件')


def normalize(label):
    return re.sub(r'[\s_-]+','',label.lower())


def custom_values(r,d,layout):
    cat=d['_category']
    source={}
    for header,value in zip(HEADERS.get(cat,GENERIC),row_values(r,d)):
        source.setdefault(normalize(header),[]).append(value)
    aliases={'sku':d['sku'],'gigasku':d['sku'],'itemcode':d['sku'],'商品编码':d['sku'],
             '标题':r.title,'上架标题':r.title,'productname':r.title,'title':r.title,
             '产品名称':r.title,'原标题':d['_original'],'类目':cat,'category':cat,
             'maincolor':d.get('mainColor'),'颜色':d.get('mainColor'),
             'mainmaterial':d.get('mainMaterial'),'材质':d.get('mainMaterial'),
             'upc':d.get('upc'),'单价':d['_price'],'unitprice':d['_price'],'折扣价':d['_sale'],
             '总卖点':r.summary,'产品描述':r.summary,'description':r.summary,'主图链接':next(iter(d['_images']),'')}
    for k,values in [('highlight',r.highlights),('h',r.highlights),('亮点',r.highlights),
                     ('卖点',r.bullets),('bullet',r.bullets)]:
        aliases.update({k+str(i):v for i,v in enumerate(values,1)})
    from backend.listing_review import copy_key
    from backend.listing_excel import UNKNOWN
    excel=d.get('_excel',[]) if layout['headers']==d.get('_headers') else []
    assembled=specs(d)
    aliases.update(zip(('产品长','产品宽','产品高','产品重'),assembled))
    aliases.update({'color/finish':d.get('mainColor'),'优惠价':d['_sale'],'原产国':d.get('placeOfOrigin') or d.get('countryOfOrigin')})
    if d.get('comboFlag') is False and d.get('lengthUnit')=='in' and d.get('weightUnit')=='lb':
        aliases.update({'多包裹?':'否','包裹数量':1})
        aliases.update(zip(('包裹1长','包裹1宽','包裹1高','包裹1重'),[d.get(k) for k in ('length','width','height','weight')]))
    roles=dict(title=r.title,summary=r.summary,**{f'h{i}':v for i,v in enumerate(r.highlights,1)},
               **{f'bullet{i}':v for i,v in enumerate(r.bullets,1)})
    result=[]
    for i,label in enumerate(layout['headers']):
        key=normalize(label)
        matches=source.get(key)
        default=matches.pop(0) if matches else aliases.get(key)
        if '_excel' in d and copy_key(key):
            default=roles.get(copy_key(key),'')
        elif i<len(excel) and excel[i] is not None and str(excel[i]).strip() not in UNKNOWN:
            default=excel[i]
        result.append(r.overrides.get(i,default) if key else None)
    return result


def get_layout(conn,edit,category):
    if not edit.template_id:
        return None
    record=conn.execute('SELECT data FROM layouts WHERE id=? AND category=?',(edit.template_id,category)).fetchone()
    if not record:
        raise HTTPException(422,'模板不存在或与草稿类目不匹配')
    return json.loads(record[0])


def build(rows,kind,layout=None):
    output=tempfile.SpooledTemporaryFile(max_size=16000000)
    if kind=='images':
        count=0
        with zipfile.ZipFile(output,'w') as archive, ThreadPoolExecutor(6) as pool:
            for r,d in rows:
                seen=set()
                log=[]
                folder=re.sub(r'[^\w.-]','_',d['sku']).strip('.') or r.key
                for i,item in enumerate(pool.map(download,d['_images']),1):
                    if not item:
                        log.append(f'{i:02} 下载失败')
                        continue
                    data,ext=item
                    digest=hashlib.sha256(data).digest()
                    if digest in seen:
                        log.append(f'{i:02} 重复')
                        continue
                    seen.add(digest)
                    archive.writestr(f'{folder}/{i:02}.{ext}',data)
                    count+=1
                    log.append(f'{i:02} 已下载')
                archive.writestr(folder+'/清单.txt',d['sku']+'\n'+'\n'.join(log or ['无图片']))
        if not count:
            output.close()
            raise HTTPException(422,'没有可下载的图片，请检查云仓详情或网络')
    else:
        from backend.listing_assets import audit, write_audit
        checks=[]
        finals=[]
        wb=Workbook()
        qa=wb.active
        qa.title='复核清单'
        append(qa,['SKU','原标题','主图','待复核','缺少亮点','缺少卖点','来源','详情请求时间','本地价格记录时间','GIGA attributes','GIGA characteristics','人工填写列号（从 1 开始）'])
        with ThreadPoolExecutor(5) as pool:
            for (r,d),pic in zip(rows,pool.map(download,[next(iter(d['_images']),'') for _,d in rows])):
                cat=d['_category']
                name={VANITY:'产品介绍',DOOR:'Product Info'}.get(cat,'通用产品表')
                if layout:
                    name=layout['sheet']
                    if name==qa.title:
                        qa.title='商品复核清单'
                if name not in wb:
                    ws=wb.create_sheet(name,index=0)
                    if layout:
                        for _ in range(layout['header_row']-1):
                            ws.append([])
                    append(ws,layout['headers'] if layout else HEADERS.get(cat,GENERIC))
                ws=wb[name]
                append(ws,d.get('_review_values') or (custom_values(r,d,layout) if layout else row_values(r,d)))
                n=ws.max_row
                headers=layout['headers'] if layout else HEADERS.get(cat,GENERIC)
                if d.get('_final',{}).get('values'):
                    from backend.listing_review import copy_key
                    roles={copy_key(normalize(h)):i+1 for i,h in reversed(list(enumerate(headers))) if h and copy_key(normalize(h))}
                    finals.append((name,n,{k:roles[k] for k in d['_final']['main'] if k in roles},d['_final']))
                checks.append((d['sku'],audit(d,headers,[c.value for c in ws[n]])))
                if not layout and cat==VANITY:
                    ws[f'BC{n}'].number_format='0.00%'
                image_col=next((get_column_letter(i+1) for i,h in enumerate(layout['headers'])
                                if normalize(h) in ('图片','产品图片','主图','image') and i not in r.overrides),None) if layout else (None if 2 in r.overrides else 'C')
                if image_col and re.match(r"^=?(?:_xlfn\.)?DISPIMG\(",str(ws[f'{image_col}{n}'].value).lstrip("'"),re.I):
                    ws[f'{image_col}{n}'].value=None
                if pic and image_col:
                    with Photo.open(io.BytesIO(pic[0])) as im:
                        im.thumbnail((96,96))
                        buf=io.BytesIO()
                        im.convert('RGB').save(buf,'JPEG')
                        buf.seek(0)
                        ws.add_image(Image(buf),f'{image_col}{n}')
                append(qa,[d['sku'],d['_original'],'不嵌入' if not image_col else ('已嵌入' if pic else '缺图'),' / '.join(d['_notes']),
                           *d.get('_missing',[r.highlights.count(''),r.bullets.count('')]),'Excel 导入' if '_excel' in d else 'GIGA detailInfo + 本地价格' if d.get('productName') else '收藏夹',
                           d['_time'],d['_updated'],json.dumps(d.get('attributes',{}),ensure_ascii=False),
                           '\n'.join(d.get('characteristics') or []), ', '.join(str(k+1) for k in r.overrides)])
        if any(d.get('_versions') or d.get('_final',{}).get('values') for _,d in rows):
            from backend.listing_copy_ai import ROLES
            comparison=wb.create_sheet('文案对照')
            append(comparison,['SKU','版本','模型','详情来源','资料时间','规则版本','待核对','上架标题','Highlight 1','Highlight 2','Highlight 3','总卖点',*[f'卖点{i}' for i in range(1,10)]])
            for _,d in rows:
                if d.get('_final',{}).get('values'):
                    final=d['_final']
                    v=final['source'] or {}
                    append(comparison,[d['sku'],'终稿（与主表一致）',final['base'],v.get('origin'),v.get('time'),v.get('skill'),
                                       ' / '.join(k+' '+x['message']+('（已放行）' if x['released'] else '') for k,items in final['issues'].items() for x in items),
                                       *[final['values'].get(k) for k in ROLES+['bullet9']]])
                    final['row']=comparison.max_row
                for v in d.get('_versions',[]):
                    append(comparison,[d['sku'],v.get('variant'),v.get('model'),v.get('origin'),v.get('time'),v.get('skill'),
                                       ' / '.join(k+' '+msg for k,msg in v['issues'].items()),
                                       *[v['values'].get(k) for k in ROLES+['bullet9']]])
        summary,links=write_audit(wb,checks,append)
        edge=Side(style='thin',color='DCE3EC')
        border=Border(top=edge,bottom=edge,left=edge,right=edge)
        for ws in wb:
            for cells in ws.iter_rows():
                for cell in cells:
                    cell.border=border
            ws.sheet_view.showGridLines=True
            head=layout['header_row'] if layout and ws.title==layout['sheet'] else 1
            ws.freeze_panes=f'B{head+1}'
            ws.auto_filter.ref=f'A{head}:{get_column_letter(ws.max_column)}{ws.max_row}'
            for cell in ws[head]:
                cell.fill=PatternFill('solid',fgColor='203654')
                cell.font=Font(color='FFFFFF',bold=True)
                ws.column_dimensions[get_column_letter(cell.column)].width=45 if re.search('标题|Name|卖|复核|GIGA |^H|^总',str(cell.value)) else 21
            for i in range(head,ws.max_row+1):
                ws.row_dimensions[i].height=42 if i==head else 100
        for col in 'FGHI':
            summary.column_dimensions[col].width=44
        links.column_dimensions['D'].width=64
        links.column_dimensions['C'].width=40
        wb.save(output)
        # Validate the serialized workbook, including SKU association and link targets.
        output.seek(0)
        with closing(load_workbook(output,keep_links=False)) as saved:
            actual=[r[0] for r in saved[summary.title].iter_rows(min_row=2,values_only=True)]
            expected=[(sku,e['label'],link) for sku,entries in checks for e in entries for _,link in e['links']]
            targets=[(r[0].value,r[1].value,r[3].hyperlink.target if r[3].hyperlink else None)
                     for r in saved[links.title].iter_rows(min_row=2)]
            if actual!=[sku for sku,_ in checks] or targets!=expected:
                output.close()
                raise HTTPException(422,'素材核验回读失败，请检查 SKU 和链接')
            from backend.listing_copy_ai import ROLES as copy_roles
            columns={k:i for i,k in enumerate(copy_roles+['bullet9'],8)}
            for name,n,roles,final in finals:
                for k,i in roles.items():
                    if (saved[name].cell(n,i).value or '')!=(saved['文案对照'].cell(final['row'],columns[k]).value or ''):
                        output.close()
                        raise HTTPException(422,'主表与文案对照不一致，请重新导出')
    output.seek(0)
    def stream():
        with output:
            while block:=output.read(131072):
                yield block
    return StreamingResponse(stream(),media_type='application/octet-stream')


def register(app,db,Product,giga_post):
    from fastapi import Depends
    from backend.listing_review import register_review
    register_review(app)

    with closing(sqlite3.connect(DB)) as conn, conn:
        conn.execute('CREATE TABLE IF NOT EXISTS layouts (id TEXT PRIMARY KEY, category TEXT, name TEXT COLLATE NOCASE, data TEXT, UNIQUE(category,name))')

    app.post('/api/sheets/templates/preview')(parse_headers)

    @app.post('/api/sheets/templates/list')
    def layouts():
        with closing(sqlite3.connect(DB)) as conn:
            return [dict(json.loads(data),id=key) for key,data in conn.execute('SELECT id,data FROM layouts ORDER BY name')]

    @app.post('/api/sheets/templates/save')
    def save_layout(layout:Layout):
        layout.name=layout.name.strip()
        if not layout.name or not layout.category.strip() or not any(h.strip() for h in layout.headers):
            raise HTTPException(422,'请填写模板名称、类目并选择有效的表头行')
        if not layout.sheet.strip() or any(c in layout.sheet for c in '[]:*?/\\'):
            raise HTTPException(422,'工作表名称无效')
        key=uuid.uuid4().hex
        with closing(sqlite3.connect(DB)) as conn, conn:
            try:
                conn.execute('INSERT INTO layouts VALUES (?,?,?,?)',(key,layout.category,layout.name,layout.model_dump_json()))
            except sqlite3.IntegrityError:
                raise HTTPException(409,'该类目已有同名模板，请换个名称')
        return dict(layout.model_dump(),id=key)

    @app.post('/api/sheets/import')
    def load(batch:Batch,s=Depends(db)):
        skus=list(dict.fromkeys(x.strip() for x in batch.skus))
        products={p.sku:p for p in s.query(Product).filter(Product.sku.in_(skus))}
        if len({p.category for p in products.values()})>1:
            raise HTTPException(422,'一次只能导入同一类目的商品，请按类目分批导入')
        from backend.listing_detail import fetch
        details,warning=fetch(giga_post,list(products))
        items=[]
        with closing(sqlite3.connect(DB)) as conn, conn:
            conn.execute('CREATE TABLE IF NOT EXISTS drafts (id TEXT PRIMARY KEY, source TEXT)')
            for sku in skus:
                if sku not in products:
                    continue
                d=details.get(sku.upper(),{})
                item=draft(products[sku],d)
                items.append(item)
                source=dict(d,sku=sku,_category=item['category'],_seller=item['seller'],_images=item['images'],
                            _original=item['original'],_price=item['price'],_sale=item['sale'],_notes=item['notes'],
                            _time=item['generated'],_updated=item['updated'])
                conn.execute('INSERT INTO drafts VALUES (?,?)',(item['key'],json.dumps(source)))
        return {'items':items,'warning':warning,'missing':[x for x in skus if x not in products]}

    from backend import listing_excel
    listing_excel.register(app,db,Product,giga_post,load)
    from backend import listing_chat
    listing_chat.register(app,db,Product,giga_post)

    @app.post('/api/sheets/{kind}')
    def export(kind:str,edits:list[Edit]):
        if kind not in ('xlsx','images','fields') or not edits:
            raise HTTPException(400,'请选择商品和文件类型')
        rows=[]
        with closing(sqlite3.connect(DB)) as conn:
            for r in edits:
                result=conn.execute('SELECT source FROM drafts WHERE id=?',(r.key,)).fetchone()
                if not result:
                    raise HTTPException(404,'草稿已失效，请重新导入')
                d=json.loads(result[0])
                limit=100 if d['_category']==DOOR else 110
                if kind=='xlsx' and (not r.title.strip() or max(map(len,r.highlights))>62 or max(map(len,r.bullets))>limit):
                    raise HTTPException(422,'请检查标题与卖点长度')
                rows.append((r,d))
            if len({d['_category'] for _,d in rows})!=1 or len({r.template_id for r,_ in rows})!=1:
                raise HTTPException(422,'同一份产品表只能使用一个类目和一个模板')
            layout=get_layout(conn,edits[0],rows[0][1]['_category'])
            if kind=='fields':
                if not layout or len(rows)!=1:
                    raise HTTPException(422,'请选择一个模板和一条草稿')
                return custom_values(*rows[0],layout)
        if kind=='xlsx':
            raise HTTPException(422,'请在识别填写页面逐件确认后导出')
        return build(rows,kind,layout)

