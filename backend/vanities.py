"""Bathroom vanity fields inferred only from observable listing titles."""
import re
from collections import defaultdict

FIELDS = {
    'width_in': '整体宽度（英寸）', 'depth_in': '整体深度（英寸）', 'height_in': '整体高度（英寸）',
    'cabinet_color': '柜体颜色', 'cabinet_material': '柜体材质', 'mounting': '安装方式',
    'top_included': '是否带台面', 'top_color': '台面颜色', 'top_material': '台面材质',
    'sink_count': '盆数', 'sink_type': '盆安装方式', 'sink_location': '盆位置',
    'faucet_hole_spacing': '龙头孔距', 'faucet_included': '是否含龙头',
    'drawers': '抽屉数', 'doors': '柜门数', 'assembly': '组装状态',
    'backsplash_included': '是否含挡水板', 'mirror_included': '是否含镜子',
    'hardware_finish': '五金颜色', 'features': '功能特性'
}
COLORS = ('gray blue', 'weathered tan', 'dark walnut', 'warm walnut', 'pearl gray', 'navy blue', 'light oak', 'white', 'black', 'gray', 'grey', 'blue', 'green', 'oak', 'walnut')
COLOR_RE = re.compile(r'\b(' + '|'.join(re.escape(c) for c in COLORS) + r')\b', re.I)

def enrich(records):
    """Return observations and conservative candidate groups, never confirmed variants."""
    groups = defaultdict(list)
    output = []
    for record in records:
        item = dict(record)
        title = re.sub('[\\u200b-\\u200d\\ufeff]', '', str(item.get('title') or item.get('name') or ''))
        observations = {key: None for key in FIELDS}
        def put(key, value, raw):
            observations[key] = {'value': value, 'raw': raw, 'source': 'title', 'status': 'inferred'}
        width = re.search(r'\b(\d+(?:\.\d+)?)\s*(?:-?inch(?:es)?\b|in\b\.?|[\"″])', title, re.I)
        if width: put('width_in', float(width.group(1)), width.group())
        sink = re.search(r'\b(single|double)\s+sink\b', title, re.I)
        if sink: put('sink_count', 1 if sink.group(1).lower() == 'single' else 2, sink.group())
        mounting = re.search(r'\b(freestanding|wall[- ]mounted|floating)\b', title, re.I)
        if mounting: put('mounting', mounting.group().lower(), mounting.group())
        # Only consider a single unambiguous color before the top description.
        cabinet_part, sep, rest = title.partition(' with ')
        matches = list(COLOR_RE.finditer(cabinet_part))
        if not matches:
            trailing = re.search(r',\s*(' + '|'.join(re.escape(c) for c in COLORS) + r')[.\s]*$', title, re.I)
            if trailing:
                cabinet_part, sep, rest = title, '', ''
                matches = list(COLOR_RE.finditer(cabinet_part))
        if len(matches) == 1:
            color = matches[0]
            put('cabinet_color', color.group().lower(), color.group())
            brand = str(item.get('brand') or item.get('seller') or '').strip().lower()
            normalized = (cabinet_part[:color.start()] + '{color}' + cabinet_part[color.end():] + (sep + rest if sep else '')).lower()
            normalized = re.sub(r'\s+', ' ', normalized).strip()
            if brand and width and normalized:
                groups[(brand, normalized)].append((len(output), color.group().lower()))
        item['vanity_attributes'] = observations
        item['variant_candidates'] = []
        output.append(item)
    for members in groups.values():
        if len({color for _, color in members}) < 2: continue
        for index, color in members:
            output[index]['variant_candidates'] = [
                {'id': str(output[other].get('product_id') or output[other].get('sku')), 'color': other_color,
                 'status': 'candidate', 'evidence': 'same brand/seller and title after color substitution; requires review'}
                for other, other_color in members if other != index and other_color != color]
    return output
