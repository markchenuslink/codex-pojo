"""Select a bounded set of existing listing routes by missing monitored items."""
from collections import Counter
import re

PAGE_LIMIT = 3


def by_width(titles, routes, limit, seen=()):
    counts=Counter()
    for title in titles:
        match=re.search(r'(?<![\d.])(\d{2})(?:\.0+)?[ -]*(?:in\b|inch\b|")',title or '',re.I)
        if match: counts[int(match[1])]+=1
    return [routes[w] for w in sorted(routes,key=lambda w:(-counts[w],w))
            if counts[w] and routes[w] not in seen][:max(0,limit)]
