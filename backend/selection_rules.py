"""Transparent provisional matching; does not infer sales or call a model."""
import json
import re
from collections import defaultdict
from sqlalchemy import select
from backend.vanities import enrich


def build_candidates(session, category, capture_class, product_class):
    captures = session.scalars(select(capture_class).where(capture_class.giga_category == category).order_by(capture_class.id)).all()
    groups = defaultdict(list)
    for run in captures:
        for item in json.loads(run.data):
            if item.get('product_id'):
                groups[(run.url, str(item['product_id']))].append((run, item))
    suppliers = session.scalars(select(product_class).where(product_class.category == category)).all()
    giga = enrich([{'sku': p.sku, 'name': p.name, 'seller': p.seller, 'price': p.price, 'stock': p.stock} for p in suppliers])
    indexes = defaultdict(list)
    for item in giga:
        width = item['vanity_attributes']['width_in']
        name = (item.get('name') or '').lower()
        # GIGA category labels may contain separate basins and vanity tops.
        cabinet = re.search(r'\b(?:bath(?:room)?\s+vanit(?:y|ies)|vanity\s+(?:cabinet|set))\b', name)
        standalone_top = re.search(r'\bvanity\s+tops?\b', name) and not re.search(r'\b(?:cabinet|with\s+vanity)\b', name)
        if width and cabinet and not standalone_top: indexes[width['value']].append(item)
    results = []
    for (source_url, product_id), observations in groups.items():
        run, hd = observations[-1]
        if not hd.get('title'): continue
        source = enrich([hd])[0]
        width = source['vanity_attributes']['width_in']
        if not width: continue
        candidates = indexes.get(width['value'], [])
        if not candidates: continue
        words = set(re.findall(r'[a-z]+', hd['title'].lower())) - {'bathroom','vanity','with','the','and','single','sink','bath','freestanding'}
        def score(g):
            tokens = set(re.findall(r'[a-z]+', (g.get('name') or '').lower()))
            return len(words & tokens)
        ordered = sorted(candidates, key=score, reverse=True)[:3]
        review_delta = None
        if len(observations) >= 2:
            first = observations[0][1].get('reviews'); last = hd.get('reviews')
            if isinstance(first, int) and isinstance(last, int): review_delta = last - first
        results.append({'competitor': {'product_id': product_id, 'title': hd['title'], 'url': hd.get('url'), 'price': hd.get('price'),
                        'reviews': hd.get('reviews'), 'capture_status': run.status, 'capture_id': run.id,
                        'review_delta': review_delta, 'observations': len(observations),
                        'first_capture': observations[0][0].created_at, 'last_capture': run.created_at, 'source_url': source_url},
                        'matches': [{'sku': x['sku'], 'name': x['name'], 'price': x['price'], 'stock': x['stock'],
                                     'width_in': width['value'], 'shared_title_words': score(x)} for x in ordered]})
    results.sort(key=lambda x: (x['competitor']['review_delta'] is not None, x['competitor']['review_delta'] or 0), reverse=True)
    return {'mode':'rules', 'message':'规则候选，尚未连接 AI；同宽和标题词仅供人工核实。评论变化不代表销量，变体可能共享评论。',
            'items':results[:100], 'total':len(results)}
