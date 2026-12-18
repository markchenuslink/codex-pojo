export const groups = ['优先核对','继续观察','暂缓对标','暂无货源'] as const
export function candidate(row:any){
  const price=row.samples[0]?.price??row.price
  const gap=(p:any)=>price>0 && p.cost>0 ? Math.round((price-p.cost)*100)/100 : null
  // Compare only returned offers. Do not override backend selection or admission.
  const offers=[...row.market.offers].sort((a,b)=>
    Number((gap(b)??0)>0)-Number((gap(a)??0)>0) ||
    a.differences.length-b.differences.length || b.score-a.score ||
    (gap(b)??-Infinity)-(gap(a)??-Infinity) || b.stock-a.stock)
  const best=offers[0], spread=best?gap(best):null
  const m=row.metrics, pressure=row.market.pressure
  let group=1, reason='规格匹配偏弱'
  if(!best){group=3;reason='暂无可信匹配'}
  else if(pressure!=='竞争较低'){group=2;reason=pressure}
  else if(spread===null){group=2;reason='缺少有效价格'}
  else if(spread<=0){group=2;reason='供货价不低于售价'}
  else if(best.differences.length){group=2;reason='存在规格差异'}
  else if(m.days<2)reason='待补监测数据'
  else if(m.delta<0 || m.gain<0)reason='评论或评分回落'
  else if(best.score>=80){
    group=0
    reason=m.approved?'动销达标，核对实物':'高匹配 · 竞争较低'
  }else if(m.delta>0)reason='评论增加，需核规格'
  return {row,price,offers,best,spread,group,reason}
}
export type Candidate=ReturnType<typeof candidate>
export function compareCandidates(a:Candidate,b:Candidate){
  return a.group-b.group || Number(b.row.metrics.approved)-Number(a.row.metrics.approved) ||
    (b.row.metrics.delta??-Infinity)-(a.row.metrics.delta??-Infinity) ||
    (b.best?.score??0)-(a.best?.score??0) || b.row.metrics.days-a.row.metrics.days ||
    a.row.market.similar-b.row.market.similar || (b.spread??-Infinity)-(a.spread??-Infinity) ||
    String(a.row.id).localeCompare(String(b.row.id))
}
