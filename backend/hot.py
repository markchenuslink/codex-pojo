"""Shared rules for picking copyable best sellers. No page access in this module."""
import re
from urllib.parse import urlsplit

from backend.market_scope import DEFAULT, category

YOUNG = 50  # 评论少于此数按新品看待，不与老品比总量
HOUSE_BRANDS = {
    'glacier bay','home decorators collection','hampton bay','stylewell','husky','hdx','everbilt','lifeproof',
    'allen + roth','allen and roth','allen roth','style selections','project source','origin 21','kobalt',
    'stainmaster','harbor breeze',
}
BUNDLE = re.compile(r'\b(toilets?|shower (?:pan|door|base|kit)s?|bathtubs?)\b',re.I)
SIZE = re.compile(r'(?<![\d.])(\d{2,3}(?:\.\d+)?)\s*-?\s*(?:in(?:ch(?:es)?)?\b|["″])',re.I)


def pid_of(item): return str(item.get('product_id') or item.get('id') or '')


def title_of(item): return re.sub('[\u200b-\u200d\ufeff]','',item.get('title') or '')


def slug_of(item):
    parts = [p for p in urlsplit(item.get('url') or '').path.split('/') if p]
    return parts[1].replace('-',' ').lower() if len(parts)>2 else ''


def brand_of(item):
    """Cards sometimes omit the brand; the product link still starts with it."""
    if item.get('brand'): return item['brand'].strip().lower()
    lead,tail = re.split(r'\d',slug_of(item),maxsplit=1)[0].strip(),series_of(dict(item,brand=''))
    return lead[:-len(tail)].strip() if tail and lead.endswith(tail) else lead


def series_of(item):
    """Words before the first number, without the brand: 'Cambridge 72 in.' -> 'cambridge'."""
    text = title_of(item).lower()
    brand = (item.get('brand') or '').strip().lower()
    if brand and text.startswith(brand): text = text[len(brand):]
    return ' '.join(re.findall(r'[a-z]+',re.split(r'\d',text,maxsplit=1)[0]))


def width_of(item):
    m = SIZE.search(title_of(item)) or SIZE.search(slug_of(item))
    return round(float(m[1])) if m else None


def topless(item): return bool(re.search(r'without (?:a )?top',title_of(item),re.I))


def is_house(item):
    brand,slug = brand_of(item),slug_of(item)
    return brand in HOUSE_BRANDS or any(slug.startswith(b+' ') for b in HOUSE_BRANDS)


def same_family(a,b):
    """Colours share reviews, and series often do across sizes. Watch one listing per design."""
    if brand_of(a)!=brand_of(b): return False
    x,y = a.get('reviews') or 0,b.get('reviews') or 0
    if series_of(a) and series_of(a)==series_of(b):
        return (width_of(a)==width_of(b) and topless(a)==topless(b)) or abs(x-y)<=max(x,y)*.05
    return x==y and a.get('rating')==b.get('rating')


def monthly_reviews(item,now):
    """Lifetime pace from the marketplace start date. An estimate: batches share dates."""
    start = item.get('listed_at')
    if not isinstance(start,(int,float)) or not 0<start<now or item.get('reviews') is None: return None
    return round(item['reviews']/max(1,(now-start)/2629800),1)


def candidates(found,known,min_rating,min_reviews,valid):
    """Rated, reviewed, single products from outside brands; one per family."""
    chosen = []
    for item in sorted(found,key=lambda p:(-(p.get('pace') or 0),-(p.get('reviews') or 0))):
        if not valid(item) or item['rating']<min_rating or item['reviews']<min_reviews: continue
        if is_house(item) or category()==DEFAULT and BUNDLE.search(title_of(item)): continue
        if any(same_family(item,other) for other in known+chosen): continue
        chosen.append(item)
    return chosen


def rising(found,known,earlier,rules,valid):
    """Young listings with few reviews that are clearly growing. Best-seller order alone favours old products."""
    ranked = []
    for item in found:
        if not valid(item) or item['rating']<rules.rating or not rules.new_reviews<=item['reviews']<YOUNG: continue
        before = earlier.get(pid_of(item))
        gained = item['reviews']-before if before is not None else 0
        pace = item.get('pace') or 0
        if gained<2 and pace<2: continue
        ranked.append((gained/max(1,before or item['reviews']),pace,item))
    ranked.sort(key=lambda x:(-x[0],-x[1],pid_of(x[2])))
    return candidates([x[2] for x in ranked],known,rules.rating,rules.new_reviews,valid)[:rules.new_slots]


def shrunk(count,previous):
    """A page set much smaller than last time is probably incomplete, not a market change."""
    return bool(previous and count<previous*.7)
