"""Title attributes for every category except bathroom vanities: product type, size, finish, material and set size.

Known conflicts reject a match. Missing facts are reported so that a picture check can settle them.
"""
from collections import Counter
import re

# 类目 → [(类型, 标题写法, 平台搜索词)]，从上到下取第一个命中的。
LIGHTS = [('镜前灯',r'vanity light|bath(?:room)? (?:light|wall)|over mirror|light bar','bathroom vanity light'),
    ('吊扇灯',r'ceiling fan|fan light','ceiling fan with light'),('枝形吊灯',r'chandelier','chandelier'),
    ('吊灯',r'pendant|island light','pendant light'),('落地灯',r'floor lamp','floor lamp'),('台灯',r'(?:table|desk) (?:lamp|light)','table lamp'),
    ('壁灯',r'sconce|wall (?:light|lamp|lantern|mount)','wall sconce'),('吸顶灯',r'flush ?mount|ceiling (?:light|lamp)','flush mount ceiling light'),
    ('庭院灯',r'path(?:way)? light|post light|lamp post|solar','outdoor solar light')]
KINDS = [
    (r'^Fans$',[('灯座小风扇',r'socket fan|light socket','socket fan light'),('塔扇',r'tower fan','tower fan'),('排气扇',r'exhaust|ventilat|shutter fan|bathroom fan','exhaust fan'),
        ('落地扇',r'pedestal|stand(?:ing)? fan|floor fan|drum fan','pedestal fan'),('壁扇',r'wall[- ]mount','wall mount fan'),('吊扇',r'ceiling|\bfan\b','ceiling fan')]),
    (r'Shower Doors',[('浴缸门',r'(?:bath)?tub (?:shower )?(?:door|screen)|\btub\b','bathtub shower door'),('折叠门',r'bi-?fold|folding','bifold shower door'),
        ('转角淋浴房',r'corner|neo-?angle|quadrant','corner shower enclosure'),('推拉门',r'sliding|by-?pass|roller','sliding shower door'),
        ('平开门',r'pivot|hinged?|swing','pivot shower door'),('固定屏',r'walk[- ]in|fixed|screen|panel','walk in shower screen')]),
    (r'Umbrellas|Gazebos|Canopies|Arch|Pergola',[('配件',r'replacement|umbrella base|\bbase\b(?!.*umbrella)|cover only','umbrella base'),('凉亭',r'gazebo','gazebo'),('藤架',r'pergola','pergola'),
        ('悬臂伞',r'cantilever|offset|hanging umbrella','cantilever umbrella'),('遮阳帆',r'\bsail\b','sun shade sail'),('遮阳棚',r'awning','retractable awning'),
        ('庭院伞',r'umbrella','patio umbrella'),('拱门',r'\barch\b|arbor|trellis','garden arbor'),('车棚',r'carport','carport'),('帐篷',r'canopy|tent','pop up canopy tent')]),
    (r'Lighting|Lamps',LIGHTS),
    (r'Mirror',[('镜柜',r'medicine cabinet','medicine cabinet'),('LED 镜',r'\bled\b|lighted|backlit|with lights?','led bathroom mirror'),
        ('全身镜',r'full[- ]length|floor mirror|standing','full length mirror'),('普通镜',r'mirror','wall mirror')]),
    (r'Sheds|Carports|Greenhouses',[('垃圾桶房',r'(?:trash|garbage) (?:can|bin)|bin shed','trash can storage shed'),('温室',r'greenhouse','greenhouse'),
        ('车棚',r'carport|garage','metal carport'),('储物棚',r'shed|storage','outdoor storage shed')]),
    (r'Patio Seating|Patio Furniture',[('吊篮椅',r'egg chair|hanging chair|hammock','egg chair'),('秋千',r'swing|glider','porch swing'),('躺椅',r'chaise|lounger|lounge chair','patio chaise lounge'),
        ('摇椅',r'rock(?:ing|er)','outdoor rocking chair'),('阿迪朗达克椅',r'adirondack','adirondack chair'),('餐桌椅',r'dining set|dining furniture|picnic','patio dining set'),
        ('小圆桌椅',r'bistro','patio bistro set'),('沙发组',r'sectional|sofa|conversation|loveseat','patio conversation set'),
        ('餐椅',r'dining chair|(?:stack|fold)\w* chair|bar stool','outdoor dining chairs'),('长凳',r'bench','outdoor bench')]),
    (r'Beds, Frames',[('上下床',r'bunk','bunk bed'),('阁楼床',r'loft','loft bed'),('日床',r'day ?bed','daybed'),('软包床',r'upholster|velvet|linen','upholstered platform bed'),('床架',r'\bbed\b|frame','platform bed frame')]),
    (r'Fireplace',[('电视柜壁炉',r'tv stand|media console|entertainment','fireplace tv stand'),('壁炉架',r'mantel|surround','electric fireplace with mantel'),
        ('原木炉芯',r'\blogs? (?:heater|set|insert)','electric fireplace log set'),('壁炉炉具',r'stove','electric fireplace stove'),
        ('嵌入壁炉',r'insert|wall[- ]mount|recessed|built[- ]in|sided','wall mounted electric fireplace'),('独立壁炉',r'fireplace','freestanding electric fireplace')]),
    (r'Outdoor Heating',[('火盆桌',r'fire (?:pit )?table','propane fire pit table'),('火盆',r'fire ?(?:pit|bowl)','outdoor fire pit'),('取暖器',r'heater','patio heater')]),
    (r'Bathtubs',[('龙爪缸',r'claw ?foot','clawfoot tub'),('嵌入缸',r'alcove|drop[- ]in','alcove bathtub'),('独立缸',r'free ?-?standing|stand alone|tub','freestanding bathtub')]),
    (r'Bathroom Storage',[('镜柜',r'medicine|mirror','bathroom medicine cabinet'),('马桶上方柜',r'over[- ]the[- ]toilet','over the toilet storage'),('高柜',r'\btall\b|linen|tower','bathroom linen cabinet'),
        ('壁柜',r'wall','bathroom wall cabinet'),('落地柜',r'cabinet|storage|organizer','bathroom floor cabinet')]),
    (r'Outdoor Tables',[('边桌',r'side|end table|accent','outdoor side table'),('茶几',r'coffee','outdoor coffee table'),('餐桌',r'dining','outdoor dining table'),('吧台桌',r'\bbar\b','outdoor bar table'),('户外桌',r'table','patio table')]),
    (r'Shelving',[('鱼缸架',r'aquarium|tank stand','aquarium stand'),('玻璃展示柜',r'display (?:cabinet|case)|curio|glass door','glass display cabinet'),('书架',r'book ?(?:case|shel)','bookshelf'),
        ('货架',r'garage|metal shel|storage shel|storage rack|shelving','garage storage shelves')]),
    (r'Christmas',[('圣诞树',r'tree','artificial christmas tree')]),
    (r'Jacks',[('拖车千斤顶',r'trailer jack','trailer jack'),('剪式千斤顶',r'scissor','rv scissor jack'),('瓶式千斤顶',r'bottle','hydraulic bottle jack'),
        ('发动机架',r'engine|cherry picker|hoist','engine hoist'),('支架',r'jack stand','jack stands'),('卧式千斤顶',r'floor jack|jack','floor jack')]),
    (r'TV &',[('壁炉电视柜',r'fireplace','fireplace tv stand'),('电视柜',r'tv|media|entertainment','tv stand')]),
    (r'Rugs',[('浴室垫',r'\bbath\b','bath rug'),('地毯',r'rug|mat','area rug')]),
    (r'Ladders',[('伸缩梯',r'telescop','telescoping ladder'),('多用梯',r'multi','multi position ladder'),('踏步梯',r'step','step ladder'),('梯子',r'ladder','extension ladder')]),
]
COLORS = {'黑':r'black|charcoal|ebony|espresso','白':r'white|ivory|cream|off-white','灰':r'gr[ae]y|slate','银':r'nickel|chrome|silver|stainless','金':r'gold(?:en)?|brass|champagne',
    '古铜':r'bronze|copper','棕':r'brown|walnut|mahogany|chestnut|cherry|coffee|teak','原木':r'oak|natural(?: wood)?|wood grain|maple|pine|rustic wood',
    '米':r'beige|tan|taupe|khaki|sand|wheat','蓝':r'blue|navy|turquoise|teal','绿':r'green|sage|olive','红':r'red|burgundy|wine','粉':r'pink|rose','黄':r'yellow|orange'}
