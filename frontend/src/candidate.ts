export const groups = ['可以推进','待核图','暂不合适','暂无货源'] as const
export const profitOf=(p:any):number|null=>p?.profit?.profit??null
// 状态、利润和货源顺序都由后端规则给出，这里只负责分组和说明。
export function candidate(row:any){
  const price=row.samples[0]?.price??row.price
  const offers=row.market.offers, best=offers[0]
  const {state,pressure}=row.market, m=row.metrics
  const blocked=['竞争偏高','规格不足'].includes(pressure)
  let group=2, reason=state
  if(state==='无货源'){group=3;reason='可让 AI 找货源'}
  else if(state==='库存不足')reason='有匹配货源，但库存低于下限'
  else if(state==='规格不足')reason='标题没有写清规格'
  else if(state==='无利润')reason='扣除运费和平台费后不赚钱'
  else if(blocked)reason=pressure
  else if(state==='待核图'){group=1;reason='标题未写明'+(best?.unknown.join('、')||'关键规格')}
  else if(state==='可做'){group=0;reason=m.approved?'增长已确认，等待人工确认':m.screened?'初筛通过，继续观察':'有货源有利润，继续积累数据'}
  return {row,price,offers,best,profit:profitOf(best),group,reason}
}
export type Candidate=ReturnType<typeof candidate>
const stages=['已确认','初筛通过','积累中','初筛未过']
export function compareCandidates(a:Candidate,b:Candidate){
  return a.group-b.group || stages.indexOf(a.row.metrics.stage)-stages.indexOf(b.row.metrics.stage) ||
    (b.row.metrics.daily??-Infinity)-(a.row.metrics.daily??-Infinity) ||
    (b.profit??-Infinity)-(a.profit??-Infinity) || (b.best?.score??0)-(a.best?.score??0) ||
    a.row.market.similar-b.row.market.similar || String(a.row.id).localeCompare(String(b.row.id))
}
