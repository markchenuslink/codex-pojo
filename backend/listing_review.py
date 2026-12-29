"""Local, source-backed suggestions for the exact columns shown before export."""
import html
import importlib.util
import os
import subprocess
from backend import listing_runtime
from functools import lru_cache
from urllib.parse import urlsplit
from backend import product_sheets
from backend.product_sheets import (HEADERS, GENERIC, VANITY, DOOR, Edit, build, clean,
    custom_values, download, get_layout, normalize, row_values, specs)
import re
import io
import json
import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from fastapi import HTTPException
from PIL import Image
from pydantic import Field


from backend import listing_copy_ai as ai, listing_jobs, listing_rules
from pydantic import BaseModel


class Waiver(BaseModel):
    text: str=Field(max_length=4000)
    reason: str=Field(min_length=2,max_length=300)


class Reviewed(Edit):
    agents: listing_jobs.Agents | None=None
    scope: listing_jobs.Scope | None=None
    checked: bool=False
    preview: list[object]=Field(default_factory=list)
    corrections: dict[int,str]=Field(default_factory=dict)
    waivers: dict[str,Waiver]=Field(default_factory=dict)


@lru_cache(maxsize=1)
def vanity_parser():
    path=Path.home()/'.codex/skills/bathroom-vanity-product-sheet/scripts/spec_parse.py'
    spec=importlib.util.spec_from_file_location('vanity_specs',path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.parse


@lru_cache(maxsize=100)
def scan(urls):
    def prepare(pair):
        index,url=pair
        try:
            item=download(url)
            if not item:
                return
            with Image.open(io.BytesIO(item[0])) as im:
                im.thumbnail((1500,1500))
                file=Path(tmp)/f'{index}.jpg'
                im.convert('RGB').save(file,quality=90)
                return (index,file)
        except (OSError,ValueError):
            return
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(4) as pool:
        files=[x for x in pool.map(prepare,enumerate(urls)) if x]
        if not files:
            raise OSError('图片下载失败')       # errors are not cached, so a retry reads again
        script=Path(__file__).with_name('listing_ocr.ps1').read_text().replace('in $args','in ($env:OCR_INPUT -split ";")')
        proc=listing_runtime.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],
            env={**os.environ,'OCR_INPUT':';'.join(str(x[1]) for x in files)},capture_output=True,
            timeout=90,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if proc.returncode:
            raise OSError('图片识别失败')
        lines=[line for line in proc.stdout.decode('utf8').splitlines() if line.strip()]
        result=[]
        for (i,_),line in zip(files,lines):
            if line.strip() and (value:=json.loads(line)) is not None:
                result.append((i,value[:1800]))
        return result