MATERIALS = {'树脂':r'resin|plastic|vinyl|polypropylene|hdpe|pvc|poly','金属':r'metal|steel|iron|alumini?um|alloy','木':r'wood(?:en)?|mdf|bamboo|acacia|cedar|fir',
    '藤编':r'wicker|rattan','水晶':r'crystal','玻璃':r'glass','亚克力':r'acrylic','布艺':r'fabric|linen|velvet|upholstered|cotton','石材':r'stone|marble|concrete|mgo|ceramic|solid surface'}
SHAPES = {'圆':r'round|circular|circle','拱':r'arch(?:ed)?','椭圆':r'oval','方':r'square|rectang\w+','八角':r'octagon\w*|hexagon\w*'}
BEDS = {'Twin XL':r'twin xl','Twin':r'twin','Full':r'full(?= size|[ -]?(?:over|bed|platform|wood|upholst))|full-size','Queen':r'queen','King':r'king'}
SHAPED = re.compile(r'Mirror|Rugs|Tables|Umbrellas|Gazebos|Bathtubs|Heating')
STRUCTURAL = re.compile(r'Sheds|Gazebos|Carports|Umbrellas')          # 这些类目换材质就是另一种商品
FEET_SOLD = re.compile(r'Sheds|Gazebos|Umbrellas|Canopies|Carports|Greenhouses|Christmas|Rugs|Trampolines|Tents|Arch')
TV_SIZE = re.compile(r'''(?:up to|for|fits?)\s+(?:a\s+)?\d+(?:\s*-\s*\d+)?\s*-?\s*(?:in(?:ch(?:es)?)?\b\.?|")?\s*tvs?\b|\btvs?\s*(?:up\s*)?to\s*\d+\s*(?:in(?:ch(?:es)?)?\b\.?|")?''')
MIRRORED = re.compile(r'Storage|Cabinet|Dresser|Vanit|Wardrobe|Bedroom Sets')
LABELS = dict(kind='类型',size='尺寸',color='颜色',material='材质',shape='形状',bed='床型',light='灯具',lights='灯头数',mirror='镜子',pack='件数',tiers='层数',load='承重')
WEIGHT = dict(kind=30,size=30,color=12,material=8,shape=8,bed=25,light=10,lights=12,mirror=6,pack=10,tiers=8,load=20)
HARD = {'kind','size','color','shape','bed','light','lights','mirror','pack','load'}
NUMBER = r'(?<![\d./])(\d{1,3}(?:\.\d+)?)'
FEET = r"(?:ft\.?|feet|foot|'(?!'))"
INCH = r'(?:-?in(?:ch(?:es)?)?\b\.?|")'
STOP = set('and with the for set pack inch inches from this that into not included size new modern style home use your all'.split())


