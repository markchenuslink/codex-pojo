<script setup lang="ts">
import MacPlan from './MacPlan.vue'
import MacDirected from './MacDirected.vue'
import TrialInbox from './TrialInbox.vue'
import CollectionInstructions from './CollectionInstructions.vue'
import WatchTrend from './WatchTrend.vue'
import WatchSchedule from './WatchSchedule.vue'
import WatchRecords from './WatchRecords.vue'
import MarketControls from './MarketControls.vue'
import ProductThumbnail from './ProductThumbnail.vue'
import axios from 'axios'
import LowesSupply from './LowesSupply.vue'
const supply = ref<any>(null)
const bookmarksOnly = ref(false)
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { compareBy, inRanges, removeMembers, type Ranges } from '../marketFilters'

const props = defineProps<{view:string,hd?:boolean,category:string,categories:{name:string,count:number}[]}>()
const platform=props.hd?'Home Depot':'Lowe’s'
const emit=defineEmits<{category:[value:string]}>()
const custom=props.category!=='Bathroom Vanities'
import { protect,user,can } from '../team'
const isAdmin=computed(()=>!user.value || user.value.role==='admin')
const viewer=computed(()=>!can('collect'))
const base=props.hd?'/api/hd':'/lowes'
const api=axios.create({baseURL:base+(custom?'/categories':''),params:custom?{category:props.category}:{},timeout:15000})
protect(api)
const editEntry=ref(false),entry=ref(''),splits=ref('')
function openEntry(){entry.value=status.value.entry;splits.value=(status.value.splits??[]).join('\n');editEntry.value=true}
const splitList=computed(()=>splits.value.split('\n').map(x=>x.trim()).filter(Boolean))
const splitIdeas=computed<string[]>(()=>(status.value.split_ideas??[]).filter((u:string)=>!splitList.value.includes(u)))
const splitName=(u:string)=>decodeURIComponent(new URL(u).pathname).split('/').filter(x=>x&&!x.startsWith('N-')).slice(1).join(' / ')
const status = ref<any>({jobs:[],plan:{},count:0,picks:0})
const quota=computed(()=>status.value.daily_new)
function recoveryLabel(row:any){
  const plan=quota.value
  if(plan?.state==='今日次数已满' && recentJobs.value[0]?.id===row.id) return plan.state
  if(plan?.automatic===row.id){
    if(!plan.next) return '待自动续采'
    const today=new Date().toLocaleDateString('sv-SE')
    return plan.next.slice(plan.next.startsWith(today)?11:5)+' 自动续采'
  }
  return plan?.hold===row.id ? plan.state : row.state
}
const items = ref<any[]>([])
const focus = ref<any>({items:[]}), rules = ref<any>(null)
const batchSize = ref(100)
const tracked = computed(()=>focus.value.items.filter((item:any)=>!item.admitted))
const measured = computed(()=>tracked.value.filter((item:any)=>item.samples[0]?.day===new Date().toLocaleDateString('sv-SE')).length)
const collecting=computed(()=>props.view==='采集任务')
const recentJobs=computed(()=>status.value.jobs.slice(0,5))
const job = ref(0), quantity = ref(24), at = ref('09:00')
const hdOnlyNew=ref(true)
const manualOpen=ref(false), manualQuantity=ref(24)
const maxMinutes=ref(0), maxRuns=ref(0), intervalMinutes=ref(2), manualMinutes=ref(0)
const limitsValid=computed(()=>maxMinutes.value!=null && maxRuns.value!=null && intervalMinutes.value>=1)
const isActive=(row:any)=>['采集中','暂停中','等待补采','待续采'].includes(row.state)
const busy = ref(false), error = ref(''), online = ref(false)
const query = ref(''), stars = ref(4), reviews = ref(20), ceiling = ref<number>()
const page = ref(1)
const running = computed(()=>status.value.jobs.find((j:any)=>['采集中','暂停中'].includes(j.state)))
function openRecord(id:number){
  resetFilters()
  expanded.value=false
  items.value=[]
  job.value=id
  refresh(true)
}
function openManual(){
  manualQuantity.value=quantity.value || 24
  manualMinutes.value=maxMinutes.value || 0
  manualOpen.value=true
}
const priorityOnly=ref(false)
const preferred=(r:any)=>r.rating>=4 && r.reviews>=20
const choosing = computed(()=>props.view==='规则选品')
const monitoring=computed(()=>props.view==='重点监测')
const ranges=ref<Ranges>({})
const expanded=ref(false), state=ref(''), sortKey=ref(''), asc=ref(false)
const rangeFields=computed<Record<string,string>>(()=>({
  price:'起售价 ($)',rating:'评分',reviews:'评论数',
  ...(monitoring.value?{'metrics.days':'近 7 天有效','metrics.span':'观察天数','metrics.recent_delta':'近 7 天新增评论','metrics.daily':'日均新增评论','metrics.swing':'价格波动 (%)'}:{'delta.reviews':'评论变化'})
} as Record<string,string>))
const sortFields=computed(()=>({...rangeFields.value,title:'商品名称',started:'采集时间'}))
const rangeCount=computed(()=>Object.values(ranges.value).filter(r=>r.min!=null||r.max!=null).length)
const invalid=computed(()=>Object.values(ranges.value).some(r=>r.min!=null&&r.max!=null&&r.min>r.max))
const keyword=computed(()=>query.value.trim().toLowerCase())
const chosen=ref<string[]>([]), done=ref(0), removing=ref(0)
const watchPage=ref(1)
const watchRows=computed<any[]>(()=>{
  const today=new Date().toLocaleDateString('sv-SE')
  const rows=focus.value.items.filter((r:any)=>{
    if(!(r.id+' '+r.title).toLowerCase().includes(keyword.value)||!inRanges(r,ranges.value))return false
    const measuredToday=r.samples[0]?.day===today
    switch(state.value){
      case '待监测':return !r.admitted&&!measuredToday
      case '今日已测':return measuredToday
      case '已确认':case '初筛通过':case '积累中':case '初筛未过':return !r.admitted&&r.metrics.stage===state.value
      case '建议移出':return !r.admitted&&!!r.metrics.drop
      case '已入库':return !!r.admitted
      default:return true
    }
  })
  return sortKey.value?rows.sort((a:any,b:any)=>compareBy(a,b,sortKey.value,asc.value)):rows
})
const watchSlice=computed(()=>watchRows.value.slice((watchPage.value-1)*20,watchPage.value*20))
const removable=computed(()=>watchRows.value.filter(r=>!r.admitted).map(r=>r.id))
const pageIds=computed(()=>watchSlice.value.filter(r=>!r.admitted).map(r=>r.id))
const countOnPage=computed(()=>pageIds.value.filter(id=>chosen.value.includes(id)).length)
function togglePage(on:boolean){
  const ids=new Set(chosen.value)
  for(const id of pageIds.value)on?ids.add(id):ids.delete(id)
  chosen.value=[...ids]
}
watch(watchRows,rows=>{
  watchPage.value=Math.min(watchPage.value,Math.max(1,Math.ceil(rows.length/20)))
  const allowed=new Set(removable.value)
  chosen.value=chosen.value.filter(id=>allowed.has(id))
})
const watchTable=ref<{clearSort:()=>void}>()
function sortWatch({prop,order}:{prop:string,order:string|null}){
  sortKey.value=order?prop:''
  asc.value=order==='ascending'
}
function resetFilters(){
  watchTable.value?.clearSort()
  ranges.value={};state.value='';sortKey.value='';asc.value=false
  query.value='';bookmarksOnly.value=false;priorityOnly.value=false
  stars.value=4;reviews.value=20;ceiling.value=undefined
  chosen.value=[];page.value=1;watchPage.value=1
}
async function bulkRemove(){
  const ids=chosen.value.filter(id=>removable.value.includes(id))
  if(!ids.length||busy.value)return
  try{
    await ElMessageBox.confirm('将从 '+platform+' · '+props.category+' 的重点监测中移出选中的 '+ids.length+' 件商品（含跨页选择）。不会取消竞品收藏或删除采集记录。','确认批量移除',{type:'warning',confirmButtonText:'确认移除',cancelButtonText:'取消'})
  }catch{return}
  busy.value=true;done.value=0;removing.value=ids.length
  try{
    const allowed=new Set(removable.value)
    const failed=await removeMembers(ids.filter(id=>allowed.has(id)),id=>api.put('/watch/member/'+encodeURIComponent(id)+'?selected=false'),()=>done.value++)
    chosen.value=failed
    await refresh(true)
    if(failed.length)ElMessage.warning('已移出 '+(done.value-failed.length)+' 件，失败 '+failed.length+' 件，请核对后重试')
    else ElMessage.success('已移出 '+done.value+' 件监测商品')
  }finally{busy.value=false;removing.value=0}
}
const visible = computed(()=>items.value.filter(r=>
  (!props.hd || !priorityOnly.value || preferred(r)) &&
  (!bookmarksOnly.value || r.picked) &&
  inRanges(r,ranges.value) &&
  (!state.value || !!status.value.watching?.includes(r.id)===(state.value==='已加入监测')) &&
  (!choosing.value || (r.rating!=null && r.rating>=stars.value && r.reviews!=null &&
    r.reviews>=reviews.value && r.price!=null && (ceiling.value==null || r.price<=ceiling.value))) &&
  (r.id+' '+r.title).toLowerCase().includes(query.value.trim().toLowerCase())
).sort((a,b)=> sortKey.value?compareBy(a,b,sortKey.value,asc.value):props.hd && collecting.value ?
  Number(preferred(b))-Number(preferred(a)) || (b.reviews??-1)-(a.reviews??-1) || (b.rating??-1)-(a.rating??-1) :
  (b.delta.reviews??-Infinity)-(a.delta.reviews??-Infinity) ||
  (b.rating??-1)-(a.rating??-1) || (b.reviews??-1)-(a.reviews??-1)))
