import {test} from 'node:test'
import assert from 'node:assert/strict'
import {candidate,compareCandidates} from './src/candidate.ts'
const offer={cost:150,score:80,differences:[],stock:10}
const item=(offers=[offer],days=2)=>candidate({price:200,samples:[],market:{offers,pressure:'竞争较低',similar:1},metrics:{days,delta:0,gain:0,approved:false}})
test('优先核对不等于动销达标，监测不足继续观察',()=>{
 assert.equal(item().group,0)
 assert.equal(item(undefined,1).group,1)
 assert.equal(item([{...offer,score:79}]).group,1)
})
test('存在差异或非正价差时暂缓，无货源放在最后',()=>{
 for(const x of [{differences:['颜色']},{cost:200},{cost:null}])assert.equal(item([{...offer,...x}]).group,2)
 assert.equal(item([]).group,3)
 assert.ok(compareCandidates(item(),item([]))<0)
})
test('高分但倒挂的货源不覆盖可比货源，保留原顺序',()=>{
 const offers=[{...offer,cost:210,score:100},offer]
 assert.equal(item(offers).spread,50)
 assert.equal(offers[0].cost,210)
})