def identify(d):
    title=d.get('productName') or d['_original']
    desc=clean(html.unescape(d.get('description') or ''))
    chars=' '.join(d.get('characteristics') or [])
    text=' '.join([title,chars,desc])
    facts={}
    def put(key,value,source):
        if value not in (None,''):
            facts[key]=(str(value),str(source)[:200])
    def extract(key,pat):
        m=re.search(pat,text,re.I)
        if m:
            put(key,m.group(1),m.group(0))
    warnings=[]
    cat=listing_rules.kind(d)
    if cat==VANITY:
        try:
            sp=vanity_parser()(dict(d,desc_text=desc,assembled=specs(d)))
        except Exception:
            sp={}
            warnings.append('浴室柜技能解析器不可用，已改用基础文本识别')
        for k,name in [('bl','台盆内长'),('bw','台盆内宽'),('bd','台盆内深'),('edge','台面厚度'),
                       ('holes','3孔直径'),('fhole','龙头孔直径'),('cap','承重')]:
            if name not in sp.get('redbox',[]):
                put(name,sp.get(k),'浴室柜技能 · 商品详情，需对照尺寸图')
        if sp.get('handle_src') in ('concealed','text'):
            put('把手',sp.get('handles'),'浴室柜技能 · 五金描述')
        put('柜子颜色',d.get('mainColor'),'GIGA mainColor，核对柜体')
        put('柜体材质',d.get('mainMaterial'),'GIGA mainMaterial，核对柜体')
        extract('安装方式',r'\b(free[ -]?standing|wall[ -]?mounted|floating)\b')
        extract('台面厚度',r'Edge Thickness\s*[:：]?\s*(\d+(?:\.\d+)?)')
        extract('承重',r'(?:capacity|supports up to)\s*:?\s*(\d+)\s*lbs?')
        extract('台盆材质',r'\b(ceramic|resin|porcelain|acrylic|cultured marble)\s+(?:vanity )?(?:sink|basin|top)')
        extract('台盆颜色',r'\b(white|black|ivory)\s+(?:ceramic |resin )?(?:sink|basin)')
        extract('台盆形状',r'\b(rectangular|oval|round|square)\s+(?:sink|basin)')
        extract('台盆类型',r'\b(undermount|drop-in|vessel|integrated)\s*(?:sink|basin|;)')
        if re.search(r'undermount\s*[;/]\s*drop-in',text,re.I):
            facts.pop('台盆类型',None)
            warnings.append('台盆类型同时出现 Undermount 和 Drop-In，请看图确认')
        for key,word in [('抽屉数量','drawer'),('门数量','door'),('架子数量','shel(?:f|ves)')]:
            hits=list(re.finditer(r'\b(\d+|one|two|three|four|five|six)\s+(?:(?:soft.close|left.side|right.side|adjustable)\s+)?'+word+r's?\b|number of '+word+r's?\s*:?\s*(\d+)',text,re.I))
            nums={}
            for hit in hits:
                n=(hit[1] or hit[2]).lower()
                nums[str('zero one two three four five six'.split().index(n)) if not n.isdigit() else n]=hit[0]
            if len(nums)==1:
                put(key,*next(iter(nums.items())))
            elif nums:
                warnings.append(key+'冲突 · '+' / '.join(nums.values()))
        if re.search(r'soft[ -]?clos',text,re.I) and not re.search(r'no(?:t)? soft[ -]?clos',text,re.I):
            put('软关闭','Y','Soft-close，核对适用部件')
        no_sink=sp.get('is_storage') or re.search(r'without (?:a )?sink|sink not included|cabinet only',title,re.I)
        pipe=re.search(r'(?:includes? (?:a )?drain pipe|drain pipe (?:is )?included)',text,re.I)
        put('Drain Pipe','N/A' if no_sink else 'Y' if pipe else 'N','无盆柜' if no_sink else pipe[0] if pipe else '浴室柜技能默认 N，未明确提供排水管')
        if no_sink:
            for k in ['台盆类型','台盆材质','台盆颜色','台盆形状','3孔直径']:
                put(k,'N/A','无盆柜')
    if cat==DOOR:
        extract('框架类型',r'\b(semi[- ]?frameless|frameless|framed)\b')
        extract('固定方式（Door Type）',r'\b(double sliding|sliding|pivot|hinged|bi-fold|bypass)\b')
        extract('玻璃厚度',r'(1/4|5/16|3/8|(?:6|8|10)\s*mm)\s*["”]?(?:\s*\(\d+\s*mm\))?\s*(?:tempered )?glass')
        extract('glass texture',r'\b(clear|frosted|fluted)\s+(?:tempered )?glass')
        if re.search(r'\breversible\b',text,re.I) and not re.search('non.reversible|not reversible',text,re.I):
            put('Reversible Install','Y','Reversible')
        m=re.search(r'walk[- ]?in (?:width|opening)\s*:?\s*(\d+(?:[ .]\d+)?(?:/\d+)?)\s*["”]',text,re.I)
        if m:
            for side in ['Min','Max']:
                put('walk-in space(width) '+side,m[1],m[0]+' · 核对是否固定宽度')
        m=re.search(r'(\d+(?: \d+/\d+)?)"?\s*[-–]\s*(\d+(?: \d+/\d+)?)"?\s*(?:in\.?\s*)?(?:W\b|width)',title,re.I)
        h=re.search(r'(\d+(?:\.\d+)?)\s*(?:"|in\.?)\s*H\b',title,re.I)
        if m:
            put('Min Installed Width (in.)',m[1],m[0])
            if h:
                put('Overall width (in.) x Height (in.)',m[2]+' in. x '+h[1]+' in.',m[0]+' '+h[0])
    return facts,warnings,desc,chars


