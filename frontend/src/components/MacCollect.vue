<script setup lang="ts">
import {computed,ref,onMounted,onUnmounted} from 'vue'
import {ElMessage} from 'element-plus'
import {team} from '../team'
type Sku={pid:string,state:string,why:string,actor:string,added:number,updated:number}
type Status={left:number,hourly:number,waiting:number,next:string,progress:string,hold:string,pause_until:number,last:string}
const widths=[24,30,36,48,60,72]
const settings=ref({rotate:true,sizes:[...widths],pages:3,depth:12})
const skus=ref<Sku[]>([]),status=ref<Status|null>(null),synced=ref(0),saved=ref(false)
const loaded=ref(false),busy=ref(false),text=ref(''),error=ref('')
const stamp=(t:number)=>new Date(t*1000).toLocaleString('zh-CN',{hour12:false})
// Mac 每 15 分钟同步一次，超过 40 分钟算失联（一轮采集遇 403 冷却时会更久）
const online=computed(()=>!!synced.value&&Date.now()/1000-synced.value<2400)
const waiting=computed(()=>skus.value.filter(s=>['待领取','待采'].includes(s.state)).length)
const names:Record<string,string>={'待领取':'等待 Mac 领取','待采':'Mac 排队中','完成':'已采集','采不到':'采不到'}
const alarm=computed(()=>{
  const s=status.value
  if(s?.hold)return 'Mac 已停止：'+s.hold+'。请在 Mac 上处理后解除'
  if(s&&s.pause_until>Date.now()/1000)return '多次 403，Mac 暂停到 '+stamp(s.pause_until)
  return ''
})
async function refresh(){
  try{
    const data=await team('mac-collect')
    if(!loaded.value)settings.value=data.settings
    loaded.value=true
    saved.value=data.saved
    skus.value=data.skus
    status.value=data.status
    synced.value=data.synced||0
    error.value=''
  }catch(e){error.value=(e as Error).message}
}
async function run(job:()=>Promise<string>){
  busy.value=true
  try{ElMessage.success(await job())}
  catch(e){ElMessage.error((e as Error).message)}
  finally{busy.value=false;await refresh()}
}
const save=()=>run(async()=>{
  settings.value=await team('mac-collect',settings.value)
  return '已保存，Mac 下次同步时生效'
})
const add=()=>run(async()=>{
  const r=await team('mac-collect/skus',{text:text.value})
  text.value=''
  return '已下单 '+r.added+' 个'+(r.skipped?'，'+r.skipped+' 个已在排队':'')
})
const cancel=(pid:string)=>run(async()=>{await team('mac-collect/cancel',{pid});return '已撤回 '+pid})
let timer:ReturnType<typeof setInterval>
onMounted(()=>{refresh();timer=setInterval(refresh,15000)})
onUnmounted(()=>clearInterval(timer))
</script>
<template>
  <div class="device mac-collect">
    <div class="plan-title"><h2>Mac Mini · SKU 定向与尺寸轮换</h2>
      <el-tag :type="online?'success':'info'">{{online?'同步正常':synced?'同步中断':'等待 Mac 首次同步'}}</el-tag>
      <span class="health">{{synced?'上次同步 '+stamp(synced):''}}</span>
      <el-button link type="primary" @click="refresh">刷新状态</el-button>
    </div>
    <p class="hint">Mac 每 15 分钟同步一次，先采 SKU，再轮换尺寸。与上方 Mac 每日计划共用每小时额度，不影响 Windows 采集。</p>
    <el-alert v-if="error" type="error" :title="error" :closable="false"/>
    <el-alert v-else-if="alarm" type="warning" show-icon :title="alarm" :closable="false"/>
    <div v-if="status" class="facts">
      <div>本小时剩余<strong>{{status.left}} / {{status.hourly}} 页</strong></div>
      <div>待采 SKU<strong>{{waiting}} 个</strong></div>
      <div>轮换进度<strong>{{status.progress||'—'}}</strong></div>
      <div>轮换下一页<strong>{{status.next||'—'}}</strong></div>
      <div v-if="status.last" class="wide">最近一轮<strong>{{status.last}}</strong></div>
    </div>
    <div class="halves">
      <section>
        <h3>SKU 定向采集</h3>
        <el-input v-model="text" type="textarea" :rows="4" aria-label="HD 商品编号" placeholder="粘贴 HD 商品编号或商品页网址，用换行、空格或逗号分隔，每次最多 200 个"/>
        <div class="row"><el-button type="primary" :disabled="busy||!loaded||!text.trim()" @click="add">下单给 Mac</el-button>
          <small>采标题、价格、评分、库存、图片和规格</small></div>
        <el-table :data="skus" max-height="260" empty-text="暂无 SKU 任务">
          <el-table-column label="商品编号" min-width="110"><template #default="{row}"><a :href="'https://www.homedepot.com/p/'+row.pid" target="_blank" rel="noreferrer">{{row.pid}}</a></template></el-table-column>
          <el-table-column label="状态" min-width="130"><template #default="{row}">
            <el-tag size="small" :type="row.state==='完成'?'success':row.state==='采不到'?'danger':'info'">{{names[row.state]||row.state}}</el-tag>
            <small v-if="row.why"> {{row.why}}</small></template></el-table-column>
          <el-table-column label="更新时间" min-width="160"><template #default="{row}">{{stamp(row.updated)}}</template></el-table-column>
          <el-table-column width="70" align="right"><template #default="{row}"><el-button v-if="row.state==='待领取'" link type="primary" :disabled="busy" @click="cancel(row.pid)">撤回</el-button></template></el-table-column>
        </el-table>
      </section>
      <section>
        <h3>尺寸自动轮换</h3>
        <el-switch v-model="settings.rotate" active-text="启用轮换" aria-label="启用尺寸轮换"/>
        <el-checkbox-group v-model="settings.sizes" :min="1" aria-label="轮换尺寸">
          <el-checkbox v-for="n in widths" :key="n" :value="n">{{n}} 英寸</el-checkbox>
        </el-checkbox-group>
        <div class="fields">
          <label>每小时页数<el-input-number v-model="settings.pages" aria-label="每小时页数" :min="1" :max="3" :precision="0" controls-position="right"/></label>
          <label>每个尺寸最多翻到（页）<el-input-number v-model="settings.depth" aria-label="每个尺寸最多页数" :min="1" :max="12" :precision="0" controls-position="right"/></label>
        </div>
        <small class="limits">每页约 24 款。{{saved?'':'尚未保存过，Mac 按本机默认设置运行。'}}</small>
        <div class="row"><el-button type="primary" :disabled="busy||!loaded||!settings.pages||!settings.depth||!settings.sizes.length" @click="save">保存轮换设置</el-button></div>
      </section>
    </div>
  </div>
</template>
<style scoped>
.health{margin-left:auto;color:#526980;font-size:13px}
.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:14px 0 4px}
.facts>div{background:#f2f7fc;border-radius:8px;padding:10px 14px;color:#53677f;font-size:13px}
.facts strong{display:block;margin-top:4px;color:#163865;font-size:15px}
.facts .wide{grid-column:1/-1}
.halves{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:24px;margin-top:16px}
.halves section{display:flex;flex-direction:column;gap:12px;min-width:0}
.halves h3{margin:0;font-size:15px;color:#163865}
.row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.row small{color:#53677f}
</style>
