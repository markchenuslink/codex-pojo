<script setup lang="ts">
import {onMounted,ref} from 'vue'
import {ElMessage} from 'element-plus'
import {post} from '../sheetsApi'
const provider=ref('local'),model=ref('gpt-5-mini'),configured=ref(false),secret=ref('')
const busy=ref(''),error=ref(''),saved=ref('')
function sync(data:any){
 provider.value=data.provider;model.value=data.model;configured.value=data.configured
 saved.value=provider.value==='hybrid'?'Qwen + Codex':provider.value==='local'?'本机 Qwen 4B':'OpenAI · '+model.value
}
async function run(action:string){
 error.value='';busy.value=action
 try{
  if(action==='settings'){sync((await post('review/settings',{})).data);return}
  const options={provider:provider.value,model:model.value.trim()||'gpt-5-mini'}
  if(provider.value==='openai'&&secret.value.trim()){
    await post('review/model-key',{token:secret.value})
    configured.value=true;secret.value=''
  }
  if(action==='model-test'){
    await post('review/model-test',options);ElMessage.success(provider.value==='hybrid'?'Codex 连接成功':'OpenAI 模型调用成功')
  }else{
    sync((await post('review/configure',options)).data)
    ElMessage.success('平台模型已保存，新任务将使用这份配置')
  }
 }catch(e:any){
  const msg=e.response?.data?.detail
  error.value=typeof msg==='string'?msg:'请检查模型服务、密钥格式和模型名称'
 }finally{busy.value=''}
}
onMounted(()=>run('settings'))
</script>
<template>
 <section class="modelsettings">
  <div class="top"><h2>AI 模型</h2><el-tag v-if="saved" round>当前使用 · {{saved}}</el-tag></div>
  <p>Listing 导入、表格识别和文案优化共用此设置。已排队的任务保留提交时的模型。</p>
  <el-radio-group v-model="provider" :disabled="!!busy">
   <el-radio-button value="hybrid">Qwen + Codex 协作</el-radio-button>
   <el-radio-button value="local">本机 Qwen 4B</el-radio-button>
   <el-radio-button value="openai">OpenAI API</el-radio-button>
  </el-radio-group>
  <div v-if="provider==='openai'">
   <label>模型 ID</label><el-input v-model="model" placeholder="gpt-5-mini"/>
   <label>API 密钥　<el-tag :type="configured?'success':'warning'">{{configured?'已配置':'未配置'}}</el-tag></label>
   <el-input type="password" autocomplete="off" v-model="secret" :placeholder="configured?'留空沿用已保存的密钥':'填写 OpenAI 项目密钥'"/>
   <p><a href="https://platform.openai.com/api-keys" target="_blank" rel="noopener">创建密钥</a>　<a href="https://platform.openai.com/settings/organization/billing/overview" target="_blank" rel="noopener">查看额度</a></p>
   <el-alert type="warning" :closable="false" title="保存或测试会将新密钥加密保存在本机。测试会发送一次短文本。启用后导入将自动发送商品描述、规格、图片识别文字和文案，按 API 用量计费。"/>
  </div>
  <p v-else-if="provider==='hybrid'">Qwen 在本机识别规格并写 A 版，Codex 根据同一份商品详情撰写 B 版和定向优化版。商品详情、前版文案和优化要求会发送至 Codex，使用本机登录账号的额度。测试连接只发送测试文本。</p>
  <p v-else>识别与生成在本机运行，使用本地显卡，不消耗 OpenAI API 额度。</p>
  <el-alert v-if="error" :title="error" type="error" :closable="false"/>
  <footer><el-button type="primary" :loading="busy==='configure'" :disabled="!!busy||!saved" @click="run('configure')">保存设置</el-button>
   <el-button v-if="provider!=='local'" :disabled="!!busy" :loading="busy==='model-test'" @click="run('model-test')">测试连接</el-button>
   <el-button v-if="!saved" @click="run('settings')">重新连接</el-button>
  </footer>
 </section>
</template>
<style scoped>
.modelsettings{padding:26px;background:white;border-radius:12px;border:1px solid #e1e8f2;max-width:800px}
.top{display:flex;align-items:center;gap:16px}h2{margin:0;font-size:19px}
p{color:#59708b;line-height:1.7;margin:16px 0}label{display:block;margin:20px 0 9px}
footer{margin-top:24px}a{color:#4065d1}
</style>
