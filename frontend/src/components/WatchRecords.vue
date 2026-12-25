<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import axios from 'axios'
const props=defineProps<{focus:any,hd?:boolean,category:string}>()
const open=ref(false), tasks=ref<any[]>([]), failed=ref(false)
const page=ref(1), day=ref('')
const hasTasks=props.hd && props.category==='Bathroom Vanities'
let version=0
async function loadTasks(){
  if(!hasTasks)return
  const current=++version
  try{
    const {data}=await axios.get(import.meta.env.PROD?'/api/competitors/captures':'http://127.0.0.1:8000/api/competitors/captures',{timeout:15000})
    if(current!==version)return
    tasks.value=data.filter((t:any)=>t.focus&&t.giga_category===props.category)
    failed.value=false
  }catch{if(current===version)failed.value=true}
}
watch(()=>[props.focus.message,props.focus.running,props.focus.queued].join('|'),loadTasks,{immediate:true})
const records=computed(()=>props.focus.items.flatMap((r:any)=>r.samples.map((s:any)=>({...s,id:r.id,title:r.title}))).sort((a:any,b:any)=>b.day.localeCompare(a.day)))
const dates=computed(()=>Array.from(new Set<string>(records.value.map((r:any)=>r.day))))
const rows=computed(()=>records.value.filter((r:any)=>!day.value||day.value===r.day))
watch(day,()=>page.value=1)
watch(rows,v=>page.value=Math.min(page.value,Math.max(1,Math.ceil(v.length/15))))
const latest=computed(()=>tasks.value[0])
</script>
<template>
  <div class="result">
    <el-button @click="open=true;loadTasks()">监测结果记录</el-button>
    <small v-if="focus.queued">等待店铺空闲</small>
    <small v-else-if="focus.running">{{focus.message}}</small>
    <small v-else-if="latest&&!failed">最近任务 #{{latest.id}} · {{latest.status}} · 有效 {{latest.count}} 件</small>
    <small v-else>{{focus.message}}</small>
    <el-dialog v-model="open" title="监测结果记录" width="min(960px,94vw)" append-to-body>
      <template v-if="hasTasks">
        <b>近期重点任务</b> · 最近 50 次采集中的监测任务
        <el-alert v-if="failed" type="warning" title="任务记录加载失败，请重新打开重试" :closable="false"/>
        <el-table v-else :data="tasks" max-height="210" empty-text="暂无近期监测任务">
          <el-table-column prop="id" label="任务" width="70"/>
          <el-table-column label="开始时间" width="180"><template #default="{row}">{{new Date(row.created_at).toLocaleString('sv-SE')}}</template></el-table-column>
          <el-table-column prop="status" label="状态" width="90"/>
          <el-table-column prop="count" label="有效数" width="76"/>
          <el-table-column prop="error" label="执行结果"/>
        </el-table>
      </template>
      <div class="line"><b>有效记录 · {{rows.length}} 条</b> 每件商品最近 30 天的有效记录
        <el-select v-model="day" clearable placeholder="全部日期" aria-label="记录日期" style="width:160px">
          <el-option v-for="date in dates" :key="date" :value="date"/>
        </el-select>
      </div>
      <el-table :data="rows.slice((page-1)*15,page*15)" max-height="360" empty-text="暂无有效记录">
        <el-table-column prop="day" label="日期" width="120"/>
        <el-table-column prop="id" label="商品 ID" width="125"/>
        <el-table-column prop="title" label="商品" min-width="180" show-overflow-tooltip/>
        <el-table-column prop="price" label="价格 ($)" width="100"/>
        <el-table-column prop="rating" label="评分" width="75"/>
        <el-table-column prop="reviews" label="评论数" width="86"/>
      </el-table>
      <el-pagination v-if="rows.length>15" v-model:current-page="page" :page-size="15" :total="rows.length" layout="prev,pager,next"/>
    </el-dialog>
  </div>
</template>
<style scoped>
.result,.line{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
small{color:#64748b}
.line{margin:20px 0 8px}
.el-pagination{margin-top:12px}
</style>
