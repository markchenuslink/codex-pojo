<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref} from 'vue'
import {ElNotification} from 'element-plus'
import ProductThumbnail from './ProductThumbnail.vue'
import {team} from '../team'
type Batch={ref:string,total:number,received:number,collected:string,indexed_count:number,flagged:number,young:string[],hot:string[],blocked:boolean,sha:string}
type Run={ref:string,started:number,state:string,target:number}
const batches=ref<Batch[]>([]),runs=ref<Run[]>([]),items=ref<any[]>([])
const current=ref<Batch>(),page=ref(1),filter=ref('全部'),query=ref(''),busy=ref(false),open=ref(false),error=ref('')
const dbFilter=ref('')
const dbLabels=['库中未见','指标有差异','指标一致']
const count=(name:string)=>items.value.filter(i=>i.comparison===name).length
const labels:Record<string,string>={price:'售价',reviews:'评论',rating:'评分'}
function source(value:string){
  if(value==='hot_all_4star')return '高评分专区 · 全部宽度'
  if(value==='all_vanities_root')return '浴室柜类目首页'
  const size=/^hot_(\d+)in_4star$/.exec(value)
  return size?'高评分专区 · '+size[1]+' 英寸':'其他列表（见展开详情）'
}
function picture(src:unknown){
  if(typeof src!=='string')return ''
  try{
    const url=new URL(src)
    return url.origin==='https://images.thdstatic.com'&&url.pathname.startsWith('/productImages/')?url.href:''
  }catch{return ''}
}
const stamp=(t:number)=>new Date(t*1000).toLocaleString('zh-CN',{hour12:false})
const checked=ref(0)
const received=computed(()=>batches.value.filter(b=>b.received))
const latest=computed(()=>received.value[0])
const partial=computed(()=>received.value.filter(b=>b.ref.startsWith('partial-')))
const total=(list:Batch[])=>list.reduce((n,b)=>n+b.indexed_count,0)
function kind(ref:string){
  if(ref.startsWith('hd-sku-'))return 'SKU 定向'
  if(ref.startsWith('hd-plugin-'))return '尺寸轮换'
  return ref.startsWith('partial-')?'中断补传':'试采回传'
}
function receipt(b:Batch){
  if(!b.received)return '等待回传'
  if(b.indexed_count!==b.total)return '数量异常 · 请核对'
  return b.blocked?'受限停止 · 已接收':'已回传'
}
const rows=computed(()=>{
  const list=batches.value.map(b=>{
    const job=runs.value.find(r=>r.ref===b.ref)
    return {batch:b,time:job?.started||Date.parse(b.collected)/1000||b.received,kind:job?(job.ref.includes('-manual-')?'手动采集':'每日计划'):kind(b.ref),
      count:b.indexed_count,state:receipt(b)}
  })
  return [...list,...runs.value.filter(r=>!list.some(b=>b.batch.ref===r.ref)).map(r=>({
    batch:null,time:r.started,kind:r.ref.includes('-manual-')?'手动采集':'每日计划',count:0,state:r.state
  }))].sort((a,b)=>b.time-a.time)
})
const filtered=computed(()=>items.value.filter(i=>
  (!dbFilter.value||i.comparison===dbFilter.value)&&
  (filter.value==='全部'||(filter.value==='新品候选'&&i.young)||(filter.value==='热门款'&&i.hot)||(filter.value==='编号异常'&&i.issue))&&
  [i.pid,i.title,i.brand].join(' ').toLowerCase().includes(query.value.trim().toLowerCase())))