def vocabulary(category): return next((k for pattern,k in KINDS if re.search(pattern,category or '')),[])


def number(m): return f'{round(float(m),2):g}'


def plain(text):
    """One spelling for sizes: 58-1/2-in -> 58.5-in, 60"W*72" -> 60"W x 72", 72.in -> 72 in."""
    text = re.sub(r'(?<=[\dwldh"\'.])\s*[*×]\s*(?=\d)',' x ',text)
    text = re.sub(r'(?<![\d./])(\d{1,3})[ -](\d{1,2})/(\d{1,2})(?!\d)',lambda m:number(int(m[1])+int(m[2])/int(m[3])) if 0<int(m[2])<int(m[3]) else m[0],text)
    text = re.sub(r'(?<=\d)\.\s*(?=in\b)',' ',text)
    return re.sub(r'(?<![\d./])(\d{2,3}) (\d{2,3}\.\d+)(?=\s*-?in\b)',r'\1-\2',text)


def sizes(text,rug=False):
    """Main dimensions in inches as (low, high) ranges. Glass thickness and other small parts are ignored."""
    text,found = plain(text),[]
    def add(low,high=None,unit=1):
        low,high = float(low)*unit,float(high or low)*unit
        if 6<=low<=high<=600 and (low,high) not in found: found.append((low,high))
    for m in re.finditer(rf'{NUMBER}\s*{FEET}?\s*(?:w|l|d)?\s*x\s*(\d{{1,3}}(?:\.\d+)?)\s*{FEET}',text): add(m[1],None,12); add(m[2],None,12)
    if rug and not found:
        for m in re.finditer(rf'{NUMBER}\s*x\s*(\d{{1,2}}(?:\.\d+)?)(?![\d.])\s*(?!{INCH})',text):
            if float(m[1])<=15 and float(m[2])<=20: add(m[1],None,12); add(m[2],None,12)
    if not found:
        for m in re.finditer(rf'{NUMBER}\s*{FEET}\s*(?:(\d{{1,2}})\s*{INCH})?',text): add(float(m[1])+float(m[2] or 0)/12,None,12)
    if not found:
        for m in re.finditer(rf'{NUMBER}\s*(?:{INCH})?\s*(?:-|to)\s*(\d{{1,3}}(?:\.\d+)?)\s*{INCH}',text):
            if float(m[1])<float(m[2]): add(m[1],m[2])
        for m in re.finditer(rf'{NUMBER}\s*(?:{INCH})?\s*(?:w|l|d|h)?\s*x\s*(\d{{1,3}}(?:\.\d+)?)\s*{INCH}',text):
            if not any(lo<=float(m[1])<=hi for lo,hi in found): add(m[1])
            add(m[2])
        if not found:
            for m in re.finditer(rf'{NUMBER}\s*-?\s*{INCH}',text): add(m[1])
    return tuple(found[:2])


