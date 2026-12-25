"""The selection library: every collected best seller on one list, with where it stands and what to do next."""
from collections import Counter, defaultdict
import json
import time

from fastapi import APIRouter

from backend import agent, agent_store as store, agent_tasks as tasks, funnel, lowes_selection as selection

router = APIRouter(prefix='/api/agent')
STAGES = ('待确认','观察中','待核图','已采纳','缺货源','不合适')
STATES = ('可做','待核图','无货源','无利润','库存不足','规格不足')
CAP = 300        # 缺货源和不合适只返回评论最多的一部分，数量仍按全部统计
FRESH = 30


def place(state,offer,metrics,pressure,advice,admitted,rules,monitored):
    """(stage, next step). Hard rules decide the stage; AI advice only moves a product up for confirmation."""
    if advice and advice['status']=='采纳': return '已采纳','安排上架，之后导入销量核对效果'
    if advice and advice['status']=='否决': return '不合适','你已否决'
    if state in ('无货源','规格不足'): return '缺货源','让 AI 找货源，或手动指定云仓 SKU'
    if state=='库存不足': return '缺货源','等云仓补货'
    if state=='无利润' or not offer: return '不合适','不赚钱，除非运费或货价能降'
    if pressure=='竞争偏高': return '不合适','同类在售太多，先不做'
    if offer['needs_check']: return '待核图','看图判断是不是同款：'+('、'.join(offer.get('unknown') or []) or '外观')+'没写清'
    if admitted or metrics and metrics['approved']:
        return '待确认','观察达标，决定是否上架' if advice else '观察达标，等 AI 写投入建议'
    if advice and advice['decision'] in ('小批试销','投入'): return '待确认','AI 建议'+advice['decision']+'，等你决定'
    if not monitored: return '观察中','有货源有利润，还没加入监测'
    look = '' if offer.get('verdict') else '，图片还没核对'
    if metrics['screened']: return '观察中',f"初筛已过，再观察 {max(1,rules.decide_days-metrics['span'])} 天可定品"+look
    if metrics['days']<5: return '观察中',f"再采 {5-metrics['days']} 天出初筛结果"+look
    return '观察中','初筛未过：'+metrics['reason']


def row_of(source,item,market,metrics,samples,advice,note,verdicts,admitted=None,monitored=True):
    offer = market.get('offer')
    stage,step = place(market['state'],offer,metrics,market.get('pressure'),advice,admitted,source.rules,monitored)
    return dict({k:item.get(k) for k in ('id','title','url','image','price','rating','reviews','brand')},platform=source.platform,category=source.category,
        key=f"{source.platform}|{source.category}|{item['id']}",stage=stage,next=step,state=market['state'],label=market.get('label') or '',why=market.get('why'),
        pressure=market.get('pressure'),peers=market.get('peers'),similar=market.get('similar'),examples=market.get('examples') or [],offer=offer,
        others=market.get('others') or [],metrics=metrics,samples=samples,need=source.rules.decide_days,advice=advice,note=note,verdicts=verdicts,
        monitored=monitored,admitted=admitted)


