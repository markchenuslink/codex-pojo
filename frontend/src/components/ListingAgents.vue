<script setup lang="ts">
import {computed} from 'vue'
const props=defineProps<{configured:boolean,model:string,disabled?:boolean,copyOnly?:boolean}>()
const reader=defineModel<string>('reader',{default:'local'})
const writer=defineModel<string>('writer',{required:true})
const remote=computed(()=>[writer.value,...(props.copyOnly?[]:[reader.value])])
</script>
<template>
 <div class="agents">
  <label v-if="!copyOnly">读取商品资料
   <el-select v-model="reader" aria-label="读取商品资料的 Agent" :disabled="disabled">
    <el-option value="local" label="本机 Qwen 4B"/>
    <el-option value="codex" label="Codex"/>
    <el-option value="openai" :disabled="!configured" :label="configured?'OpenAI · '+model:'OpenAI · 未配置密钥'"/>
   </el-select>
  </label>
  <label>生成文案
   <el-select v-model="writer" aria-label="生成文案的 Agent" :disabled="disabled">
    <el-option value="hybrid" label="Qwen + Codex 协作"/>
    <el-option value="codex" label="Codex"/>
    <el-option value="local" label="本机 Qwen 4B"/>
    <el-option value="openai" :disabled="!configured" :label="configured?'OpenAI · '+model:'OpenAI · 未配置密钥'"/>
   </el-select>
  </label>
  <small>
   <template v-if="writer==='hybrid'">首版由 Qwen 起稿、Codex 复核改写，其余版本用 Codex。</template>
   <template v-if="remote.includes('codex')||writer==='hybrid'">Codex 使用登录账号额度。</template>
   <template v-if="remote.includes('openai')">OpenAI API 按量计费。</template>
   <template v-if="remote.every(v=>v==='local')">仅在本机处理，不做语义复核，事实须人工核对。</template>
   <template v-else>所选云端服务会接收相关商品资料。</template>
  </small>
 </div>
</template>
<style scoped>
.agents{display:flex;align-items:center;flex-wrap:wrap;gap:10px 20px;background:#f5f8fe;padding:12px 14px;border:1px solid #e1e9f7;border-radius:9px;margin:12px 0;color:#344661;font-size:13px}
label{display:flex;align-items:center;gap:10px;white-space:nowrap}
.el-select{width:185px}
small{color:#60738f;line-height:1.6;flex:1;min-width:155px;font-size:12px}
</style>