def copy_fields(d,facts):
    def val(k):
        v=facts.get(k,('',''))[0]
        return '' if v=='N/A' else v
    result={}
    cat=d['_category']
    if cat not in (VANITY,DOOR):
        return result
    dims=specs(d)
    color=d.get('mainColor') or ''
    material=d.get('mainMaterial') or ''
    parts=[]
    def add(label,value):
        if value and len(label+value)<=(98 if cat==DOOR else 108):
            parts.append(label+': '+value)
    if all(dims[:3]):
        add('Dimensions',' × '.join(f'{x:g}' for x in dims[:3])+' in. (L × W × H)')
    if cat==VANITY:
        sink=val('台盆材质')
        mounted=val('安装方式')
        width=re.search(r'(\d+(?:\.\d+)?)\s*(?:inches|inch|in\.|"|\x27\x27)',d['_original'],re.I)
        if width and all(dims[:2]) and float(width[1])==max(dims[:2]) and 'vanity' in d['_original'].lower() and sink and 'sink' in d['_original'].lower() and 'without' not in d['_original'].lower():
            result['title']=clean(f'{width[1]} in. W {color} {mounted} Bath Vanity Cabinet with {val("台盆类型")} {sink} Sink')
        if mounted:add('Installation',mounted+' vanity design')
        if sink:add('Sink',sink+' basin')
        for key,label in [('抽屉数量','Drawers'),('门数量','Cabinet doors'),('架子数量','Shelves')]:
            if val(key):add(label,val(key))
        if val('承重'):add('Load capacity',val('承重')+' lb')
        if val('台面厚度'):add('Top edge',val('台面厚度')+' in. thick')
        if val('软关闭'):add('Closing mechanism','Soft-close hardware')
    else:
        for key,label in [('Overall width (in.) x Height (in.)','Width × height'),('玻璃厚度','Glass thickness'),('框架类型','Frame'),('固定方式（Door Type）','Door style'),('walk-in space(width) Min','Walk-in width'),('glass texture','Glass finish')]:
            if val(key):
                value=val(key)
                if label=='Walk-in width' or (label=='Glass thickness' and '/' in value):
                    value+=' in.'
                add(label,value)
        if re.search(r'\btempered glass\b',d['_original'],re.I):add('Glass type','Tempered glass')
        if re.search(r'neo[- ]angle',d['_original'],re.I):add('Layout','Neo-angle corner configuration')
        if val('Reversible Install'):add('Installation','Reversible orientation')
    if material:add('Main material',material)
    if color:add('Finish color',color)
    if dims[3]:add('Assembled weight',f'{dims[3]:g} lb')
    descriptions={
        'Dimensions':'Check the assembled size of {} against your available space.',
        'Installation':'Plan your installation around the {}.',
        'Sink':'The vanity includes a {}.',
        'Drawers':'Use the {} drawers to separate daily essentials.',
        'Cabinet doors':'The cabinet has {} door(s) for enclosed storage.',
        'Shelves':'Organize toiletries across {} shelves.',
        'Load capacity':'Keep the total load within the stated {} limit.',
        'Top edge':'The vanity top measures {} at the edge.',
        'Closing mechanism':'The vanity features {}.',
        'Walk-in width':'Check the {} opening against the clearance you need.',
        'Glass thickness':'The door uses {} glass.',
        'Main material':'The listed material is {}.',
        'Finish color':'Match the {} finish to your bathroom fixtures.',
        'Assembled weight':'Allow for {} when planning installation.',
    }
    if cat==DOOR:
        descriptions['Installation']='The door supports a reversible installation.'
    sentences=[]
    for i,line in enumerate(parts[:8],1):
        label,v=line.split(': ',1)
        sentence=descriptions.get(label,'The '+label.lower()+' is {}.').format(v)
        if label=='Cabinet doors':
            sentence=sentence.replace('door(s)','door' if v=='1' else 'doors')
        sentences.append(sentence)
        full=label+': '+sentence
        result['bullet'+str(i)]=full if len(full)<=(100 if cat==DOOR else 110) else line
    for i,line in enumerate([p for p in parts if len(p)<=62][:3],1):
        result['h'+str(i)]=line
    if len(parts)>=3:
        result['summary']=' '.join(sentences[:3])
    return result

def copy_key(h):
    if h in ('title','标题','上架标题','优化后标题','产品名称','productname'):return 'title'
    if h in ('总卖点','总','description','产品描述'):return 'summary'
    if re.fullmatch(r'(h|highlight|hightlight|亮点)[123]',h):return 'h'+h[-1]
    if re.fullmatch(r'(卖点?|bullet|bulletpoint)[1-9]',h):return 'bullet'+h[-1]
    return ''