def build():
    advice,verdicts = {},{p:defaultdict(list) for p in agent.PORTS}
    for r in tasks.advice_rows():
        key = (r['platform'],r['category'],r['pid'])
        body = json.loads(r['body'])
        found = dict(sku=r['sku'],decision=r['decision'],status=r['status'],day=r['day'],**{k:body.get(k) for k in ('headline','reasons','risks','plan','unverified')})
        # 同一商品有多条建议时，人已决定的优先
        if key not in advice or advice[key]['status']=='待确认' and found['status']!='待确认': advice[key] = found
    for p in verdicts:
        for (pid,sku),v in store.verdicts(p).items():
            verdicts[p][pid].append(dict(sku=sku,verdict=v['verdict'],reason=v['reason'],source=v['source']))
    rows,failed = [],[]
    for source in agent.sources():
        try:
            with source.scoped():
                source.load()
                known = {x['id']:x for x in funnel.leads(source.platform,source.category,STATES)}
                seen = set()
                for r in source.items+source.admitted:
                    seen.add(r['id'])
                    m = r['market']
                    offers = [{k:o.get(k) for k in (*funnel.OFFER,'trend','on_sale')} for o in m['offers']]
                    rows.append(row_of(source,r,dict(m,offer=offers[0] if offers else None,others=offers[1:]),r['metrics'],r['samples'],
                        advice.get((source.platform,source.category,r['id'])),known.get(r['id'],{}).get('note',''),verdicts[source.platform].get(r['id'],[]),r.get('admitted')))
                for x in known.values():
                    if x['id'] in seen: continue
                    result = source.market.evaluate(x,source.rules,x)       # 库存、费用或看图结论可能变了，按现在的重算
                    offers = [{k:o.get(k) for k in (*funnel.OFFER,'trend','on_sale')} for o in result['offers']]
                    rows.append(row_of(source,x,dict(result,offer=offers[0] if offers else None,others=offers[1:]),None,[],
                        advice.get((source.platform,source.category,x['id'])),x['note'],verdicts[source.platform].get(x['id'],[]),None,False))
        except Exception as exc:
            agent.logging.exception('选品库读取失败 %s %s',source.platform,source.category)
            failed.append(f'{agent.NAMES[source.platform]} · {source.category}（{type(exc).__name__}）')
    return rows,failed


def summary(rows):
    """How many products survive each check. Each step counts only products that passed the previous one."""
    steps = [('采到的热款',lambda r:True),('云仓有货源',lambda r:r['state'] in ('可做','待核图','无利润')),('有利润',lambda r:r['state'] in ('可做','待核图')),
             ('看图是同款',lambda r:bool(r['offer'] and (r['offer'].get('verdict') or {}).get('verdict') in ('同款','相似款'))),
             ('初筛通过',lambda r:bool(r['metrics'] and r['metrics']['screened'])),('可以定品',lambda r:bool(r['metrics'] and r['metrics']['approved']))]
    out,left = [],rows
    for name,test in steps:
        left = [r for r in left if test(r)]
        out.append(dict(name=name,count=len(left)))
    return out


def gaps(rows,limit=12):
    """Sizes and styles that sell on the platforms but are missing in GIGA: a shopping list for new suppliers."""
    groups = defaultdict(list)
    for r in rows:
        if r['state']=='无货源' and r['label'] and r['why'] and r['why']['code'] not in ('规格不足',): groups[(r['category'],r['label'])].append(r)
    out = [dict(category=c,label=label,count=len(found),reviews=sum(r['reviews'] or 0 for r in found),
                price=sorted(r['price'] or 0 for r in found)[len(found)//2],reason=Counter(r['why']['code'] for r in found).most_common(1)[0][0],
                example=dict(title=found[0]['title'],url=found[0]['url'])) for (c,label),found in groups.items()]
    return sorted(out,key=lambda g:(-g['count'],-g['reviews']))[:limit]


@router.get('/library')
def read_library(fresh:bool=False):
    cached = agent._cache.get('library')
    if cached and not fresh and time.monotonic()-cached[0]<FRESH: return cached[1]
    rows,failed = build()
    counts = Counter(r['stage'] for r in rows)
    reasons = {s:Counter((r['why'] or {}).get('code') or r['pressure'] if r['next']!='你已否决' else '已否决' for r in rows if r['stage']==s) for s in ('缺货源','不合适')}
    def order(r):
        money = ((r['offer'] or {}).get('profit') or {}).get('profit')
        if r['stage'] in ('缺货源','不合适'): return -(r['reviews'] or 0),
        return -((r['metrics'] or {}).get('span') or 0),-(money if money is not None else -1e9)
    kept = []
    for s in STAGES:
        found = sorted((r for r in rows if r['stage']==s),key=order)
        kept += found[:CAP] if s in ('缺货源','不合适') else found
    data = dict(rows=kept,counts={s:counts.get(s,0) for s in STAGES},steps=summary(rows),gaps=gaps(rows),
                reasons={s:c.most_common() for s,c in reasons.items()},failed=failed)
    agent._cache['library'] = (time.monotonic(),data)
    return data
