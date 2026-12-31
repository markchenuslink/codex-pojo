<script setup lang="ts">
import {computed,nextTick,onUnmounted,ref} from 'vue'
import {ElMessage} from 'element-plus'
import {ChatDotRound,Paperclip,Promotion} from '@element-plus/icons-vue'
import {post} from '../sheetsApi'
import {user} from '../team'
type Col={kind:string,source:number,value:string}
type Layout={id:string,name:string,category:string,headers:string[]}
defineProps<{disabled:boolean}>()
const emit=defineEmits<{imported:[data:any]}>()
const storage='giga.listing.chat'+(user.value?'.'+user.value.name:'')
const open=ref(false),busy=ref(''),chat=ref<any>(null),error=ref('')
const text=ref(''),engine=ref('auto'),log=ref<HTMLElement>()
const mode=ref('upload'),layouts=ref<Layout[]>([]),shown=ref(''),find=ref(''),query=ref(''),onlyOpen=ref(false)
const isAdmin=computed(()=>!user.value||user.value.role==='admin')
const thinking=computed(()=>chat.value?.status==='thinking')
const locked=computed(()=>!!busy.value||thinking.value||!chat.value)
const source=computed(()=>chat.value?.source)
const template=computed(()=>chat.value?.template)
const plan=computed(()=>chat.value?.plan)
const total=computed(()=>plan.value?.skus?.length||source.value?.skus.length||0)
const names:Record<string,string>={ai:'AI / 云仓资料',fixed:'固定值',blank:'留空'}
function letter(i:number):string{return (i>=26?letter(Math.floor(i/26)-1):'')+String.fromCharCode(65+i%26)}
const fields=computed(()=>{
 const cols:Col[]=plan.value?.columns||[]
 const q=query.value.trim().toLowerCase()
 return (template.value?.headers||[]).map((label:string,i:number)=>({label,i,...(cols[i]||{kind:'',source:-1,value:''})}))
  .filter((f:any)=>f.label.trim()&&f.label.toLowerCase().includes(q)&&(!onlyOpen.value||f.kind!=='source'))
})
const tally=computed(()=>{
 const out:Record<string,number>={source:0,ai:0,fixed:0,blank:0}
 ;(plan.value?.columns||[]).forEach((c:Col,i:number)=>{if(template.value.headers[i]?.trim())out[c.kind]=(out[c.kind]||0)+1})
 return out
})
const matches=computed(()=>layouts.value.filter(t=>t.name.toLowerCase().includes(find.value.trim().toLowerCase())))
const example=(f:any)=>f.kind==='source'?source.value?.sample.map((r:string[])=>r[f.source]).find(Boolean)||'（空）':f.kind==='fixed'?f.value:''
const fail=(e:any,fallback:string)=>{const d=e.response?.data?.detail;error.value=typeof d==='string'?d:e.response?.status===404?'后端版本较旧，请更新并重启平台':fallback}
let timer=0
function show(data:any){
 const more=data.messages.length!==chat.value?.messages.length||data.status!==chat.value?.status
 chat.value=data
 if(data.error)error.value=data.error
 if(more)void nextTick(()=>log.value?.scrollTo({top:log.value.scrollHeight}))
 window.clearTimeout(timer)
 if(open.value&&data.status==='thinking')timer=window.setTimeout(poll,2000)
}
async function poll(){
 try{show((await post('chat/state',{id:chat.value.id})).data)}
 catch{if(open.value)timer=window.setTimeout(poll,5000)}
}
async function call(name:string,path:string,body:any,fallback='操作失败，请重试'){
 busy.value=name;error.value=''
 try{show((await post(path,body)).data);return true}
 catch(e){fail(e,fallback);return false}
 finally{busy.value=''}
}
async function start(fresh=false){
 open.value=true;error.value=''
 if(!fresh&&chat.value)return void poll()
 const id=fresh?'':localStorage.getItem(storage)
 busy.value='open'
 try{
  let data:any
  if(id)try{data=(await post('chat/state',{id})).data}catch(e:any){if(![404,422].includes(e.response?.status))throw e}
  data??=(await post('chat/open',{})).data
  chat.value=null
  localStorage.setItem(storage,data.id)
  show(data)
  mode.value=data.template?.from||'upload'
  layouts.value=(await post('chat/templates',{})).data
 }catch(e){fail(e,'对话打不开，请检查产品表服务')}
 finally{busy.value=''}
}
async function upload(e:Event,kind:string){
 const input=e.target as HTMLInputElement,files=[...input.files||[]]
 input.value=''
 for(const file of files){
  const form=new FormData()
  form.append('file',file)
  if(!await call(kind,'chat/file?'+new URLSearchParams({id:chat.value.id,kind}),form,'文件读取失败'))return
 }
}
const reread=(kind:string,sheet:string,header:number)=>call(kind,'chat/use',{id:chat.value.id,kind,sheet,header:header||0})
const adopt=(ref:string,kind:string)=>call(kind,'chat/use',{id:chat.value.id,kind,ref}).then(ok=>{if(ok&&kind==='template')mode.value='upload'})
const choose=(id:string)=>call('template','chat/template',{id:chat.value.id,template:id})
function own(){if(mode.value==='own'&&source.value)void choose('own')}
function setKind(f:any,v:string){
 const c=v.startsWith('s')?{kind:'source',source:+v.slice(1),value:''}:{kind:v,source:-1,value:v==='fixed'?f.value:''}
 void call('plan','chat/plan',{id:chat.value.id,changes:[{i:f.i,...c}]})
}
const setValue=(f:any,value:string)=>call('plan','chat/plan',{id:chat.value.id,changes:[{i:f.i,kind:'fixed',value}]})
async function keep(){
 const t=template.value,stamp=new Date().toLocaleDateString('sv-SE').slice(5)
 busy.value='keep'
 try{
  const name=t.name.replace(/\.xlsx$/i,'').slice(0,60)
  const body={category:'模板库',sheet:t.sheet,header_row:t.header_row,headers:t.headers}
  try{await post('templates/save',{...body,name})}
  catch(e:any){if(e.response?.status!==409)throw e;await post('templates/save',{...body,name:name+' '+stamp+' '+new Date().toTimeString().slice(0,5)})}
  layouts.value=(await post('chat/templates',{})).data
  ElMessage.success('模板已保存，下次可直接选用')
 }catch(e){fail(e,'模板保存失败')}
 finally{busy.value=''}
}
async function send(value=text.value){
 if(!value.trim()||locked.value)return
 if(await call('send','chat/send',{id:chat.value.id,text:value.trim(),engine:engine.value},'发送失败，请重试'))text.value=''
}
function enter(e:KeyboardEvent){if(!e.shiftKey&&!e.isComposing){e.preventDefault();void send()}}
async function apply(){
 busy.value='apply';error.value=''
 try{
  const {data}=await post('chat/apply',{id:chat.value.id})
  open.value=false
  emit('imported',data)
  void poll()
 }catch(e){fail(e,'生成失败，方案已保留，请重试')}
 finally{busy.value=''}
}
const closed=()=>window.clearTimeout(timer)
onUnmounted(closed)
const tips=['检查列对应，名称不同但意思相同的帮我对上','文案面向租房人群，突出省空间，不提价格','只做前 5 个商品，先看效果']
</script>
<template>
 <el-button type="primary" :icon="ChatDotRound" :disabled="disabled" @click="start()">对话制表</el-button>
 <el-dialog v-model="open" title="对话制表" width="min(1240px,96vw)" top="3vh" append-to-body :close-on-click-modal="false" @closed="closed">
  <el-alert v-if="error" type="error" :title="error" class="alert" @close="error=''"/>
  <div v-if="chat" class="desk">
   <div class="setup">
    <section>
     <h4><i>1</i>要生成的产品表</h4>
     <div class="line">
      <label class="pick" :class="{off:locked}"><input type="file" accept=".xlsx" :disabled="locked" @change="upload($event,'source')"/>{{busy==='source'?'读取中…':source?'换一份':'上传 .xlsx'}}</label>
      <template v-if="source">
       <b class="file" :title="source.name">{{source.name}}</b>
       <el-select :model-value="source.sheet" size="small" aria-label="产品表工作表" :disabled="locked" @change="(v:string)=>reread('source',v,0)"><el-option v-for="n in source.sheets" :key="n" :value="n"/></el-select>
       <span>表头行 <el-input-number :model-value="source.header" size="small" aria-label="产品表表头行" :min="1" :max="1000" :precision="0" controls-position="right" :disabled="locked" @change="(v:number|undefined)=>reread('source',source.sheet,v||0)"/></span>
      </template>
      <small v-else>需要有 SKU 或商品编码列，每次最多 200 款</small>
     </div>
     <small v-if="source">识别 {{source.skus.length}} 款，云仓匹配 {{source.matched}} 款。<template v-if="source.matched<source.skus.length">没匹配到的缺少依据，文案可能无法生成。</template><template v-if="source.skipped.length">跳过空编号或重复 {{source.skipped.length}} 行。</template></small>
    </section>
    <section>
     <h4><i>2</i>生成到哪个模板</h4>
     <el-radio-group v-model="mode" size="small" :disabled="locked" @change="own">
      <el-radio-button value="upload">上传最新模板</el-radio-button><el-radio-button value="saved">选已保存的</el-radio-button><el-radio-button value="own" :disabled="!source">沿用产品表表头</el-radio-button>
     </el-radio-group>
     <div v-if="mode==='upload'" class="line">
      <label class="pick" :class="{off:locked}"><input type="file" accept=".xlsx" :disabled="locked" @change="upload($event,'template')"/>{{busy==='template'?'读取中…':template?.from==='upload'?'换一份':'上传 .xlsx'}}</label>
      <template v-if="template?.from==='upload'">
       <b class="file" :title="template.name">{{template.name}}</b>
       <el-select :model-value="template.sheet" size="small" aria-label="模板工作表" :disabled="locked" @change="(v:string)=>reread('template',v,0)"><el-option v-for="n in template.sheets" :key="n" :value="n"/></el-select>
       <span>表头行 <el-input-number :model-value="template.header_row" size="small" aria-label="模板表头行" :min="1" :max="1000" :precision="0" controls-position="right" :disabled="locked" @change="(v:number|undefined)=>reread('template',template.sheet,v||0)"/></span>
       <el-button v-if="isAdmin" link type="primary" :loading="busy==='keep'" :disabled="locked" @click="keep">存到模板列表</el-button>
      </template>
      <small v-else>只读取表头和列位置，不带入模板里的商品和公式</small>
     </div>
     <template v-else-if="mode==='saved'">
      <el-input v-if="layouts.length>6" v-model="find" size="small" clearable placeholder="搜索模板" class="gap"/>
      <div class="layouts">
       <div v-for="t in matches" :key="t.id" :class="{on:template?.id===t.id}">
        <div class="line"><b>{{t.name}}</b><small>{{t.category}} · {{t.headers.filter(h=>h.trim()).length}} 列</small>
         <el-button link :aria-expanded="shown===t.id" @click="shown=shown===t.id?'':t.id">{{shown===t.id?'收起字段':'查看字段'}}</el-button>
         <el-button link type="primary" :disabled="locked||template?.id===t.id" @click="choose(t.id)">{{template?.id===t.id?'使用中':'使用'}}</el-button></div>
        <div v-if="shown===t.id" class="chips"><span v-for="(h,i) in t.headers" v-show="h.trim()" :key="i"><em>{{letter(i)}}</em>{{h}}</span></div>
       </div>
       <small v-if="!matches.length">没有匹配的模板</small>
      </div>
     </template>
    </section>
    <section v-if="template" class="map">
     <h4><i>3</i>每列怎么填 <small>{{fields.length}} 列<template v-if="source"> · 取自产品表 {{tally.source}} · AI {{tally.ai}} · 固定 {{tally.fixed}} · 留空 {{tally.blank}}</template></small></h4>
     <div class="line"><el-input v-model="query" size="small" clearable placeholder="搜索字段"/><el-checkbox v-if="source" v-model="onlyOpen" size="small">只看不是取自产品表的</el-checkbox></div>
     <div class="rows">
      <div v-for="f in fields.slice(0,200)" :key="f.i" class="row">
       <em>{{letter(f.i)}}</em><span :title="f.label">{{f.label}}</span>
       <template v-if="source">
        <select :value="f.kind==='source'?'s'+f.source:f.kind" :aria-label="f.label+' 的来源'" :disabled="locked" @change="setKind(f,($event.target as HTMLSelectElement).value)">
         <option value="ai">{{names.ai}}</option><option value="fixed">{{names.fixed}}</option><option value="blank">{{names.blank}}</option>
         <optgroup label="取自产品表"><option v-for="(h,i) in source.headers" v-show="h" :key="i" :value="'s'+i">{{h||'（空列）'}}</option></optgroup>
        </select>
        <input v-if="f.kind==='fixed'" :value="f.value" :aria-label="f.label+' 的固定值'" placeholder="填写固定值" :disabled="locked" @change="setValue(f,($event.target as HTMLInputElement).value)"/>
        <small v-else :title="example(f)">{{example(f)}}</small>
       </template>
      </div>
      <small v-if="fields.length>200">只显示前 200 列，请用搜索查找其余列</small>
     </div>
    </section>
   </div>
   <div class="talk">
    <div ref="log" class="log" aria-live="polite">
     <div v-if="!chat.messages.length" class="hello">
      <p>用平常的话告诉我这张表要怎么做，比如哪些列照抄、文案什么风格、只做哪些商品。也可以上传图片或说明文件给我参考。</p>
      <button v-for="t in tips" :key="t" :disabled="locked" @click="text=t">{{t}}</button>
     </div>
     <div v-for="(m,i) in chat.messages" :key="i" :class="['msg',m.role]">{{m.text}}</div>
     <div v-if="thinking" class="msg agent wait">正在处理，通常要几十秒…</div>
    </div>
    <div v-if="chat.refs.length" class="refs">
     <span v-for="r in chat.refs" :key="r.id"><b :title="r.name">{{r.name}}</b><template v-if="r.kind==='xlsx'"><el-button link size="small" type="primary" :disabled="locked" @click="adopt(r.id,'source')">作产品表</el-button><el-button link size="small" type="primary" :disabled="locked" @click="adopt(r.id,'template')">作模板</el-button></template></span>
    </div>
    <el-input v-model="text" type="textarea" :rows="3" maxlength="4000" resize="none" aria-label="给 AI 的要求" placeholder="写下制表要求，回车发送，Shift+回车换行" @keydown.enter="enter"/>
    <div class="line send">
     <label class="pick plain" :class="{off:locked}" title="xlsx、csv、txt、md 或图片"><input type="file" multiple accept=".xlsx,.csv,.txt,.md,.png,.jpg,.jpeg,.webp" :disabled="locked" @change="upload($event,'reference')"/><el-icon><Paperclip/></el-icon>{{busy==='reference'?'上传中…':'参考文件'}}</label>
     <el-select v-model="engine" size="small" aria-label="对话使用的 AI">
      <el-option value="auto" label="自动选择"/><el-option value="codex" label="Codex" :disabled="!chat.engines.codex"/><el-option value="claude" label="Claude" :disabled="!chat.engines.claude"/>
     </el-select>
     <el-button type="primary" :icon="Promotion" :loading="busy==='send'" :disabled="locked||!text.trim()" @click="send()">发送</el-button>
    </div>
    <small>表头、样例和参考文件会发给所选 AI，请勿上传密钥或客户隐私。</small>
   </div>
  </div>
  <div v-else class="loading" v-loading="busy==='open'"/>
  <template #footer>
   <div v-if="chat" class="foot">
    <el-button link :disabled="!!busy||thinking" @click="start(true)">新建对话</el-button>
    <span :class="{warn:chat.pending}">{{chat.pending||('将生成 '+total+' 款'+(plan.requirement?' · 文案要求：'+plan.requirement:''))}}</span>
    <el-button type="primary" :loading="busy==='apply'" :disabled="locked||!!chat.pending" @click="apply">生成草稿{{total?' ('+total+' 款)':''}}</el-button>
   </div>
  </template>
 </el-dialog>
