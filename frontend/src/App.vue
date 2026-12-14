<script setup lang="ts">
import { ref, onMounted, onUnmounted, computed, reactive } from 'vue'
import axios from 'axios'
import { ElMessageBox } from 'element-plus'
import ProductThumbnail from './components/ProductThumbnail.vue'
import CompetitorHistory from './components/CompetitorHistory.vue'
import { DataBoard, Goods, Refresh, Search, Setting, TrendCharts, Box, Clock, Shop, EditPen, CollectionTag, ArrowDown, ArrowRight } from '@element-plus/icons-vue'

const api = axios.create({ baseURL: 'http://localhost:8000/api' })
const active = ref('总览'), treeOpen = ref(false)
const overview = ref<any>({ products: 0, low_stock: 0, categories: [] })
const categories = ref<any[]>([]), products = ref<any[]>([]), q = ref(''), busy = ref(false)
const result = ref<any>(null), page = ref(1), total = ref(0)
const captures = ref<any[]>([]), captureError = ref(''), captureBusy = ref(false), captureItems = ref<any[]>([]), capturePageNo = ref(1), captureTotal = ref(0), selectedCapture = ref<number | null>(null), captureSources = ref<any[]>([])
const competitorFilter = reactive({ platform: 'homedepot', category: '', min_price: undefined as number | undefined, max_price: undefined as number | undefined, min_rating: undefined as number | undefined, min_reviews: undefined as number | undefined })
const schedules = ref<any[]>([]), scheduleForm = reactive({ platform: 'homedepot', category: 'bathroom-vanities', giga_category: '', start_at: '', days: 7 }), scheduleBusy = ref(false)
const clientState = ref<any>(null)
async function loadClientStatus() { try { clientState.value = (await api.get('/competitors/client-status')).data } catch { clientState.value = { state: 'error', message: '无法检查紫鸟客户端' } } }
const historyOpen = ref(false), historyTitle = ref(''), historyPoints = ref<any[]>([])
async function showHistory(row: any) { try { const categoryName = active.value === 'AI 选品' ? competitorFilter.category : captures.value.find(c => c.id === selectedCapture.value)?.giga_category; if (!categoryName) { captureError.value = '请先为采集记录关联 GIGA 类目'; return }; const r = await api.get(`/competitors/history/${encodeURIComponent(row.product_id)}`, { params: { giga_category: categoryName } }); historyTitle.value = `${row.title || row.product_id} · 变化趋势`; historyPoints.value = r.data.points; historyOpen.value = true } catch (e: any) { captureError.value = e.response?.data?.detail || e.message } }
async function loadSchedules() { try { schedules.value = (await api.get('/competitors/schedules')).data } catch (e: any) { captureError.value = e.response?.data?.detail || e.message } }
async function saveSchedule() { scheduleBusy.value = true; captureError.value = ''; try { await api.post('/competitors/schedules', scheduleForm); await loadSchedules() } catch (e: any) { captureError.value = e.response?.data?.detail || e.message } finally { scheduleBusy.value = false } }
async function stopSchedule(id: number) { try { await api.post(`/competitors/schedules/${id}/stop`); await loadSchedules() } catch (e: any) { captureError.value = e.response?.data?.detail || e.message } }
async function updateCaptureCategory(row: any, value: string) { try { await api.put(`/competitors/captures/${row.id}/category`, { giga_category: value }); await loadCaptures() } catch (e: any) { captureError.value = e.response?.data?.detail || e.message; await loadCaptures() } }
async function resumeCapture(row: any) { try { captureError.value = ''; await api.post(`/competitors/captures/${row.id}/resume`); selectedCapture.value = row.id; await loadCaptures(); await loadCaptureItems() } catch (e: any) { captureError.value = e.response?.data?.detail || e.message } }
async function deleteCapture(row: any) {
  try { await ElMessageBox.confirm(`删除任务 #${row.id} 将同时删除该次采集的 ${row.count} 条商品数据及其历史趋势记录。`, '删除采集记录', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }) }
  catch { return }
  try { await api.delete(`/competitors/captures/${row.id}`); if (selectedCapture.value === row.id) { selectedCapture.value = null; captureItems.value = []; captureTotal.value = 0 }; await loadCaptures() } catch (e: any) { captureError.value = e.response?.data?.detail || e.message }
}
function formatTime(value: string | null | undefined) { if (!value) return '—'; const d = new Date(value); if (Number.isNaN(d.getTime())) return '—'; const pad = (n: number) => String(n).padStart(2, '0'); return `${d.getFullYear()}年${pad(d.getMonth()+1)}月${pad(d.getDate())}日${pad(d.getHours())}时${pad(d.getMinutes())}分` }
function categoryLabel(key: string) { return key === 'bathroom-vanities' ? '浴室柜' : key === 'with-tops' ? '浴室柜（带台面）' : key === 'without-tops' ? '浴室柜（不带台面）' : '其他 / 试采' }
async function applyCompetitorFilters() { captureError.value = ''; if (competitorFilter.min_price != null && competitorFilter.max_price != null && competitorFilter.min_price > competitorFilter.max_price) { captureError.value = '最低价格不能高于最高价格'; return }; capturePageNo.value = 1; await loadCaptureItems() }
async function loadCaptures() { try { captures.value = (await api.get('/competitors/captures')).data } catch (e: any) { captureError.value = e.response?.data?.detail || e.message } }
async function loadCaptureItems() { try { if (active.value === 'AI 选品') { if (!competitorFilter.category) { captureItems.value = []; captureTotal.value = 0; captureSources.value = []; return }; const r = await api.get('/competitors/items', { params: { page: capturePageNo.value, size: 100, giga_category: competitorFilter.category, min_price: competitorFilter.min_price, max_price: competitorFilter.max_price, min_rating: competitorFilter.min_rating, min_reviews: competitorFilter.min_reviews } }); captureItems.value = r.data.items; captureTotal.value = r.data.total; captureSources.value = r.data.sources; return }; if (selectedCapture.value == null) return; const r = await api.get(`/competitors/captures/${selectedCapture.value}/items`, { params: { page: capturePageNo.value, size: 100 } }); captureItems.value = r.data.items; captureTotal.value = r.data.total } catch (e: any) { captureError.value = e.response?.data?.detail || e.message } }
async function selectCapture(row: any) { selectedCapture.value = row.id; capturePageNo.value = 1; await loadCaptureItems() }
async function capturePage() {
  captureBusy.value = true; captureError.value = ''
  try { const r = await api.post('/competitors/category-runs', { category: 'bathroom-vanities', giga_category: scheduleForm.giga_category }); selectedCapture.value = r.data.id; capturePageNo.value = 1; await loadCaptures(); await loadCaptureItems() }
  catch (e: any) { captureError.value = e.response?.data?.detail || e.message }
  finally { captureBusy.value = false }
}
const filters = reactive({ category: '', stockStatus: '', minStock: undefined as number | undefined, maxStock: undefined as number | undefined })
const menu = computed(() => [['总览', DataBoard], ['全部产品', Goods], ['AI 选品', TrendCharts], ['选品库', CollectionTag], ['Listing 审核', EditPen], ['供应商', Shop], ['采集任务', Refresh], ['任务调度', Clock], ['设置', Setting]] as any[])
const isCategory = computed(() => categories.value.some(c => c.name === active.value))

