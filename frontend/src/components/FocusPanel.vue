<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'
import ProductThumbnail from './ProductThumbnail.vue'
import CompetitorHistory from './CompetitorHistory.vue'

const props = defineProps<{ selection?: boolean }>()
defineEmits(['manage'])
const data = ref<any>(null), error = ref(''), saving = ref(false), settings = ref(false)
const form = ref<any>({}), tab = ref('watched'), pid = ref('')
const points = ref<any[]>([]), detail = ref<any>(null)
const root = '/competitors/focus'
const approved = computed(()=>data.value?.watched.filter((r:any)=>r.approved) || [])
const sampled = computed(()=>data.value?.watched.filter((r:any)=>r.today).length || 0)
const market = ref<any>(null), pressure = ref('')
const rows = computed(()=>{
  const source = props.selection ? approved.value : data.value?.[tab.value] || []
  return pressure.value ? source.filter((x:any)=>x.pressure===pressure.value) : source
})
function signed(n:number|null){ return n==null?'—':(n>0?'+':'')+n }
const fields = [
  ['capacity','监测名额',1,200,1], ['rating','最低评分',0,5,0.1], ['reviews','最低累计评论',0,1000000,1],
  ['days','有效观测天数',2,30,1], ['gaps','允许缺测天数',0,7,1], ['growth','最低评论净增',0,100000,1],
  ['rating_gain','最低评分净增',0,5,0.1], ['swing','最大价格波幅 (%)',0,500,1],
  ['band','竞品价差 ± (%)',5,100,1], ['similarity','相似度下限 (%)',20,100,1],
  ['max_similar','最多相似商品数',0,500,1], ['min_peers','最少可比样本',3,500,1]
] as const
function fail(e:any) {
  const msg = e.response?.data?.detail
  error.value = typeof msg === 'string' ? msg : e.response?.status===422 ? '请检查输入范围和时间' : '重点监测加载失败，请检查服务连接'
}
let version = 0
async function load() {
  const v = ++version
  try {
    const res = await api.get(root)
    if (v===version) {data.value=res.data; error.value=''}
  } catch(e) { if (v===version) fail(e) }
}
async function action(name:string,id='') {
  saving.value=true
  try {
    if (name==='rules') {
      await api.put(root+'/rules',form.value)
      settings.value=false
    } else await api.post(root+'/'+name,null,{params:{pid:id}})
    if (name==='add'||name==='fill') {tab.value='watched';pid.value=''}
    await load()
    ElMessage.success(name==='queue'?'已排队，采集服务空闲后执行':name==='rules'?'规则已保存并重新评估':'重点监测已更新')
  } catch(e) {fail(e);ElMessage.error(error.value)}
  finally {saving.value=false}
}
async function show(row:any) {
  try {points.value=(await api.get(root+'/history/'+row.product_id)).data; detail.value=row}
  catch(e){fail(e)}
}
let timer:ReturnType<typeof setInterval>
onMounted(()=>{load();timer=setInterval(()=>{if(!saving.value && !settings.value && !document.hidden) load()},60000)})
onUnmounted(()=>clearInterval(timer))
</script>
<template>
  <el-alert v-if="error" type="error" :title="error" :closable="false"/>
  <div v-if="data" class="focus">
    <div class="head">
      <div><h2>{{selection?'高增长 · 少相似款':'浴室柜竞品池'}}</h2>
        <p>Home Depot · 本地 TF-IDF 相似度模型 · {{data.total}} 件有详情链接的商品</p>
      </div>
      <el-button @click="load">刷新</el-button>
      <el-button v-if="selection" type="primary" @click="$emit('manage')">管理监测池</el-button>
      <template v-else>
        <el-button @click="form={...data.rules}; settings=true">调整规则</el-button>
        <el-button :disabled="saving || !data.eligible || data.watched.length>=data.rules.capacity" @click="action('fill')">自动补满名额</el-button>
        <el-button v-if="data.queued" :disabled="saving" @click="action('cancel')">取消排队</el-button>
        <el-button v-else type="primary" :loading="saving" @click="action('queue')">补满并采详情</el-button>
      </template>
    </div>
    <div class="stats">
      <div>固定监测<strong>{{data.watched.length}} / {{data.rules.capacity}}</strong></div>
      <div>今日有效详情<strong>{{sampled}}</strong></div>
      <div>库内相似款少<strong>{{data.watched.filter((r:any)=>r.pressure==='相似款少').length}}</strong></div>
      <div>符合推荐条件<strong>{{approved.length}}</strong></div>
    </div>
    <div class="criteria">
      最近 {{data.rules.days+data.rules.gaps}} 天取 {{data.rules.days}} 个有效日 · 评论净增 ≥ {{data.rules.growth}} · 评分净增 ≥ {{data.rules.rating_gain}} · 价格波幅 ≤ {{data.rules.swing}}% · 库内相似商品 ≤ {{data.rules.max_similar}} 件
    </div>
    <p v-if="!selection">{{data.rules.enabled?'每天 '+data.rules.at+' 自动补位并排队':'每日自动采集未开启'}}　·　{{data.message}}。与常规任务串行，排队不会打断正在运行的任务。</p>
    <details><summary>查看评分及推荐依据</summary>
      <p>初筛要求评分 ≥ {{data.rules.rating}}，累计评论 ≥ {{data.rules.reviews}}。不足两个有效日，按校正评分 55% 和相似款稀缺程度 45% 排队。之后按评论增长 35%、评分增长 20%、价格稳定 15%、稀缺程度 30% 排序。只有各项门槛都通过才推荐。</p>
      <p>模型从全库商品标题学习属性权重，比较宽度相差 1 英寸内、价格相差 ±{{data.rules.band}}% 的商品。排除已知盆数、安装方式或台面配置不一致的款式。相似度 ≥ {{data.rules.similarity}}% 计为相似。至少需 {{data.rules.min_peers}} 件样本和 3 个已知品牌，缺失记录可能改变结论时暂缓推荐。</p>
      <p>只计价格、评分、评论齐全的详情观测日。同日只计一次，最近有效日需为今天或昨天，评论回落需复核。波幅为最高与最低价之差除以首日价。变体可能共享评价，评论和评分增幅只能作为销售线索。竞争判断仅覆盖采集库。</p>
    </details>
    <div v-if="!selection" class="bar">
      <el-radio-group v-model="tab"><el-radio-button value="watched">监测中 {{data.watched.length}}</el-radio-button><el-radio-button value="candidates">待选 {{data.eligible}}</el-radio-button><el-radio-button value="excluded">已排除 {{data.excluded.length}}</el-radio-button></el-radio-group>
      <el-select v-model="pressure" clearable placeholder="全部竞争情况" style="width:156px"><el-option v-for="name in ['相似款少','相似款多','样本不足']" :key="name" :value="name" :label="name"/></el-select>
      <el-input v-model="pid" style="width:190px" placeholder="采集库中的商品 ID" clearable/>
      <el-button :disabled="!pid.trim() || saving" @click="action('add',pid.trim())">手动加入</el-button>
    </div>
    <p v-if="!selection && tab==='candidates'">按优先分展示前 50 件，可手动加入。自动补位只填空位，保留现有监测对象。</p>
    <el-table :data="rows" max-height="540" row-key="product_id" :empty-text="selection?'尚无达标商品。详情观测满期且符合规则后自动出现。':tab==='watched'?'暂无监测对象，可自动补满名额或输入 ID 加入。':'暂无商品'">
      <el-table-column label="竞品" min-width="250"><template #default="{row}">
        <div class="product"><ProductThumbnail :src="row.image_url" :alt="row.title"/>
          <div><a :href="row.url" target="_blank" rel="noopener noreferrer" :title="row.title">{{row.title || row.product_id}}</a><small>{{row.brand}} · {{row.product_id}}</small></div>
        </div>
      </template></el-table-column>
      <el-table-column label="优先分" width="85"><template #default="{row}"><el-tooltip :content="row.why"><b>{{row.score??'—'}}</b></el-tooltip></template></el-table-column>
      <el-table-column label="最新 USD / 评分" width="130"><template #default="{row}">{{row.price??'—'}} / {{row.rating??'—'}}<small>{{row.reviews??'—'}} 条评论</small></template></el-table-column>
      <el-table-column v-if="selection || tab==='watched'" label="有效日" width="122"><template #default="{row}">{{row.days}} / {{data.rules.days}} · {{row.today?'已采':'待采'}}<el-progress :percentage="Math.floor(row.days*100/data.rules.days)" :show-text="false"/></template></el-table-column>
      <el-table-column label="库内竞争" width="128"><template #default="{row}">
        <el-button link type="primary" @click="market=row">{{row.pressure}} ↗</el-button>
        <small>相似 {{row.similar}} / 可比 {{row.peers}}</small>
      </template></el-table-column>
      <el-table-column v-if="selection || tab==='watched'" label="评论 / 评分净增" width="130"><template #default="{row}">
        {{signed(row.delta)}} / {{signed(row.rating_gain)}}
        <small>波幅 {{row.swing==null?'—':row.swing+'%'}}</small>
      </template></el-table-column>
      <el-table-column :label="selection || tab==='watched'?'评估结果':'初筛依据'" min-width="150"><template #default="{row}"><span :class="{pass:row.approved}">{{selection || tab==='watched'?row.verdict:row.why}}</span><small v-if="row.recent">最近有效 {{row.recent}}</small></template></el-table-column>
      <el-table-column label="操作" fixed="right" width="120"><template #default="{row}">
        <el-button v-if="selection || tab==='watched'" link type="primary" @click="show(row)">详情趋势</el-button>
        <el-button v-if="!selection" :disabled="saving" link @click="action(tab==='excluded'?'restore':tab==='watched'?'remove':'add',row.product_id)">{{tab==='excluded'?'解除排除':tab==='watched'?'移出':'加入'}}</el-button>
      </template></el-table-column>
    </el-table>
    <el-dialog :model-value="!!market" @close="market=null" title="同尺寸、近价竞品对比" width="min(850px,94vw)" destroy-on-close>
      <template v-if="market">
        <strong>{{market.title}}</strong>
        <p>{{market.why}} · {{market.pressure}}。另有 {{market.missing_peers}} 件价格或规格不完整，其中 {{market.uncertain}} 件可能相似。</p>
        <p>按标题属性相似度列出最接近的 8 件。达到 {{data.rules.similarity}}% 才计为相似，未收录的市场商品无法评估。</p>
        <el-table :data="market.examples" max-height="420" empty-text="没有足够的可比商品">
          <el-table-column label="相似度" width="100"><template #default="{row}"><b :class="{pass:row.similarity>=data.rules.similarity}">{{row.similarity}}%</b></template></el-table-column>
          <el-table-column label="竞品" min-width="280"><template #default="{row}"><div class="product"><ProductThumbnail :src="row.image_url" :alt="row.title"/><div><a :href="row.url" target="_blank" rel="noopener noreferrer">{{row.title}}</a><small>{{row.brand}} · {{row.product_id}}</small></div></div></template></el-table-column>
          <el-table-column label="价格 USD" prop="price" width="110"/>
        </el-table>
      </template>
    </el-dialog>
    <el-dialog v-model="settings" title="重点监测规则" width="min(640px,94vw)">
      <div class="fields"><label v-for="f in fields" :key="f[0]">{{f[1]}}<el-input-number v-model="form[f[0]]" :min="f[2]" :max="f[3]" :step="f[4]" :precision="f[4]===1?0:1"/></label></div>
      <div class="bar"><el-switch v-model="form.enabled" active-text="每日自动采详情"/><el-time-select v-model="form.at" start="00:00" end="23:45" step="00:15" :clearable="false" style="width:130px"/></div>
      <p>按电脑本地时间运行。若今天的时间已过且尚未执行，开启后会排队。移出商品不会自动补回，可在已排除列表恢复。</p>
      <template #footer><el-button @click="settings=false">取消</el-button><el-button type="primary" :loading="saving" @click="action('rules')">保存并重新评估</el-button></template>
    </el-dialog>
    <el-dialog :model-value="!!detail" @close="detail=null" width="min(960px,94vw)" title="重点监测 · 详情页历史" destroy-on-close>
      <p>{{detail?.title}}</p><p>{{detail?.why}}</p>
      <p v-if="detail">评论净增 {{signed(detail.delta)}} · 评分净增 {{signed(detail.rating_gain)}} · 价格净变化 {{signed(detail.price_change)}}% · 波幅 {{detail.swing??'—'}}% · {{detail.verdict}}</p><CompetitorHistory :points="points"/>
    </el-dialog>
  </div>
</template>
<style scoped>
.focus{padding:22px;background:white;border:1px solid #dee6f0;border-radius:14px;margin:16px 0}
.head,.bar,.product{display:flex;align-items:center;gap:9px;flex-wrap:wrap}
.head>div{margin-right:auto}.head h2{margin:0;font-size:18px}.head button,.bar button{margin-left:0}
.focus p,details{color:#677892;font-size:13px;line-height:1.7;margin:7px 0}summary{cursor:pointer;color:#4160a5}
.stats,.fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:18px 0}
.stats>div{padding:16px;background:#f4f7fc;border-radius:10px;color:#63748c;font-size:13px}
.stats strong{display:block;color:#173354;font-size:24px;margin-top:6px}.stats>div:last-child{background:#eaf8f3}.stats>div:last-child strong,.pass{color:#087658}
.criteria{font-size:13px;color:#284879;line-height:1.8}.bar{margin:18px 0}.product{flex-wrap:nowrap}.product>div{min-width:0}.product a{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;text-decoration:none;color:#244275;line-height:1.5}small{display:block;color:#7689a1}.fields label{display:grid;gap:8px}b{color:#345fc8;cursor:help}
</style>
