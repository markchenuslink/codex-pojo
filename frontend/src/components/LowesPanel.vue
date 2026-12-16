<script setup lang="ts">
import axios from 'axios'
import LowesSupply from './LowesSupply.vue'
const supply = ref<any>(null)
const bookmarksOnly = ref(false)
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'

const props = defineProps<{view:string}>()
const api = axios.create({baseURL:'http://127.0.0.1:8002',timeout:10000})
const status = ref<any>({jobs:[],plan:{},count:0,picks:0})
const items = ref<any[]>([])
const focus = ref<any>({items:[]}), rules = ref<any>(null)
const batchSize = ref(100)
const tracked = computed(()=>focus.value.items.filter((item:any)=>!item.admitted))
const measured = computed(()=>tracked.value.filter((item:any)=>item.samples[0]?.day===new Date().toLocaleDateString('sv-SE')).length)
const mode = ref('new')
const onlyNew = computed(()=>mode.value==='new')
watch(mode,value=>daily.value=value==='daily')
const job = ref(0), quantity = ref(24), daily = ref(false), at = ref('09:00')
const busy = ref(false), error = ref(''), online = ref(false)
const query = ref(''), stars = ref(4), reviews = ref(20), ceiling = ref<number>()
const page = ref(1)
const running = computed(()=>status.value.jobs.find((j:any)=>['采集中','暂停中'].includes(j.state)))
const blocked = computed(()=> !online.value ? '服务未连接' : running.value ? '采集任务执行中' :
  status.value.watch?.running ? '重点监测中' : busy.value ? '正在提交' : !quantity.value ? '请填写数量' : '')