let timer:number, version=0, signature=''
// An in-place upgrade can serve the daily scheduler on the upgrade port
// while the original API finishes its other jobs against the same database.
async function readStatus(){
  return api.get('/status')
}
async function refresh(force=false){
  const current=++version
  try {
    const {data}=await readStatus()
    if(current!==version) return
    if(!online.value || quantity.value==null) {
      maxMinutes.value=data.plan.max_minutes ?? 0
      maxRuns.value=data.plan.max_runs ?? 0
      intervalMinutes.value=data.plan.interval_minutes ?? 2
      quantity.value=data.plan.quantity
      at.value=data.plan.at || '09:00'
    }
    if(custom && data.category!==props.category)throw Error('类目数据不一致')
    status.value=data
    if(props.view==='云仓匹配'){
      const response=await api.get('/selection')
      if(current!==version)return
      supply.value=response.data
      online.value=true
      error.value=''
      return
    }
    if(props.view==='重点监测'){
      const response=await api.get('/watch')
      if(current!==version)return
      focus.value=response.data
      if(!rules.value) rules.value={...response.data.rules}
      online.value=true
      error.value=''
      return
    }
    if(collecting.value && !job.value){
      online.value=true
      error.value=''
      return
    }
    const next=JSON.stringify([data.jobs[0]?.id,data.jobs[0]?.count,data.jobs[0]?.state,data.bookmarks,job.value])
    if(force || signature!==next){
      const list=await api.get('/items',{params:{job:job.value}})
      if(current!==version) return
      items.value=list.data
      signature=next
    }
    online.value=true
    error.value=''
  } catch (e:any) {
    if(current===version) {
      online.value=false
      supply.value=null
      error.value=e.response?.data?.detail || (props.hd?'Home Depot 服务未连接，请运行新版 start-backend.bat。':'Lowe’s 服务未连接，请运行 start-lowes.bat。')
    }
  }
}
async function act(path:string,body:any={},method='post'){
  busy.value=true
  try{
    const response=await api.request({method,url:path,data:body})
    if(path.startsWith('/watch/fill')) ElMessage.success('已加入 '+response.data.added+' 件重点商品')
    if(path==='/watch/rules') ElMessage.success('已保存监测计划与入库条件')
    if(path==='/jobs'){manualOpen.value=false;job.value=0;ElMessage.success('已提交手动采集任务')}
    if(path==='/entry'){editEntry.value=false;ElMessage.success('已保存该平台的类目入口')}
    await refresh(true)
    if(path==='/plan') ElMessage.success(body.at?'已保存每日计划':'已停用每日计划')
  }catch(e:any){ const d=e.response?.data?.detail; ElMessage.error(typeof d==='string'?d:d?'请检查时间与各项数值是否完整':'请求失败，请检查 '+platform+' 服务') }
  finally{busy.value=false}
}
watch(()=>props.view,()=>{job.value=0;items.value=[];manualOpen.value=false;resetFilters();expanded.value=false;refresh(true)})
watch([ranges,state,query],()=>{chosen.value=[];watchPage.value=1;page.value=1},{deep:true})
watch([sortKey,asc,job],()=>{page.value=1;watchPage.value=1})
watch([query,stars,reviews,ceiling,priorityOnly],()=>page.value=1)
watch(visible,v=>page.value=Math.min(page.value,Math.max(1,Math.ceil(v.length/20))))
onMounted(()=>{refresh(true);timer=window.setInterval(()=>refresh(),6000)})
onUnmounted(()=>window.clearInterval(timer))
</script>
<template>
  <div class="lowes">
    <div class="headline">
      <div><h1>{{platform}} · {{ view }}</h1><p v-if="!collecting">{{category}}　/　{{hd?'Homedepot-D28(+D59)-IDM':"LOWE'S1P-TOOLCAT"}}　·　公开买家页　·　后台采集</p></div>
      <div class="chooser">
        <label>GIGA 类目</label>
        <el-select aria-label="GIGA 类目" :model-value="category" filterable :disabled="busy" @change="emit('category',$event)" style="width:260px">
          <el-option v-for="c in categories" :key="c.name" :label="c.name" :value="c.name">
            {{c.name}} <span style="float:right;color:#8492a6;margin-left:16px">{{c.count}} 件</span>
          </el-option>
        </el-select>
        <el-button v-if="!collecting" :loading="busy" @click="refresh(true)">刷新数据</el-button>
      </div>
    </div>
    <el-alert v-if="error" :title="error" type="error" :closable="false"/>
    <div v-if="!collecting && view!=='云仓匹配'" class="summary">
      <template v-if="view==='重点监测'">
        <div>今日有效 / 待跟踪<strong>{{measured}} / {{tracked.length}}</strong></div>
        <div>已入选品库<strong>{{focus.items.length-tracked.length}}</strong></div>
        <div>每日监测<strong>{{focus.rules?.enabled?focus.rules.at:'未启用'}}</strong></div>
        <div>当前状态<strong>{{focus.running?'监测中':focus.queued?'排队中':'空闲'}}</strong></div>
      </template>
      <template v-else>
        <div>已采商品<strong>{{status.count}}</strong></div>
        <div>已入选品库<strong>{{status.picks}}</strong></div>
        <div>每日计划<strong>{{status.plan.at || '未启用'}}</strong></div>
        <div>最近采集<strong>{{quota?.state || status.jobs[0]?.state || '暂无记录'}}</strong></div>
      </template>
    </div>
    <el-alert v-if="status.cooldown && (collecting || view==='重点监测')" type="warning" :closable="false" show-icon
      style="margin-bottom:14px" :title="platform+' 访问受限，不建议执行采集'"
      description="系统已暂停访问该站点。已采集的数据仍可查看，限制解除后可继续采集。"/>
    <section v-if="view==='采集任务'" class="schedule">
      <div class="devices">
      <div class="device">
      <div class="plan-title">
        <h2>{{hd&&!custom?"Windows · ":""}}每日采集计划</h2>
        <el-tag :type="status.plan.at?'success':'info'">{{status.plan.at?'已启用 · '+status.plan.at+' · '+status.plan.quantity+' 件':'未启用'}}</el-tag>
        <small v-if="status.plan.at && status.plan.max_runs">今日已启动 {{quota?.starts_today ?? status.jobs.find((j:any)=>j.plan_day===new Date().toLocaleDateString('sv-SE'))?.runs ?? 0}} / {{status.plan.max_runs}} 次</small>
        <el-button v-if="isAdmin && custom && status.entry" link type="primary" :disabled="!!running" @click="openEntry">设置采集入口</el-button>
      </div>
      <el-dialog v-model="editEntry" :title="platform+' · '+category" width="min(570px,94vw)">
        <p>填写 {{hd?'Home Depot /b/ 类目或 /s/ 搜索':'Lowe’s /pl/ 类目'}}首页地址，不含页码和筛选参数。留空恢复按 GIGA 类目名搜索。修改后保留历史商品，旧断点不再续采。</p>
        <el-input v-model="entry" clearable placeholder="粘贴平台类目首页链接"/>
        <p style="margin-top:18px">拆分入口：平台一次翻页看不全整个类目，可按品牌、价格段再加几个入口，每行一个。每天轮流采集，重复商品只算一次。</p>
        <el-input v-model="splits" type="textarea" :rows="4" aria-label="拆分入口" placeholder="每行一个链接"/>
        <template v-if="splitIdeas.length"><p>页面上发现的筛选入口，点一下加入：</p>
          <div class="ideas"><el-button v-for="u in splitIdeas" :key="u" size="small" :title="u" @click="splits=[...splitList,u].join('\n')">{{splitName(u)}}</el-button></div>
        </template>
        <template #footer><el-button @click="editEntry=false">取消</el-button><el-button type="primary" :loading="busy" @click="act('/entry',{url:entry,splits:splitList},'put')">保存入口</el-button></template>
      </el-dialog>
      <el-alert v-if="online && !status.collection_limits" type="warning" :closable="false" title="当前采集服务版本较旧，请重启后台以启用时长、次数和评价筛选。"/>
      <p class="hint">请保持 Chrome 和采集扩展运行。列表只读商品卡片，重点监测只打开当日缺测的详情页。遇到访问限制会停止。</p>
      <div class="fields">
        <label>每日目标（件）<el-input-number aria-label="每日采集数量" v-model="quantity" :min="1" :max="100000" :precision="0" controls-position="right"/></label>
        <label>执行时间<input id="plan-time" v-model="at" type="time"/></label>
        <label>每次最长（分钟）<el-input-number aria-label="每次最长分钟" v-model="maxMinutes" :min="0" :max="1440" :precision="0" controls-position="right"/></label>
        <label>每天最多（次）<el-input-number aria-label="每天最多启动次数" v-model="maxRuns" :min="0" :max="1440" :precision="0" controls-position="right"/></label>
        <label>结束后间隔（分钟）<el-input-number aria-label="两次间隔分钟" v-model="intervalMinutes" :min="1" :max="1440" :precision="0" controls-position="right"/></label>
      </div>
      <small class="limits">时长和次数填 0 表示不限。自动重试计入次数，手动采集单独计算。仅采集有评分且至少有 1 条评论的商品。</small>
      <div class="actions">
        <el-button type="primary" v-if="isAdmin" :disabled="!online || busy || !at || !quantity || !limitsValid || !status.collection_limits"
          @click="act('/plan',{provider:'chrome',at,quantity,daily:false,only_new:true,max_minutes:maxMinutes,max_runs:maxRuns,interval_minutes:intervalMinutes},'put')">{{status.plan.at?'更新计划':'启用计划'}}</el-button>
        <el-button v-if="isAdmin && status.plan.at" :disabled="busy || !online" @click="act('/plan',{...status.plan,at:'',quantity:status.plan.quantity,daily:!!status.plan.daily,only_new:!!status.plan.only_new},'put')">停用计划</el-button>
        <el-button class="manual" :disabled="busy || !online || !status.collection_limits || !!running || status.watch?.running || quota?.state==='冷却中'" v-if="!viewer" @click="openManual">手动采集</el-button>
      </div>
      <el-dialog v-model="manualOpen" title="手动采集" width="min(420px,94vw)" :close-on-click-modal="false">
        <el-checkbox v-if="hd" v-model="hdOnlyNew">仅入库历史未见商品</el-checkbox>
        <p >使用普通 Chrome 逐页读取并关闭。请先小批试采，访问受限时检查任务记录。</p>
        <div class="tools">本次采集数量 <el-input-number aria-label="本次采集数量" v-model="manualQuantity" :min="1" :max="100000" :precision="0"/> 件</div>
        <div class="tools">每次最长 <el-input-number aria-label="手动采集最长分钟" v-model="manualMinutes" :min="0" :max="1440" :precision="0"/> 分钟</div>
        <small>0 表示不限时。仅采集有评分和评论的商品，不修改每日计划。</small>
        <template #footer>
          <el-button @click="manualOpen=false">取消</el-button>
          <el-button type="primary" :loading="busy" :disabled="!online || manualMinutes==null || !manualQuantity || !!running || status.watch?.running || quota?.state==='冷却中'"
            @click="act('/jobs',{provider:'chrome',quantity:manualQuantity,max_minutes:manualMinutes,daily:false,only_new:hd?hdOnlyNew:true})">{{quota?.state==='访问受限'?'已确认恢复，开始采集':'开始采集'}}</el-button>
        </template>
      </el-dialog>
      </div>
      <MacPlan v-if="hd && !custom && isAdmin"/>
      </div>
      <CollectionInstructions v-if="can('collect')" :market="hd?'hd':'lowes'" :category="category" :plan="status.plan"/>
    </section>
    <section v-if="collecting" class="box records">
      <div class="plan-title"><h2>采集记录</h2></div>
      <TrialInbox v-if="hd && !custom && isAdmin"/>
      <div class="plan-title"><b>{{hd&&!custom?'Windows · ':''}}本机记录</b><small>最近 5 条</small></div>
      <el-table :data="recentJobs" row-key="id" empty-text="暂无采集记录">
        <el-table-column label="开始时间" min-width="176"><template #default="{row}">{{row.started.replace('T',' ')}}</template></el-table-column>
        <el-table-column label="状态" min-width="180"><template #default="{row}">
          <el-tag :type="row.state==='完成'?'success':isActive(row)?'primary':'warning'">{{recoveryLabel(row)}}</el-tag>
        </template></el-table-column>
        <el-table-column label="操作" width="210" align="right"><template #default="{row}">
          <el-button v-if="isAdmin && quota?.hold===row.id" link type="primary" :disabled="busy || !!running || !online" @click="act('/daily-new/confirm?job='+row.id)">确认恢复并继续</el-button>
          <el-button v-if="!viewer && isActive(row)" link :disabled="busy || row.state==='暂停中'" @click="act('/jobs/'+row.id+'/pause')">暂停</el-button>
          <el-button v-else link type="primary" @click="openRecord(job===row.id?0:row.id)">{{job===row.id?'收起详情':'查看记录'}}</el-button>
          <el-button v-if="!viewer && !isActive(row) && ['已暂停','失败','中断','不完整'].includes(row.state) && row.quantity && row.can_resume!==false && !quota?.hold && !quota?.automatic" link type="primary" :disabled="busy || !!running || status.watch?.running" @click="act('/jobs/'+row.id+'/resume')">续采</el-button>
        </template></el-table-column>
      </el-table>
    </section>
    <section v-if="view==='重点监测'" class="box">
      <template v-if="rules">
        <WatchSchedule v-model="rules" :hd="hd" :hot="!custom" :busy="busy || !isAdmin" @save="act('/watch/rules',rules,'put')"/>
        <MacDirected v-if="hd && !custom && isAdmin"/>
        <div class="tools">
          <b>监测列表 {{focus.items.length}} 件</b>
          <el-input-number v-model="batchSize" :min="1" :max="500" :precision="0"/>
          <el-button title="优先加入评分和评论达标的商品，数量不足时优先补入评论达标的商品，再按评分、评论数补足。自动入库条件保持不变。" :disabled="!can('watch') || busy||!batchSize" @click="act('/watch/fill?limit='+batchSize)">批量加入</el-button>
          <el-button type="primary" :disabled="!can('watch') || busy||!!focus.running||!!focus.queued||(custom&&!focus.items.length)" @click="act('/watch/run')">{{custom?'立即补测':'找热款并更新'}}</el-button>
          <el-button v-if="focus.running||focus.queued" @click="act('/watch/stop')">停止本次</el-button>
          <WatchRecords :focus="focus" :hd="hd" :category="category"/>
        </div>
        <MarketControls v-model:ranges="ranges" v-model:expanded="expanded" v-model:state="state" v-model:sort-key="sortKey" v-model:asc="asc" :monitoring="true" :fields="rangeFields" :sorts="sortFields" :count="rangeCount" :invalid="invalid" @reset="resetFilters">
          <el-input v-model="query" placeholder="按标题或商品 ID 搜索" clearable style="width:225px"/>
          <b>匹配 {{watchRows.length}} / {{focus.items.length}} 件</b>
          <el-button link type="primary" :disabled="busy||!removable.length" @click="chosen=[...removable]">全选筛选结果 ({{removable.length}})</el-button>
          <el-button link :disabled="busy||!chosen.length" @click="chosen=[]">清空选择</el-button>
          <el-button type="danger" plain :disabled="busy||!online||!chosen.length" @click="bulkRemove">{{removing?'正在移除 '+done+'/'+removing:'批量移除 ('+chosen.length+')'}}</el-button>
        </MarketControls>
        <el-table ref="watchTable" @sort-change="sortWatch" :data="watchSlice" row-key="id" :empty-text="focus.items.length?'暂无符合条件的监测商品':custom?'可从规则选品加入商品，也可使用上方按钮批量加入':'点击“找热款并更新”自动挑选，也可从规则选品加入'">
          <el-table-column width="44" align="center">
            <template #header><el-checkbox aria-label="选择本页可移出商品" :disabled="busy||!pageIds.length" :model-value="!!pageIds.length&&countOnPage===pageIds.length" :indeterminate="countOnPage>0&&countOnPage<pageIds.length" @change="togglePage(!!$event)"/></template>
            <template #default="{row}"><el-checkbox :model-value="chosen.includes(row.id)" @change="chosen=$event?[...chosen,row.id]:chosen.filter(id=>id!==row.id)" :disabled="busy||!!row.admitted" :aria-label="'选择 '+row.id" /></template>
          </el-table-column>
          <el-table-column type="expand"><template #default="{row}">
            <WatchTrend :samples="row.samples"/>
          </template></el-table-column>
          <el-table-column label="商品" prop="title" sortable="custom" min-width="245"><template #default="{row}"><div class="product"><ProductThumbnail :src="row.image" :alt="row.title"/><div><a :href="row.url" target="_blank" rel="noopener">{{row.title}}</a><small>{{row.id}}</small></div></div></template></el-table-column>
          <el-table-column label="价格 ($)" prop="price" sortable="custom" width="108"><template #default="{row}">{{row.price??'—'}}</template></el-table-column>
          <el-table-column label="评分" prop="rating" sortable="custom" width="82"><template #default="{row}">{{row.rating??'—'}}</template></el-table-column>
          <el-table-column label="评论数" prop="reviews" sortable="custom" width="96"><template #default="{row}">{{row.reviews??'—'}}</template></el-table-column>
          <el-table-column label="近 7 天有效" prop="metrics.days" sortable="custom" width="120"><template #default="{row}">{{row.metrics.days}} 天</template></el-table-column>
          <el-table-column label="观察天数" prop="metrics.span" sortable="custom" width="106"><template #default="{row}">{{row.metrics.span||'—'}}</template></el-table-column>
          <el-table-column label="7 天新增" prop="metrics.recent_delta" sortable="custom" width="108"><template #default="{row}">{{row.metrics.recent_delta??'—'}}</template></el-table-column>
          <el-table-column label="日均新增" prop="metrics.daily" sortable="custom" width="118"><template #default="{row}">{{row.metrics.daily??'—'}} {{row.metrics.trend&&row.metrics.trend!=='平稳'?row.metrics.trend:''}}</template></el-table-column>
          <el-table-column label="价格波动" prop="metrics.swing" sortable="custom" width="110"><template #default="{row}">{{row.metrics.swing==null?'—':row.metrics.swing+'%'}}</template></el-table-column>
          <el-table-column v-if="hd && !custom" label="今日监测" min-width="165"><template #default="{row}">
            <span :style="{color:row.update_note==='今日已更新'?'#087758':'#885414'}">{{row.update_note||'—'}}</span>
          </template></el-table-column>
          <el-table-column label="采集时间" prop="started" sortable="custom" width="114"><template #default="{row}">{{row.started?.replace('T',' ').slice(0,16)??'—'}}</template></el-table-column>
          <el-table-column label="动销判断" min-width="160"><template #default="{row}">{{row.admitted?'已于 '+row.admitted+' 入库':row.metrics.stage+(row.metrics.approved?'，详见云仓匹配':'：'+row.metrics.reason)}}</template></el-table-column>
          <el-table-column width="100"><template #default="{row}"><el-button link v-if="!row.admitted" :disabled="!can('watch') || busy" @click="act('/watch/member/'+row.id+'?selected=false',{},'put')">移出监测</el-button></template></el-table-column>
        </el-table>
        <el-pagination v-if="watchRows.length>20" v-model:current-page="watchPage" :page-size="20" :total="watchRows.length" layout="total,prev,pager,next"/>
      </template>
    </section>
    <template v-else-if="view==='云仓匹配'">
      <LowesSupply v-if="supply" :key="view" :data="supply" :platform="platform" :category="category"/>
    </template>
    <section v-else-if="!collecting || job" class="box">
      <div class="tools">
        <b>{{job?'采集记录 #'+job:'竞品初筛'}} · {{visible.length}} 件</b>
        <el-checkbox v-if="hd" v-model="priorityOnly">仅看 ≥ 4 星且 ≥ 20 条评论</el-checkbox>
        <el-checkbox v-model="bookmarksOnly" @change="page=1">仅看收藏</el-checkbox>
        <el-button v-if="job" link @click="openRecord(0)">关闭详情</el-button>
        <el-input v-model="query" placeholder="按标题或商品 ID 搜索" clearable style="width:225px"/>
      </div>
      <div v-if="choosing" class="tools">
        最低评分 <el-input-number v-model="stars" :min="0" :max="5" :step="0.1" :precision="1"/>
        最少评论 <el-input-number v-model="reviews" :min="0" :precision="0"/>
        起售价上限 $ <el-input-number v-model="ceiling" :min="0" :controls="false" placeholder="不限"/>
      </div>
      <MarketControls v-if="!choosing && items.length" v-model:ranges="ranges" v-model:expanded="expanded" v-model:state="state" v-model:sort-key="sortKey" v-model:asc="asc" :monitoring="false" :fields="rangeFields" :sorts="sortFields" :count="rangeCount" :invalid="invalid" @reset="resetFilters"/>
      <p v-if="choosing">按新增评论、评分、评论总数排序。变化对比上次采集，首次采集显示 —。</p>
      <el-table :data="visible.slice((page-1)*20,page*20)"  :empty-text="job && !items.length ? '本次未采集到商品' : '暂无符合条件的商品'" row-key="id">
        <el-table-column :label="platform+' 商品'"  min-width="290">
          <template #default="{row}">
            <div class="product"><ProductThumbnail :src="row.image" :alt="row.title"/>
              <div><a :href="row.url" target="_blank" rel="noopener noreferrer">{{row.title}}</a><small>{{row.id}} · {{row.started.slice(0,10)}}</small></div>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="价格 USD" width="150" prop="price"><template #default="{row}">{{row.price==null?'—':'$'+row.price}}{{row.high?' – $'+row.high:''}}</template></el-table-column>
        <el-table-column label="评分" width="80"><template #default="{row}">{{row.rating??'—'}}</template></el-table-column>
        <el-table-column label="评论" width="85"><template #default="{row}">{{row.reviews??'—'}}</template></el-table-column>
        <el-table-column label="评论变化" width="90"><template #default="{row}">{{row.delta.reviews??'—'}}</template></el-table-column>
        <el-table-column label="重点监测" width="95" fixed="right"><template #default="{row}">
          <el-button link type="primary" :disabled="!can('watch') || busy||!online||status.watching?.includes(row.id)" @click="act('/watch/member/'+row.id+'?selected=true',{},'put')">{{status.watching?.includes(row.id)?'已加入':'加入监测'}}</el-button>
        </template></el-table-column>
        <el-table-column label="竞品收藏" width="90" fixed="right"><template #default="{row}">
          <el-button :disabled="!can('selection') || busy || !online" link :type="row.picked?'info':'primary'" @click="act('/picks/'+row.id+'?selected='+!row.picked,{},'put')">{{row.picked?'移出':'加入'}}</el-button>
        </template></el-table-column>
      </el-table>
      <el-pagination v-if="visible.length>20" v-model:current-page="page" :page-size="20" :total="visible.length" layout="prev,pager,next"/>
    </section>
  </div>
