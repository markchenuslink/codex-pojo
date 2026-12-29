"""One acceptance standard for listing copy, used after generation, in review and before export.

Levels: block = must be rewritten, reason = a person may release it with a written reason,
hint = worth one rewrite but never stops a delivery.
"""
import re

VANITY='Bathroom Vanities'
DOOR='Shower Doors'
COPY_KEYS=['title','h1','h2','h3','summary',*[f'bullet{i}' for i in range(1,10)]]
WORDS='zero one two three four five six seven eight nine ten eleven twelve'.split()
RANK=dict(block=9,reason=4,hint=1)


def kind(d):
    """Business category. Excel imports keep it in _kind, their _category is only the sheet name."""
    value=str(d.get('_kind') or d.get('_category') or '')
    if re.search(r'bath(?:room)? vanit(?:y|ies)\b(?! (?:light|mirror|stool))|浴室柜',value,re.I):
        return VANITY
    if re.search(r'shower doors?\b|淋浴门',value,re.I):
        return DOOR
    return value


def limit(role,category):
    if role=='title':return 120
    if role in ('h1','h2','h3'):return 62
    if role.startswith('bullet'):return 100 if category==DOOR else 110
    return 4000


def american(text):
    def swap(us):
        return lambda m:us.upper() if m[0].isupper() else us.capitalize() if m[0][0].isupper() else us
    for uk,us in (('grey','gray'),('colour','color'),('mould','mold')):
        text=re.sub(rf'\b{uk}(?=s?\b)',swap(us),text,flags=re.I)
    return text


def plain(text):
    """Comparable text: American spelling, no hyphens, counted words as digits."""
    text=american(str(text or '')).lower().replace('″','"').replace('”','"').replace('“','"')
    text=re.sub(r'(?<=[a-z])[-‐‑–](?=[a-z])',' ',text)
    text=re.sub(r'(?<=\d)[-‐‑](?=[a-z])',' ',text)
    return re.sub(r'\b('+'|'.join(WORDS)+r')\b(?=\s+(?:[a-z]+\s+){0,3}(?:'+PARTS+r')\b)',
                  lambda m:str(WORDS.index(m[1])),text)


PARTS=r'drawers?|doors?|shelf|shelves|tiers?|hooks?|cabinets?|compartments?|cubb(?:y|ies)|sinks?|lights?|bulbs?|legs?|wheels?|panels?|racks?|baskets?|pieces?'
_starters=r'(?:The|This|These|That|Its?|You|Your|Use|Place|Store|Keep|Set|With|Inside|Behind|Two|Three|Four|Each|An?|For|At|When|Because|Assembly|Freestanding)\b'


def sentences(text):
    text=re.sub(r'\b(sq|cu)\.\s*(ft|in)\.',r'\1 \2.',' '.join(str(text).split()),flags=re.I)
    parts=[]
    start=0
    for m in re.finditer(r'[.!?]["”)]?(?=\s|$)',text):
        before=text[start:m.start()].rsplit(' ',1)[-1].lower()
        after=text[m.end():].lstrip()
        # An abbreviation only closes a sentence when a new one clearly starts.
        if before in ('in','lb','lbs','ft','oz','sq','cu','approx','no') and after and not re.match(_starters,after):
            continue
        parts.append(text[start:m.end()].strip())
        start=m.end()
    if text[start:].strip():
        parts.append(text[start:].strip())
    return parts


def fragment(sentence):
    """Sentences without a subject, such as 'Includes two shelves.' or 'Ideal for small rooms.'"""
    if re.match(r'(?:includes|features(?! (?:include|are))|offers|provides|comes|measures|has|delivers|boasts|supports|fits|holds|makes)\b',sentence,re.I):
        return True
    if re.match(r'(?:ideal|great|suitable|perfect|excellent) (?:for|as|in)\b',sentence,re.I) and ',' not in sentence:
        return True
    return bool(re.match(r'(?:designed|made|crafted|built|constructed|finished|equipped)\b',sentence,re.I) and ',' not in sentence)


