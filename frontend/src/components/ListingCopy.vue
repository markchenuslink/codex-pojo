<script setup lang="ts">
import { computed,ref,onMounted } from 'vue'
import ListingAgents from './ListingAgents.vue'
import { ElMessage } from 'element-plus'
const props=defineProps<{row:any,post:(path:string,body:any)=>Promise<any>}>()
const emit=defineEmits<{adopt:[row:any,values:Record<string,string>]}>()
const provider=ref(props.row.body.agents?.writer||'local'),configured=ref(false)
const model=ref('gpt-5-mini')
const show=ref(false),working=ref(''),direction=ref(''),error=ref('')
const versions=computed(()=>props.row.versions)
// One version per click. Click again for a different angle.
const next=computed(()=>['A','B','D','E'].find(k=>!versions.value.some((v:any)=>v.variant===k))||'A')
const groups=computed(()=>[
 {name:'上架标题',keys:['title']},
 {name:'Highlight',keys:['h1','h2','h3']},
 {name:'总卖点',keys:['summary']},
 {name:'分项卖点',keys:Array.from({length:9},(_,i)=>'bullet'+(i+1))}
])

async function status(){
 const {data}=await props.post('review/settings',{})
 configured.value=data.configured;model.value=data.model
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
   const {data}=await props.post('review/generate',{row:{...r.body,agents:{...r.body.agents,writer:provider.value},corrections},options:{...options,variant,previous,direction:instruction}})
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
 const pairs=keys.filter(k=>props.row.fields.some((f:any)=>f.role===k&&!f.skipped)&&v.values[k]&&!v.issues[k]).map(k=>[k,v.values[k]])
 if(!pairs.length)return ElMessage.warning('没有可采用的合格文案，请检查提示或手动核对')
 emit('adopt',props.row,Object.fromEntries(pairs))
 ElMessage.success('已填入 '+pairs.length+' 项，请在审核页核对')
}
</script>
<template>
 <div class="ai">
  <el-button type="primary" @click="show=true">AI 文案 · {{working|| (versions.length?'查看 '+versions.length+' 版':'生成文案')}}</el-button>
  <small>标题 · 3 条亮点 · 总卖点 · 9 条分项卖点</small>
 </div>
 <el-dialog v-model="show" append-to-body width="91%" top="4vh" :title="'AI 文案对照 · '+row.item.sku" :close-on-click-modal="false">
  <div class="toolbar">
   <ListingAgents v-model:writer="provider" :model="model" :configured="configured" :disabled="!!working" copy-only/>
   <el-input class="grow" v-model="direction" maxlength="500" placeholder="优化要求，如突出安装空间、保留开口尺寸" clearable/>
  </div>
  <div class="toolbar">
   <el-button type="primary" :disabled="!!working||!row.copyEvidence" @click="generate([next])">{{versions.length?'再生成 1 版':'生成 1 版'}}</el-button>
   <el-button :disabled="!!working||!row.copyEvidence" @click="generate(['C'])">按要求优化为新版</el-button>
   <span>{{working?working+'中，请稍候…':'每次只生成 1 版，需要对比时再点一次'}}</span>
  </div>
  <el-alert v-if="!row.copyEvidence" title="未取得同 SKU 的商品详情，暂不生成新版。请补齐详情后重新导入。" type="warning" :closable="false"/>
  <el-alert v-if="error" :title="error" type="error" :closable="false"/>
  <p>只采用通过校验且主表有对应列的文案。固定模板缺少的第 9 条会保留在文案对照表中。</p>
  <div v-if="versions.length" class="comparison">
   <div v-for="(v,i) in [...versions].reverse()" :key="versions.length-Number(i)" class="version">
    <div class="toolbar head"><b>第 {{versions.length-Number(i)}} 版 · {{v.variant}}</b><small>{{v.model}}</small>
     <el-button type="primary" plain size="small" @click="take(v,Object.keys(v.values))">采用合格项</el-button>
    </div>
    <small v-if="v.origin">{{v.origin}} · {{v.time}} · 整合版 Skill {{v.skill}}</small>
    <small v-if="v.direction">{{v.direction}}</small>
    <div v-for="g in groups.filter(group=>group.keys.some(k=>k in v.values))" :key="g.name">
     <div class="toolbar section"><b>{{g.name}}</b><el-button link type="primary" @click="take(v,g.keys)">采用此组</el-button></div>
     <div v-for="key in g.keys.filter(k=>k in v.values)" :key="key" class="phrase">
      <span>{{v.values[key]}} <small>({{v.values[key]?.length||0}})</small><em v-if="v.issues[key]">{{v.issues[key]}}</em><small v-if="v.hints?.[key]">建议：{{v.hints[key]}}</small></span>
      <el-button link type="primary" :disabled="!!v.issues[key]||!v.values[key]||!row.fields.some((f:any)=>f.role===key&&!f.skipped)" @click="take(v,[key])">采用</el-button>
     </div>
    </div>
   </div>
  </div>
  <el-empty v-else :description="working||'仅生成标题、亮点、总卖点和分卖点，保留原表规格'"/>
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
