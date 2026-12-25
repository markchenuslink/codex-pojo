import {test} from 'node:test'
import assert from 'node:assert/strict'
import {candidate,compareCandidates} from './src/candidate.ts'
const offer={sku:'A',score:80,unknown:['柜色'],profit:{profit:70}}
const item=(market={},metrics={},id='1')=>candidate({id,price:200,samples:[],
  market:{offers:[offer],state:'可做',pressure:'竞争较低',similar:1,...market},metrics:{stage:'积累中',daily:1,...metrics}})
test('分组只看后端状态和竞争结论',()=>{
 assert.equal(item().group,0)
 assert.equal(item({state:'待核图'}).group,1)
 for(const state of ['无利润','库存不足','规格不足'])assert.equal(item({state}).group,2)
 assert.equal(item({pressure:'竞争偏高'}).group,2)
 assert.equal(item({state:'无货源',offers:[]}).group,3)
})
test('增长已确认的排在前面，其次看日均评论和利润',()=>{
 const sorted=[item({},{},'c'),item({},{daily:2},'b'),item({},{stage:'已确认',daily:.5},'a'),item({state:'无货源',offers:[]},{stage:'已确认'},'d')].sort(compareCandidates)
 assert.deepEqual(sorted.map(x=>x.row.id),['a','b','c','d'])
})
test('保留后端给出的货源顺序和利润',()=>{
 const x=item({offers:[offer,{...offer,sku:'B',score:99,profit:{profit:500}}]})
 assert.equal(x.best.sku,'A');assert.equal(x.profit,70)
 assert.equal(item({offers:[]}).profit,null)
})
