<script setup lang="ts">
import { computed } from 'vue'
const props = defineProps<{ points: any[] }>()
const metrics = [{ key: 'price', label: '价格 USD' }, { key: 'rating', label: '评分' }, { key: 'reviews', label: '评论数' }]
function chart(key: string) {
  const values = props.points.map(p => typeof p[key] === 'number' ? p[key] : null)
  const numbers = values.filter((v): v is number => v !== null)
  if (!numbers.length) return []
  const lo = Math.min(...numbers), hi = Math.max(...numbers)
  return values.map((v, i) => v === null ? null : { x: values.length === 1 ? 300 : 35 + i * 530 / (values.length - 1), y: hi === lo ? 65 : 110 - (v - lo) * 90 / (hi - lo), v, i })
}
const hasPoints = computed(() => props.points.length > 0)
function delta(index: number, key: string) {
  if (!index) return '—'
  const current = props.points[index]?.[key], previous = props.points[index - 1]?.[key]
  if (typeof current !== 'number' || typeof previous !== 'number') return '—'
  const difference = Math.round((current - previous) * 100) / 100
  return `${difference > 0 ? '+' : ''}${difference}${previous ? ` (${difference > 0 ? '+' : ''}${(difference / previous * 100).toFixed(1)}%)` : ''}`
}
function date(value: string) { return new Date(value).toLocaleString() }
</script>
<template>
  <p v-if="!hasPoints">暂无历史记录。</p>
  <template v-else>
    <p>每天保留最后一次观测，与前一自然日比较。缺测不连线。不同来源或未完成任务的结果需谨慎比较。</p>
    <div v-for="metric in metrics" :key="metric.key" class="history-chart">
      <strong>{{ metric.label }}</strong>
      <svg viewBox="0 0 600 135" role="img" :aria-label="metric.label + '变化曲线'">
        <line x1="35" y1="110" x2="565" y2="110" stroke="#d5deea" />
        <template v-for="(p, i) in chart(metric.key)" :key="i">
          <line v-if="p && i > 0 && chart(metric.key)[i-1]" :x1="chart(metric.key)[i-1]?.x" :y1="chart(metric.key)[i-1]?.y" :x2="p.x" :y2="p.y" stroke="#4b70f2" stroke-width="2" />
          <g v-if="p"><circle :cx="p.x" :cy="p.y" r="4" fill="#4b70f2"><title>{{ date(points[p.i].captured_at) }}：{{ p.v }}</title></circle><text :x="p.x" :y="p.y - 8" text-anchor="middle" font-size="11" fill="#34445c">{{ p.v }}</text></g>
        </template>
      </svg>
    </div>
    <el-table :data="points" size="small" max-height="320"><el-table-column label="采集时间" min-width="170"><template #default="s">{{ s.row.captured_at ? date(s.row.captured_at) : s.row.day }}</template></el-table-column><el-table-column prop="status" label="状态" width="90"/><el-table-column prop="source" label="来源" min-width="150" show-overflow-tooltip/><el-table-column label="价格 / 变化" min-width="145"><template #default="s">{{ s.row.price ?? '—' }} / {{ delta(s.$index, 'price') }}</template></el-table-column><el-table-column label="评分 / 变化" min-width="145"><template #default="s">{{ s.row.rating ?? '—' }} / {{ delta(s.$index, 'rating') }}</template></el-table-column><el-table-column label="评论数 / 变化" min-width="145"><template #default="s">{{ s.row.reviews ?? '—' }} / {{ delta(s.$index, 'reviews') }}</template></el-table-column></el-table>
  </template>
</template>