</template>
<style scoped>
.desk{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(320px,1fr);gap:18px;height:min(70vh,760px);color:#344660}
.setup{overflow:auto;display:flex;flex-direction:column;gap:12px;min-width:0}
section{border:1px solid #dfe7f0;border-radius:10px;padding:14px;background:white}
h4{margin:0 0 10px;color:#183b65;font-size:15px}
h4 i{display:inline-grid;place-items:center;width:20px;height:20px;border-radius:50%;background:#4166ed;color:white;font:600 12px/1 sans-serif;margin-right:8px}
.line{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.el-radio-group{margin-bottom:12px}
small{color:#64748b;font-size:12px;line-height:1.7}
.file{max-width:210px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px}
.line .el-select{width:130px}.line .el-input-number{width:84px}.line span{font-size:13px}
.pick{position:relative;cursor:pointer;background:#eef3ff;color:#3559d8;border:1px solid #c4d1fb;border-radius:6px;padding:5px 12px;font-size:13px;display:inline-flex;align-items:center;gap:5px}
.pick:focus-within{outline:2px solid #4166ed;outline-offset:1px}
.pick input{position:absolute;inset:0;opacity:0;width:100%;cursor:inherit;font-size:0}
.pick.plain{background:none;border-color:#dce4ef;color:#40536b}
.off{opacity:.55;cursor:not-allowed}
.gap{margin-bottom:8px}
.layouts{max-height:230px;overflow:auto;display:grid;gap:6px}
.layouts>div{border:1px solid #e5ebf3;border-radius:7px;padding:7px 10px}
.layouts .on{border-color:#4166ed;background:#f5f8ff}
.layouts b{font-size:13px}.layouts .line small{margin-right:auto}.layouts .el-button{margin:0}
.chips{display:flex;flex-wrap:wrap;gap:5px;margin-top:8px}
.chips span{background:#f1f5fa;border-radius:4px;padding:2px 7px;font-size:12px}
em{font-style:normal;color:#5272d6;font-size:12px;margin-right:5px}
.map .el-input{width:200px}
.rows{margin-top:8px}
.row{display:grid;grid-template-columns:30px minmax(0,1fr) minmax(0,150px) minmax(0,1fr);gap:8px;align-items:center;padding:5px 0;border-top:1px solid #eef2f7;font-size:13px}
.row span,.row small{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.row select,.row input{width:100%;min-width:0;border:1px solid #d5deea;border-radius:5px;padding:4px 6px;background:white;color:inherit;font:inherit}
.talk{display:flex;flex-direction:column;gap:10px;min-width:0;min-height:0}
.log{flex:1;min-height:0;overflow:auto;background:#f5f8fd;border-radius:10px;padding:14px;display:flex;flex-direction:column;gap:10px}
.msg{white-space:pre-wrap;overflow-wrap:anywhere;padding:9px 13px;border-radius:10px;line-height:1.7;max-width:88%;font-size:14px}
.msg.user{align-self:flex-end;background:#4166ed;color:white}
.msg.agent{align-self:flex-start;background:white;border:1px solid #e1e8f2}
.wait{color:#64748b}
.hello p{margin:0 0 10px;line-height:1.8}
.hello button{display:block;text-align:left;width:100%;background:white;border:1px solid #d9e2f0;border-radius:8px;padding:8px 12px;margin-top:8px;color:#3559d8;font:inherit;font-size:13px;cursor:pointer}
.refs{display:flex;flex-wrap:wrap;gap:6px;max-height:84px;overflow:auto}
.refs>span{display:inline-flex;align-items:center;gap:6px;background:#f1f5fa;border-radius:6px;padding:3px 9px;font-size:12px}
.refs b{font-weight:500;max-width:150px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.refs .el-button{margin:0}
.send .el-select{width:112px;margin-left:auto}
.foot{display:flex;align-items:center;gap:14px}
.foot span{flex:1;text-align:left;font-size:13px;color:#40536b;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.foot .warn{color:#91501a}
.talk .is-disabled,.foot .is-disabled{opacity:.5}
.alert{margin-bottom:12px}.loading{height:240px}
@media(max-width:860px){.desk{grid-template-columns:minmax(0,1fr);height:auto}.log{min-height:260px;max-height:45vh}.setup{overflow:visible}.rows{max-height:320px;overflow:auto}.row{grid-template-columns:26px minmax(0,1fr) minmax(0,1fr)}.row small{display:none}.row input{grid-column:2/4}.foot{flex-wrap:wrap}.foot span{flex-basis:100%;order:-1;white-space:normal}}
</style>