</template>
<style scoped>
.chooser{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.chooser label{font-weight:600;color:#40536b;font-size:13px}

.headline{flex-wrap:wrap;gap:12px}
.plan-title{display:flex;align-items:center;gap:12px;margin-bottom:18px}
.plan-title h2{margin:0;font-size:16px;color:#163865}
.plan{margin:0}
.tools.limits{margin-top:16px}
small.limits{margin:10px 0 18px;line-height:1.6}
.plan label{font-size:14px;color:#40536b}
.plan .el-button{margin-left:0}
.summary{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin:18px 0}
.summary>div,.box{background:white;border:1px solid #dfe7f0;border-radius:12px;padding:18px;margin-bottom:12px}
.summary>div,small,p{color:#64748b;font-size:13px}
strong{display:block;font-size:22px;color:#163865;margin-top:8px}
.tools,.product{display:flex;align-items:center;gap:12px}
.tools{flex-wrap:wrap;margin-bottom:16px}
.tools :deep(.el-input-number){width:120px}
input{padding:6px;border:1px solid #ccd7e4;border-radius:6px}
.product :deep(.thumbnail-button),.product :deep(.thumb-empty){flex:none;width:60px;height:64px}
.product a{color:#164887;text-decoration:none;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.product a:hover{text-decoration:underline}
small{display:block}
.ideas{display:flex;flex-wrap:wrap;gap:8px;max-height:150px;overflow:auto}.ideas .el-button{margin:0}
.el-pagination{margin-top:16px}
@media(max-width:1050px){.summary{grid-template-columns:repeat(2,1fr)}}
.schedule{container-type:inline-size;margin-bottom:16px}
.devices{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,510px),1fr));gap:16px;margin-bottom:16px}
.records>.plan-title:first-child{border-bottom:1px solid #e6ecf4;padding-bottom:14px}
.records>.plan-title:first-child h2{font-size:18px}
</style>
<style>
.lowes .schedule .device{display:flex;flex-direction:column;min-width:0;background:white;border:1px solid #dae3ef;border-radius:12px;padding:20px;box-shadow:0 2px 5px #19396306}
.lowes .schedule .device .plan-title{display:flex;align-items:center;flex-wrap:wrap;margin:0;gap:10px;min-height:28px}
.lowes .schedule .device .hint,.lowes .schedule .device small.limits{font-size:13px;color:#53677f;line-height:1.65;margin:12px 0 16px}
.lowes .schedule .fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(136px,1fr));gap:14px}
.lowes .schedule .fields > label:not(.el-checkbox){display:grid;gap:7px;color:#354961;font-size:14px;align-content:start}
.lowes .schedule .fields .el-input-number,.lowes .schedule .fields .el-date-editor,.lowes .schedule .fields #plan-time{width:100%;min-width:0;height:34px}
.lowes .schedule .fields #plan-time{border:1px solid #dcdfe6;border-radius:4px;padding:0 10px;background:white;text-align:center;color:#455469}
.lowes .schedule .device .actions{display:flex;align-items:center;flex-wrap:wrap;gap:10px;margin-top:auto;border-top:1px solid #e6ecf4;padding-top:16px}
.lowes .schedule .actions .el-button{margin:0}
.lowes .schedule .actions .manual{margin-left:auto;color:#315bce}
.lowes .schedule .actions .manual.is-disabled{color:#94a3b8}
.lowes .schedule .device .plan-title h2{font-size:16px;color:#163865;margin:0}
@container (min-width:1036px){.lowes .schedule .devices:has(.mac-plan) .fields{grid-template-columns:repeat(3,1fr)}}
</style>