def analyze(r,d,layout):
    from types import SimpleNamespace
    from backend.product_sheets import draft
    headers=layout['headers'] if layout else HEADERS.get(d['_category'],GENERIC)
    values=custom_values(r,d,layout) if layout else row_values(r,d)
    original=draft(SimpleNamespace(name=d['_original'],sku=d['sku'],category=d['_category'],
        seller=d['_seller'],updated=d['_updated'],price=d['_price'],discounted_price=d['_sale'],
        image_url=next(iter(d['_images']),'')),d)
    auto=r.model_copy(update={k:original[k] for k in ['title','summary','highlights','bullets']})
    if '_excel' in d:
        auto=r.model_copy(update=d['_initial'])
    baseline=custom_values(auto,d,layout) if layout else row_values(auto,d)
    facts,warnings,desc,chars=identify(d)
    if not re.search(r'3\s*[- ]?holes?|three[- ]holes?',desc+' '+chars,re.I):
        facts.pop('3孔直径',None)
    copy=copy_fields(d,facts)
    if any('抽屉数量冲突' in w for w in warnings):
        copy['title']=clean(re.sub(r',?\s*\d+\s+drawers?.*','',original['title'],flags=re.I)).rstrip(',')
    if d['_category'] in (VANITY,DOOR):
        for i in range(1,9):
            copy.setdefault('bullet'+str(i),'')
        for i in range(1,4):
            copy.setdefault('h'+str(i),'')
    suggestions={normalize(k):v for k,v in facts.items()}
    for k,v in (d.get('attributes') or {}).items():
        if isinstance(v,(str,int,float)):
            suggestions.setdefault(normalize(k),(v,'GIGA attributes · '+k))
    fields=[]
    for i,label in enumerate(headers):
        if not label.strip():
            continue
        key=normalize(label)
        role=copy_key(key)
        value=values[i]
        limit=listing_rules.limit(role,listing_rules.kind(d)) if role and role!='summary' else 32767
        source='云仓资料 / 本地记录'
        if i in r.overrides or value!=baseline[i] or (not layout and r.specs.get(i+1)):
            source='原有人工填写'
        elif '_excel' in d and i<len(d['_excel']) and d['_excel'][i] is not None and str(value)==str(d['_excel'][i]):
            source='Excel 原表 · '+label
        elif role in copy and len(copy[role])<=limit:
            value=copy[role]
            source='依据商品描述与规格生成，需核对' if value else '资料不足，请补写'
        elif value in (None,'') and key in suggestions:
            value,source=suggestions[key]
        elif key in ('图片','主图','产品图片','image') and d['_images']:
            source='导出时嵌入首图'
        elif value in (None,''):
            source='缺少依据，可留空'
        elif role:
            source='原草稿文案，需核对'
        field=dict(i=i,label=label,value=value,source=source,role=role,limit=limit)
        if headers==d.get('_headers') and i<len(d['_excel']):
            field['original']=d['_excel'][i]
        fields.append(field)
    images=list(d['_images'])
    for url in re.findall(r'<img[^>]*?src=["\x27]([^"\x27]+)',d.get('description') or '',re.I):
        url=html.unescape(url)
        if url.startswith('https://') and url not in images and (urlsplit(url).hostname or '').endswith(('.gigab2b.cn','.gigab2b.com')):
            images.append(url)
    from backend.listing_detail import evidence
    detail=evidence(d)
    from backend.listing_assets import audit
    return dict(assets=audit(d,headers,values),fields=fields,warnings=warnings+d['_notes'],images=images,desc=desc[:15000],chars=chars[:10000],
                copyEvidence=detail,excel=d.get('_headers')==headers)