TOPICS={
    'adjustable shelf':r'adjust(?:able|s)?\b[^.;]{0,24}\b(?:shelf|shelves|shelving)|(?:shelf|shelves)[^.;]{0,16}\badjust|shelf spacing',
    'fixed shelf':r'(?:fixed|open) (?:shelf|shelves)',
    'door storage':r'(?:door|\d) (?:tiers?|racks?|shelves|storage|pockets?)|tier door',
    'door style':r'(?:recessed|raised|shaker|flat|louvered|glass|arched|fluted|panel(?:ed)?)[a-z ]{0,14}doors?|(?:double|single|\d) doors?|doors? (?:hide|conceal|close|open)',
    'drawer':r'drawers?\b','lift top':r'lift(?:s|ing)? (?:up|top)|flip up','drop front':r'drop (?:front|down)|fold(?:s|ing)? down',
    'tilt out':r't(?:ilt|ip) out|hamper','soft close':r'soft clos',
    'material':r'\b(?:solid wood|wood|mdf|steel|metal|bamboo|particle ?board|marble|ceramic|acrylic|iron|rattan|aluminum|resin|plywood)\b',
    'legs':r'\blegs?\b|\bfeet\b|\bcasters?\b','hardware':r'\b(?:handles?|knobs?|pulls?|hinges?)\b',
    'finish':r'\b(?:finish|painted|gray|white|black|oak|walnut|espresso|navy|green|blue|brown|natural)\b',
    'height':r'\d[\d./ ]*(?:in\.?|inch(?:es)?|")\s*(?:h\b|high|tall|height)|\b(?:tall|height)\b',
    'depth':r'\d[\d./ ]*(?:in\.?|inch(?:es)?|")\s*(?:d\b|deep|depth)|\bdepth\b',
    'width':r'\d[\d./ ]*(?:in\.?|inch(?:es)?|")\s*(?:w\b|wide|width)|\bwidth\b|\bwide\b',
    'capacity':r'\b(?:capacity|supports?|holds up)\b[^.;]*\blbs?\b|\blbs?\b[^.;]*\b(?:capacity|load)',
    'anti-tip':r'anti tip|tip over|tipping|anchor|secure[sd]? to the wall','assembly':r'\bassembl',
    'sink':r'\b(?:sink|basin)\b','faucet':r'\b(?:faucet|centerset)\b','glass':r'\bglass\b','lighting':r'\b(?:led|lighting|bulbs?|dimm)',
    'corner':r'\bcorner\b','room':r'\b(?:bathroom|bedroom|laundry|kitchen|entryway|hallway|living room|small spaces?)\b',
    'install':r'\b(?:wall mount|floating|freestanding|free standing|install|reversible)',
    'stored items':r'\b(?:towels?|toiletries|linens?|bottles|cosmetics|supplies|essentials)\b',
}


def topics(text):
    text=plain(text)
    return {name for name,pattern in TOPICS.items() if re.search(pattern,text)}


STOP=set('a an and the with for of to in on your you its it is are this that or by from at as each into use keep get pair enjoy place store'.split())


def tokens(text):
    out=set()
    for word in re.findall(r'[a-z]+|\d+(?:\.\d+)?',plain(text)):
        if word not in STOP:
            out.add(re.sub(r'(?:ing|ed|es|s)$','',word) if len(word)>4 else word)
    return out


def body(role,text):
    return text.partition(':')[2].strip() if role.startswith('bullet') and ':' in text else text


def similar(a,b):
    a,b=tokens(a),tokens(b)
    return bool(a and b) and len(a&b)/min(len(a),len(b))>=.7 and min(len(a),len(b))>=3


