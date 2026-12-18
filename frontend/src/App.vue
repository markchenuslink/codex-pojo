<script setup lang="ts">
import { user } from './team'
const isAdmin = computed(()=>!user.value || user.value.role==='admin')
const teamMode=import.meta.env.PROD
import TeamMenu from './TeamMenu.vue'
import {suppliersByName, points, scoreHint, readReport, report as supplierReport} from './supplierScores'
import SupplierPanel from './components/SupplierPanel.vue'
import ModelSettings from './components/ModelSettings.vue'
import ListingSheets from './components/ListingSheets.vue'
import LowesPanel from './components/LowesPanel.vue'
import { ref, onMounted, onUnmounted, computed, reactive } from 'vue'
import { api } from './api'
import { ElMessage, ElMessageBox } from 'element-plus'
import ProductThumbnail from './components/ProductThumbnail.vue'

import MonitorPanel from './components/MonitorPanel.vue'
import CompetitorHistory from './components/CompetitorHistory.vue'
import { DataBoard, Goods, Refresh, Search, Setting, TrendCharts, Box, Shop, EditPen, CollectionTag, ArrowDown, ArrowRight } from '@element-plus/icons-vue'


const sections = ['每日监控','采集计划','分区管理','执行记录']
const section = ref(sections[0]!), collectionOpen = ref(false)
const scope = ref('Bathroom Vanities')
const supported = computed(()=>scope.value === 'Bathroom Vanities')
const running = computed(()=>captures.value.find(c=>['运行中','暂停中'].includes(c.status)))
function openSection(label:string) {
  section.value = label
  collectionOpen.value = true
  captureError.value = ''
  selectMenu('采集任务')
}
const active = ref('总览'), treeOpen = ref(false)
const overview = ref<any>({ products: 0, low_stock: 0, categories: [] })
const categories = ref<any[]>([]), products = ref<any[]>([]), q = ref(''), busy = ref(false)
const result = ref<any>(null), page = ref(1), total = ref(0)
const captures = ref<any[]>([]), captureError = ref(''), captureBusy = ref(false), captureItems = ref<any[]>([]), capturePageNo = ref(1), captureTotal = ref(0), selectedCapture = ref<number | null>(null), captureSources = ref<any[]>([])
const competitorFilter = reactive({ platform: 'homedepot', category: '', min_price: undefined as number | undefined, max_price: undefined as number | undefined, min_rating: undefined as number | undefined, min_reviews: undefined as number | undefined })
const schedules = ref<any[]>([]), scheduleForm = reactive({ platform: 'homedepot', category: 'bathroom-vanities', giga_category: 'Bathroom Vanities', start_at: '', days: 7, daily_target: 1000 }), scheduleBusy = ref(false)
const partitionForm = reactive({category: 'with-tops', url: ''})
const selectionBusy = ref(false), selectionResult = ref<any>(null)
async function startPartition() {
  captureError.value = ''; captureBusy.value = true
  try { const r = await api.post('/competitors/category-runs', {category: partitionForm.category, giga_category: 'Bathroom Vanities', partition_url: partitionForm.url.trim()}); section.value = '执行记录'; selectedCapture.value = r.data.id; await loadCaptures(); await loadCaptureItems() }
  catch (e: any) { captureError.value = e.response?.data?.detail || e.message } finally { captureBusy.value = false }
}
async function runCandidates() {
  selectionBusy.value = true; captureError.value = ''
  try { selectionResult.value = (await api.get('/selection/candidates', {params:{category: 'Bathroom Vanities'}})).data }
  catch (e: any) { captureError.value = e.response?.data?.detail || e.message } finally { selectionBusy.value = false }
}
const clientState = ref<any>(null)
async function loadClientStatus() { try { clientState.value = (await api.get('/competitors/client-status')).data } catch { clientState.value = { state: 'error', message: '无法检查紫鸟客户端' } } }
const vanityOpen = ref(false), vanityItem = ref<any>(null), vanityFields = ref<Record<string, string>>({}), vanityError = ref('')
async function showVanity(row: any, source: string) {
  vanityError.value = ''; vanityItem.value = null; vanityOpen.value = true
  try {
    const captureId = row.capture_id || selectedCapture.value
    const r = await api.get('/bathroom-vanities/attributes', { params: { source, ...(source === 'homedepot' ? { capture_id: captureId } : {}) } })
    vanityFields.value = r.data.fields
    vanityItem.value = r.data.items.find((x: any) => source === 'giga' ? x.sku === row.sku : x.product_id === row.product_id)
    if (!vanityItem.value) vanityError.value = '该商品不在所选浴室柜数据中。'
  } catch (e: any) { vanityError.value = e.response?.data?.detail || e.message }
}
const historyOpen = ref(false), historyTitle = ref(''), historyPoints = ref<any[]>([])
async function showHistory(row: any) { try { const categoryName = row.monitor ? scope.value : active.value === '历史竞品查询' ? competitorFilter.category : captures.value.find(c => c.id === selectedCapture.value)?.giga_category; if (!categoryName) { captureError.value = '请先为采集记录关联 GIGA 类目'; return }; const r = await api.get(`/competitors/history/${encodeURIComponent(row.product_id)}`, { params: { giga_category: categoryName } }); historyTitle.value = `${row.title || row.product_id} · 变化趋势`; historyPoints.value = r.data.points; historyOpen.value = true } catch (e: any) { captureError.value = e.response?.data?.detail || e.message } }
async function loadSchedules() { try { schedules.value = (await api.get('/competitors/schedules')).data } catch (e: any) { captureError.value = e.response?.data?.detail || e.message } }
const startNow = ref(false)
async function saveSchedule() {
  scheduleBusy.value = true
  captureError.value = ''
  const payload = { ...scheduleForm, start_at: startNow.value ? 'now' : scheduleForm.start_at }
  try {
    try {
      await api.post('/competitors/schedules', payload)
    } catch (e:any) {
      // Older servers require a future local timestamp. Retry only after explicit rejection.
      if (payload.start_at !== 'now' || e.response?.status !== 400 ||
          e.response.data?.detail !== '开始时间格式无效') throw e
      const date = new Date(Date.now() + 10000)
      payload.start_at = new Date(date.getTime() - date.getTimezoneOffset()*60000).toISOString().slice(0,19)
      await api.post('/competitors/schedules', payload)
    }
    await loadSchedules()
  } catch (e:any) {
    const detail = e.response?.data?.detail
    captureError.value = Array.isArray(detail) ? detail.map(item=>item.msg).join('，') : detail || e.message
  } finally { scheduleBusy.value = false }
}
async function stopSchedule(id: number) { try { await api.post(`/competitors/schedules/${id}/stop`); await loadSchedules() } catch (e: any) { captureError.value = e.response?.data?.detail || e.message } }
async function updateCaptureCategory(row: any, value: string) { try { await api.put(`/competitors/captures/${row.id}/category`, { giga_category: value }); await loadCaptures() } catch (e: any) { captureError.value = e.response?.data?.detail || e.message; await loadCaptures() } }
async function resumeCapture(row: any) { try { captureError.value = ''; await api.post(`/competitors/captures/${row.id}/resume`); selectedCapture.value = row.id; await loadCaptures(); await loadCaptureItems() } catch (e: any) { captureError.value = e.response?.data?.detail || e.message } }
async function pauseCapture(row: any) { try { captureError.value = ''; await api.post(`/competitors/captures/${row.id}/pause`); await loadCaptures() } catch (e: any) { captureError.value = e.response?.data?.detail || e.message } }
async function deleteCapture(row: any) {
  try { await ElMessageBox.confirm(`删除任务 #${row.id} 将同时删除该次采集的 ${row.count} 条商品数据及其历史趋势记录。`, '删除采集记录', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }) }
  catch { return }
  try { await api.delete(`/competitors/captures/${row.id}`); if (selectedCapture.value === row.id) { selectedCapture.value = null; captureItems.value = []; captureTotal.value = 0 }; await loadCaptures() } catch (e: any) { captureError.value = e.response?.data?.detail || e.message }
}
function formatTime(value: string | null | undefined) { if (!value) return '—'; const d = new Date(value); if (Number.isNaN(d.getTime())) return '—'; const pad = (n: number) => String(n).padStart(2, '0'); return `${d.getFullYear()}年${pad(d.getMonth()+1)}月${pad(d.getDate())}日${pad(d.getHours())}时${pad(d.getMinutes())}分` }
function categoryLabel(key: string) { return key === 'bathroom-vanities' ? '浴室柜' : key === 'with-tops' ? '浴室柜（带台面）' : key === 'without-tops' ? '浴室柜（不带台面）' : '其他 / 试采' }
async function applyCompetitorFilters() { captureError.value = ''; if (competitorFilter.min_price != null && competitorFilter.max_price != null && competitorFilter.min_price > competitorFilter.max_price) { captureError.value = '最低价格不能高于最高价格'; return }; capturePageNo.value = 1; await loadCaptureItems() }
async function loadCaptures() { try { captures.value = (await api.get('/competitors/captures')).data } catch (e: any) { captureError.value = e.response?.data?.detail || e.message } }
async function loadCaptureItems() { try { if (active.value === '历史竞品查询') { if (!competitorFilter.category) { captureItems.value = []; captureTotal.value = 0; captureSources.value = []; return }; const r = await api.get('/competitors/items', { params: { page: capturePageNo.value, size: 100, giga_category: competitorFilter.category, min_price: competitorFilter.min_price, max_price: competitorFilter.max_price, min_rating: competitorFilter.min_rating, min_reviews: competitorFilter.min_reviews } }); captureItems.value = r.data.items; captureTotal.value = r.data.total; captureSources.value = r.data.sources; return }; if (selectedCapture.value == null) return; const r = await api.get(`/competitors/captures/${selectedCapture.value}/items`, { params: { page: capturePageNo.value, size: 100 } }); captureItems.value = r.data.items; captureTotal.value = r.data.total } catch (e: any) { captureError.value = e.response?.data?.detail || e.message } }
async function selectCapture(row: any) { selectedCapture.value = row.id; capturePageNo.value = 1; await loadCaptureItems() }
async function capturePage(detailsOnly = false) {
  captureBusy.value = true; captureError.value = ''
  try { const r = await api.post('/competitors/category-runs', { category: 'bathroom-vanities', details_only: detailsOnly, daily_target: detailsOnly ? 0 : scheduleForm.daily_target, giga_category: detailsOnly ? 'Bathroom Vanities' : scheduleForm.giga_category }); section.value = '执行记录'; selectedCapture.value = r.data.id; capturePageNo.value = 1; await loadCaptures(); await loadCaptureItems() }
  catch (e: any) { captureError.value = e.response?.data?.detail || e.message }
  finally { captureBusy.value = false }
}
const filters = reactive({ category: '', stockStatus: '', minStock: undefined as number | undefined, maxStock: undefined as number | undefined })
const market = ref(localStorage.getItem('giga.market') === 'lowes' ? 'lowes' : 'hd')
const platformView = ref('采集任务')
const marketCategory=ref(localStorage.getItem('giga.competitorCategory') || 'Bathroom Vanities')
function chooseMarketCategory(category:string){
  marketCategory.value=category
  localStorage.setItem('giga.competitorCategory',category)
}
function collectCategory(category:string){
  chooseMarketCategory(category)
  platformView.value='采集任务'
  active.value=platformTitle.value
}
const platformTitle = computed(()=>market.value==='hd'?'Home Depot':'Lowe’s')
const views = ['采集任务','重点监测','规则选品','云仓匹配','选品库']
function switchMarket(value:string) {
  if(!['Home Depot','Lowe’s'].includes(active.value)) platformView.value='采集任务'
  market.value=value
  localStorage.setItem('giga.market',value)
  active.value=platformTitle.value
}
const menu = computed(() => [['总览', DataBoard], ['全部产品', Goods],
  ['采集任务', Refresh],['重点监测',DataBoard],['规则选品', TrendCharts],['云仓匹配', Goods],['选品库', CollectionTag],
  ...(market.value==='hd' ? [['采集工具',Setting]] : []),
  ...(user.value?.role==='viewer'?[]:[['Listing 审核', EditPen]]), ['供应商', Shop],
  ...(isAdmin.value?[['设置', Setting]]:[])] as any[])
