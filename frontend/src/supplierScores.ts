import {ref,computed} from 'vue'
import {api} from './api'

export const cached=ref(false)
export const report=ref<{items:any[],times:string[],unknown:number}>({items:[],times:[],unknown:0})
export const suppliersByName=computed(()=>new Map(report.value.items.map(row=>[row.name,row])))
export function points(row:any) {
  return row?.composite==null?'—':(row.upper?'<':'')+row.composite.toFixed(1)
}
export function scoreHint(r:any){
  if(!r) return '暂无供应商数据'
  const giga=r.score?.toFixed(2)??(r.label==='<60'?'<60':'暂无评分')
  return [r.name,'GIGA '+giga,r.days?'活跃度 '+r.activity?.toFixed(1)+' · 可比 '+r.days+' 天':'暂无连续两日数据',r.upper?'仅显示综合分上限':''].filter(Boolean).join(' · ')
}
let pending:Promise<void>|undefined
export function readReport(){
  pending??=read().finally(()=>{pending=undefined})
  return pending
}
async function read(){
  let data=(await api.get('/suppliers')).data
  cached.value=Array.isArray(data)
  if(cached.value){
    if(!import.meta.env.DEV) throw Error('Backend update required')
    const response=await fetch('/supplier-report.local',{cache:'no-store'})
    data=JSON.parse(await response.text())
  }
  if(!Array.isArray(data.items)) throw Error('Missing supplier report')
  report.value=data
}
