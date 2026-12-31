<script setup lang="ts">
import {computed,ref,onMounted,onUnmounted} from 'vue'
import {ElMessage} from 'element-plus'
import {team} from '../team'
const plan=ref({enabled:false,at:'09:00',quantity:24,minutes:30,only_new:true})
const widths=[24,30,36,48,60,72]
const rotation=ref({rotate:true,sizes:[...widths],pages:3,depth:12})
const mac=ref<any>(null)
const alarm=computed(()=>{
  const s=mac.value
  if(s?.hold)return 'Mac 已停止：'+s.hold+'，请在 Mac 上处理'
  if(s&&s.pause_until>Date.now()/1000)return '多次 403，Mac 暂停到 '+new Date(s.pause_until*1000).toLocaleString('zh-CN',{hour12:false})
  return ''
})
const ready=computed(()=>loaded.value&&!!(plan.value.quantity&&plan.value.minutes&&plan.value.at&&rotation.value.pages&&rotation.value.depth&&rotation.value.sizes.length))
const loaded=ref(false),online=ref(false),note=ref(''),busy=ref(false),error=ref(''),beat=ref(0)

const pending=ref(false),running=ref(false),starting=ref(false)
async function start(){
  starting.value=true
  try{
    await team('mac-plan/start',{quantity:plan.value.quantity,minutes:plan.value.minutes,only_new:plan.value.only_new})
    pending.value=true
    ElMessage.success('已派单，等待 Mac 领取，5 分钟未领取自动失效')
  }catch(e){ElMessage.error((e as Error).message)}
  finally{starting.value=false;await refresh()}
}
async function refresh(){
  try{
    const [data,extra]=await Promise.all([team('mac-plan'),team('mac-collect')])
    if(!loaded.value){plan.value=data.plan;rotation.value=extra.settings}
    mac.value=extra.status
    loaded.value=true
    beat.value=data.beat
    online.value=!!data.beat&&Date.now()/1000-data.beat<150
    pending.value=!!data.pending
    running.value=!!data.running
    note.value=data.note
    error.value=''
  }catch(e){error.value=(e as Error).message}
}
async function save(){
  busy.value=true
  try{
    plan.value=await team('mac-plan',plan.value)
    rotation.value=await team('mac-collect',rotation.value)
    ElMessage.success('Mac 采集设置已保存，下次同步时生效')
  }catch(e){ElMessage.error((e as Error).message)}
  finally{busy.value=false;await refresh()}
}
let timer:ReturnType<typeof setInterval>
onMounted(()=>{refresh();timer=setInterval(refresh,15000)})
onUnmounted(()=>clearInterval(timer))
</script>
<template>
  <div class="mac-plan device">
    <div class="plan-title"><h2>Mac Mini · 采集计划</h2>
      <span class="health">{{online?'采集程序在线':beat?'采集程序心跳过期':'等待 Mac 采集程序连接'}}</span>
      <el-button link type="primary" @click="refresh">刷新状态</el-button>
    </div>
    <p class="hint">每日列表按 Windows 时间执行一次；尺寸轮换每小时自动翻几页。Mac 同一时间只采一项，与 Windows 采集互不影响。</p>
    <div class="part"><el-switch v-model="plan.enabled" active-text="每日列表"/><small>{{online?(pending?'等待 Mac 领取（5 分钟有效）':running?'Mac 已领取，等待回传':note):'请在 Mac 启动计划客户端'}}</small></div>
    <div class="fields">
      <label>每日目标（件）<el-input-number v-model="plan.quantity" aria-label="Mac 每日目标" :min="1" :max="1000" :precision="0" controls-position="right"/></label>
      <label>执行时间 <el-time-picker v-model="plan.at" aria-label="Mac 执行时间" format="HH:mm" value-format="HH:mm" :clearable="false"/></label>
      <label>每次最长（分钟）<el-input-number v-model="plan.minutes" aria-label="Mac 最长时长" :min="1" :max="180" :precision="0" controls-position="right"/></label>
      <el-checkbox v-model="plan.only_new">仅采新品</el-checkbox>
    </div>
    <div class="part"><el-switch v-model="rotation.rotate" active-text="尺寸轮换"/><small v-if="mac">下一页 {{mac.next}}<template v-if="mac.hourly<99"> · 本小时剩余 {{mac.left}}/{{mac.hourly}} 页</template></small></div>
    <div class="fields">
      <label>轮换尺寸（英寸）<el-select v-model="rotation.sizes" aria-label="轮换尺寸" multiple collapse-tags placeholder="至少选一个"><el-option v-for="n in widths" :key="n" :value="n" :label="String(n)"/></el-select></label>
      <label>每小时页数<el-input-number v-model="rotation.pages" aria-label="每小时页数" :min="1" :max="3" :precision="0" controls-position="right"/></label>
      <label>每个尺寸最多（页）<el-input-number v-model="rotation.depth" aria-label="每个尺寸最多页数" :min="1" :max="12" :precision="0" controls-position="right"/></label>
    </div>
    <p v-if="error||alarm" class="warn">{{error||alarm}}</p>
    <div class="actions">
      <el-button type="primary" :disabled="busy||!ready" @click="save">保存设置</el-button>
      <el-button style="margin-left:auto" type="primary" plain :loading="starting" title="立即采一次每日列表，不修改计划"
        :disabled="busy||!loaded||!online||pending||running||!plan.quantity||!plan.minutes"
        @click="start">{{pending?'等待领取':running?'执行中':'立即采列表'}}</el-button>
    </div>
  </div>
</template>
<style scoped>
.health{margin-left:auto;color:#526980;font-size:13px}
.warn{color:#91501a}
.fields .el-checkbox{grid-column:1/-1}
.part{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:4px 0 12px}
.fields+.part{border-top:1px solid #e6ecf4;padding-top:14px;margin-top:14px}
.fields:has(+.actions),.fields:has(+.warn){margin-bottom:16px}
.part small{color:#53677f}
</style>
