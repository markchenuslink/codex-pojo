<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'
import { user } from '../team'
import { money } from '../library'
const emit=defineEmits<{collect:[category:string]}>()
const isAdmin=computed(()=>!user.value||user.value.role==='admin')
const rows=ref<any[]>([]), loading=ref(true), error=ref(''), query=ref(''), busy=ref(false)
const editing=ref<any>(null), terms=ref(''), platforms=ref<string[]>(['hd','lowes'])
async function load(){
  try{rows.value=(await api.get('/agent/categories',{timeout:60000})).data;error.value=''}
  catch(e:any){error.value=e.response?.status===404?'后端版本较旧，请重启后端服务。':e.response?.data?.detail||'读取失败，请检查后端服务。'}
  finally{loading.value=false}
}
const on=(r:any)=>r.active.hd.length+r.active.lowes.length>0
const shown=computed(()=>rows.value.filter(r=>r.category.toLowerCase().includes(query.value.trim().toLowerCase())))
const running=computed(()=>rows.value.filter(on).length)
function edit(r:any){editing.value=r;terms.value=(on(r)?Array.from(new Set([...r.active.hd,...r.active.lowes])):r.terms.map((t:any)=>t.term)).join('\n');platforms.value=on(r)?['hd','lowes'].filter(p=>r.active[p].length):['hd','lowes']}
const list=computed(()=>terms.value.split('\n').map(x=>x.trim()).filter(Boolean))
async function save(category:string,enabled:boolean){
  busy.value=true
  try{
    await api.put('/agent/categories',{category,enabled,platforms:enabled?platforms.value:['hd','lowes'],terms:enabled?list.value:[]})
    ElMessage.success(enabled?'已开启，执行每日计划时开始采集':'已停止采集，已有数据保留')
    editing.value=null
    await load()
  }catch(e:any){const d=e.response?.data?.detail;ElMessage.error(typeof d==='string'?d:'保存失败，请检查填写内容')}
  finally{busy.value=false}
}
onMounted(load)
</script>
<template>
<div class="plan">
  <div class="headline"><div><h1>类目机会</h1><p>按云仓实际有货的规格，去平台搜同类热款。先有货再找款，匹配率更高。</p></div>
    <el-input v-model="query" clearable placeholder="搜索类目" aria-label="搜索类目" style="width:200px"/></div>
  <el-alert v-if="error" type="error" :title="error" :closable="false"/>
  <section v-loading="loading" class="box">
    <p class="lead">正在采集 {{running}} 个类目。排在前面的现货款多，近 30 天库存也在减少。库存减少可能是卖出，也可能是调仓。</p>
    <el-table :data="shown" empty-text="没有符合条件的类目">
      <el-table-column label="类目" min-width="185"><template #default="{row}"><b>{{row.category}}</b><small v-if="row.mixed">商品太杂，需要自己填搜索词</small><small v-else>{{row.sellers}} 家供应商</small></template></el-table-column>
      <el-table-column label="现货款数" prop="skus" sortable width="105"/>
      <el-table-column label="库存在减少" prop="moving" sortable width="135"><template #default="{row}">{{row.moving}} 款<small>共 {{row.sold.toLocaleString()}} 件</small></template></el-table-column>
      <el-table-column label="货价中位数" prop="cost" sortable width="120"><template #default="{row}">{{money(row.cost)}}<small>{{row.category==='Bathroom Vanities'?'运费按宽度估':'运费按 '+money(row.freight)+' 估'}}</small></template></el-table-column>
      <el-table-column label="会去平台搜什么" min-width="300"><template #default="{row}">
        <span v-if="row.category==='Bathroom Vanities'">已有专门的热门榜入口</span>
        <span v-for="t in row.terms" v-else :key="t.term" class="term" :title="t.count+' 款云仓现货，'+t.sellers+' 家供应商'">{{t.term}} <i>{{t.count}}</i></span></template></el-table-column>
      <el-table-column label="状态" width="180" align="right"><template #default="{row}">
        <template v-if="row.category==='Bathroom Vanities'"><el-tag type="success">默认采集</el-tag></template>
        <template v-else-if="on(row)"><el-tag type="success">采集中</el-tag><div v-if="isAdmin"><el-button link type="primary" @click="edit(row)">修改</el-button><el-button link @click="emit('collect',row.category)">查看</el-button><el-button link :disabled="busy" @click="save(row.category,false)">停止</el-button></div></template>
        <el-button v-else-if="isAdmin" type="primary" plain size="small" @click="edit(row)">开启采集</el-button><span v-else>未开启</span></template></el-table-column>
    </el-table>
  </section>
  <el-dialog :model-value="!!editing" :title="editing?.category" width="min(560px,94vw)" @close="editing=null">
    <label for="terms">搜索词，每行一个</label>
    <el-input id="terms" v-model="terms" type="textarea" :rows="7"/>
    <p>尺寸和类型写得越具体，越容易找到能对上云仓现货的款。每个平台每天读 3 个搜索页，几个词轮流来，页面间隔仍是 8 到 12 秒。</p>
    <el-checkbox-group v-model="platforms"><el-checkbox value="hd">Home Depot</el-checkbox><el-checkbox value="lowes">Lowe’s</el-checkbox></el-checkbox-group>
    <template #footer><el-button @click="editing=null">取消</el-button><el-button type="primary" :loading="busy" :disabled="!list.length||list.length>12||!platforms.length" @click="save(editing.category,true)">{{editing&&on(editing)?'保存':'开启采集'}}</el-button></template>
  </el-dialog>
</div>
</template>
<style scoped>
.plan{color:#52657b;font-size:13px;font-variant-numeric:tabular-nums}.box{background:white;border:1px solid #dfe7f0;border-radius:12px;padding:20px}
p{line-height:1.7}.lead{margin:0 0 14px;font-size:14px}b{color:#1d3150}small{display:block;color:#6c7b8f;font-size:12px}
.term{display:inline-block;margin:2px 14px 2px 0;color:#1d3150}.term i{font-style:normal;color:#7b8a9d}
label{display:block;margin-bottom:7px;color:#1d3150;font-weight:600}
</style>