# Product mechanisms that customers would receive wrong if one is written for another.
MECHANISMS=[
    ({'lift-up':r'\b(?:lift(?:s|ing)? (?:up|top)|lift up|flip(?:s)? up|opens? upward)',
      'drop-front':r'\b(?:drop (?:front|down)|fold(?:s|ing)? down|flip(?:s)? down|opens? downward|pulls? down)',
      'tilt-out':r'\b(?:tilt|tip)(?:s)? out'},'开合方向'),
    ({'wall-mounted':r'\b(?:wall mount(?:ed)?|wall hung|floating)\b','freestanding':r'\bfree ?standing\b'},'安装方式'),
    ({'sliding':r'\b(?:sliding|barn) doors?\b','hinged':r'\bhinged doors?\b','bifold':r'\bbi ?fold\b','pivot':r'\bpivot\b'},'门型'),
    ({'undermount':r'\bundermount\b','drop-in':r'\bdrop in\b','vessel':r'\bvessel\b'},'台盆类型'),
]
CLAIMS={k:v for k,v in [
    ('waterproof',r'water ?proof'),('water resistant',r'water (?:resistant|repellent)|resists? water'),
    ('moisture resistant',r'(?:moisture|humidity) (?:resistant|proof)|resists? (?:moisture|humidity)'),
    ('mold/mildew',r'(?:mold|mildew)'),('rust',r'rust (?:resistant|proof|free)|resists? rust'),
    ('scratch',r'scratch (?:resistant|proof)|resists? scratch'),('stain',r'stain (?:resistant|proof)|resists? stain'),
    ('damage',r'(?:damage|warp|crack|fade) (?:resistant|proof)|(?:prevents?|resists?|protects? against) (?:damage|warping|cracking|fading)'),
    ('fireproof',r'fire ?proof|flame (?:resistant|retardant)'),('eco/non-toxic',r'eco friendly|non toxic|odor free|formaldehyde'),
    ('certification',r'\b(?:ul|etl|csa|carb|tsca|epa|ansi|sgcc|fsc|cupc|dot)\b|certifi(?:ed|cation)|(?:ul|etl) listed'),
    ('warranty',r'warrant(?:y|ies)'),('soft-close',r'soft clos(?:e|ing)'),('tempered',r'tempered'),
    ('solid wood',r'solid (?:[a-z]+ )?wood'),('heavy-duty',r'heavy duty|commercial grade'),
    ('child-safe',r'child ?(?:safe|proof)|baby ?(?:safe|proof)'),
]}
ANCHOR=r'(?:wall )?(?:anti tip )?(?:mount(?:ing)?|anchor(?:s|ing)?|attachment|drilling|securing|fasten(?:ing|ers)?)'
NO_ANCHOR=[rf'\b(?:requires?|needs?|with) (?:no|zero)\b[^.;]{{0,30}}\b{ANCHOR}\b',
           rf'\bno (?:need (?:for|to) )?[^.;]{{0,24}}\b(?:{ANCHOR}|hardware)\b[^.;]{{0,24}}\b(?:needed|required|necessary)',
           rf'\bno need (?:for|to)\b[^.;]{{0,24}}\b(?:{ANCHOR}|anchor|mount|secure)\b',
           rf'\b(?:without|does(?: not|n.t) (?:require|need))\b[^.;]{{0,30}}\b{ANCHOR}\b']


def positive(evidence):
    """Drop negated statements so 'not waterproof' never supports 'waterproof'."""
    return re.sub(r"\b(?:not|non|no|without|isn't|never)\s+(?:a\s+|fully\s+|soft\s+)?[a-z]+(?:\s+(?:closing|close|proof|resistant))?",' ',evidence)


def counts(text):
    out={}
    for n,noun in re.findall(r'\b(\d{1,2})\s+(?:[a-z]+\s+){0,2}?(drawers?|doors?|shelf|shelves)\b',plain(text)):
        name='shelf' if noun.startswith('shel') else noun.rstrip('s')
        out.setdefault(name,set()).add(int(n))
    for noun,n in re.findall(r'number of (drawers?|doors?|shelf|shelves)\s*:?\s*(\d+)',plain(text)):
        out.setdefault('shelf' if noun.startswith('shel') else noun.rstrip('s'),set()).add(int(n))
    return out