def inspect(r,d,report,versions):
    """Final copy of one draft against the shared rules. Used by the review page and by export."""
    values={f['role']:str(r.corrections.get(f['i'],f['value']) or '').strip()
            for f in report['fields'] if f['role'] and (not f.get('skipped') or f['i'] in r.corrections)}
    if not values:
        return dict(values={},issues={},base='')
    used=[v for v in versions if any(t and v['values'].get(k)==t for k,t in values.items())]
    base=max(reversed(used),key=lambda v:sum(v['values'].get(k)==t for k,t in values.items()),default=None)
    main=set(values)
    if base and base['values'].get('bullet9') and 'bullet9' not in values and 'bullet8' in values:
        values['bullet9']=base['values']['bullet9']       # delivered on the comparison sheet
    facts=ai.evidence_for(d,report,r.corrections)
    found=listing_rules.check(values,listing_rules.kind(d),ai.proof(facts),listing_rules.american(facts['color']),facts['dims'],None,facts['redacted'])
    def add(k,message):
        found.setdefault(k,[]).append(('reason',message))
    if not facts['detail']:
        add(next(iter(values)),'没有同 SKU 的云仓详情，事实未核对')
    edited=0
    for k,text in values.items():
        if not base or not text or base['values'].get(k)==text:
            if base and base.get('audit',{}).get(k):
                add(k,base['audit'][k])
            continue
        other=next((v for v in versions if v['values'].get(k)==text),None)
        if other and k in base['values']:
            add(k,'取自另一版本，与主表所用版本不一致')
        else:
            edited+=1
    name=base['variant']+' 版' if base else '原表 / 人工'
    if base and edited:
        name+=f' · 人工修改 {edited} 项'
    issues={}
    for k,entries in found.items():
        waiver=r.waivers.get(k)
        released=waiver.reason if waiver and waiver.text.strip()==values[k] else ''
        issues[k]=[dict(level=level,message=message,released=released if level=='reason' else '') for level,message in entries]
    return dict(values=values,main=sorted(main),issues=issues,base=name,source=base)


def history(r):
    with closing(sqlite3.connect(product_sheets.DB)) as db:
        return [json.loads(v) for v, in db.execute('SELECT version FROM listing_copy_history WHERE draft=? AND layout=? ORDER BY rowid',(r.key,r.template_id))]


