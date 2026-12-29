<script setup lang="ts">
import {ref} from 'vue'
import {ElMessage} from 'element-plus'
import {team} from './team'

const labels={ping:'测试连接',verify:'校验传输',enable:'启用',disable:'停用'}
type Action=keyof typeof labels
type Entry={node:string,actor:string,started:number,action:Action,result:string,size:number,ms:number|null}
type Peer={bridge:{paired?:boolean,beat?:number,done?:number},id:string,name:string,ip:string,enabled:boolean,last:Entry|null}
const visible=ref(false),busy=ref(''),error=ref('')
const peers=ref<Peer[]>([]),logs=ref<Entry[]>([])
const stamp=(t:number)=>new Date(t*1000).toLocaleString('zh-CN',{hour12:false})
async function update(id='',action?:Action){
  if(busy.value)return
  busy.value=id+action
  error.value=''
  try{
    if(action){
      const {result}=await team('nodes/'+id+'/'+action,{})
      if(['完成','通过'].includes(result)) ElMessage.success(labels[action]+ ' · '+result)
      else ElMessage.error(result)
    }
    const data=await team('nodes')
    peers.value=data.nodes
    logs.value=data.logs
  }catch(e){error.value=(e as Error).message}
  finally{busy.value=''}
}
</script>
<template>
  <div><el-button link @click="visible=true;update()">采集节点管理</el-button></div>
  <el-dialog v-model="visible" append-to-body title="采集节点管理" width="min(940px,95vw)">
    <div class="summary"><span>Tailscale · SSH　支持连接检测与模拟任务联调，不启动正式采集。</span>
      <el-button :disabled="!!busy" @click="update()">刷新记录</el-button></div>
    <el-alert v-if="error" type="error" :title="error" :closable="false"/>
    <el-empty v-else-if="!busy&&!peers.length" description="本机尚未登记节点"/>
    <article v-for="p in peers" :key="p.id">
      <div><strong>{{p.name}}</strong>　<el-tag :type="p.enabled?'success':'info'">{{p.enabled?'已启用':'已停用'}}</el-tag>
        <small>{{p.id}} · {{p.ip}}</small>
        <small v-if="p.bridge?.paired!==undefined">联调 · {{p.bridge.paired?'已配对':'待配对'}}{{p.bridge.done?' · 模拟回传已入库':''}}</small>
        <small v-if="p.bridge?.beat">上次心跳 {{stamp(p.bridge.beat)}}</small></div>
      <div v-if="p.last">上次检测 · {{p.last.result}} <span v-if="p.last.ms!=null">{{p.last.ms}} ms</span>
        <small>{{stamp(p.last.started)}}</small></div><span v-else>尚未检测</span>
      <div>
        <el-button :disabled="!!busy||!p.enabled" :loading="busy===p.id+'ping'" @click="update(p.id,'ping')">测试连接</el-button>
        <el-button type="primary" :disabled="!!busy||!p.enabled" :loading="busy===p.id+'verify'" @click="update(p.id,'verify')">校验 64 KiB</el-button>
        <el-button text :disabled="!!busy" @click="update(p.id,p.enabled?'disable':'enable')">{{p.enabled?'停用':'启用'}}</el-button>
      </div>
    </article>
    <h4>任务记录 · 最近 100 条</h4>
    <el-table :data="logs" max-height="320" empty-text="点击测试连接，发起第一次检测">
      <el-table-column label="发起时间" width="185"><template #default="{row}">{{stamp(row.started)}}</template></el-table-column>
      <el-table-column prop="node" label="节点" min-width="100"/>
      <el-table-column prop="actor" label="操作人"/>
      <el-table-column label="操作" width="100"><template #default="{row}">{{labels[row.action as Action]}}</template></el-table-column>
      <el-table-column label="字节" prop="size"/>
      <el-table-column label="耗时 (ms)" prop="ms" width="100"/>
      <el-table-column prop="result" label="结果" min-width="160"/>
    </el-table>
  </el-dialog>
</template>
<style scoped>
.summary,article{display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap}
article{padding:18px;background:#f2f7fc;border:1px solid #dbe6f2;border-radius:10px;margin-top:16px}
strong{font-size:17px;color:#183858}small{display:block;color:#586f87;margin-top:7px;font-size:13px}
h4{margin:24px 0 8px}
</style>