def loads(text):
    text=plain(text)
    out=set()
    for m in re.finditer(r'(\d+(?:\.\d+)?)\s*(?:lbs?\b|pounds?)',text):
        near=text[max(0,m.start()-45):m.end()+22]
        if re.search(r'capacity|support|hold|load|bear',near):
            out.add(float(m[1]))
    return out


def number(value):
    return format(float(value),'g')


def size_issue(title,dims):
    """Titles open with the front width. A height must never pass as the product size."""
    m=re.match(r'(\d+(?:\.\d+)?)(?:\s*[-–]\s*(\d+(?:\.\d+)?))?\s*(?:in\.?|inch(?:es)?|")?\s*(?:(w|h|d|l|wide|high|tall|deep|long)\b)?',title,re.I)
    if not m:
        return 'block','标题须以尺寸开头'
    axis=(m[3] or '').lower()
    if axis in ('h','high','tall','d','deep'):
        return 'block','标题应以正面宽度开头，不能以高度或深度开头'
    length,width,height=(list(dims or [])+[None]*3)[:3]
    if not (length and width):
        return None
    value=float(m[1])
    top=float(m[2] or value)       # adjustable products state a range
    near=lambda x:x is not None and value-.6<=x<=top+.6
    if not near(length) and not near(width):
        if near(height):
            return 'block','标题开头的尺寸是高度，须改为正面宽度'
        return 'reason','标题尺寸与组装尺寸不符，请核对'
    return None