def close(a,b):
    slack = max(1,.03*max(a[1],b[1]))
    return a[0]<=b[1]+slack and b[0]<=a[1]+slack


def same_size(a,b):
    if len(a)==1 or len(b)==1: return any(close(x,y) for x in a for y in b)
    return close(a[0],b[0]) and close(a[1],b[1]) or close(a[0],b[1]) and close(a[1],b[0])


def show(size):
    def one(r):
        unit,name = (12,' 英尺') if r[0]>=96 and r[0]%12==0 and r[1]%12==0 else (1,' 英寸')
        return (number(r[0]/unit) if r[0]==r[1] else number(r[0]/unit)+'–'+number(r[1]/unit))+name
    return ' × '.join(one(r) for r in size)


def families(table,text): return frozenset(k for k,p in table.items() if re.search(rf'\b(?:{p})\b',text))


def read(text,category,light=None,mirror=None):
    """text must already be cleaned to lower case."""
    out = {}
    text = re.sub(r'(?:warm|cool|soft|pure|bright)?[ -]*(?:white|colou?rful)[ -]+(?:led[ -]+)?(?:lights?|bulbs?)',' ',TV_SIZE.sub(' ',text))
    kind = next((k for k,pattern,_ in vocabulary(category) if re.search(pattern,text)),None)
    if kind: out['kind'] = kind
    size = sizes(text,'Rugs' in category)
    if size: out['size'] = size
    if kind=='推拉门' and len(size)==2 and size[1][1]<=66: out['kind'] = '浴缸门'          # 高度不到 66 寸只能装在浴缸上
    for key,table in (('color',COLORS),('material',MATERIALS)):
        found = families(table,re.sub(r'tempered glass|glass (?:shade|door)s?','',text) if key=='material' and 'Shower' not in category else text)
        if key=='color' and '银' in found and 'stainless' in text and not re.search(r'(?:brushed|polished) stainless',text):
            found = families(table,text.replace('stainless',' ')) or found          # 不锈钢把手、骨架不代表表面颜色
        if found: out[key] = found
    if SHAPED.search(category):
        shape = families(SHAPES,text)
        if shape: out['shape'] = shape
    if re.search(r'Bed|Kids',category):
        bed = next((k for k,p in BEDS.items() if re.search(rf'\b(?:{p})\b' if k!='Full' else p,text)),None)
        if bed: out['bed'] = bed
    if light: out['light'] = light
    if mirror and MIRRORED.search(category): out['mirror'] = mirror
    m = re.search(r'\b(\d{1,2})[ -]+lights?\b',text) if re.search(r'Light|Lamp',category) else None
    if m: out['lights'] = m[1]+' 头'
    m = re.search(r'\bset of (\d{1,2})\b|\b(\d{1,2})[ -]?(?:pack|pcs|pieces?|-?piece set)\b',text)
    if m and (m[1] or m[2])!='1': out['pack'] = (m[1] or m[2])+' 件'
    m = re.search(r'\b(\d{1,2})[ -]+(?:tiers?|shel(?:f|ves))\b',text)
    if m: out['tiers'] = m[1]+' 层'
    m = re.search(r'\b(\d{1,2}(?:\.\d+)?)[ -]?tons?\b',text)
    if m: out['load'] = number(m[1])+' 吨'
    return out


