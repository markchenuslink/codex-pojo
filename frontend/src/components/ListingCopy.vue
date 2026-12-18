<script setup lang="ts">
import { computed,ref,onMounted } from 'vue'
import { ElMessage } from 'element-plus'
const props=defineProps<{row:any,post:(path:string,body:any)=>Promise<any>}>()
const emit=defineEmits<{adopt:[row:any,values:Record<string,string>]}>()
const provider=ref('local')
const model=ref('gpt-5-mini')
const show=ref(false),working=ref(''),direction=ref(''),error=ref('')
const versions=computed(()=>props.row.versions)
const groups=[
 {name:'上架标题',keys:['title']},
 {name:'Highlight',keys:['h1','h2','h3']},
 {name:'总卖点',keys:['summary']},
 {name:'分项卖点',keys:Array.from({length:8},(_,i)=>'bullet'+(i+1))}
]
const cloud=computed(()=>provider.value==='openai')
async function status(){
 const {data}=await props.post('review/settings',{})
 provider.value=data.provider;model.value=data.model
 return {provider:data.provider,model:data.model}
}
onMounted(()=>status().catch(()=>error.value='模型服务未连接'))
async function generate(styles:string[]){
 const r=props.row

 const corrections={...r.changes}
 const instruction=direction.value.trim()
 error.value='';show.value=true
 try{
  working.value='读取设置'
  const options=await status()
  for(const variant of styles){
   working.value='生成 '+variant+' 版'
   const previous=r.versions.at(-1)?.values||{}
   const {data}=await props.post('review/generate',{row:{...r.body,corrections},options:{...options,variant,previous,direction:instruction}})
   const version={...data,direction:instruction}
   r.versions.push(version)
   if(r.automatic)r.item.copyVersions[r.body.template_id||'builtin'].push(version)
  }
 }catch(e:any){
  const detail=e.response?.data?.detail
  error.value=typeof detail==='string'?detail:'生成失败，请检查模型名称和服务连接'
 }finally{working.value=''}
}
function take(v:any,keys:string[]){
 const pairs=keys.filter(k=>props.row.fields.some((f:any)=>f.role===k)&&v.values[k]).map(k=>[k,v.values[k]])
 if(!pairs.length)return ElMessage.warning('当前模板中没有对应的文案列')
 emit('adopt',props.row,Object.fromEntries(pairs))
 ElMessage.success('已填入 '+pairs.length+' 项，请在审核页核对')
}
</script>
<template>
 <div class="ai">
  <el-button type="primary" @click="show=true">AI 文案 · {{working|| (versions.length?'查看 '+versions.length+' 版':'多版本生成')}}</el-button>
  <small>标题 · 3 条亮点 · 总卖点 · 8 条分项卖点</small>
 </div>
 <el-dialog v-model="show" append-to-body width="91%" top="4vh" :title="'AI 文案对照 · '+row.item.sku" :close-on-click-modal="false">
  <div class="toolbar">
   <el-tag>平台模型 · {{cloud?'OpenAI '+model:'本机 Qwen 4B'}}</el-tag>
   <small>在「设置 → AI 模型」更改</small>
   <el-input class="grow" v-model="direction" maxlength="500" placeholder="优化要求，如突出安装空间、保留开口尺寸" clearable/>
  </div>
  <p v-if="cloud">生成将使用平台配置的 OpenAI API，按用量计费。</p>
  <p v-else>本机生成，无 API 费用。先核对规格，采用图片识别结果后再生成。橙色提示需要人工确认。</p>
  <div class="toolbar">
   <el-button type="primary" :disabled="!!working" @click="generate(['A','B'])">生成 A / B 两版</el-button>
   <el-button :disabled="!!working" @click="generate(['C'])">按要求优化为新版</el-button>
   <span>{{working?working+'中，请稍候…':'A 规格优先 · B 使用场景 · C 安装适配'}}</span>
  </div>
  <el-alert v-if="error" :title="error" type="error" :closable="false"/>
  <div v-if="versions.length" class="comparison">
   <div v-for="(v,i) in [...versions].reverse()" :key="versions.length-Number(i)" class="version">
    <div class="toolbar head"><b>第 {{versions.length-Number(i)}} 版 · {{v.variant}}</b><small>{{v.model}}</small>
     <el-button type="primary" plain size="small" @click="take(v,Object.keys(v.values))">采用整版</el-button>
    </div>
    <small v-if="v.direction">{{v.direction}}</small>
    <div v-for="g in groups" :key="g.name">
     <div class="toolbar section"><b>{{g.name}}</b><el-button link type="primary" @click="take(v,g.keys)">采用此组</el-button></div>
     <div v-for="key in g.keys" :key="key" class="phrase">
      <span>{{v.values[key]}} <small>({{v.values[key].length}})</small><em v-if="v.issues[key]">{{v.issues[key]}}</em></span>
      <el-button link type="primary" @click="take(v,[key])">采用</el-button>
     </div>
    </div>
   </div>
  </div>
  <el-empty v-else :description="working||'选择模型后生成两套完整文案，原稿会保留到你采用新版为止'"/>
  <template #footer><el-button type="primary" @click="show=false">返回审核</el-button></template>
 </el-dialog>
</template>
<style scoped>
.ai,.toolbar,.phrase{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.ai{padding:10px;background:#f1f6ff;border-radius:8px}
.grow{flex:1;min-width:240px}
.comparison{display:flex;overflow:auto;max-height:56vh;margin-top:14px;gap:14px}
.version{flex:1 0 43%;min-width:350px;padding:0 14px;border:1px solid #dbe4f3;border-radius:10px}
.head{position:sticky;top:0;background:white;padding:14px 0;border-bottom:1px solid #dde6f3;z-index:2}
.section{margin:14px 0 4px;color:#294685;justify-content:space-between}
.phrase{line-height:1.6;border-bottom:1px solid #eef2f7;padding:7px 0;align-items:flex-start}
.phrase span{flex:1;overflow-wrap:anywhere}
small,p,.toolbar span{font-size:12px;color:#697e98}
em{display:block;color:#b95f10;font-style:normal;font-size:12px}
</style>
