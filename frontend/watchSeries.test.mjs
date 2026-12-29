import test from 'node:test'
import assert from 'node:assert/strict'
import {calendar,series} from './src/components/watchSeries.ts'
for(const n of [7,14,30])test('监测趋势跨年、缺测与恒定值 '+n,()=>{
 const data=calendar(['2027-01-02','2026-12-31'].map((day,i)=>({day,price:100+i,rating:4,reviews:0})),n,new Date(2027,0,2))
 assert.equal(data.length,n)
 assert.equal(data.at(-3).day,'2026-12-31')
 assert.deepEqual(series(data,'price').slice(-3).map(p=>p?.y),[15,undefined,85])
 assert.equal(series(data,'rating').at(-1).y,50)
 assert.equal(series(data,'reviews').at(-1).value,0)
})
