export type Row=Record<string,any>
export const stages=[
  {key:'待确认',tone:'good',hint:'货源、利润、观察都过了，等你决定做不做'},
  {key:'观察中',tone:'blue',hint:'有货源有利润，正在看评论是不是持续增长'},
  {key:'待核图',tone:'warn',hint:'标题没写清颜色或材质，看一眼图片就能定'},
  {key:'已采纳',tone:'good',hint:'你决定要做的款，安排上架'},
  {key:'缺货源',tone:'mute',hint:'平台在卖，云仓暂时没有合适的货'},
  {key:'不合适',tone:'mute',hint:'不赚钱、竞争太多，或你已否决'},
] as const
export const sorts:Record<string,(r:Row)=>number|null|undefined>={
  '单件利润':r=>r.offer?.profit?.profit,'利润率':r=>r.offer?.profit?.margin,'评论数':r=>r.reviews,
  '日均新增评论':r=>r.metrics?.daily,'观察天数':r=>r.metrics?.span,'云仓库存':r=>r.offer?.stock,
}
export const reasonOf=(r:Row)=>r.next==='你已否决'?'已否决':r.why?.code??r.pressure
export function choose(rows:Row[],f:{stage:string,platform:string,category:string,query:string,reason:string,sort:string}){
  const q=f.query.trim().toLowerCase()
  const found=rows.filter(r=>r.stage===f.stage&&(!f.platform||r.platform===f.platform)&&(!f.category||r.category===f.category)
    &&(!f.reason||reasonOf(r)===f.reason)
    &&(!q||[r.id,r.title,r.label,r.offer?.sku,r.offer?.name].join(' ').toLowerCase().includes(q)))
  const by=sorts[f.sort]
  return by?found.sort((a,b)=>(by(b)??-Infinity)-(by(a)??-Infinity)):found
}
// 先打开最需要人处理的一栏
export const firstStage=(counts:Record<string,number>)=>['待确认','待核图','观察中','已采纳','缺货源','不合适'].find(s=>counts[s])??'待确认'
export const money=(n:any)=>n==null?'—':(n<0?'−$':'$')+Math.abs(Number(n)).toFixed(Math.abs(n)>=100?0:2)
export const sourceUrl=(sku:string)=>'https://www.gigab2b.com/index.php?route=product/product&sku='+encodeURIComponent(sku)