const isCategory = computed(() => categories.value.some(c => c.name === active.value))

async function load() {
  overview.value = (await api.get('/overview')).data
  categories.value = overview.value.categories || []
  if(!categories.value.some(c=>c.name===marketCategory.value))chooseMarketCategory('Bathroom Vanities')
  await loadProducts()
}
const productLoading = ref(false)
const productSort = reactive({ prop: '', order: '' })
const stockPeriods = [
  { key: '24h', label: '24h库存变化' }, { key: '3d', label: '3天库存变化' },
  { key: '7d', label: '近一周库存变化' }, { key: '30d', label: '近一月库存变化' },
]
function sortProducts({ prop, order }: { prop: string, order: string | null }) {
  productSort.prop = order ? prop : ''
  productSort.order = order || ''
  page.value = 1
  loadProducts()
}
let productRequest = 0
async function loadProducts() {
  const request = ++productRequest
  productLoading.value = true
  products.value = []
  try {
    const { data } = await api.get('/products', { params: {
      q: q.value, category: filters.category, stock_status: filters.stockStatus,
      min_stock: filters.minStock, max_stock: filters.maxStock, page: page.value, size: 100,
      sort_by: productSort.prop || undefined, sort_order: productSort.order === 'descending' ? 'desc' : 'asc',
    } })
    if (request !== productRequest) return
    products.value = data.items
    total.value = data.total
  } catch {
    if (request !== productRequest) return
    total.value = 0
    ElMessage.error('商品加载失败，请重试')
  } finally {
    if (request === productRequest) productLoading.value = false
  }
}
function selectCategory(name: string) { active.value = name; filters.category = name; treeOpen.value = true; page.value = 1; q.value = ''; loadProducts() }
function selectMenu(name: string) {
  if (name === '采集任务') treeOpen.value = false
  if (name === '全部产品') { treeOpen.value = !treeOpen.value; active.value = '全部产品'; filters.category = ''; page.value = 1; q.value = ''; loadProducts(); return }
  active.value = name
  if (name === '采集任务' || name === '历史竞品查询') { openCaptures(); if (name === '采集任务') { loadSchedules(); loadClientStatus() } }
  if (name === '总览') { filters.category = ''; page.value = 1; loadProducts() }
}
function applyFilters() { active.value = '全部产品'; page.value = 1; loadProducts() }
async function openCaptures() {
  await loadCaptures()
  if (active.value === '历史竞品查询') { await applyCompetitorFilters(); return }
  if (section.value==='执行记录' && selectedCapture.value == null) {
    const latest = captures.value.find(c => c.count > 0)
    if (latest) await selectCapture(latest)
  }
}
function resetFilters() { filters.category = ''; filters.stockStatus = ''; filters.minStock = undefined; filters.maxStock = undefined; q.value = ''; page.value = 1; active.value = '全部产品'; loadProducts() }
function money(value: number | null | undefined) { return value == null ? '—' : '$' + Number(value).toFixed(2) }
function delta(value: number | null | undefined) { return value == null ? '—' : (value > 0 ? '+' : '') + value }
function deltaType(value: number | null | undefined) { return value == null || value === 0 ? 'info' : value < 0 ? 'danger' : 'success' }
function percent(value: number | null | undefined) { return value == null ? '—' : (value > 0 ? '+' : '') + value.toFixed(1) + '%' }
async function sync() {
  busy.value = true; result.value = null
  try { result.value = (await api.post('/giga/sync/full', {}, { timeout: 1200000 })).data; await load(); await updateSuppliers() }
  catch (e: any) { result.value = e.response?.data?.detail || e.message }
  finally { busy.value = false }
}
let supplierTimer: ReturnType<typeof setInterval>
async function updateSuppliers(){
  try{
    const before=supplierReport.value.times[0]
    await readReport()
    if(before && before!==supplierReport.value.times[0]) await load()
  }catch{ /* keep the previous scores during a connection interruption */ }
}
onMounted(()=>{
  updateSuppliers()
  supplierTimer=setInterval(updateSuppliers,60000)
})
onUnmounted(()=>clearInterval(supplierTimer))
let captureTimer: ReturnType<typeof setInterval>
onMounted(() => { load(); captureTimer = setInterval(() => { if (active.value === '采集任务' || active.value === '历史竞品查询') { loadCaptures(); if (active.value === '采集任务') loadSchedules(); if (active.value === '历史竞品查询' || (section.value==='执行记录' && selectedCapture.value != null)) loadCaptureItems() } }, 8000) })
onUnmounted(() => clearInterval(captureTimer))
</script>

