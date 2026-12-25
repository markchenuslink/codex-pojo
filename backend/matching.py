"""Title attributes for source matching. Known conflicts reject; unknowns are reported, never assumed."""
import re

COLORS = {
    'oak':r'(?:natural|imitative|light|white|weathered|honey|washed)?\s*oak|natural(?: wood)?|teak|light brown',
    'walnut':r'walnut|espresso|brown|cherry|chestnut|mahogany|coffee',
    'black':r'black|charcoal','white':r'white|ivory|cream',
    'gray':r'gr[ae]y','blue':r'blue|navy','green':r'green|sage','beige':r'beige|taupe|almond|khaki',
    'red':r'red|burgundy|pink',
}
COLOR_NAMES = dict(oak='浅木色',walnut='深木色',black='黑色',white='白色',gray='灰色',blue='蓝色',green='绿色',beige='米色',red='红色')
TONE = re.compile('|'.join(rf'(?P<{k}>\b(?:{v})\b)' for k,v in COLORS.items()),re.I)
# 台面、盆、五金的颜色不是柜色
PART = r'(?:cultured|engineered|carrara|sintered|ceramic|porcelain|quartz|marble|granite|stone|resin|acrylic|solid surface|integrated|undermount|vessel|rectangular|round|oval|glossy|matte|pure|metal|zinc|alloy)'
NOT_CABINET = re.compile(rf'\b(?:white|black|gold|gr[ae]y|silver|brown|beige|bronze|brass|brushed|matte|carrara)(?:[\s&-]*{PART})*\s+(?:{PART}|sinks?|basins?|tops?|countertops?|backsplash|handles?|hardware|knobs?|pulls?|accents?|legs?|faucets?|marble|stone ?tops?|metal)\b',re.I)
# 'White Undermount Single Sink Bathroom Vanity' 里的颜色说的是柜子
CABINET = re.compile(rf'(?P<tone>[a-z]+(?: oak)?)\s+(?:(?:{PART}|single|double)\s+)*sinks?\s+(?:[a-z-]+\s+){{0,2}}vanit',re.I)
STONE = [
    ('人造石',r'cultured marble|engineered marble|composite|resin|acrylic|solid surface|smc|polymarble|gel'),
    ('石材',r'quartz|marble|granite|sintered stone|engineered stone|natural stone|stone'),
    ('陶瓷',r'ceramic|porcelain|vitreous china'),
    ('玻璃',r'tempered glass|glass'),
]
HARD = ('sink','mount','top','color','material','mirror')
PEER_HARD = ('sink','mount','top')      # 同款式不同颜色仍然是竞争对手
LABELS = dict(color='柜色',sink='盆数',mount='安装',top='台面',material='台面材质',mirror='镜子',style='风格',light='灯具')
WEIGHT = dict(sink=15,mount=15,color=15,top=10,material=10,style=10,mirror=5)


def clean(text):
    return re.sub('[\u200b-\u200d\ufeff]','',text or '').replace("''",'"').replace('’’','"').replace('”','"').lower()


def color_of(text):
    """Cabinet finish. Parts such as 'white ceramic sink' are removed first."""
    head = text.partition(' with ')[0]
    direct = CABINET.search(head)
    tone = direct and TONE.fullmatch(direct['tone'].strip())
    if tone: return tone.lastgroup
    for part in (head,text):
        found = {m.lastgroup for m in TONE.finditer(NOT_CABINET.sub(' ',part))}
        # 'White Oak' / 'Walnut Brown' already resolve to a single family through alternation order
        if len(found)==1: return found.pop()
        if len(found)>1: return None
    return None


def material_of(text):
    for name,pattern in STONE:
        if re.search(rf'\b(?:{pattern})\b[\s\w&-]{{0,18}}?\b(?:vanity tops?|counter ?tops?|tops?)\b',text): return name
    for name,pattern in STONE:
        if re.search(rf'\b(?:{pattern})\b(?!\s+(?:doors?|shel))',text): return name
    return None


def mirror_of(text):
    if re.search(r'(?:without|no|not incl\w*|excluding)\s+(?:a\s+|the\s+|led\s+)?mirrors?|mirrors?\s*(?:is |are )?(?:not included|sold separately|excluded)',text): return '不含'
    return '含' if re.search(r'\bmirrors?\b|medicine cabinet',text) else '不含'