def register_review(app):
    def load(r):
        with closing(sqlite3.connect(product_sheets.DB)) as conn:
            record=conn.execute('SELECT source FROM drafts WHERE id=?',(r.key,)).fetchone()
            if not record:
                raise HTTPException(404,'草稿不存在，请重新导入')
            d=json.loads(record[0])
            return d,get_layout(conn,r,d['_category'])

    app.post('/api/sheets/review/model-key')(ai.listing_credentials.save)

    @app.post('/api/sheets/review/model-status')
    def model_status():
        return dict(configured=bool(ai.key()),local=ai.LOCAL)

    @app.post('/api/sheets/review/model-test')
    def model_test(options:ai.Options):
        if options.provider=='hybrid':
            from backend.listing_codex import check
            check()
            return {'ok':True}
        ai.cloud(options.model,'Reply only OK','Test connection')
        return {'ok':True}

    with closing(sqlite3.connect(product_sheets.DB)) as db,db:
        db.execute('CREATE TABLE IF NOT EXISTS listing_copy_history(draft TEXT, layout TEXT, version TEXT)')

    @app.post('/api/sheets/review/generate')
    def generate_copy(row:Reviewed,options:ai.Options):
        d,layout=load(row)
        current=listing_jobs.resolve_agents(row.agents,copy_only=True)
        report=listing_jobs.enrich(row,analyze(row,d,layout))
        report['all_fields']=report['fields']
        if report.get('scope'):
            report['requested_roles']=list(listing_jobs.version_plan(report['fields'],listing_jobs.Scope(**report['scope'])))
            if not report['requested_roles']:
                raise HTTPException(422,'本批未选文案列')
        version=ai.generate(options.model_copy(update=current),report,d,row.corrections)
        with closing(sqlite3.connect(product_sheets.DB)) as db,db:
            db.execute('INSERT INTO listing_copy_history VALUES(?,?,?)',
                       (row.key,row.template_id,json.dumps(version,ensure_ascii=False)))
        return version

    @app.post('/api/sheets/review/identify')
    def recognize(r:Reviewed):
        d,layout=load(r)
        return listing_jobs.enrich(r,analyze(r,d,layout))

    @app.post('/api/sheets/review/check')
    def check_copy(r:Reviewed):
        d,layout=load(r)
        report=listing_jobs.enrich(r,analyze(r,d,layout))
        result=inspect(r,d,report,[*report.get('versions',[]),*history(r)])
        return dict(issues=result['issues'],base=result['base'])

    @app.post('/api/sheets/review/ocr')
    def ocr(r:Reviewed,start:int=0):
        d,layout=load(r)
        images=analyze(r,d,layout)['images']
        urls=tuple(images[max(0,start):max(0,start)+6])
        try:
            lines=scan(urls)
        except (ValueError,OSError,subprocess.SubprocessError):
            lines=[]
        matches=[]
        for i,text in lines:
            text=re.sub(r'(?<=\d)\s*[·．]\s*(?=\d)', '.',text)
            text=re.sub(r'(?<=\d)\s*/\s*(?=\d)', '/',text)
            def suggest(label,value):
                matches.append(dict(label=label,value=value,image=start+i))
            if listing_rules.kind(d)==VANITY:
                if re.search('ceramic (?:basin|sink)',text,re.I):
                    suggest('台盆材质','Ceramic')
                holes=re.search(r'(4|8)\s*["“”]\s*centerset',text,re.I)
                if holes and re.search('(?:three|3) faucet holes',text,re.I):
                    suggest('3孔直径',holes[1]+' in. centerset / 3 holes')
                if re.search('tip.out drawer',text,re.I):
                    suggest('抽屉数量','请核对翻斗抽与普通抽屉是否分开计数')
            if listing_rules.kind(d)==DOOR:
                opening=re.search(r'[:：]\s*(\d+(?:\.\d+)?(?: \d+/\d+)?)\s*in\s*access width',text,re.I)
                if opening:
                    for side in ('Min','Max'):
                        suggest('walk-in space(width) '+side,opening[1])
                if re.search('pivot mechanism',text,re.I):
                    suggest('固定方式（Door Type）','Pivot')
            for label,pattern in [('台盆内长','inner length'),('台盆内宽','inner width'),('台盆内深','inner depth'),('台面厚度','edge thickness'),('玻璃厚度','glass thickness'),('龙头孔直径','faucet hole diameter')]:
                m=re.search(pattern+r'\s*:?\s*(\d+(?:\.\d+)?(?:/\d+)?)\s*(mm|inches|in\b|")',text,re.I)
                if m:
                    matches.append(dict(label=label,value=m[1]+' '+m[2],image=start+i))
        return dict(lines=[dict(image=start+i,text=t) for i,t in lines if t],matches=matches,read=len(lines))

    listing_jobs.register(app,Reviewed,load,analyze,ocr)

    @app.post('/api/sheets/review/export')
    def export_reviewed(rows:list[Reviewed]):
        if not rows or len({r.template_id for r in rows})!=1 or len({r.key for r in rows})!=len(rows):
            raise HTTPException(422,'请选择同模板的非重复草稿')
        ready=[]
        for r in rows:
            if not r.checked:
                raise HTTPException(422,'请逐项审核后再导出')
            d,layout=load(r)
            if ready and d['_category']!=ready[0][1]['_category']:
                raise HTTPException(422,'不能跨类目导出')
            report=listing_jobs.enrich(r,analyze(r,d,layout))
            if r.preview!=[f['value'] for f in report['fields']]:
                raise HTTPException(409,'识别结果已变化，请重新打开审核')
            versions=[*report.get('versions',[]),*history(r)]
            final=inspect(r,d,report,versions)
            for level,hint in (('block','须修改'),('reason','须修改，或填写理由后放行')):
                held=[(k,x['message']) for k,items in final['issues'].items() for x in items if x['level']==level and not x['released']]
                if held:
                    raise HTTPException(422,f"{d['sku']} 有 {len(held)} 项文案{hint}：{held[0][0]} {held[0][1]}")
            values=[None]*len(layout['headers'] if layout else HEADERS.get(d['_category'],GENERIC))
            missing=[]
            for f in report['fields']:
                i=f['i']
                v=r.corrections.get(i,f['value'])
                if f.get('skipped') and i not in r.corrections:
                    values[i]=v
                    continue
                if len(str(v or ''))>f['limit'] or (f['role']=='title' and not str(v or '').strip()):
                    raise HTTPException(422,d['sku']+' 请检查 '+f['label'])
                if normalize(f['label'])=='drainpipe' and d['_category']==VANITY and v not in ('N','Y','N/A'):
                    raise HTTPException(422,'Drain Pipe 仅允许 Y、N 或 N/A')
                if f['role'] and not str(v or '').strip():
                    missing.append(f['role'])
                values[i]=v
            d['_review_values']=values
            d['_versions']=versions
            d['_final']=final
            d['_notes']=report['warnings']+(['缺少 '+', '.join(missing)] if missing else [])
            d['_missing']=[sum(x.startswith(p) for x in missing) for p in ['h','bullet']]
            r.overrides.update(r.corrections)
            d['_notes'].extend(f"放行 {k}：{x['message']}，理由：{x['released']}" for k,items in final['issues'].items() for x in items if x['released'])
            d['_notes'].extend('人工修改 '+str(i+1)+' 列' for i in r.corrections)
            ready.append((r,d))
        return build(ready,'xlsx',layout)

