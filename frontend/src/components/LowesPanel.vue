<script setup lang="ts">
import axios from 'axios'
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'

const props = defineProps<{view:string}>()
const api = axios.create({baseURL:'http://127.0.0.1:8002',timeout:10000})
const status = ref<any>({jobs:[],plan:{},count:0,picks:0})
const items = ref<any[]>([])
const job = ref(0), quantity = ref(24), daily = ref(false), at = ref('09:00')
const busy = ref(false), error = ref(''), online = ref(false)
const query = ref(''), stars = ref(4), reviews = ref(20), ceiling = ref<number>()
const page = ref(1)
const running = computed(()=>status.value.jobs.find((j:any)=>['采集中','暂停中'].includes(j.state)))
const choosing = computed(()=>props.view==='规则选品')
const visible = computed(()=>items.value.filter(r=>
  (props.view!=='选品库' || r.picked) &&
  (!choosing.value || (r.rating!=null && r.rating>=stars.value && r.reviews!=null &&
    r.reviews>=reviews.value && r.price!=null && (ceiling.value==null || r.price<=ceiling.value))) &&
  (r.id+' '+r.title).toLowerCase().includes(query.value.trim().toLowerCase())
).sort((a,b)=> (b.delta.reviews??-Infinity)-(a.delta.reviews??-Infinity) ||
  (b.rating??-1)-(a.rating??-1) || (b.reviews??-1)-(a.reviews??-1)))
