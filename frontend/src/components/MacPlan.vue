<script setup lang="ts">
import {ref,onMounted,onUnmounted} from 'vue'
import {ElMessage} from 'element-plus'
import {team} from '../team'
const plan=ref({enabled:false,at:'09:00',quantity:24,minutes:30,only_new:true})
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
    const data=await team('mac-plan')
    if(!loaded.value)plan.value=data.plan
    loaded.value=true
    beat.value=data.beat
    online.value=!!data.beat&&Date.now()/1000-data.beat<150
    pending.value=!!data.pending
    running.value=!!data.running
    note.value=data.note
    error.value=''
  }catch(e){error.value=(e as Error).message}
}
async function save(enabled:boolean){
  busy.value=true
  try{
    plan.value=await team('mac-plan',{...plan.value,enabled})
    ElMessage.success(enabled?'已启用 Mac 每日计划':'Mac 计划已保存，当前停用')
    note.value=enabled?"等待 Mac 下一次领单":"计划已停用"
  }catch(e){ElMessage.error((e as Error).message)}
  finally{busy.value=false}
}
let timer:ReturnType<typeof setInterval>
onMounted(()=>{refresh();timer=setInterval(refresh,15000)})
onUnmounted(()=>clearInterval(timer))
</script>
<template>
  <div class="mac-plan device">
    <div class="plan-title"><h2>Mac Mini · 每日采集计划</h2>
      <el-tag :type="plan.enabled?'success':'info'">{{plan.enabled?'已启用':'未启用'}}</el-tag>
      <span class="health">{{online?'采集程序在线':beat?'采集程序心跳过期':'等待 Mac 采集程序连接'}}</span>
      <el-button link type="primary" @click="refresh">刷新状态</el-button>
    </div>
    <p class="hint">Home Depot · Bathroom Vanities　每日计划按 Windows 时间执行一次。立即启动仅采集一次列表，不修改每日计划。</p>
    <div class="fields">
      <label>每日目标（件）<el-input-number v-model="plan.quantity" aria-label="Mac 每日目标" :min="1" :max="1000" :precision="0" controls-position="right"/></label>
      <label>执行时间 <el-time-picker v-model="plan.at" aria-label="Mac 执行时间" format="HH:mm" value-format="HH:mm" :clearable="false"/></label>
      <label>每次最长（分钟）<el-input-number v-model="plan.minutes" aria-label="Mac 最长时长" :min="1" :max="180" :precision="0" controls-position="right"/></label>
      <el-checkbox v-model="plan.only_new">仅采新品</el-checkbox>
    </div>
    <p v-if="error" class="warn">{{error}}</p>
    <p v-else class="hint">{{online?(pending?'等待 Mac 领取（5 分钟有效）':running?'Mac 已领取，等待回传':note):'请在 Mac 启动计划客户端。'}}　两台设备独立排程，Windows 任务状态不影响 Mac 领单。</p>
    <div class="actions">
      <el-button type="primary" :disabled="busy||!loaded||!plan.quantity||!plan.minutes||!plan.at" @click="save(plan.enabled)">保存设置</el-button>
      <el-button v-if="!plan.enabled" :disabled="busy||!loaded||!plan.quantity||!plan.minutes||!plan.at" @click="save(true)">启用 Mac 计划</el-button>
      <el-button v-else :disabled="busy" @click="save(false)">停用后续任务</el-button>
      <el-button style="margin-left:auto" type="primary" plain :loading="starting"
        :disabled="busy||!loaded||!online||pending||running||!plan.quantity||!plan.minutes"
        @click="start">{{pending?'等待领取':running?'执行中':'立即启动'}}</el-button>

    </div>
  </div>
</template>
<style scoped>
.health{margin-left:auto;color:#526980;font-size:13px}
.warn{color:#91501a}
.fields .el-checkbox{grid-column:1/-1}
</style>