def words(text):
    found = {w.rstrip('s') for w in re.findall(r'[a-z]{3,}',text)}-STOP
    return frozenset(found)


def agree(key,x,y):
    if key=='size': return same_size(x,y)
    if isinstance(x,frozenset): return bool(x&y)
    return x==y


def label(key,value):
    if key=='size': return show(value)
    return '/'.join(sorted(value)) if isinstance(value,frozenset) else value


def conflicts(a,b,category=''):
    """Facts stated by both titles that differ."""
    return [k for k in LABELS if k in a and k in b and not agree(k,a[k],b[k])]


def compare(a,b,hard=True,category=''):
    """a, b: dict(attrs, words). hard=False compares competitors, where colour does not matter."""
    x,y = a['attrs'],b['attrs']
    differ = conflicts(x,y)
    block = (HARD if hard else HARD-{'color'})|({'material'} if STRUCTURAL.search(category) else set())
    if any(k in block for k in differ): return None
    both = [k for k in WEIGHT if k in x and k in y]
    got = sum(WEIGHT[k] for k in both if k not in differ)
    total = sum(WEIGHT[k]*(1 if k in both else .5) for k in WEIGHT if k in x or k in y)
    shared = a['words']&b['words']
    text = 2*len(shared)/max(1,len(a['words'])+len(b['words']))
    score = round(100*(got+30*min(1,text*1.6))/max(1,total+30))
    matches = [LABELS[k]+' '+label(k,y[k] if k!='color' else x[k]&y[k]) for k in both if k not in differ]
    if not matches and text<.3: return None
    if len(matches)<2 and text>=.3: matches.append('标题用词接近')
    unknown = [LABELS[k] for k in ('kind','size','color','material','light','bed','pack') if (k in x)!=(k in y)]
    return dict(score=score,matches=matches,differences=[LABELS[k]+' '+label(k,x[k])+' → '+label(k,y[k]) for k in differ],unknown=unknown)


def demand(rows,category,limit=6):
    """Type and size groups that GIGA really stocks, turned into platform search terms. rows: (product, spec)."""
    phrases = {k:p for k,_,p in vocabulary(category)}
    groups,styles = Counter(),{}
    for p,d in rows:
        attrs = d['attrs']
        kind = attrs.get('kind')
        if vocabulary(category) and (not kind or kind=='配件'): continue
        size = attrs.get('bed') or (search_size(attrs['size'],category) if 'size' in attrs and 'Jacks' not in category else '')
        key = (kind or category,size)
        groups[key] += 1
        styles.setdefault(key,set()).add(p.get('seller') or '')
    out,used = [],Counter()
    for (kind,size),count in sorted(groups.items(),key=lambda x:(-x[1],x[0])):
        if count<3 or used[kind]>=3: continue
        used[kind] += 1
        base = phrases.get(kind,category.replace('&','and'))
        out.append(dict(kind=kind,size=size,count=count,sellers=len(styles[(kind,size)]),term=(size+' '+base).strip().lower()))
        if len(out)>=limit: break
    return out


def search_size(size,category):
    if FEET_SOLD.search(category) and size[0][1]>=42: return ' x '.join(number(round(r[1]/12)) for r in size)+' ft'
    return number(round(size[0][1]))+' in'