async function load(batch?:Batch){
  if(busy.value)return
  busy.value=true
  error.value=''
  try{
    if(batch){
      const data=await team('hd-trials?all_rows=true&ref='+encodeURIComponent(batch.ref))
      items.value=data.items.map((r:any)=>({raw:JSON.parse(r.body),...JSON.parse(r.body),comparison:r.comparison||'暂无法比对',changes:r.changes,previous:r.previous,pid:r.pid,issue:r.issue,young:batch.young.includes(r.pid),hot:batch.hot.includes(r.pid)}))
      current.value=batch
      dbFilter.value=''
      query.value=''
      filter.value='全部'
      page.value=1
      open.value=true
    }else{
      const [data,state]=await Promise.all([team('hd-trials'),team('mac-plan')])
      const known=new Set(received.value.map(b=>b.ref))
      batches.value=data.batches.filter((b:any)=>!b.category||b.ref.startsWith('hd-sku-')||b.category==='bathroom-vanities'||b.category==='Bathroom Vanities')
      runs.value=state.runs
      const added=received.value.filter(b=>!known.has(b.ref))
      if(checked.value && added.length){
        const mismatch=added.some(b=>b.indexed_count!==b.total)
        ElNotification({title:'Mac 采集回传',type:mismatch?'warning':'success',
          message:'收到 '+added.length+' 批，回传记录 '+total(added)+' 件。'+(mismatch?'数量异常，请核对。':'请到商品库查看。')})
      }
      checked.value=Date.now()/1000
    }
  }catch(e){error.value=(e as Error).message}
  finally{busy.value=false}
}
let timer:ReturnType<typeof setInterval>
function refreshVisible(){if(!document.hidden)load()}
onMounted(()=>{
  load()
  timer=setInterval(refreshVisible,15000)
  document.addEventListener('visibilitychange',refreshVisible)
})
onUnmounted(()=>{
  clearInterval(timer)
  document.removeEventListener('visibilitychange',refreshVisible)
})
</script>
<template>
  <div class="history">
    <div class="bar"><strong>Mac Mini · 采集记录</strong><span>最近 {{rows.length}} 条</span><el-button link type="primary" :loading="busy" @click="load()">刷新记录</el-button></div>
    <div v-if="checked" class="comparison">
      <b>已接收 {{received.length}} 批 · 回传 {{total(received)}} 条</b>
      <span v-if="partial.length">其中中断补传 {{partial.length}} 批 · {{total(partial)}} 条</span>
      <span v-if="latest">最近回传 {{stamp(latest.received)}}</span>
      <small>仅统计下方批次，跨批次未去重。商品库按编号展示近 60 天最新数据。每 15 秒刷新 · 上次成功 {{stamp(checked)}}</small>
    </div>
    <el-alert v-if="error" type="error" :title="error" :closable="false"/>
    <el-table :data="rows" max-height="320" empty-text="暂无 Mac 采集记录">
      <el-table-column label="采集时间" min-width="175"><template #default="{row}">{{row.time?stamp(row.time):'—'}}</template></el-table-column>
      <el-table-column label="任务" prop="kind" width="100"/>
      <el-table-column label="状态" min-width="135"><template #default="{row}"><el-tag :type="row.batch?.received&&row.batch.indexed_count===row.batch.total&&!row.batch.blocked?'success':'warning'">{{row.state}}</el-tag></template></el-table-column>
      <el-table-column label="采集内容" min-width="228"><template #default="{row}">{{row.count}} 件 <span v-if="row.batch"> · 新品候选 {{row.batch.young.length}} · 热门 {{row.batch.hot.length}}</span></template></el-table-column>
      <el-table-column label="操作" align="right" width="110"><template #default="{row}"><el-button link type="primary" :disabled="!row.count||busy" @click="load(row.batch)">查看商品</el-button></template></el-table-column>
    </el-table>
    <el-dialog v-model="open" append-to-body title="Mac Mini · 采集商品" width="min(1450px,97vw)">
      <template v-if="current">
        <p>Home Depot · 浴室柜　回传时间 {{stamp(current.received)}}　编号异常 {{current.flagged}} 条</p>
        <div class="comparison">
          <b>商品库自动汇总有效编号 · 以下与 Windows 采集记录比对</b>
          <span v-if="items.some(i=>i.comparison==='暂无法比对')">暂时无法读取Windows 采集记录</span>
          <span v-else v-for="n in dbLabels" :key="n">{{n}} {{count(n)}} 件</span>
          <small>按商品编号比对Windows 采集记录最近一次观测的售价、评分和评论数。缺值也计入差异。箭头左侧为Windows 采集记录，右侧为 Mac 回传值。</small>
        </div>
        <div class="bar">
          <el-radio-group v-model="filter" @change="page=1"><el-radio-button v-for="n in ['全部','新品候选','热门款','编号异常']" :key="n" :value="n">{{n}}</el-radio-button></el-radio-group>
          <el-select v-model="dbFilter" clearable placeholder="全部比对结果" style="width:160px" @change="page=1"><el-option v-for="n in dbLabels" :key="n" :label="n" :value="n"/></el-select>
          <el-input v-model="query" clearable placeholder="搜索标题、品牌或商品编号" style="width:260px" @input="page=1"/>
          <span>{{filtered.length}} / {{items.length}} 件</span>
        </div>
        <el-table :data="filtered.slice((page-1)*20,page*20)" max-height="55vh" empty-text="没有匹配商品">
          <el-table-column type="expand"><template #default="{row}"><pre style="white-space:pre-wrap;overflow-wrap:anywhere;padding:12px">{{JSON.stringify(row.raw,null,2)}}</pre></template></el-table-column>
          <el-table-column label="主图" width="94"><template #default="{row}"><div class="photo"><ProductThumbnail :src="picture(row.image||row.image_url)" :alt="row.title"/></div></template></el-table-column>
          <el-table-column label="商品 / 品牌" min-width="265"><template #default="{row}">
            <b>{{row.brand}} · {{row.pid}}</b> <el-tag v-if="row.young" size="small">新品候选</el-tag><el-tag v-if="row.hot" size="small" type="warning">热门款</el-tag>
            <div>{{row.title}}</div>
          </template></el-table-column>
          <el-table-column label="售价 (USD)" width="105"><template #default="{row}">{{row.price??'—'}}</template></el-table-column>
          <el-table-column label="评分" prop="rating" width="78"/>
          <el-table-column label="评论数" prop="reviews" width="95"/>
          <el-table-column label="宽度 (英寸)" width="102"><template #default="{row}">{{row.width_in??'—'}}</template></el-table-column>
          <el-table-column label="采集来源 · HD 浴室柜" min-width="176"><template #default="{row}">
            <template v-if="Array.isArray(row.sources)&&row.sources.length"><div v-for="s in row.sources" :key="s">{{source(s)}}</div></template>
            <span v-else>浴室柜商品列表</span>
          </template></el-table-column>
          <el-table-column label="Windows 采集记录 → Mac" min-width="176"><template #default="{row}">
            <el-tag size="small" :type="row.comparison==='指标有差异'?'warning':row.comparison==='库中未见'?'primary':'info'">{{row.comparison}}</el-tag>
            <div v-for="(v,k) in row.changes" :key="k">{{labels[String(k)]}} {{v[0]??'缺失'}} → {{v[1]??'缺失'}}</div>
            <small v-if="row.previous">库内 {{stamp(row.previous)}}</small>
          </template></el-table-column>
        </el-table>
        <el-pagination v-model:current-page="page" layout="prev,pager,next" :page-size="20" :total="filtered.length"/>
      </template>
    </el-dialog>
  </div>
</template>
<style scoped>
.history{margin:12px 0 24px}.bar{display:flex;gap:14px;align-items:center;flex-wrap:wrap;margin:12px 0}
.bar span{color:#566d84;font-size:13px;margin-right:auto}.bar strong{color:#155b65}
.comparison{display:flex;align-items:center;gap:8px 22px;flex-wrap:wrap;background:#eef6fa;color:#234866;padding:14px 16px;border-radius:9px}
.comparison small{width:100%;color:#52677b}.photo :deep(.thumbnail-button),.photo :deep(.product-thumb){width:72px;height:72px;object-fit:contain}
</style>