async function load() {
  overview.value = (await api.get('/overview')).data
  categories.value = overview.value.categories || []
  await loadProducts()
}
async function loadProducts() {
  const navCategory = isCategory.value ? active.value : ''
  const r = await api.get('/products', { params: { q: q.value, category: filters.category || navCategory, stock_status: filters.stockStatus, min_stock: filters.minStock, max_stock: filters.maxStock, page: page.value, size: 100 } })
  products.value = r.data.items
  total.value = r.data.total
}
function selectCategory(name: string) { active.value = name; filters.category = name; treeOpen.value = true; page.value = 1; q.value = ''; loadProducts() }
function selectMenu(name: string) {
  if (name === '全部产品') { treeOpen.value = !treeOpen.value; active.value = '全部产品'; filters.category = ''; page.value = 1; q.value = ''; loadProducts(); return }
  active.value = name
  if (name === '采集任务' || name === 'AI 选品') { openCaptures(); if (name === '采集任务') { loadSchedules(); loadClientStatus() } }
  if (name === '总览') { filters.category = ''; page.value = 1; loadProducts() }
}
function applyFilters() { active.value = '全部产品'; page.value = 1; loadProducts() }
async function openCaptures() {
  await loadCaptures()
  if (active.value === 'AI 选品') { await applyCompetitorFilters(); return }
  if (selectedCapture.value == null) {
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
  try { result.value = (await api.post('/giga/sync/full', {}, { timeout: 1200000 })).data; await load() }
  catch (e: any) { result.value = e.response?.data?.detail || e.message }
  finally { busy.value = false }
}
let captureTimer: ReturnType<typeof setInterval>
onMounted(() => { load(); captureTimer = setInterval(() => { if (active.value === '采集任务' || active.value === 'AI 选品') { loadCaptures(); if (active.value === '采集任务') loadSchedules(); if (active.value === 'AI 选品' || selectedCapture.value != null) loadCaptureItems() } }, 8000) })
onUnmounted(() => clearInterval(captureTimer))
</script>

<template>
  <el-dialog v-model="historyOpen" :title="historyTitle" width="min(1000px, 90vw)" destroy-on-close><CompetitorHistory :points="historyPoints" /></el-dialog>
  <div class="app">
    <aside class="side">
      <div class="brand"><div class="mark">G</div><div><b>GIGA 选品中台</b><small>收藏夹 · 多类目管理</small></div></div>
      <div class="env"><i></i>生产账号 · 全量收藏夹</div>
      <div class="navlabel">数据空间</div>
      <template v-for="[name, icon] in menu" :key="name">
        <div class="nav" :class="{ on: active === name || (name === '全部产品' && isCategory) }" @click="selectMenu(name)">
          <el-icon><component :is="icon" /></el-icon><span>{{ name }}</span>
          <el-icon v-if="name === '全部产品'" class="tree-toggle"><component :is="treeOpen ? ArrowDown : ArrowRight" /></el-icon>
        </div>
        <div v-if="name === '全部产品' && treeOpen" class="category-tree">
          <div v-for="c in categories" :key="c.name" class="tree-item" :class="{ on: active === c.name }" @click="selectCategory(c.name)">
            <span>{{ c.name }}</span><em>{{ c.count.toLocaleString() }}</em>
          </div>
        </div>
      </template>
      <div class="sidefoot"><div class="avatar">M</div><div>本地工作区<small>SQLite · Windows</small></div></div>
    </aside>

    <main class="main">
      <header><div class="crumb">GIGA 商品数据 <span>/</span> <b>{{ active }}</b></div><div class="header-right"><span class="status"><i></i>生产 API · {{ overview.products.toLocaleString() }} SKU</span><el-button type="primary" :icon="Refresh" :loading="busy" @click="sync">{{ busy ? '正在同步全量数据' : '同步全量库存' }}</el-button></div></header>
      <section class="content">
        <div class="headline"><div><h1>{{ active === '总览' ? '全类目经营总览' : active }}</h1><p>{{ active === '总览' ? '收藏夹商品按类目自动分区，统一观察商品数、库存与价格。' : active === 'AI 选品' ? '查看 Home Depot 竞品采集结果；AI 匹配功能尚未启用。' : active === '采集任务' ? '管理 Home Depot 类目采集任务并查看进度。' : active === '全部产品' ? '浏览全部 GIGA 收藏夹商品与完整库存口径。' : '浏览该类目下的 GIGA 收藏夹商品与完整库存口径。' }}</p></div><el-tag type="success" effect="light" round>生产环境</el-tag></div>
        <div v-if="result" class="result"><b>全量同步结果</b><pre>{{ JSON.stringify(result, null, 2) }}</pre></div>

        <template v-if="active === '总览'">
          <div class="metrics"><div class="metric"><span>收藏夹 SKU</span><strong>{{ overview.products?.toLocaleString() }}</strong><small>有效产品编码</small></div><div class="metric"><span>类目分区</span><strong>{{ categories.length }}</strong><small>按末级类目自动归档</small></div><div class="metric"><span>低库存 SKU</span><strong>{{ overview.low_stock?.toLocaleString() }}</strong><small>供应商可用量低于 20 件</small></div><div class="metric"><span>库存快照</span><strong class="date">{{ overview.snapshot_time || '—' }}</strong><small>生产 API 最近同步时间</small></div></div>
          <div class="sectionhead"><div><h2>类目分区</h2><p>点选类目进入独立商品区，产品分类源自 GIGA 详情。</p></div><span>{{ categories.length }} 个类目</span></div>
          <div class="category-grid"><div v-for="c in categories" :key="c.name" class="category-card" @click="selectCategory(c.name)"><div class="cat-icon"><el-icon><Box /></el-icon></div><div class="catname"><b>{{ c.name }}</b><small>类目商品</small></div><strong>{{ c.count.toLocaleString() }}</strong><span class="arrow">›</span></div></div>
          <div class="sectionhead recent"><div><h2>最近商品</h2><p>Buyer 与供应商库存分开显示</p></div><el-button text @click="selectMenu('全部产品')">查看全量商品 →</el-button></div>
          <el-table :data="products.slice(0, 8)" stripe><el-table-column label="首页图" width="86"><template #default="s"><ProductThumbnail :src="s.row.image_url" :alt="s.row.name" /></template></el-table-column><el-table-column prop="sku" label="SKU" width="155"/><el-table-column prop="name" label="产品名称" show-overflow-tooltip/><el-table-column prop="category" label="末级类目" width="160"/><el-table-column prop="buyer_available" label="Buyer 可用" width="110"><template #default="s">{{ s.row.buyer_available ?? '—' }}</template></el-table-column><el-table-column prop="seller_available" label="供应商可用" width="120"><template #default="s">{{ s.row.seller_available ?? '—' }}</template></el-table-column><el-table-column prop="price" label="供货价 USD" width="125"><template #default="s">{{ s.row.price == null ? '—' : '$' + Number(s.row.price).toFixed(2) }}</template></el-table-column></el-table>
        </template>

        <template v-else-if="isCategory || active === '全部产品'">
          <div class="toolbar"><div><h2>{{ active === '全部产品' ? '全量收藏夹商品' : active }}</h2><p>{{ total.toLocaleString() }} 个 SKU · 每页 100 条</p></div><el-input v-model="q" placeholder="搜索 SKU / 产品名称" :prefix-icon="Search" clearable @input="page = 1; loadProducts()" style="width: 300px" /></div>
          <div class="filter-bar">
            <el-select v-model="filters.category" placeholder="全部类目" clearable filterable style="width:210px"><el-option v-for="c in categories" :key="c.name" :label="`${c.name} (${c.count})`" :value="c.name" /></el-select>
            <el-select v-model="filters.stockStatus" placeholder="全部库存状态" clearable style="width:160px"><el-option label="有库存（≥20）" value="in_stock"/><el-option label="低库存（1–19）" value="low_stock"/><el-option label="无库存" value="out_of_stock"/></el-select>
            <el-input-number v-model="filters.minStock" :min="0" :controls="false" placeholder="最低可用" style="width:130px"/><el-input-number v-model="filters.maxStock" :min="0" :controls="false" placeholder="最高可用" style="width:130px"/>
            <el-button type="primary" :icon="Search" @click="applyFilters">筛选</el-button><el-button @click="resetFilters">重置</el-button>
          </div>
          <el-table :data="products" stripe height="calc(100vh - 380px)"><el-table-column label="首页图" width="86"><template #default="s"><ProductThumbnail :src="s.row.image_url" :alt="s.row.name" /></template></el-table-column><el-table-column prop="sku" label="SKU" width="145"/><el-table-column prop="name" label="产品名称" min-width="240" show-overflow-tooltip/><el-table-column prop="category_path" label="完整类目路径" width="220" show-overflow-tooltip/><el-table-column prop="stock" label="当前可用" width="100"><template #default="s"><b>{{ s.row.stock ?? '—' }}</b></template></el-table-column><el-table-column prop="buyer_available" label="Buyer 可用" width="100"><template #default="s">{{ s.row.buyer_available ?? '—' }}</template></el-table-column><el-table-column prop="buyer_estimated" label="Buyer 预估" width="100"><template #default="s">{{ s.row.buyer_estimated ?? '—' }}</template></el-table-column>
            <el-table-column label="24h库存变化" width="110"><template #default="s"><el-tag v-if="s.row.stock_changes['24h'] != null" :type="deltaType(s.row.stock_changes['24h'])">{{ delta(s.row.stock_changes['24h']) }}</el-tag><span v-else>—</span></template></el-table-column><el-table-column label="3天库存变化" width="110"><template #default="s"><el-tag v-if="s.row.stock_changes['3d'] != null" :type="deltaType(s.row.stock_changes['3d'])">{{ delta(s.row.stock_changes['3d']) }}</el-tag><span v-else>—</span></template></el-table-column><el-table-column label="近一周库存变化" width="125"><template #default="s"><el-tag v-if="s.row.stock_changes['7d'] != null" :type="deltaType(s.row.stock_changes['7d'])">{{ delta(s.row.stock_changes['7d']) }}</el-tag><span v-else>—</span></template></el-table-column><el-table-column label="近一月库存变化" width="125"><template #default="s"><el-tag v-if="s.row.stock_changes['30d'] != null" :type="deltaType(s.row.stock_changes['30d'])">{{ delta(s.row.stock_changes['30d']) }}</el-tag><span v-else>—</span></template></el-table-column>
            <el-table-column prop="seller_available" label="供应商可用" width="110"><template #default="s">{{ s.row.seller_available ?? '—' }}</template></el-table-column><el-table-column prop="price" label="GIGA专享价 USD" width="130"><template #default="s">{{ money(s.row.price) }}</template></el-table-column><el-table-column prop="discounted_price" label="折扣后价格 USD" width="140"><template #default="s"><el-tag v-if="s.row.discounted_price != null" type="warning" effect="light">折后 {{ money(s.row.discounted_price) }}</el-tag><span v-else>—</span></template></el-table-column><el-table-column label="近一周价格变化" width="135"><template #default="s"><el-tag v-if="s.row.price_change_7d != null" :type="s.row.price_change_7d > 0 ? 'danger' : s.row.price_change_7d < 0 ? 'success' : 'info'">{{ percent(s.row.price_change_7d) }}</el-tag><span v-else>—</span></template></el-table-column><el-table-column prop="seller" label="供应商店铺" width="135"/><el-table-column prop="updated" label="产品更新时间" width="180"/></el-table>
          <div class="pager"><span>共 {{ total.toLocaleString() }} 条</span><el-pagination v-model:current-page="page" :page-size="100" :total="total" layout="prev, pager, next" @current-change="loadProducts" /></div>
        </template>
        <template v-else-if="active === '采集任务' || active === 'AI 选品'">
          <el-alert v-if="active === '采集任务'" title="采集任务逐页保存；网站限制或页面异常时会停止并显示原因。" type="warning" :closable="false" show-icon />
          <el-alert v-else title="按 GIGA 类目查看关联的平台竞品；每个平台子类目展示最近一次有数据的采集记录。未完成任务可能包含不完整数据。" type="info" :closable="false" show-icon />
          <div v-if="active === 'AI 选品'" class="filter-bar" style="margin-top:20px">
            <el-select v-model="competitorFilter.platform" style="width:150px"><el-option label="Home Depot" value="homedepot"/></el-select>
            <el-select v-model="competitorFilter.category" filterable clearable placeholder="输入或选择 GIGA 类目" style="width:220px"><el-option v-for="c in categories" :key="c.name" :label="`${c.name} (${c.count})`" :value="c.name"/></el-select>
            <el-input-number v-model="competitorFilter.min_price" :min="0" :controls="false" placeholder="最低价格 USD" style="width:130px"/><el-input-number v-model="competitorFilter.max_price" :min="0" :controls="false" placeholder="最高价格 USD" style="width:130px"/>
            <el-input-number v-model="competitorFilter.min_rating" :min="0" :max="5" :step="0.1" :controls="false" placeholder="最低评分" style="width:110px"/><el-input-number v-model="competitorFilter.min_reviews" :min="0" :precision="0" :controls="false" placeholder="最少评论数" style="width:120px"/>
            <el-button type="primary" :icon="Search" @click="applyCompetitorFilters">筛选</el-button>
          </div>
          <el-alert v-if="captureError" :title="captureError" type="error" :closable="false" />
          <template v-if="active === '采集任务'">
            <div class="filter-bar" style="margin-top:16px"><span>紫鸟客户端：{{ clientState?.message || '正在检查' }}</span><el-button size="small" @click="loadClientStatus">重新检查</el-button><span>采集时如未启动会自动启动；未登录时请在紫鸟窗口选择企业登录。</span></div>
            <div class="sectionhead" style="margin-top:24px"><div><h2>定时采集计划</h2><p>按电脑本地时间每天执行一次；后端、电脑和紫鸟客户端需保持运行。错过的日期不补跑。</p></div></div>
            <div class="filter-bar"><el-select v-model="scheduleForm.platform" style="width:140px"><el-option label="Home Depot" value="homedepot"/></el-select><el-select v-model="scheduleForm.giga_category" filterable placeholder="选择 GIGA 类目" style="width:210px"><el-option v-for="c in categories" :key="c.name" :label="`${c.name} (${c.count})`" :value="c.name"/></el-select><el-date-picker v-model="scheduleForm.start_at" type="datetime" value-format="YYYY-MM-DDTHH:mm:ss" placeholder="首次执行时间" style="width:220px"/><span>连续</span><el-input-number v-model="scheduleForm.days" :min="1" :max="365" :precision="0" style="width:110px"/><span>天</span><el-button type="primary" :loading="scheduleBusy" :disabled="!scheduleForm.start_at || !scheduleForm.giga_category" @click="saveSchedule">创建计划</el-button><el-button :loading="captureBusy" :disabled="!scheduleForm.giga_category || captures.some(c => c.status === '运行中')" @click="capturePage">立即采集</el-button></div>
            <el-table :data="schedules" stripe><el-table-column prop="id" label="计划" width="70"/><el-table-column label="平台" width="130"><template #default>Home Depot</template></el-table-column><el-table-column prop="giga_category" label="GIGA 类目" width="170"/><el-table-column label="平台类目" width="200"><template #default="s">{{ categoryLabel(s.row.category) }}</template></el-table-column><el-table-column prop="next_run" label="下次执行（本机时间）" width="210"/><el-table-column prop="remaining_days" label="剩余天数" width="100"/><el-table-column label="状态" width="100"><template #default="s">{{ s.row.enabled ? '启用中' : '已结束' }}</template></el-table-column><el-table-column prop="last_message" label="最近状态" min-width="170"/><el-table-column label="操作" width="80"><template #default="s"><el-button v-if="s.row.enabled" text type="danger" @click="stopSchedule(s.row.id)">停止</el-button></template></el-table-column></el-table>
            <div class="sectionhead" style="margin-top:24px"><div><h2>采集记录</h2><p>点击记录查看数据；时间为本机时间。</p></div></div>
            <el-table :data="captures" stripe highlight-current-row @row-click="selectCapture"><el-table-column prop="id" label="任务" width="70"/><el-table-column label="采集时间（本机）" width="210"><template #default="s">{{ formatTime(s.row.created_at) }}</template></el-table-column><el-table-column prop="status" label="状态" width="110"/><el-table-column prop="count" label="商品数" width="90"/><el-table-column label="关联 GIGA 类目" width="220"><template #default="s"><el-select :model-value="s.row.giga_category || undefined" :disabled="s.row.status === '运行中'" filterable placeholder="未关联 · 点击选择" @click.stop @change="(value: string) => updateCaptureCategory(s.row, value)"><el-option v-for="c in categories" :key="c.name" :label="`${c.name} (${c.count})`" :value="c.name"/></el-select></template></el-table-column><el-table-column prop="url" label="平台类目" show-overflow-tooltip/><el-table-column prop="error" label="进度 / 原因" min-width="220" show-overflow-tooltip/><el-table-column label="操作" width="135"><template #default="s"><el-button v-if="(s.row.status === '失败' || s.row.status === '不完整') && s.row.can_resume" text type="primary" @click.stop="resumeCapture(s.row)">续采</el-button><el-button v-if="s.row.status === '失败' || s.row.status === '不完整'" text type="danger" @click.stop="deleteCapture(s.row)">删除</el-button></template></el-table-column></el-table>
          </template>
          <div class="sectionhead"><div><h2>{{ active === 'AI 选品' ? '竞品数据' : '采集商品' }}</h2><p v-if="active === 'AI 选品'">{{ !competitorFilter.category ? '请选择 GIGA 类目。' : captureSources.length ? captureSources.map(s => `任务 #${s.id}（${s.status}）`).join('、') : '该类目暂无关联的竞品数据。' }} 每页 100 条。</p><p v-else>点击记录查看商品；{{ selectedCapture ? `当前任务 #${selectedCapture}` : '暂无已选任务' }}。</p></div></div>
          <el-table :data="captureItems" stripe><el-table-column label="图片" width="86"><template #default="s"><ProductThumbnail :src="s.row.image_url" :alt="s.row.title" /></template></el-table-column><el-table-column label="采集时间" width="165"><template #default="s">{{ formatTime(s.row.captured_at) }}</template></el-table-column><el-table-column label="趋势" width="70"><template #default="s"><el-button text type="primary" @click="showHistory(s.row)">查看</el-button></template></el-table-column><el-table-column prop="position" label="位置" width="65"/><el-table-column prop="product_id" label="商品 ID" width="115"/><el-table-column prop="brand" label="品牌" width="135"/><el-table-column prop="title" label="标题" min-width="230" show-overflow-tooltip/><el-table-column prop="model" label="型号" width="130"/><el-table-column label="价格" width="90"><template #default="s">{{ money(s.row.price) }}</template></el-table-column><el-table-column prop="rating" label="评分" width="70"/><el-table-column prop="reviews" label="评论" width="75"/><el-table-column label="广告" width="65"><template #default="s">{{ s.row.sponsored == null ? '—' : s.row.sponsored ? '是' : '否' }}</template></el-table-column><el-table-column prop="text" label="卡片原文" min-width="200" show-overflow-tooltip/><el-table-column label="链接" width="75"><template #default="s"><a :href="s.row.url" target="_blank" rel="noopener noreferrer" @click.stop>查看</a></template></el-table-column></el-table>
          <div class="pager"><span>共 {{ captureTotal }} 条</span><el-pagination v-model:current-page="capturePageNo" :page-size="100" :total="captureTotal" layout="prev, pager, next" @current-change="loadCaptureItems" /></div>
        </template>
        <div v-else class="empty"><el-icon><TrendCharts /></el-icon><h2>{{ active }}</h2><p>全量多类目数据底座已就绪，可按需扩展此业务模块。</p></div>
      </section>
    </main>
  </div>
</template>
