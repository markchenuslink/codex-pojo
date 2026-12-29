<script setup lang="ts">
import {computed,ref,onMounted,watch} from 'vue'
import {calendar,series,type Sample} from './watchSeries'
const props=defineProps<{samples:Sample[]}>()
const period=ref(14)
const scroll=ref<HTMLDivElement>()
function showLatest(){
  if(scroll.value) scroll.value.scrollLeft=scroll.value.scrollWidth
}
onMounted(showLatest)
watch(period,showLatest,{flush:'post'})
const hover=ref<number>()
const metrics=[
  {key:'price',name:'价格 ($)',color:'#3466d9'},
  {key:'rating',name:'评分',color:'#b76909'},
  {key:'reviews',name:'评论数',color:'#008474'}
] as const
const days=computed(()=>calendar(props.samples,period.value,new Date()))
const latest=computed(()=>props.samples.map(s=>s.day).sort().at(-1))
const charts=computed(()=>metrics.map(m=>({...m,points:series(days.value,m.key)})))
</script>
<template>
  <div class="trend">
    <header>
      <b>监测趋势</b>
      <el-radio-group v-model="period" size="small" aria-label="趋势周期">
        <el-radio-button v-for="n in [7,14,30]" :key="n" :value="n">{{n}} 天</el-radio-button>
      </el-radio-group>
      <span>有效 {{days.filter(d=>d.sample).length}} / {{period}} 天</span>
      <span>最近有效日期 {{latest||'暂无'}}</span>
      <span>— 缺测，折线断开</span>
    </header>
    <div ref="scroll" class="scroll" @mouseleave="hover=undefined">
      <div class="plot" :style="{'--days':period,minWidth:period*64+88+'px'}">
        <div class="row dates"><b>日期</b>
          <span v-for="(d,i) in days" :key="d.day" :class="{active:hover===i}" :title="d.day" @mouseenter="hover=i">{{d.day.slice(5).replace('-','/')}}</span>
        </div>
        <div v-for="m in charts" :key="m.key" class="row">
          <b :style="{color:m.color}">{{m.name}}</b>
          <div class="lines">
            <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
              <template v-for="(p,i) in m.points" :key="i">
                <line v-if="p && m.points[i-1]" :x1="m.points[i-1]!.x" :y1="m.points[i-1]!.y" :x2="p.x" :y2="p.y" :stroke="m.color" stroke-width="2" vector-effect="non-scaling-stroke"/>
              </template>
            </svg>
            <div v-for="(p,i) in m.points" :key="i" class="cell" :class="{active:hover===i,empty:!p}" @mouseenter="hover=i">
              <div class="track"><i v-if="p" :style="{top:p.y+'%',background:m.color}"/></div>
              {{p ? (m.key==='price'?p.value.toFixed(2):p.value) : '—'}}
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
<style scoped>
.trend{padding:16px;background:#f5f8fd;color:#435873;position:sticky;left:0;max-width:calc(100vw - 380px);min-width:min(480px,85vw)}
header{display:flex;align-items:center;flex-wrap:wrap;gap:12px 20px;margin-bottom:14px;font-size:13px}
header b{font-size:16px;color:#193859}
.scroll{overflow:auto;border:1px solid #dfe7f1;border-radius:8px;background:white}
.row,.lines{display:grid;grid-template-columns:88px 1fr;align-items:stretch;text-align:center;font-size:13px;font-variant-numeric:tabular-nums}
.row+.row{border-top:1px solid #e4eaf2}
.row b{position:sticky;left:0;background:#f7faff;display:grid;place-items:center;z-index:2}
.lines{position:relative;grid-template-columns:repeat(var(--days),1fr)}
.dates{grid-template-columns:88px repeat(var(--days),1fr);background:#f7faff;line-height:34px}
.cell{border-left:1px solid #eff3f8;padding:6px 0}
.empty{color:#93a5bc;background:#f9fafc}
.active{background:#e7f0ff}
svg,.track{height:60px;width:100%}
svg{position:absolute;top:6px;pointer-events:none;z-index:1}
.track{position:relative}
i{position:absolute;left:50%;transform:translate(-50%,-50%);height:8px;width:8px;border-radius:50%;z-index:1}
@media(max-width:900px){.trend{max-width:85vw;min-width:0}}
</style>