def attributes(text):
    """Bathroom vanity attributes that are stated in, or safely implied by, a title."""
    text = clean(text)
    terms = {}
    sink = re.search(r'\b(single|double|dual)[ -]+(?:\w+[ -]+)?(?:sinks?|basins?|vanity)\b',text)
    if sink and not re.search(r'single (?:and|or|/) double',text):
        terms['sink'] = 'single' if sink[1]=='single' else 'double'
    if re.search(r'\bwall[ -]?(?:mount(?:ed)?|hung)\b|\bfloating\b',text): terms['mount'] = 'wall'
    elif re.search(r'\bfree[ -]?standing\b',text): terms['mount'] = 'floor'
    if re.search(r'no top|without (?:a )?(?:top|sink|countertop)|(?:cabinet|base) only|sink not included',text): terms['top'] = 'no'
    elif re.search(r'\b(?:counter)?tops?\b|\b(?:sinks?|basins?)\b',text): terms['top'] = 'yes'
    color = color_of(text)
    if color: terms['color'] = color
    material = material_of(text) if terms.get('top')!='no' else None
    if material: terms['material'] = material
    terms['mirror'] = mirror_of(text)
    style = re.search(r'\b(shaker|farmhouse|rustic|traditional|fluted|transitional|french|modern)\b',text)
    if style: terms['style'] = style[1]
    return terms


def light_of(text):
    """Ceiling fans: 'without light' and 'with light' are different products."""
    text = clean(text)
    if re.search(r'(?:without|no|not include)\s+(?:led\s+)?lights?|light ?kit (?:compatible|not included)',text): return '不带灯'
    if re.search(r'with (?:\w+ ){0,3}lights?\b|\bled\b|\blights?\b',text): return '带灯'
    return None


# 决定外观的款式词。规格相同时，款式词越接近越先看图
LOOKS = {k:re.compile(rf'\b(?:{p})\b') for k,p in dict(fluted=r'fluted|reeded|ribbed|slat(?:ted)?',shaker=r'shaker',barn=r'barn|sliding',shutter=r'shutter|louver(?:ed)?',rattan=r'rattan|cane|woven',
    arch=r'arch(?:ed)?|curved',farmhouse=r'farmhouse|rustic|vintage',modern=r'modern|contemporary|sleek',mid=r'mid[- ]century',vessel=r'vessel',undermount=r'undermount',shelf=r'open shel(?:f|ves)|shel(?:f|ves)',
    legs=r'legs?|feet',gold=r'gold(?:en)?|brass').items()}


def looks(text):
    found = {k for k,p in LOOKS.items() if p.search(text)}
    return frozenset(found|{m[1]+m[2][:4] for m in re.finditer(r'\b(\d|one|two|three|four|six)[ -](?:\w+[ -]){0,2}(doors?|drawers?)\b',text)})


def alike(a,b):
    x,y = a.get('looks') or (),b.get('looks') or ()
    return len(x&y)/len(x|y) if x and y else 0


def blockers(a,b):
    """Which stated facts stop this source from matching, as (label, wanted, offered)."""
    out = []
    if a['width'] and b['width'] and abs(a['width']-b['width'])>1: out.append(('宽度',f"{a['width']:g} 英寸",f"{b['width']:g} 英寸"))
    x,y = a['attrs'],b['attrs']
    return out+[(LABELS[k],NAMES.get(x[k],x[k]),NAMES.get(y[k],y[k])) for k in HARD if k in x and k in y and x[k]!=y[k]]


NAMES = dict(single='单盆',double='双盆',wall='壁挂',floor='落地',yes='带台面',no='不带台面',**COLOR_NAMES)


def compare(a,b,hard=HARD):
    if not a['width'] or not b['width'] or abs(a['width']-b['width'])>1: return None
    x,y = a['attrs'],b['attrs']
    if any(k in x and k in y and x[k]!=y[k] for k in hard): return None
    common = [k for k in LABELS if k in x and x[k]==y.get(k) and not (k=='mirror' and x[k]=='不含')]
    conflicts = [k for k in WEIGHT if k in x and k in y and x[k]!=y[k]]
    score = (40 if a['width']==b['width'] else 35)+sum(WEIGHT.get(k,0) for k in common)-10*len(conflicts)
    if x.get('mirror')==y.get('mirror')=='不含': score += WEIGHT['mirror']
    return dict(score=max(0,min(100,score)),matches=[LABELS[k]+' '+NAMES.get(x[k],x[k]) for k in common],
                differences=[LABELS[k]+' '+NAMES.get(x[k],x[k])+' → '+NAMES.get(y[k],y[k]) for k in conflicts],
                unknown=[LABELS[k] for k in ('color','material','sink') if k not in x or k not in y]
                        # 不写安装方式的多为落地款，只有另一方写明壁挂时才存疑
                        +([LABELS['mount']] if (x.get('mount'),y.get('mount')) in (('wall',None),(None,'wall')) else []))