<template>
  <el-dialog v-model="vanityOpen" title="浴室柜属性与颜色候选" width="min(900px, 90vw)">
    <el-alert v-if="vanityError" :title="vanityError" type="error" :closable="false" />
    <template v-if="vanityItem"><p>{{ vanityItem.title || vanityItem.name }}</p><p>以下值来自标题推导；空白表示尚未采集。候选关系需人工核实。</p>
      <el-descriptions :column="2" border><el-descriptions-item v-for="(label, key) in vanityFields" :key="key" :label="label">{{ vanityItem.vanity_attributes[key]?.value ?? '—' }}<span v-if="vanityItem.vanity_attributes[key]">（标题推导）</span></el-descriptions-item></el-descriptions>
      <h3>颜色变体候选</h3><p v-if="!vanityItem.variant_candidates.length">暂无可识别候选</p><ul v-else><li v-for="v in vanityItem.variant_candidates" :key="v.id">{{ v.id }} · {{ v.color }} · 待核实</li></ul>
    </template>
  </el-dialog>
  <el-dialog v-model="historyOpen" :title="historyTitle" width="min(1000px, 90vw)" destroy-on-close><CompetitorHistory :points="historyPoints" /></el-dialog>
  <div class="app">
    <aside class="side">
      <div class="brand"><div class="mark">G</div><div><b>GIGA 选品中台</b><small>收藏夹 · 多类目管理</small></div></div>
      <TeamMenu v-if="teamMode" />
      <div v-else class="env"><i></i>生产账号 · 全量收藏夹</div>
      <div class="navlabel">数据空间</div>
      <template v-for="[name, icon] in menu" :key="name">
        <template v-if="name==='采集任务'">
          <div class="navlabel">竞品平台</div>
          <div class="markets">
            <button :aria-pressed="market==='hd'" @click="switchMarket('hd')">Home Depot</button>
            <button :aria-pressed="market==='lowes'" @click="switchMarket('lowes')">Lowe’s</button>
          </div>
        </template>
        <div v-if="name==='Listing 审核'" class="navlabel">运营管理</div>
        <div v-if="views.includes(name)" class="nav"
             :class="{on:active===platformTitle && platformView===name}" @click="active=platformTitle;platformView=name">
          <el-icon><component :is="icon"/></el-icon><span>{{name}}</span>
        </div>
        <div v-else-if="name==='采集工具'" class="nav" @click="collectionOpen=!collectionOpen">
          <el-icon><Setting/></el-icon><span>浴室柜采集工具</span>
          <el-icon class="tree-toggle"><component :is="collectionOpen ? ArrowDown : ArrowRight"/></el-icon>
        </div>
        <div v-else class="nav" :class="{ on: active === name || (name === '全部产品' && isCategory) }" @click="selectMenu(name)">
          <el-icon><component :is="icon" /></el-icon><span>{{ name }}</span>
          <el-icon v-if="name === '全部产品'" class="tree-toggle"><component :is="treeOpen ? ArrowDown : ArrowRight" /></el-icon>
        </div>
        <div v-if="name==='采集工具' && collectionOpen" class="category-tree capture-tree">
          <button v-for="label in sections" :key="label" class="tree-item" :class="{on:active==='采集任务' && section===label}" @click="openSection(label)">{{label}}<i v-if="label==='执行记录' && running"></i></button>
          <button class="tree-item" :class="{on:active==='历史竞品查询'}" @click="selectMenu('历史竞品查询')">历史竞品查询</button>
        </div>
        <div v-if="name === '全部产品' && treeOpen" class="category-tree">
          <div v-for="c in categories" :key="c.name" class="tree-item" :class="{ on: active === c.name }" @click="selectCategory(c.name)">
            <span>{{ c.name }}</span><em>{{ c.count.toLocaleString() }}</em>
          </div>
        </div>
      </template>
      <div v-if="!teamMode" class="sidefoot"><div class="avatar">M</div><div>本地工作区<small>SQLite · Windows</small></div></div>
    </aside>

    <main class="main">
      <header><div class="crumb">GIGA 商品数据 <span>/</span> <b>{{ active === '采集任务' ? '采集任务 / ' + section : active }}</b></div><div class="header-right"><span class="status"><i></i>生产 API · {{ overview.products.toLocaleString() }} SKU</span><el-button type="primary" v-if="isAdmin" :icon="Refresh" :loading="busy" @click="sync">{{ busy ? '正在同步全量数据' : '同步全量库存' }}</el-button></div></header>
      <section class="content">
        <LowesPanel v-if="active===platformTitle" :key="market+'|'+marketCategory" :hd="market==='hd'" :view="platformView"
          :category="marketCategory" :categories="categories" @category="chooseMarketCategory"/>
        <template v-else>
        <div class="headline"><div><h1>{{ active === '总览' ? '全类目经营总览' : active === '采集任务' ? section : active }}</h1><p>{{ active === '供应商' ? '仅统计 GIGA 收藏夹商品，未覆盖供应商全店。货值变化不代表销量。' : active === '设置' ? '配置平台使用的 AI 模型和 API 连接。' : active === 'Listing 审核' ? '从云仓导入后自动识别规格、生成两版文案，逐件审核后导出。' : active === '总览' ? '收藏夹商品按类目自动分区，统一观察商品数、库存与价格。' : active === '历史竞品查询' ? '按采集任务查询历史商品，实时匹配请使用云仓匹配。' : active === '采集任务' ? ({'重点监测':'固定跟踪高潜力竞品，用多日详情数据评估是否值得选品。','每日监控':'查看商品价格、评论和评分的每日变化。','分区管理':'细分超出 29 页的搜索结果，扩大商品覆盖。','采集计划':'立即发现商品，或安排每天自动执行。','执行记录':'查看各类目任务进度，选择记录查看商品。'} as Record<string,string>)[section] : active === '全部产品' ? '浏览全部 GIGA 收藏夹商品与完整库存口径。' : '浏览该类目下的 GIGA 收藏夹商品与完整库存口径。' }}</p></div><div v-if="active==='采集任务' && section!=='执行记录'" class="scope"><b>Home Depot</b><el-select v-model="scope" filterable style="width:245px" @change="captureError=''"><el-option v-for="c in categories" :key="c.name" :value="c.name" :label="c.name"/></el-select></div><el-tag v-else type="success"  effect="light" round>生产环境</el-tag></div>
        <div v-if="result" class="result"><b>全量同步结果</b><pre>{{ JSON.stringify(result, null, 2) }}</pre></div>

        <template v-if="active === '总览'">
          <div class="metrics"><div class="metric"><span>收藏夹 SKU</span><strong>{{ overview.products?.toLocaleString() }}</strong><small>有效产品编码</small></div><div class="metric"><span>类目分区</span><strong>{{ categories.length }}</strong><small>按末级类目自动归档</small></div><div class="metric"><span>低库存 SKU</span><strong>{{ overview.low_stock?.toLocaleString() }}</strong><small>供应商可用量低于 20 件</small></div><div class="metric"><span>库存快照</span><strong class="date">{{ overview.snapshot_time || '—' }}</strong><small>生产 API 最近同步时间</small></div></div>
          <div class="sectionhead"><div><h2>类目分区</h2><p>点选类目进入独立商品区，产品分类源自 GIGA 详情。</p></div><span>{{ categories.length }} 个类目</span></div>
          <div class="category-grid"><div v-for="c in categories" :key="c.name" class="category-card" @click="selectCategory(c.name)"><div class="cat-icon"><el-icon><Box /></el-icon></div><div class="catname"><b>{{ c.name }}</b><small>类目商品</small></div><strong>{{ c.count.toLocaleString() }}</strong><span class="arrow">›</span></div></div>
          <div class="sectionhead recent"><div><h2>最近商品</h2><p>Buyer 与供应商库存分开显示</p></div><el-button text @click="selectMenu('全部产品')">查看全量商品 →</el-button></div>
          <el-table :data="products.slice(0, 8)" stripe><el-table-column label="首页图" width="86"><template #default="s"><ProductThumbnail :src="s.row.image_url" :alt="s.row.name" /></template></el-table-column><el-table-column prop="sku" label="SKU" width="155"/><el-table-column prop="name" label="产品名称" show-overflow-tooltip/><el-table-column label="供应商综合分" width="150">
              <template #default="{row}">
                <el-tooltip :content="scoreHint(suppliersByName.get(row.seller))">
                  <div style="line-height:20px"><b style="color:#345bd8">{{points(suppliersByName.get(row.seller))}}</b><span style="color:#79889d"> / 100</span>
                  <div style="font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{{row.seller||'未归属'}}</div></div>
                </el-tooltip>
              </template>
            </el-table-column><el-table-column prop="category" label="末级类目" width="130"/><el-table-column prop="buyer_available" label="Buyer 可用" width="110"><template #default="s">{{ s.row.buyer_available ?? '—' }}</template></el-table-column><el-table-column prop="seller_available" label="供应商可用" width="120"><template #default="s">{{ s.row.seller_available ?? '—' }}</template></el-table-column><el-table-column prop="price" label="供货价 USD" width="125"><template #default="s">{{ s.row.price == null ? '—' : '$' + Number(s.row.price).toFixed(2) }}</template></el-table-column></el-table>
        </template>

        <template v-else-if="isCategory || active === '全部产品'">
          <div class="toolbar"><div><h2>{{ active === '全部产品' ? '全量收藏夹商品' : active }}</h2><p>{{ total.toLocaleString() }} 个 SKU · 每页 100 条</p></div>
            <el-button v-if="filters.category || isCategory" type="primary" plain @click="collectCategory(filters.category || active)">采集该类目竞品</el-button><el-input v-model="q" placeholder="搜索 SKU / 产品名称" :prefix-icon="Search" clearable @input="page = 1; loadProducts()" style="width: 300px" /></div>
          <div class="filter-bar">
            <el-select v-model="filters.category" @change="applyFilters" placeholder="全部类目" clearable filterable style="width:210px"><el-option v-for="c in categories" :key="c.name" :label="`${c.name} (${c.count})`" :value="c.name" /></el-select>
            <el-select v-model="filters.stockStatus" placeholder="全部库存状态" clearable style="width:160px"><el-option label="有库存（≥20）" value="in_stock"/><el-option label="低库存（1–19）" value="low_stock"/><el-option label="无库存" value="out_of_stock"/></el-select>
            <el-input-number v-model="filters.minStock" :min="0" :controls="false" placeholder="最低可用" style="width:130px"/><el-input-number v-model="filters.maxStock" :min="0" :controls="false" placeholder="最高可用" style="width:130px"/>
            <el-button type="primary" :icon="Search" @click="applyFilters">筛选</el-button><el-button @click="resetFilters">重置</el-button>
          </div>
          <el-table v-loading="productLoading" :data="products" stripe height="calc(100vh - 380px)"
            :default-sort="productSort" @sort-change="sortProducts">
            <el-table-column label="首页图" width="86"><template #default="s"><ProductThumbnail :src="s.row.image_url" :alt="s.row.name" /></template></el-table-column>
            <el-table-column prop="sku" label="SKU（云仓直达）" width="165">
              <template #default="{ row }">
                <a :href="`https://www.gigab2b.com/index.php?route=product/product&amp;sku=${encodeURIComponent(row.sku)}`"
                   target="_blank" rel="noopener noreferrer" title="打开云仓商品详情" style="color: var(--el-color-primary)">{{ row.sku }}</a>
              </template>
            </el-table-column>
            <el-table-column prop="name" label="产品名称" min-width="240" show-overflow-tooltip/>
            <el-table-column label="供应商综合分" width="150">
              <template #default="{row}">
                <el-tooltip :content="scoreHint(suppliersByName.get(row.seller))">
                  <div style="line-height:20px"><b style="color:#345bd8">{{points(suppliersByName.get(row.seller))}}</b><span style="color:#79889d"> / 100</span>
                  <div style="font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{{row.seller||'未归属'}}</div></div>
                </el-tooltip>
              </template>
            </el-table-column>
            <el-table-column prop="category_path" label="完整类目路径" width="220" show-overflow-tooltip/>
            <el-table-column prop="stock" label="当前可用" sortable="custom" width="130"><template #default="s"><b>{{ s.row.stock ?? '—' }}</b></template></el-table-column>
            <el-table-column prop="buyer_available" label="Buyer 可用" sortable="custom" width="130"><template #default="s">{{ s.row.buyer_available ?? '—' }}</template></el-table-column>
            <el-table-column prop="buyer_estimated" label="Buyer 预估" sortable="custom" width="130"><template #default="s">{{ s.row.buyer_estimated ?? '—' }}</template></el-table-column>
            <el-table-column v-for="period in stockPeriods" :key="period.key" :label="period.label"
              :prop="'stock_change_' + period.key" sortable="custom" width="150">
              <template #default="{ row }">
                <el-tag v-if="row.stock_changes[period.key] != null" :type="deltaType(row.stock_changes[period.key])">
                  {{ delta(row.stock_changes[period.key]) }}
                </el-tag>
                <span v-else>—</span>
              </template>
            </el-table-column>
            <el-table-column prop="seller_available" label="供应商可用" sortable="custom" width="140"><template #default="s">{{ s.row.seller_available ?? '—' }}</template></el-table-column>
            <el-table-column prop="price" label="GIGA专享价 USD" sortable="custom" width="160"><template #default="s">{{ money(s.row.price) }}</template></el-table-column>
            <el-table-column prop="discounted_price" label="折扣后价格 USD" sortable="custom" width="170"><template #default="s"><el-tag v-if="s.row.discounted_price != null" type="warning" effect="light">折后 {{ money(s.row.discounted_price) }}</el-tag><span v-else>—</span></template></el-table-column>
            <el-table-column prop="price_change_7d" label="近一周价格变化" sortable="custom" width="165"><template #default="s"><el-tag v-if="s.row.price_change_7d != null" :type="s.row.price_change_7d > 0 ? 'danger' : s.row.price_change_7d < 0 ? 'success' : 'info'">{{ percent(s.row.price_change_7d) }}</el-tag><span v-else>—</span></template></el-table-column>
            <el-table-column prop="updated" label="产品更新时间" sortable="custom" width="210"/>
          </el-table>
          <div class="pager"><span>共 {{ total.toLocaleString() }} 条</span><el-pagination v-model:current-page="page" :page-size="100" :total="total" layout="prev, pager, next" @current-change="loadProducts" /></div>
        </template>
        <template v-else-if="active === '采集任务' || active === '历史竞品查询'">
          <template v-if="active==='采集任务'">
            <div v-if="running && section!=='执行记录'" class="runline"><b>任务 #{{running.id}} · {{running.status}}</b><span>{{running.error || '正在连接紫鸟'}}</span><el-button link type="primary" @click="openSection('执行记录')">查看进度 →</el-button></div>
            <el-alert v-if="!supported && section!=='执行记录'" title="此类目可查看已关联的数据。尚未设置 Home Depot 采集入口，暂不能启动任务。" type="info" :closable="false"/>

            <MonitorPanel v-if="section==='每日监控'" :key="scope" :category="scope" :busy="!supported || captureBusy || !!running" @history="showHistory" @repair="capturePage(true)" />
          </template>

          <el-alert v-if="active==='历史竞品查询'" title="按 GIGA 类目查看关联的平台竞品；每个平台子类目展示最近一次有数据的采集记录。未完成任务可能包含不完整数据。" type="info" :closable="false" show-icon />
          <div v-if="active === '历史竞品查询'" class="filter-bar" style="margin-top:20px">
            <el-select v-model="competitorFilter.platform" style="width:150px"><el-option label="Home Depot" value="homedepot"/></el-select>
            <el-select v-model="competitorFilter.category" filterable clearable placeholder="输入或选择 GIGA 类目" style="width:220px"><el-option v-for="c in categories" :key="c.name" :label="`${c.name} (${c.count})`" :value="c.name"/></el-select>
            <el-input-number v-model="competitorFilter.min_price" :min="0" :controls="false" placeholder="最低价格 USD" style="width:130px"/><el-input-number v-model="competitorFilter.max_price" :min="0" :controls="false" placeholder="最高价格 USD" style="width:130px"/>
            <el-input-number v-model="competitorFilter.min_rating" :min="0" :max="5" :step="0.1" :controls="false" placeholder="最低评分" style="width:110px"/><el-input-number v-model="competitorFilter.min_reviews" :min="0" :precision="0" :controls="false" placeholder="最少评论数" style="width:120px"/>
            <el-button type="primary" :icon="Search" @click="applyCompetitorFilters">筛选</el-button>
          </div>
          <el-alert v-if="captureError" :title="captureError" type="error" :closable="false" />
          <template v-if="active === '历史竞品查询'">
            <div class="sectionhead"><div><h2>浴室柜选品候选</h2><p>按标题推测的宽度与关键词匹配，评论变化仅作观察信号；需要人工核实。</p></div><el-button type="primary" :loading="selectionBusy" @click="runCandidates">生成规则候选</el-button></div>
            <el-alert v-if="selectionResult" :title="selectionResult.message" type="warning" :closable="false" />
            <el-table v-if="selectionResult" :data="selectionResult.items" stripe><el-table-column label="Home Depot 竞品" min-width="260"><template #default="s"><a :href="s.row.competitor.url" target="_blank" rel="noopener noreferrer">{{ s.row.competitor.title }}</a><p>ID {{ s.row.competitor.product_id }} · 任务 #{{ s.row.competitor.capture_id }}（{{ s.row.competitor.capture_status }}）</p></template></el-table-column><el-table-column label="观察趋势" width="220"><template #default="s">{{ s.row.competitor.observations }} 次观察；评论变化 {{ s.row.competitor.review_delta ?? '数据不足' }}<p>{{ s.row.competitor.first_capture }} 至 {{ s.row.competitor.last_capture }}</p></template></el-table-column><el-table-column label="GIGA 候选（待核实）" min-width="350"><template #default="s"><p v-for="m in s.row.matches" :key="m.sku">{{ m.sku }} · {{ m.name }} · 宽 {{ m.width_in }} in · 库存 {{ m.stock ?? '未知' }} · {{ money(m.price) }}</p></template></el-table-column></el-table>
          </template>
          <template v-if="active === '采集任务'">
            <template v-if="section==='采集计划' && supported">
              <div class="launch">
                <div><h2>紫鸟 · 每日去重采集</h2><p>从首页进入 Bathroom Vanities 搜索结果，轮流扫描带台面、不带台面与已保存分区，每个入口最多 29 页。</p></div>
                <span>每天累计</span><el-input-number v-model="scheduleForm.daily_target" :min="1" :max="100000" :precision="0" :step="100" /><span>个不同商品 ID</span>
                <el-button type="primary" :disabled="!!running || captureBusy || !scheduleForm.daily_target"  :loading="captureBusy" @click="capturePage()">立即采集</el-button>
                <span v-if="running">任务 #{{running.id}} {{running.status}}，请在执行记录查看进度</span>
                <p style="width:100%">立即采集和下方定时计划共用此目标。按本机自然日累计，已采 ID 不重复写入。页码错位、识别偏少或超时先回首页重试 2 次，仍失败时每个任务最多重启一次当前紫鸟店铺浏览器，可能中断该店铺其他标签页。拒绝访问、验证、连续 2 轮无新增或达到 10 轮时暂停。</p>
              </div>
            <div class="filter-bar" style="margin-top:16px"><span>紫鸟客户端：{{ clientState?.message || '正在检查' }}</span><el-button size="small" @click="loadClientStatus">重新检查</el-button><span>采集时如未启动会自动启动；未登录时请在紫鸟窗口选择企业登录。</span></div>


            <div class="sectionhead" style="margin-top:24px"><div><h2>定时采集计划</h2><p>按电脑本地时间每天执行一次；后端、电脑和紫鸟客户端需保持运行。错过的日期不补跑。</p></div></div>
            <div class="filter-bar"><el-checkbox v-model="startNow">立即开始（下次调度执行）</el-checkbox><el-date-picker v-if="!startNow" v-model="scheduleForm.start_at" type="datetime" value-format="YYYY-MM-DD[T]HH:mm:ss" placeholder="首次执行时间" style="width:220px"/><span>连续</span><el-input-number v-model="scheduleForm.days" :min="1" :max="365" :precision="0" style="width:110px"/><span>天</span><el-button type="primary" :loading="scheduleBusy" :disabled="(!startNow && !scheduleForm.start_at) || !scheduleForm.days || !scheduleForm.giga_category || !scheduleForm.daily_target" @click="saveSchedule">创建计划</el-button></div>
            <el-table :data="schedules" stripe><el-table-column prop="id" label="计划" width="70"/><el-table-column label="平台" width="130"><template #default>Home Depot</template></el-table-column><el-table-column prop="giga_category" label="GIGA 类目" width="170"/><el-table-column label="平台类目" width="200"><template #default="s">{{ categoryLabel(s.row.category) }}</template></el-table-column><el-table-column prop="next_run" label="下次执行（本机时间）" width="210"/><el-table-column label="每日目标" width="95"><template #default="s">{{s.row.daily_target || "分区扫描"}}</template></el-table-column><el-table-column prop="remaining_days" label="剩余天数" width="100"/><el-table-column label="状态" width="100"><template #default="s">{{ s.row.enabled ? '启用中' : '已结束' }}</template></el-table-column><el-table-column prop="last_message" label="最近状态" min-width="170"/><el-table-column label="操作" width="80"><template #default="s"><el-button v-if="s.row.enabled" text type="danger" @click="stopSchedule(s.row.id)">停止</el-button></template></el-table-column></el-table>
            </template>
            <template v-if="section==='分区管理' && supported">
            <div class="sectionhead" style="margin-top:24px"><div><h2>浴室柜筛选分区采集</h2><p>在 Home Depot 选择宽度和价格后，复制筛选结果第一页地址。单独试采后，该链接会加入后续浴室柜自动任务。</p></div></div>
            <div class="filter-bar"><el-select v-model="partitionForm.category" style="width:160px"><el-option label="带台面" value="with-tops"/><el-option label="不带台面" value="without-tops"/></el-select><el-input v-model="partitionForm.url" placeholder="粘贴 Home Depot 筛选结果第一页地址" style="width:520px"/><el-button type="primary" :loading="captureBusy" :disabled="!partitionForm.url || captures.some(c => c.status === '运行中')" @click="startPartition">采集此分区</el-button></div>
              <MonitorPanel :category="scope" partitions :busy="true" />
            </template>
            <template v-if="section==='执行记录'">
            <div class="sectionhead" style="margin-top:24px"><div><h2>采集记录</h2><p>点击记录查看数据；时间为本机时间。</p></div></div>
            <el-table :data="captures" stripe highlight-current-row @row-click="selectCapture">
              <el-table-column type="expand">
                <template #default="{row}">
                  <div style="padding:12px 24px">
                    <strong>本页重试 {{row.retries || 0}} 次 · 本任务重启尝试 {{row.restarts || 0}} 次</strong>
                    <p v-if="!row.events?.length">暂无恢复记录</p>
                    <p v-for="(entry,i) in row.events" :key="i" style="white-space:normal;overflow-wrap:anywhere">
                      {{entry.time}} · 第 {{entry.page}} 页 · {{entry.action}} {{entry.reason}}
                      <small v-if="entry.request_id">（请求 {{entry.request_id}}）</small>
                    </p>
                  </div>
                </template>
              </el-table-column><el-table-column label="任务" width="106"><template #default="{row}">#{{row.id}} {{row.focus ? "重点监测" : ""}}</template></el-table-column><el-table-column label="采集时间（本机）" width="210"><template #default="s">{{ formatTime(s.row.created_at) }}</template></el-table-column><el-table-column prop="status" label="状态" width="110"/><el-table-column prop="count" label="本次商品" width="90"/><el-table-column label="当日进度" width="150"><template #default="{row}"><template v-if="row.daily_target">{{row.daily_count}} / {{row.daily_target}}<el-progress :percentage="Math.min(100,Math.floor(100*row.daily_count/row.daily_target))" :show-text="false"/></template><span v-else>—</span></template></el-table-column><el-table-column label="关联 GIGA 类目" width="220"><template #default="s"><el-select :model-value="s.row.giga_category || undefined" :disabled="s.row.status === '运行中'" filterable placeholder="未关联 · 点击选择" @click.stop @change="(value: string) => updateCaptureCategory(s.row, value)"><el-option v-for="c in categories" :key="c.name" :label="`${c.name} (${c.count})`" :value="c.name"/></el-select></template></el-table-column><el-table-column prop="url" label="平台类目" show-overflow-tooltip/><el-table-column prop="error" label="进度 / 原因" min-width="220" show-overflow-tooltip/><el-table-column label="操作" width="135"><template #default="s"><el-button v-if="s.row.status === '运行中' && s.row.can_resume" text type="warning" @click.stop="pauseCapture(s.row)">暂停</el-button><el-button v-if="(['失败', '不完整', '已暂停'].includes(s.row.status)) && s.row.can_resume" text type="primary" @click.stop="resumeCapture(s.row)">续采</el-button><el-button v-if="s.row.status === '失败' || s.row.status === '不完整'" text type="danger" :disabled="!isAdmin" @click.stop="deleteCapture(s.row)">删除</el-button></template></el-table-column></el-table>
            </template>
          </template>
          <template v-if="active==='历史竞品查询' || (active==='采集任务' && section==='执行记录' && selectedCapture!=null)">
          <div class="sectionhead"><div><h2>{{ active === '历史竞品查询' ? '竞品数据' : '采集商品' }}</h2><p v-if="active === '历史竞品查询'">{{ !competitorFilter.category ? '请选择 GIGA 类目。' : captureSources.length ? captureSources.map(s => `任务 #${s.id}（${s.status}）`).join('、') : '该类目暂无关联的竞品数据。' }} 每页 100 条。</p><p v-else>点击记录查看商品；{{ selectedCapture ? `当前任务 #${selectedCapture}` : '暂无已选任务' }}。</p></div></div>
          <el-table :data="captureItems" stripe><el-table-column label="专属属性" width="100"><template #default="s"><el-button v-if="(active === '历史竞品查询' ? competitorFilter.category : captures.find(c => c.id === selectedCapture)?.giga_category) === 'Bathroom Vanities'" text type="primary" @click="showVanity(s.row, 'homedepot')">查看</el-button></template></el-table-column><el-table-column label="图片" width="86"><template #default="s"><ProductThumbnail :src="s.row.image_url" :alt="s.row.title" /></template></el-table-column><el-table-column label="采集时间" width="165"><template #default="s">{{ formatTime(s.row.captured_at) }}</template></el-table-column><el-table-column label="趋势" width="70"><template #default="s"><el-button text type="primary" @click="showHistory(s.row)">查看</el-button></template></el-table-column><el-table-column prop="position" label="位置" width="65"/><el-table-column prop="product_id" label="商品 ID" width="115"/><el-table-column prop="brand" label="品牌" width="135"/><el-table-column prop="title" label="标题" min-width="230" show-overflow-tooltip/><el-table-column prop="model" label="型号" width="130"/><el-table-column label="价格" width="90"><template #default="s">{{ money(s.row.price) }}</template></el-table-column><el-table-column prop="rating" label="评分" width="70"/><el-table-column prop="reviews" label="评论" width="75"/><el-table-column label="广告" width="65"><template #default="s">{{ s.row.sponsored == null ? '—' : s.row.sponsored ? '是' : '否' }}</template></el-table-column><el-table-column prop="text" label="卡片原文" min-width="200" show-overflow-tooltip/><el-table-column label="链接" width="75"><template #default="s"><a :href="s.row.url" target="_blank" rel="noopener noreferrer" @click.stop>查看</a></template></el-table-column></el-table>
          <div class="pager"><span>共 {{ captureTotal }} 条</span><el-pagination v-model:current-page="capturePageNo" :page-size="100" :total="captureTotal" layout="prev, pager, next" @current-change="loadCaptureItems" /></div>
          </template>
        </template>
        <SupplierPanel v-else-if="active==='供应商'" :snapshot="overview.snapshot_time" />
        <ModelSettings v-else-if="active==='设置'" />
        <ListingSheets v-else-if="active==='Listing 审核'" :categories="categories" />
        <div v-else class="empty"><el-icon><TrendCharts /></el-icon><h2>{{ active }}</h2><p>全量多类目数据底座已就绪，可按需扩展此业务模块。</p></div>
        </template>
      </section>
    </main>
  </div>
</template>
<style scoped>
.markets{display:flex;padding:4px;background:#091526;border-radius:10px;margin:0 4px 10px}
.markets button{flex:1;padding:9px 2px;border:0;border-radius:7px;background:none;color:#b8c7da;cursor:pointer;font-weight:600}
.markets button[aria-pressed=true]{background:#215dae;color:white}
.markets button:first-child[aria-pressed=true]{background:#a8470b}
</style>
