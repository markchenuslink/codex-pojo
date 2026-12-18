<script setup lang="ts">
import { computed, ref, onMounted, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'

import {cached, report as data, points, readReport, scoreHint} from '../supplierScores'
const props = defineProps<{snapshot?:string}>()
const query = ref(''), loading = ref(false), error = ref(''), page = ref(1)
const rows = computed(()=>data.value.items.filter(r=>(r.name+' '+r.code).toLowerCase().includes(query.value.trim().toLowerCase())))
const current = computed(()=>data.value.items.filter(r=>r.count))
const sum = (field:string)=>data.value.items.reduce((s,r)=>s+(r[field]??0),0)
const money = (v:number|null, sign=false)=>v==null?'—':(sign&&v>0?'+':'')+(v/100).toLocaleString('en-US',{style:'currency',currency:'USD'})
const date = (s?:string)=>s?.replace('T',' ')||'—'
const flows=[{key:'gross',name:'增减合计'},{key:'incoming',name:'增库货值'},{key:'outgoing',name:'减库货值'}]
const sorting = ref({prop:'value',order:'descending'})
const sorted = computed(()=>{
  const {prop,order}=sorting.value
  const key=(r:any)=>prop==='gross'?(r.common?r.incoming+r.outgoing:null):prop==='score'&&r.label==='<60'?59.999:r[prop]
  return [...rows.value].sort((a,b)=>key(a)==null?Number(key(b)!=null):key(b)==null?-1:(key(a)-key(b))*(order==='ascending'?1:-1))
})
function sort({prop,order}:any){
  sorting.value=order?{prop,order}:{prop:'value',order:'descending'}
  page.value=1
}
async function load(refresh=false){
  loading.value=true
  error.value=''
  try{
    if(refresh){
      const {data:result}=await api.post('/suppliers/ratings')
      ElMessage.success('已更新 '+result.updated+' 家评分，其余保留原记录')
    }
    await readReport()
    page.value=1
  }catch{
    error.value=refresh?'GIGA 评分更新失败，已保留原记录。':'读取供应商失败，请重试。'
  }finally{loading.value=false}
}
onMounted(()=>load())
watch(()=>props.snapshot,()=>load())
watch(query,()=>page.value=1)
</script>
<template>
<div class="suppliers">
  <el-alert v-if="error" type="error" :title="error" :closable="false"><el-button link @click="load()">重新读取</el-button></el-alert>
  <el-alert type="info" :title="'每天 09:00 采集，页面每分钟检查更新。'+(data.times[1]&&Date.parse(data.times[0]!.slice(0,10))-Date.parse(data.times[1].slice(0,10))>86400000?'最近两期跨越多天，区间增减未计入活跃度。':'')" :closable="false" style="margin-bottom:14px"/>
  <div class="cards">
    <div><span>本期供应商</span><b>{{current.length}}</b>综合分 {{current.filter(r=>r.composite!=null&&!r.upper).length}} 家 · 上限 {{current.filter(r=>r.upper).length}} 家</div>
    <div><span>已估值 SKU</span><b>{{(sum('count')-sum('missing')).toLocaleString()}}</b>缺库存或美元价格 {{sum('missing')}} · 未归属 {{data.unknown}}</div>
    <div><span>收藏夹库存估值</span><b>{{money(sum('count')>sum('missing')?sum('value'):null)}}</b>供应商可用量 × 供货价</div>
    <div><span>同款货值变化</span><b :class="sum('delta')>0?'up':sum('delta')<0?'down':''">{{money(sum('common')?sum('delta'):null,true)}}</b>两期均可估值 {{sum('common').toLocaleString()}} 款</div>
  </div>
  <div class="panel" v-loading="loading">
    <div class="tools">
      <div><h2>供应商明细</h2>上期 {{date(data.times[1])}}　→　本期 {{date(data.times[0])}}</div>
      <el-input v-model="query" clearable placeholder="搜索供应商名称或编码" style="width:230px"/>
      <el-button v-if="cached" @click="load()">读取最新日报</el-button>
      <el-button v-else type="primary" plain @click="load(true)">刷新 GIGA 评分</el-button>
    </div>
    <div class="rule">综合分 = GIGA 评分 × 60% + 库存活跃度 × 40%。近 7 天按可比日的日均增减货值、变动比例分别排名，各占活跃度一半。<br>按上期供货价计算同款库存增减，排除调价和缺测。&lt; 表示上限，— 表示评分或连续快照不足。</div>
    <el-table :data="sorted.slice((page-1)*25,page*25)" row-key="name" @sort-change="sort" empty-text="暂无匹配的供应商">
      <el-table-column type="expand" fixed width="36">
        <template #default="{row:r}">
          <div class="detail">
            <strong>{{scoreHint(r)}}</strong>
            <div v-if="r.days">近 7 天日均增减总额 {{money(Math.round(r.daily))}}　·　变动比例 {{(r.ratio*100).toFixed(2)}}%</div>
            <div v-for="h in r.history" :key="h.day">{{h.day}}　增库 {{money(h.incoming)}}　减库 {{money(h.outgoing)}}　同款货值变化 {{money(h.delta,true)}}　可比 {{h.common}} 款</div>
            <div>评分更新时间 {{date(r.checked)}}　·　上期估值 {{money(r.previous)}}　·　上期缺数据 {{r.previousMissing}} 款</div>
            <div v-if="r.common">同款 {{r.common}} 款　数量影响 {{money(r.stock,true)}}　价格影响 {{money(r.price,true)}}</div>
            <div v-if="data.times.length>1">可估值范围新增 {{r.added}} 款，移出 {{r.lost}} 款，合计影响 {{money(r.coverage,true)}}（含数据缺失或恢复）</div>
          </div>
        </template>
      </el-table-column>
      <el-table-column fixed label="供应商 / 编码" min-width="175"><template #default="{row}"><strong>{{row.name}}</strong><small>{{row.code||'—'}} · {{row.count}} 款<span v-if="row.missing"> · 缺 {{row.missing}}</span></small></template></el-table-column>
      <el-table-column label="综合分 / 100" prop="composite" sortable="custom" width="142" align="right"><template #default="{row}"><el-tooltip :content="scoreHint(row)"><strong class="score">{{points(row)}}</strong></el-tooltip></template></el-table-column>
      <el-table-column label="活跃度" prop="activity" sortable="custom" width="103" align="right"><template #default="{row}">{{row.activity?.toFixed(1)??'—'}}</template></el-table-column>
      <el-table-column label="GIGA 评分" prop="score" sortable="custom" width="128" align="right"><template #default="{row}"><strong class="score">{{row.score?.toFixed(2)??(row.label==='N/A'?'暂无评分':row.label||'—')}}</strong></template></el-table-column>


      <el-table-column label="库存估值 (USD)" prop="value" sortable="custom" min-width="169" align="right"><template #default="{row}">{{money(row.value)}}</template></el-table-column>
      <el-table-column v-for="f in flows" :key="f.key" :label="f.name" :prop="f.key" sortable="custom" min-width="134" align="right"><template #default="{row}">{{money(row.common?(f.key==='gross'?row.incoming+row.outgoing:row[f.key]):null)}}</template></el-table-column>
      <el-table-column label="同款货值变化" prop="delta" sortable="custom" min-width="164" align="right"><template #default="{row}"><span :class="row.delta>0?'up':row.delta<0?'down':''">{{money(row.delta,true)}}</span></template></el-table-column>
    </el-table>
    <div class="pager"><span>共 {{rows.length}} 家，含仅上期出现的供应商。展开行查看变化原因。</span><el-pagination v-model:current-page="page" :total="rows.length" :page-size="25" layout="prev,pager,next"/></div>
  </div>
</div>
</template>
<style scoped>
.suppliers{font-variant-numeric:tabular-nums;color:#65768c;font-size:13px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px;margin-bottom:20px}
.cards>div,.panel{border:1px solid #e2e8f0;border-radius:12px;background:white;padding:20px}
.cards span,strong,h2{color:#20324a}
.cards b{display:block;font-size:clamp(20px,1.55vw,28px);margin:10px 0;color:#142742}
.tools{display:flex;align-items:center;gap:12px;margin-bottom:20px;flex-wrap:wrap}
.tools>div:first-child{margin-right:auto}
h2{font-size:17px;margin:0 0 7px}
small{display:block;color:#73849c}
.rule{padding:10px 14px;background:#f4f7fc;border-radius:8px;line-height:1.8;margin-bottom:12px}
.score{color:#345bd8}
.up{color:#008664!important}.down{color:#c54938!important}
.detail{background:#f5f8fd;padding:14px 36px;line-height:2}
</style>
