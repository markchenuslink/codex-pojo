"""Corpus-trained TF-IDF similarity with explicit vanity compatibility checks."""
from collections import Counter, defaultdict
from math import log, sqrt
import re


def features(title):
    title = re.sub('[\u200b-\u200d\ufeff]', '', (title or '').lower()).replace('grey','gray')
    width = re.search(r'\b(\d+(?:\.\d+)?)\s*(?:-?inch(?:es)?\b|in\b|["″])',title)
    size = round(float(width[1])) if width else None
    cabinet = title.partition(' with ')[0]
    terms = {}
    for key, pattern, text in [
        ('sink',r'\b(single|double)\s+(?:sink|basin)',title),
        ('mount',r'\b(free[ -]?standing|wall[ -]?mounted|floating)\b',title),
        ('color',r'\b(natural oak|oak|walnut|black|white|gray|blue|green|brown|navy|beige|espresso)\b',cabinet),
        ('material',r'\b(quartz|marble|granite|ceramic|resin|acrylic|porcelain|stone)\b',title),
        ('style',r'\b(shaker|modern|farmhouse|rustic|traditional|fluted|transitional)\b',title),
    ]:
        match = re.search(pattern,text)
        if match: terms[key] = match[1]
    if 'mount' in terms: terms['mount']='floor' if terms['mount'].startswith('free') else 'wall'
    if re.search(r'no top|without (?:a )?top|cabinet only|base only',title): terms['top']='no'
    elif re.search(r'\btop\b',title): terms['top']='yes'
    if re.search(r'\bside cabinet|\bvanity tops?\b(?!.*\bvanity\b)',title) and not re.search(r'\bvanity with\b',title):
        size = None
    tokens = {k+'='+v for k,v in terms.items()}
    for token in re.findall(r'\b(?:drawer|door|undermount|vessel|mirror|backsplash|frameless|integrated|soft.close|open shelf)\b',title):
        tokens.add(token)
    return size,terms,tokens


def competition(latest,rules):
    groups = defaultdict(list)
    docs = {}
    freq = Counter()
    for pid,x in latest.items():
        width,attrs,tokens=features(x.get('title'))
        if not width: continue
        groups[width].append(pid)
        docs[pid]=(width,attrs,tokens)
        freq.update(tokens)
    idf = {t:1+log((len(docs)+1)/(n+1)) for t,n in freq.items()}
    vec = {}
    for pid,(_,_,tokens) in docs.items():
        norm=sqrt(sum(idf[t]**2 for t in tokens)) or 1
        vec[pid]={t:idf[t]/norm for t in tokens}

    def compare(pid):
        base = latest.get(pid,{})
        width,attrs,_=docs.get(pid,(None,{},None))
        price=base.get('price')
        peers,brands,hits = 0,set(),[]
        uncertain = 0
        missing=0
        if width and price and price>0:
            for w in range(width-1,width+2):
                for other in groups[w]:
                    if other==pid: continue
                    item=latest[other]
                    _,a,_=docs[other]
                    if any(k in attrs and k in a and attrs[k]!=a[k] for k in ('mount','sink','top')): continue
                    p=item.get('price')
                    if p and p>0 and abs(p-price)>price*rules.band/100: continue
                    similarity=round(sum(v*vec[other].get(t,0) for t,v in vec[pid].items())*100,1)
                    if not p or p<=0 or len(a)<2:
                        missing+=1
                        uncertain+=int(similarity>=rules.similarity)
                        continue
                    peers+=1
                    if item.get('brand'): brands.add(item['brand'].lower().strip())
                    hits.append(dict(product_id=other,similarity=similarity,
                                     **{k:item.get(k) for k in ('brand','title','price','url','image_url')}))
        hits.sort(key=lambda x:(-x['similarity'],x['product_id']))
        similar=sum(x['similarity']>=rules.similarity for x in hits)
        reliable=bool(width and len(attrs)>=2 and peers>=rules.min_peers and len(brands)>=3 and missing<=peers and not (similar<=rules.max_similar<similar+uncertain))
        pressure = '样本不足' if not reliable else '相似款少' if similar<=rules.max_similar else '相似款多'
        return dict(peers=peers,brands=len(brands),similar=similar,uncertain=uncertain,examples=hits[:8],pressure=pressure,
                    missing_peers=missing,covered=reliable,width=width)
    return compare