let timer:number, version=0, signature=''
async function refresh(force=false){
  const current=++version
  try {
    const {data}=await api.get('/status')
    if(current!==version) return
    if(!online.value || quantity.value==null) {
      quantity.value=data.plan.quantity
      daily.value=!!data.plan.daily
      at.value=data.plan.at || '09:00'
    }
    status.value=data
    const next=JSON.stringify([data.jobs[0],data.picks,job.value])
    if(force || signature!==next){
      const list=await api.get('/items',{params:{job:job.value}})
      if(current!==version) return
      items.value=list.data
      signature=next
    }
    online.value=true
    error.value=''
  } catch {
    if(current===version) {
      online.value=false
      error.value='Lowe’s 服务未连接，请运行 start-lowes.bat。Home Depot 可单独使用。'
    }
  }
}
async function act(path:string,body:any={},method='post'){
  busy.value=true
  try{
    await api.request({method,url:path,data:body})
    if(path==='/jobs') job.value=0
    await refresh(true)
    if(path==='/plan') ElMessage.success(body.at?'已保存每日计划':'已停用每日计划')
  }catch(e:any){ ElMessage.error(e.response?.data?.detail || '请求失败，请检查 Lowe’s 服务') }
  finally{busy.value=false}
}
watch(()=>props.view,()=>{job.value=0;query.value='';page.value=1;refresh(true)})
watch([query,stars,reviews,ceiling],()=>page.value=1)
watch(visible,v=>page.value=Math.min(page.value,Math.max(1,Math.ceil(v.length/20))))
onMounted(()=>{refresh(true);timer=window.setInterval(()=>refresh(),6000)})
onUnmounted(()=>window.clearInterval(timer))
</script>
<template>
  <div class="lowes">
    <div class="headline">
      <div><h1>Lowe’s · {{ view }}</h1><p>Bathroom Vanities　/　LOWE'S1P-TOOLCAT　·　公开买家页</p></div>
      <el-button :loading="busy" @click="refresh(true)">刷新数据</el-button>
    </div>
    <el-alert v-if="error" :title="error" type="error" :closable="false"/>
    <div class="summary">
      <div>已采商品<strong>{{status.count}}</strong></div>
      <div>已入选品库<strong>{{status.picks}}</strong></div>
      <div>每日计划<strong>{{status.plan.at || '未启用'}}</strong></div>
      <div>最近采集<strong>{{status.jobs[0]?.state || '暂无记录'}}</strong></div>
    </div>
    <section v-if="view==='采集任务'" class="box">
      <div class="tools">
        <el-radio-group v-model="daily"><el-radio-button :value="false">本次采集</el-radio-button><el-radio-button :value="true">今日累计</el-radio-button></el-radio-group>
        <el-input-number v-model="quantity" :min="1" :max="100000" :precision="0" style="width:145px"/>件不同商品
        <el-button type="primary" :disabled="!online || !!running || busy || !quantity" @click="act('/jobs',{quantity,daily})">立即采集</el-button>
        <el-button v-if="running" :disabled="busy || running.state==='暂停中'" @click="act('/jobs/'+running.id+'/pause')">暂停采集</el-button>
      </div>
      <p>今日已采 {{status.today || 0}} 件。{{daily?'只补足今日目标，已采商品不重复计入。':'按本次任务去重，可重新采集历史商品。'}} 保存计划时使用上方数量和模式。</p>
      <div class="tools">
        <b>每日执行</b><input v-model="at" type="time"/>
        <el-button :disabled="!online || busy || !at || !quantity" @click="act('/plan',{at,quantity,daily},'put')">保存计划</el-button>
        <el-button v-if="status.plan.at" :disabled="busy" @click="act('/plan',{at:'',quantity:status.plan.quantity,daily:!!status.plan.daily},'put')">停用</el-button>
        <span v-if="status.plan.at">已保存 {{status.plan.daily?'每日累计':'每次'}} {{status.plan.quantity}} 件</span>
        <small>本机时间 · 每天一次 · 当天已过设定时间将立即补跑</small>
      </div>
      <el-table :data="status.jobs" max-height="260" empty-text="暂无采集记录">
        <el-table-column label="开始时间" min-width="165"><template #default="{row}">{{row.started.replace('T',' ')}}</template></el-table-column>
        <el-table-column prop="state" label="状态" width="90"/>
        <el-table-column label="目标进度" width="170"><template #default="{row}">{{row.quantity ? (row.daily?'今日 ':'本次 ')+(row.baseline+row.count)+' / '+row.quantity : row.done+' / '+row.pages+' 页'}}</template></el-table-column>
        <el-table-column prop="count" label="本次采集" width="92"/>
        <el-table-column prop="message" label="说明" min-width="140"/>
        <el-table-column width="100"><template #default="{row}"><el-button link type="primary" @click="job=row.id;page=1;refresh(true)">查看本次</el-button></template></el-table-column>
      </el-table>
    </section>
    <section class="box">
      <div class="tools">
        <b>{{job?'任务 #'+job:choosing?'候选商品':view==='选品库'?'已选商品':'全部商品'}} · {{visible.length}}</b>
        <el-button v-if="job" link @click="job=0;refresh(true)">返回全部</el-button>
        <el-input v-model="query" placeholder="按标题或商品 ID 搜索" clearable style="width:225px"/>
      </div>
      <div v-if="choosing" class="tools">
        最低评分 <el-input-number v-model="stars" :min="0" :max="5" :step="0.1" :precision="1"/>
        最少评论 <el-input-number v-model="reviews" :min="0" :precision="0"/>
        起售价上限 $ <el-input-number v-model="ceiling" :min="0" :controls="false" placeholder="不限"/>
      </div>
      <p>按新增评论、评分、评论总数排序。变化对比上次采集，首次采集显示 —。价格区间覆盖不同规格。</p>
      <el-table :data="visible.slice((page-1)*20,page*20)" empty-text="暂无符合条件的商品" row-key="id">
        <el-table-column label="Lowe’s 商品" min-width="290">
          <template #default="{row}">
            <div class="product"><img v-if="row.image" :src="row.image" loading="lazy" referrerpolicy="no-referrer"/>
              <div><a :href="row.url" target="_blank" rel="noopener noreferrer">{{row.title}}</a><small>{{row.id}} · {{row.started.slice(0,10)}}</small></div>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="价格 USD" width="150" prop="price"><template #default="{row}">{{row.price==null?'—':'$'+row.price}}{{row.high?' – $'+row.high:''}}</template></el-table-column>
        <el-table-column label="评分" width="80"><template #default="{row}">{{row.rating??'—'}}</template></el-table-column>
        <el-table-column label="评论" width="85"><template #default="{row}">{{row.reviews??'—'}}</template></el-table-column>
        <el-table-column label="评论变化" width="90"><template #default="{row}">{{row.delta.reviews??'—'}}</template></el-table-column>
        <el-table-column label="选品库" width="90" fixed="right"><template #default="{row}">
          <el-button :disabled="busy || !online" link :type="row.picked?'info':'primary'" @click="act('/picks/'+row.id+'?selected='+!row.picked,{},'put')">{{row.picked?'移出':'加入'}}</el-button>
        </template></el-table-column>
      </el-table>
      <el-pagination v-if="visible.length>20" v-model:current-page="page" :page-size="20" :total="visible.length" layout="prev,pager,next"/>
    </section>
  </div>
</template>
<style scoped>
.summary{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin:18px 0}
.summary>div,.box{background:white;border:1px solid #dfe7f0;border-radius:12px;padding:18px;margin-bottom:12px}
.summary>div,small,p{color:#64748b;font-size:13px}
strong{display:block;font-size:22px;color:#163865;margin-top:8px}
.tools,.product{display:flex;align-items:center;gap:12px}
.tools{flex-wrap:wrap;margin-bottom:16px}
.tools :deep(.el-input-number){width:120px}
input{padding:6px;border:1px solid #ccd7e4;border-radius:6px}
.product img{width:60px;height:64px;object-fit:contain}
.product a{color:#164887;text-decoration:none;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.product a:hover{text-decoration:underline}
small{display:block}
.el-pagination{margin-top:16px}
@media(max-width:1050px){.summary{grid-template-columns:repeat(2,1fr)}}
</style>
