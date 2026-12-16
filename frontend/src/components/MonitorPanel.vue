<script setup lang="ts">
import { ref, onMounted, watch } from 'vue'
import { api } from '../api'
const props = defineProps<{ busy: boolean, category:string, partitions?:boolean }>()
defineEmits(['history','repair'])
const report = ref<any>({known:0, fresh:0, measured:0, total:0, items:[]})
const search = ref(''), mode = ref('all'), sort = ref('reviews'), page = ref(1)
const error = ref(''), loading = ref(false)
const metrics = [{key:'price',name:'价格 USD'}, {key:'reviews',name:'评论数'}, {key:'rating',name:'评分'}]
let request = 0
async function refresh(reset = false) {
  if (reset) page.value = 1
  const id = ++request
  loading.value = true
  try {
    const {data} = await api.get('/competitors/monitor', { params: {giga_category:props.category, page:page.value, mode:mode.value, sort:sort.value, search:search.value} })
    if (id === request) { report.value = data; error.value = '' }
  } catch (e:any) { if (id === request) error.value = e.response?.data?.detail || '监控数据加载失败，请检查后端服务' }
  finally { if (id === request) loading.value = false }
}
onMounted(()=>refresh())
watch(()=>props.busy, busy=>{ if (!busy) refresh() })
</script>
<template>
  <section class="tracking">
    <template v-if="!partitions">
    <div class="tools">
      <h2>商品覆盖</h2>
      <el-button :loading="loading" @click="refresh()">刷新数据</el-button>
      <el-button type="primary" :disabled="busy || report.measured >= report.known" @click="$emit('repair')">补采今日缺测</el-button>
    </div>
    <el-alert v-if="error" :title="error" type="error" :closable="false"/>
    <div class="counts">
      <div>累计商品 ID<strong>{{report.known}}</strong></div>
      <div>今日已观测<strong>{{report.fresh}}</strong></div>
      <div>三项齐全<strong>{{report.measured}}</strong></div>
      <div>今日待补<strong style="color:#b66217">{{report.known-report.measured}}</strong></div>
    </div>
    <div class="tools">
      <el-radio-group v-model="mode" @change="refresh(true)">
        <el-radio-button value="all">全部</el-radio-button><el-radio-button value="changed">较昨日变化</el-radio-button><el-radio-button value="missing">今日待补</el-radio-button>
      </el-radio-group>
      <el-select v-model="sort" style="width:190px" @change="refresh(true)"><el-option v-for="m in metrics" :key="m.key" :value="m.key" :label="m.name+' 日变化 ↓'"/></el-select>
      <el-input v-model="search" clearable placeholder="商品 ID、品牌、型号或标题" style="width:260px" @keyup.enter="refresh(true)" @clear="refresh(true)"/>
      <el-button @click="refresh(true)">查询</el-button>
    </div>
    <p>显示最近一次观测值。日变化按本机日期计算，今天或昨天缺测时显示 —。未出现的商品仍保留在监控中。</p>
    <el-table :data="report.items" max-height="52vh" empty-text="暂无符合条件的商品">
      <el-table-column label="商品 ID · 品牌" width="180" show-overflow-tooltip><template #default="{row}">{{row.product_id}} · {{row.brand}}</template></el-table-column>
      <el-table-column prop="title" label="商品" min-width="180" show-overflow-tooltip/>
      <el-table-column prop="day" label="最近观测" width="116"/>
      <el-table-column v-for="m in metrics" :key="m.key" :label="m.name+' / 日变化'" width="148"><template #default="{row}">
        {{row[m.key] ?? '—'}} <span :class="{change:row.delta[m.key]}">/ {{row.delta[m.key]>0?'+':''}}{{row.delta[m.key] ?? '—'}}</span>
      </template></el-table-column>
      <el-table-column width="80" fixed="right"><template #default="{row}"><el-button text type="primary" @click="$emit('history',{...row,monitor:true})">趋势</el-button></template></el-table-column>
    </el-table>
    <div class="pager"><span>共 {{report.total}} 件</span><el-pagination v-model:current-page="page" :page-size="25" :total="report.total" layout="prev, pager, next" @current-change="refresh()"/></div>
    </template>
    <template v-else>
    <p>定时计划按当日商品 ID 去重，达标即停。缺少价格、评论或评分时，可在每日监控单独补采。</p>
    <details open v-if="report.capped?.length">
      <summary>最近扫描中有 {{report.capped.length}} 个分区覆盖未确认，建议按宽度、品牌或价格细分</summary>
      <a v-for="url in report.capped" :key="url" :href="url" target="_blank" rel="noopener noreferrer">{{url}}</a>
    </details>
    <p v-else>最近一次分区扫描暂无待细分记录。</p>
    </template>
  </section>
</template>
<style scoped>
.tracking{background:white;padding:22px;border-radius:14px;border:1px solid #e1e8f1;margin:14px 0 24px}
.tools{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.tools h2{margin:0 auto 0 0;font-size:20px}
.counts{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:12px;margin:18px 0}
.counts div{border:1px solid #dfe7f2;background:#f6f9fd;color:#526582;padding:14px 18px;border-radius:10px;font-size:13px}
.counts strong{display:block;color:#153254;font-size:25px;margin-top:5px;font-variant-numeric:tabular-nums}
details{font-size:13px;cursor:pointer;color:#99601a} details a{display:block;overflow-wrap:anywhere;margin:8px 0}
.change{color:#275cd8;font-weight:600}
.tracking p{color:#566984;font-size:13px;line-height:1.6}
</style>