const choosing = computed(()=>props.view==='规则选品')
const visible = computed(()=>items.value.filter(r=>
  (!bookmarksOnly.value || r.picked) &&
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
      mode.value=data.plan.at?(data.plan.only_new?'new':data.plan.daily?'daily':'run'):'new'
      at.value=data.plan.at || '09:00'
    }
    status.value=data
    if(['云仓匹配','选品库'].includes(props.view)){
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
    const next=JSON.stringify([data.jobs[0],data.bookmarks,job.value])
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
      error.value=e.response?.data?.detail || 'Lowe’s 服务未连接，请运行 start-lowes.bat。Home Depot 可单独使用。'
    }
  }
}
async function act(path:string,body:any={},method='post'){
  busy.value=true
  try{
    const response=await api.request({method,url:path,data:body})
    if(path.startsWith('/watch/fill')) ElMessage.success('已加入 '+response.data.added+' 件重点商品')
    if(path==='/watch/rules') ElMessage.success('已保存监测计划与入库条件')
    if(path==='/jobs') job.value=0
    await refresh(true)
    if(path==='/plan') ElMessage.success(body.at?'已保存每日计划':'已停用每日计划')
  }catch(e:any){ const d=e.response?.data?.detail; ElMessage.error(typeof d==='string'?d:d?'请检查时间与各项数值是否完整':'请求失败，请检查 Lowe’s 服务') }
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
      <template v-if="view==='重点监测'">
        <div>今日有效 / 待跟踪<strong>{{measured}} / {{tracked.length}}</strong></div>
        <div>五日达标入库<strong>{{focus.items.length-tracked.length}}</strong></div>
        <div>每日监测<strong>{{focus.rules?.enabled?focus.rules.at:'未启用'}}</strong></div>
        <div>当前状态<strong>{{focus.running?'监测中':focus.queued?'排队中':'空闲'}}</strong></div>
      </template>
      <template v-else>
        <div>已采商品<strong>{{status.count}}</strong></div>
        <div>已入选品库<strong>{{status.picks}}</strong></div>
        <div>每日计划<strong>{{status.plan.at || '未启用'}}</strong></div>
        <div>最近采集<strong>{{status.jobs[0]?.state || '暂无记录'}}</strong></div>
      </template>
    </div>
    <section v-if="view==='采集任务'" class="box">
      <div class="tools">
        <el-radio-group v-model="mode"><el-radio-button value="new">只采新品</el-radio-button><el-radio-button value="run">本次采集</el-radio-button><el-radio-button value="daily">今日累计</el-radio-button></el-radio-group>
        <el-input-number v-model="quantity" :min="1" :max="100000" :precision="0" style="width:145px"/>件不同商品
        <el-button type="primary" :disabled="!!blocked" @click="act('/jobs',{quantity,daily,only_new:onlyNew})">{{blocked || '立即采集'}}</el-button>
        <el-button v-if="running" :disabled="busy || running.state==='暂停中'" @click="act('/jobs/'+running.id+'/pause')">暂停采集</el-button>
      </div>
      <div v-if="running?.quantity" class="progress">
        <b>#{{running.id}} · {{running.only_new?'新增商品':running.daily?'今日累计':'本次采集'}} {{running.count+running.baseline}} / {{running.quantity}}</b>
        <el-progress :percentage="Math.min(100,Math.floor((running.count+running.baseline)*100/running.quantity))"/>
        <small>{{running.message || '正在连接紫鸟店铺并读取商品…'}}</small>
      </div>
      <p>今日已采 {{status.today || 0}} 件。{{onlyNew?'按最新上架排序，先查全类目，再按宽度分区补采。仅计 Lowe’s 库中从未出现过的商品 ID。':daily?'只补足今日目标，已采商品不重复计入。':'按本次任务去重，可重新采集历史商品。'}} 加载异常时自动刷新，访问受限时保留断点。</p>
      <el-alert v-if="status.watch?.running" type="info" :closable="false"
        :title="'Lowe’s 店铺正在执行重点监测 · '+status.watch.message"
        description="监测和列表采集共用一个紫鸟店铺。监测结束后按钮会自动恢复，也可到「重点监测」停止本次监测。"/>
      <div class="tools">
        <b>每日执行</b><input v-model="at" type="time"/>
        <el-button :disabled="!online || busy || !at || !quantity" @click="act('/plan',{at,quantity,daily,only_new:onlyNew},'put')">{{status.plan.at?'更新每日计划':'启用每日计划'}}</el-button>
        <el-button v-if="status.plan.at" :disabled="busy" @click="act('/plan',{at:'',quantity:status.plan.quantity,daily:!!status.plan.daily,only_new:!!status.plan.only_new},'put')">停用</el-button>
        <span v-if="status.plan.at">已保存 {{status.plan.only_new?'只采新品':status.plan.daily?'每日累计':'每次'}} {{status.plan.quantity}} 件</span>
        <small>本机时间 · 每天一次 · 当天已过设定时间将立即补跑</small>
      </div>
      <el-table :data="status.jobs" max-height="260" empty-text="暂无采集记录">
        <el-table-column label="开始时间" min-width="165"><template #default="{row}">{{row.started.replace('T',' ')}}</template></el-table-column>
        <el-table-column prop="state" label="状态" width="90"/>
        <el-table-column label="目标进度" width="170"><template #default="{row}">{{row.quantity ? (row.only_new?'新品 ':row.daily?'今日 ':'本次 ')+(row.baseline+row.count)+' / '+row.quantity : row.done+' / '+row.pages+' 页'}}</template></el-table-column>
        <el-table-column prop="count" label="本次采集" width="92"/>
        <el-table-column prop="message" label="说明" min-width="140"/>
        <el-table-column width="150" fixed="right"><template #default="{row}"><el-button link type="primary" @click="job=row.id;page=1;refresh(true)">查看本次</el-button>
          <el-button v-if="row.quantity && ['已暂停','中断','不完整'].includes(row.state)" link type="primary" :disabled="busy||!!running||!!status.watch?.running" @click="act('/jobs/'+row.id+'/resume')">续采</el-button>
        </template></el-table-column>
      </el-table>
    </section>
    <section v-if="view==='重点监测'" class="box">
      <template v-if="rules">
        <div class="tools"><b>连续 5 天 · 动销达标且竞争较低，匹配有货 GIGA SKU 入库</b>
          <el-switch v-model="rules.enabled" active-text="每日监测"/><input type="time" v-model="rules.at"/>
          <el-button :disabled="busy" @click="act('/watch/rules',rules,'put')">保存设置</el-button>
        </div>
        <div class="tools">
          最低评分 <el-input-number v-model="rules.rating" :step="0.1" :min="0" :max="5"/>
          最少评论 <el-input-number v-model="rules.reviews" :min="0" :precision="0"/>
          评论净增 ≥ <el-input-number v-model="rules.growth" :min="0" :precision="0"/>
          评分增幅 ≥ <el-input-number v-model="rules.gain" :step="0.1" :min="0" :max="5"/>
          价格波动 ≤ <el-input-number v-model="rules.swing" :min="0" :max="500"/>%
          评论增幅 ≥ <el-input-number v-model="rules.growth_pct" :min="0" :max="10000"/>%
          单日涨跌幅 ≤ <el-input-number v-model="rules.daily_limit" :min="0" :max="500"/>%
          最少可比款 <el-input-number v-model="rules.min_peers" :precision="0" :min="3" :max="500"/>
          最多相似款 <el-input-number v-model="rules.max_similar" :precision="0" :min="0" :max="500"/>
        </div>
        <p>按本机自然日取一次详情，缺测会中断连续天数。第 5 天起滚动评估，评论数不能回落。价格波动按最高价与最低价的差除以首日价格计算。入库后停止监测。</p>
        <div class="tools">
          <b>监测列表 {{focus.items.length}} 件</b>
          <el-input-number v-model="batchSize" :min="1" :max="500" :precision="0"/>
          <el-button :disabled="busy||!batchSize" @click="act('/watch/fill?limit='+batchSize)">批量加入</el-button>
          <el-button type="primary" :disabled="busy||!!focus.running||!!focus.queued||!focus.items.length" @click="act('/watch/run')">立即补测</el-button>
          <el-button v-if="focus.running||focus.queued" @click="act('/watch/stop')">停止本次</el-button>
          <small>{{focus.queued?'等待店铺空闲':focus.message}}</small>
        </div>
        <p>优先选择达到评分和评论门槛的商品。数量不足时先补评论数达标的商品，再按评分、评论数排序补足。自动入库条件保持不变。</p>
        <el-table :data="focus.items" row-key="id" empty-text="可从规则选品加入商品，也可使用上方按钮批量加入">
          <el-table-column type="expand"><template #default="{row}">
            <p v-for="s in row.samples" :key="s.day">{{s.day}}　价格 $ {{s.price}}　评分 {{s.rating}}　评论 {{s.reviews}}</p>
            <p v-if="!row.samples.length">暂无有效详情记录</p>
          </template></el-table-column>
          <el-table-column label="商品" min-width="210"><template #default="{row}"><a :href="row.url" target="_blank" rel="noopener">{{row.title}}</a></template></el-table-column>
          <el-table-column label="有效日" width="80"><template #default="{row}">{{row.metrics.days}} / 5</template></el-table-column>
          <el-table-column label="评论净增" width="90"><template #default="{row}">{{row.metrics.delta??'—'}}</template></el-table-column>
          <el-table-column label="评分变化" width="90"><template #default="{row}">{{row.metrics.gain??'—'}}</template></el-table-column>
          <el-table-column label="价格波动" width="90"><template #default="{row}">{{row.metrics.swing==null?'—':row.metrics.swing+'%'}}</template></el-table-column>
          <el-table-column label="动销判断" min-width="160"><template #default="{row}">{{row.admitted?'已于 '+row.admitted+' 入库':row.metrics.approved?'动销达标，详见云仓匹配':row.metrics.reason}}</template></el-table-column>
          <el-table-column width="85"><template #default="{row}"><el-button link @click="act('/watch/member/'+row.id+'?selected=false',{},'put')">移出监测</el-button></template></el-table-column>
        </el-table>
      </template>
    </section>
    <template v-else-if="view==='云仓匹配'||view==='选品库'">
      <LowesSupply v-if="supply" :key="view" :data="supply" :library="view==='选品库'"/>
    </template>
    <section v-else class="box">
      <div class="tools">
        <b>{{job?'任务 #'+job:choosing?'竞品初筛':'全部商品'}} · {{visible.length}}</b>
        <el-checkbox v-model="bookmarksOnly" @change="page=1">仅看收藏</el-checkbox>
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
        <el-table-column label="重点监测" width="95" fixed="right"><template #default="{row}">
          <el-button link type="primary" :disabled="busy||!online||status.watching?.includes(row.id)" @click="act('/watch/member/'+row.id+'?selected=true',{},'put')">{{status.watching?.includes(row.id)?'已加入':'加入监测'}}</el-button>
        </template></el-table-column>
        <el-table-column label="竞品收藏" width="90" fixed="right"><template #default="{row}">
          <el-button :disabled="busy || !online" link :type="row.picked?'info':'primary'" @click="act('/picks/'+row.id+'?selected='+!row.picked,{},'put')">{{row.picked?'移出':'加入'}}</el-button>
        </template></el-table-column>
      </el-table>
      <el-pagination v-if="visible.length>20" v-model:current-page="page" :page-size="20" :total="visible.length" layout="prev,pager,next"/>
    </section>
  </div>
</template>
<style scoped>
.progress{padding:14px 18px;background:#f0f6ff;border-radius:8px;color:#19457e}
.progress .el-progress{margin:7px 0}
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