def check(values,category,evidence='',color='',dims=None,previous=None,redacted=()):
    """values: role -> text. Returns role -> list of (level, message)."""
    issues={k:[] for k in values}
    def add(k,level,message):
        if (level,message) not in issues[k]:
            issues[k].append((level,message))
    source=plain(evidence)
    support=positive(source)
    numbers={number(n) for n in re.findall(r'\d+(?:\.\d+)?',source)}
    have_counts,have_loads=counts(evidence),loads(evidence)
    vanity=category==VANITY
    for k,v in values.items():
        v=str(v or '').strip()
        if not v:
            add(k,'block' if k=='title' else 'reason','缺失')
            continue
        cap=limit(k,category)
        if len(v)>cap:
            add(k,'block',f'超长 {len(v)}/{cap}')
        text=plain(v)
        if re.search(r'\bgrey\b|\bcolour',v,re.I):
            add(k,'block','统一用美式拼写 Gray / Color')
        if re.search(r'\b(?:best|guaranteed?|perfect(?:ly)?|unmatched|ultimate|unbeatable|flawless)\b',text) or (
                '100%' in v and '100%' not in str(evidence)):
            add(k,'block','绝对化用语')
        if any(re.search(p,text) for p in NO_ANCHOR):
            add(k,'block','不得宣称免固定或免安装，请按说明书核对')
        if re.search(r'\b(?:4|8)\s*(?:inch|in\.?|")\s+(?:sink |faucet )?(?:holes?|diameter)\b',text):
            add(k,'block','孔距与孔径混淆')
        if source:
            missing=[n for n in re.findall(r'\d+(?:\.\d+)?',text) if number(n) not in numbers]
            if missing:
                add(k,'reason','资料中没有数字 '+'、'.join(dict.fromkeys(missing)))
            for part,found in counts(v).items():
                if have_counts.get(part) and not found<=have_counts[part]:
                    add(k,'reason',{'drawer':'抽屉','door':'门','shelf':'层板'}[part]+'数量与资料不符')
            wrong=loads(v)-have_loads
            if wrong:
                add(k,'reason','承重与资料不符或无依据')
            for options,label in MECHANISMS:
                has={name for name,p in options.items() if re.search(p,support)}
                for name in {n for n,p in options.items() if re.search(p,text)}-has:
                    if has:
                        add(k,'block',f'{label}与资料冲突：资料为 {"/".join(sorted(has))}，文案写 {name}')
                    else:
                        add(k,'reason',f'{label}无依据：{name}')
            for name,p in CLAIMS.items():
                if re.search(p,text) and not re.search(p,support):
                    add(k,'reason','宣传无依据：'+name)
        for pattern,message in redacted:
            if re.search(pattern,v,re.I):
                add(k,'block',message)
        if previous and previous.get(k) and sorted(re.findall(r'\w+',previous[k].lower()))==sorted(re.findall(r'\w+',v.lower())):
            add(k,'reason','与上版相同或仅调整词序')
    title=str(values.get('title') or '')
    if title:
        found=size_issue(title,dims)
        if found:
            add('title',*found)
        ending=title.rsplit(', ',1)[1].strip() if ', ' in title else ''
        if color:
            if plain(ending)!=plain(color).strip():
                add('title','block',f'结尾颜色须与颜色列一致：{american(color)}')
        elif not ending or (source and plain(ending) not in source):
            add('title','reason','缺少可核对的颜色后缀')
    if values.get('summary'):
        parts=sentences(values['summary'])
        size=len(values['summary'].split())
        low,high,words=(3,3,(60,90)) if vanity else (5,7,(90,140))
        if not low<=len(parts)<=high:
            add('summary','block',f'总卖点应为 {low if low==high else f"{low}–{high}"} 句，现为 {len(parts)} 句')
        if not words[0]<=size<=words[1]:
            add('summary','block',f'总卖点应为 {words[0]}–{words[1]} 词，现为 {size} 词')
        broken=[p for p in parts if fragment(p)]
        if broken:
            add('summary','block','残句，缺主语：'+broken[0][:45])
        if len(parts)>2 and _repeat([p.split()[0].lower().strip(',') for p in parts if p.split()[0].lower() not in ('the','this','its','it','a','an')],3):
            add('summary','hint','多句以同一个词开头')
    highs=[k for k in ('h1','h2','h3') if values.get(k)]
    owned={k:topics(values[k]) for k in highs}
    for i,k in enumerate(highs):
        for other in highs[:i]:
            shared=(owned[k]&owned[other])-{'finish','room','material','install','door style','stored items','width'}
            if shared or similar(values[k],values[other]):
                add(k,'block',f'与 {other.upper()} 重复'+('：'+'、'.join(sorted(shared)) if shared else ''))
    if len(highs)==3:
        points=set().union(*owned.values())
        if len(points)<5:
            add(min(highs,key=lambda k:(len(owned[k]),k)),'hint',f'三条 Highlight 只识别到 {len(points)} 个信息点，应为 5–6 个')
        if _repeat([values[k].split()[0].lower() for k in highs],2):
            add(highs[-1],'hint','Highlight 开头用词重复')
    bullets=[k for k in values if k.startswith('bullet') and values.get(k)]
    labels={}
    for i,k in enumerate(bullets):
        label,_,rest=values[k].partition(':')
        if not rest or len(label)>32:
            add(k,'block','缺少短标题')
        else:
            name=label.strip().lower()
            if name in labels:
                add(k,'block','短标题与 '+labels[name]+' 重复：'+label.strip())
            labels.setdefault(name,k)
        for other in bullets[:i]:
            if similar(body(k,values[k]),body(other,values[other])):
                add(k,'block','与 '+other+' 含义重复')
            elif (a:=topics(body(k,values[k]))) and a==topics(body(other,values[other])):
                add(k,'hint','与 '+other+' 主题接近')
    openers=[body(k,values[k]).split()[0].lower() for k in bullets if body(k,values[k]).split()]
    if len(openers)>3:
        for word in {w for w in openers if openers.count(w)>=3 and w not in ('the','a','an','this','two','one')}:
            k=[k for k in bullets if body(k,values[k]).lower().startswith(word)][-1]
            add(k,'hint','多条卖点以 '+word.capitalize()+' 开头')
    return {k:v for k,v in issues.items() if v}


def _repeat(items,times):
    return any(items.count(x)>=times for x in items)


def text_of(entries,levels=('block','reason')):
    return '、'.join(m for level,m in entries if level in levels)


def score(issues):
    return sum(RANK[level] for entries in issues.values() for level,_ in entries)
