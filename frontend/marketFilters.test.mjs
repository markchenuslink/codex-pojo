import {test} from 'node:test'
import assert from 'node:assert/strict'
import {compareBy,inRanges,removeMembers} from './src/marketFilters.ts'

test('筛选支持边界、负值和缺失数据',()=>{
 const ranges={price:{max:100},'metrics.delta':{min:-1,max:0}}
 assert.ok(inRanges({price:100,metrics:{delta:-1}},ranges))
 assert.ok(inRanges({price:0,metrics:{delta:0}},ranges))
 assert.ok(!inRanges({price:90,metrics:{delta:null}},ranges))
 assert.ok(!inRanges({price:101,metrics:{delta:0}},ranges))
})
test('先对全量排序再分页，空值始终最后',()=>{
 const rows=[null,...Array.from({length:45},(_,i)=>i)].map(reviews=>({delta:{reviews}}))
 for(const asc of [true,false]){
   const all=[...rows].sort((a,b)=>compareBy(a,b,'delta.reviews',asc))
   assert.equal(all.at(-1).delta.reviews,null)
   assert.equal(all.slice(0,20)[0].delta.reviews,asc?0:44)
   assert.equal(all[20].delta.reviews,asc?20:24)
 }
})
test('批量移除不重复，单项失败保留重试且继续处理',async()=>{
 const seen=[]
 let count=0
 const failed=await removeMembers(['a','b','a','c'],async id=>{
   seen.push(id)
   if(id==='b')throw Error('模拟超时')
 },()=>count++)
 assert.deepEqual(seen,['a','b','c'])
 assert.equal(count,3)
 assert.deepEqual(failed,['b'])
 assert.deepEqual(await removeMembers(failed,async()=>{},()=>{}),[])
})
