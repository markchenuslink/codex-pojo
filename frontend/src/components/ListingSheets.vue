<script setup lang="ts">
import { ref, watch, computed, onMounted, onUnmounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Search, Picture, Plus } from '@element-plus/icons-vue'
import { post } from '../sheetsApi'
import { api } from '../api'
import ListingAgents from './ListingAgents.vue'
import ListingExcel from './ListingExcel.vue'
import ListingChat from './ListingChat.vue'
import ListingScope from './ListingScope.vue'
import ListingReview from './ListingReview.vue'
const audit=ref<InstanceType<typeof ListingReview>>()
import ProductThumbnail from './ProductThumbnail.vue'

defineProps<{categories:{name:string,count:number}[]}>()
const specLabels:Record<string,Record<number,string>>={
  'Bathroom Vanities':{2:'安装方式',8:'台盆类型',9:'台面厚度',10:'架子数量',11:'开放收纳',12:'抽屉数量',13:'门数量',14:'把手',15:'软关闭',16:'台盆内长',17:'台盆内宽',18:'台盆内深',19:'柜子颜色',20:'台盆颜色',21:'柜体材质',22:'台盆材质',23:'承重',24:'3孔直径',25:'龙头孔直径',26:'Drain Pipe',27:'台盆形状'},
  'Shower Doors':{14:'框架类型',15:'Door Type',16:'玻璃厚度',17:'有无把手',18:'有无圆导轨',19:'玻璃纹理',20:'总宽 × 高 (in)',21:'最小开口宽 (in)',22:'最大开口宽 (in)',23:'开口高 (in)',24:'最小安装宽 (in)',25:'可反向安装'}
}
import { user } from '../team'
const storage = 'giga.listing.v1'+(user.value?'.'+user.value.name.length+'.'+user.value.name:'')
const drafts = ref<any[]>(JSON.parse(localStorage.getItem(storage)||'[]'))
const review = ref(!!drafts.value.length)
const products = ref<any[]>([]), chosen = ref<any[]>([]), selected = ref<any[]>([])
const category = ref('Bathroom Vanities'), query = ref(''), page = ref(1), total = ref(0)
const loading = ref(false), busy = ref(''), paste = ref(false), codes = ref(''), warning = ref('')
const current = ref<any>(), drawer = ref(false)
type Layout={id:string,name:string,category:string,headers:string[],sheet:string,header_row:number}
const layouts=ref<Layout[]>([])
const projectKey=(r:any):string=>r?.projectId||r?.category||''
const project=ref(projectKey(drafts.value[0]))
const projects=computed(()=>{
 const map=new Map<string,any[]>()
 for(const item of drafts.value){
  const id=projectKey(item)
  if(!map.has(id))map.set(id,[])
  map.get(id)!.push(item)
 }
 return [...map].map(([id,items])=>{
  const first=items[0]
  const title=first.projectName||first.category.replace(/^Excel · /,'').replace(/ · [0-9a-f]{8}$/,'')
  return {id,items,title,category:first.category,created:first.generated?.replace('T',' ')||''}
 })
})
const activeProject=computed(()=>projects.value.find(t=>t.id===project.value))
const visible=computed(()=>activeProject.value?.items||[])
const group=computed<string>(()=>activeProject.value?.category||'')
const targets=computed(()=>selected.value.length?selected.value:visible.value)
const choices=ref<Record<string,string>>(JSON.parse(localStorage.getItem(storage+'.choices')||'{}'))
const available=computed(()=>layouts.value.filter(t=>t.category===group.value))
const layout=computed(()=>available.value.find(t=>t.id===choices.value[project.value]))
const importing=ref(false), file=ref<File>(), reading=ref(false), previewError=ref('')
const headers=ref<string[]>([]), sheets=ref<string[]>([]), sheet=ref(''), headerRow=ref(1), name=ref('')
const defaults=ref<any[]>([]), fetching=ref(false), filter=ref('')
const fieldList=computed(()=>(layout.value?.headers||[]).map((label,i)=>({label,i})).filter(f=>f.label.trim()&&f.label.toLowerCase().includes(filter.value.trim().toLowerCase())))
function column(i:number):string{return (i>=26?column(Math.floor(i/26)-1):'')+String.fromCharCode(65+i%26)}
function choose(id:string){
  choices.value[project.value]=id
  localStorage.setItem(storage+'.choices',JSON.stringify(choices.value))
}
watch(project,()=>{selected.value=[]},{flush:'sync'})
watch(review,()=>{selected.value=[];chosen.value=[]})
function openImport(){
  file.value=undefined;headers.value=[];sheets.value=[];sheet.value='';name.value=''
  headerRow.value=1;previewError.value='';importing.value=true
}
async function preview(e?:Event){
  if(e){
    file.value=(e.target as HTMLInputElement).files?.[0]
    sheet.value='';sheets.value=[];headerRow.value=1
    name.value=file.value?.name.replace(/\.xlsx$/i,'').slice(0,80)||''
  }
  headers.value=[]
  if(!file.value)return
  reading.value=true;previewError.value=''
  try{
    const form=new FormData()
    form.append('file',file.value)
    const params=new URLSearchParams({sheet:sheet.value,header_row:String(headerRow.value)})
    const {data}=await post('templates/preview?'+params,form)
    headers.value=data.headers;sheet.value=data.sheet;sheets.value=data.sheets
    if(!data.headers.length)previewError.value='这一行没有表头，请切换工作表或行号'
    if(data.headers.length>1024)previewError.value='最多支持 1024 列'
  }catch(e:any){previewError.value=e.response?.data?.detail||'读取失败，请检查文件'}
  finally{reading.value=false}
}
async function storeLayout(){
  reading.value=true
  try{
    const {data}=await post('templates/save',{name:name.value,category:group.value,sheet:sheet.value,header_row:headerRow.value,headers:headers.value})
    layouts.value.push(data);choose(data.id);importing.value=false
    ElMessage.success('模板已保存并应用到当前类目')
  }catch(e:any){ElMessage.error(e.response?.data?.detail||'模板保存失败')}
  finally{reading.value=false}
}
function payload(r:any){
  const {key,title,highlights,summary,bullets,specs}=r
  const id=layout.value?.id||''
  return {key,title,highlights,summary,bullets,specs,agents:agents.value,template_id:id,overrides:r.custom?.[id]||{}}
}
let requestId=0
watch([layout,current,drawer],async()=>{
  const t=layout.value,r=current.value,id=++requestId
  filter.value='';defaults.value=[];fetching.value=false
  if(!drawer.value||!r||!t)return
  r.custom??={};r.custom[t.id]??={}
  fetching.value=true
  try{
    const {data}=await post('fields',[{...payload(r),overrides:{}}])
    if(id===requestId)defaults.value=data
  }catch{if(id===requestId)ElMessage.error('无法加载预填值，仍可手动填写')}
  finally{if(id===requestId)fetching.value=false}
},{flush:'sync'})
onMounted(async()=>{
  try{layouts.value=(await post('templates/list',{})).data}
  catch{ElMessage.error('模板列表读取失败，请检查产品表服务')}
})
const template = (c:string)=>c==='Bathroom Vanities'?'浴室柜 · 56 列':c==='Shower Doors'?'淋浴门 · 60 列':'通用 · 25 列'
const exists = (p:any)=>drafts.value.some(r=>r.sku===p.sku)
watch(drafts,()=>{
  try { localStorage.setItem(storage,JSON.stringify(drafts.value)) }
  catch { warning.value='浏览器存储空间不足，本次修改未保存，请及时导出。' }
},{deep:true})
let seq=0
async function search(n=1){
  const id=++seq
  loading.value=true
  page.value=n
  try {
    const {data}=await api.get('/products',{params:{q:query.value.trim(),category:category.value,page:n,size:20}})
    if(id===seq){products.value=data.items;total.value=data.total}
  } catch {ElMessage.error('云仓商品读取失败')}
  finally { if(id===seq)loading.value=false }
}
onMounted(()=>search())
const progress=ref<Record<string,{status:string,step:string,reader?:string,writer?:string}>>({})
const ready=computed(()=>targets.value.filter(r=>progress.value[r.key]?.status==='完成'))
const pending=computed(()=>targets.value.filter(r=>['未生成','失败','已暂停'].includes(progress.value[r.key]?.status||'未生成')))
const queued=computed(()=>targets.value.filter(r=>progress.value[r.key]?.status==='排队中'))
const running=computed(()=>visible.value.find(r=>progress.value[r.key]?.status==='处理中'))
const reader=ref('local'),writer=ref('hybrid'),model=ref(''),configured=ref(false),agentsReady=ref(false)
const names:Record<string,string>={local:'Qwen 4B',codex:'Codex',hybrid:'Qwen + Codex',openai:'OpenAI'}
const agents=computed(()=>({reader:reader.value,writer:writer.value}))
const aiName=computed(()=>names[reader.value]+' 读取 · '+names[writer.value]+' 生成')
const agentKey=storage+'.agents'
watch(agents,value=>{if(agentsReady.value)localStorage.setItem(agentKey,JSON.stringify(value))},{flush:'sync'})
let timer:number|undefined,revision=0
function layoutId(id:string){
 const choice=choices.value[id]
 return choice&&choice!=='builtin'?choice:''
}
const boards=computed(()=>projects.value.map(table=>{
 const count=(...states:string[])=>table.items.filter(r=>states.includes(progress.value[r.key]?.status)).length
 return {...table,done:count('完成'),active:count('排队中','处理中'),paused:count('已暂停'),failed:count('失败')}
}))
const activeCount=computed(()=>boards.value.find(b=>b.id===project.value)?.active||0)
async function refreshJobs(){
 const n=++revision
 const missing=new Map(drafts.value.filter(r=>!r.images?.length).map(r=>[r.key,r] as const))
 const byLayout=new Map<string,string[]>()
 for(const t of projects.value){
  const id=layoutId(t.id)
  if(!byLayout.has(id))byLayout.set(id,[])
  byLayout.get(id)!.push(...t.items.map(r=>r.key))
 }
 try{
  const next:typeof progress.value={}
  await Promise.all([...byLayout].map(async ([template_id,keys])=>{
   for(let i=0;i<keys.length;i+=5000){
    const batchKeys=keys.slice(i,i+5000)
    const missing_images=batchKeys.filter(key=>missing.has(key)).slice(0,200)
    const {data}=await post('review/progress',{keys:batchKeys,template_id,missing_images})
    for(const key of missing_images){
     const row=missing.get(key)
     if(row && data[key]?.thumbnail && !row.images?.length)row.images=[data[key].thumbnail]
    }
    Object.assign(next,data)
   }
  }))
  if(n===revision)progress.value=next
 }catch{warning.value='暂时无法获取 AI 任务进度，请检查产品表服务。'}
}
const builtinHeaders=ref<Record<string,string[]>>({}),generic=ref<string[]>([])
const activeHeaders=computed(()=>layout.value?.headers||builtinHeaders.value[group.value]||generic.value)
const redo=ref(false)
const scopeDialog=ref(false),batch=ref<any[]>([]),scope=ref<any>(),initialScope=ref<any>()
const adjustable=computed(()=>[...pending.value,...queued.value])
function configure(items:any[],again=false){
 if(!items.length)return
 redo.value=again
 if(!activeHeaders.value.length)return ElMessage.error('无法读取模板列，请刷新后重试')
 batch.value=items.slice()
 const saved=items[0]?.generationScopes?.[layout.value?.id||'builtin']
 initialScope.value=saved&&{columns:saved.columns}   // remember columns only: every run starts at one version
 scope.value=undefined
 scopeDialog.value=true
}
const isCopy=(label:string)=>/^(title|标题|上架标题|优化后标题|产品名称|productname|总卖点|总|description|产品描述|(h|highlight|hightlight|亮点)[123]|(卖点?|bullet|bulletpoint)[1-9])$/.test(label.toLowerCase().replace(/[\s_-]+/g,''))
async function enqueue(items:any[],settings:any){
 scopeDialog.value=false
 if(!items.length)return
 busy.value='queue'
 try{
  const id=layout.value?.id||'builtin'
  const again=redo.value
  const copy=new Set(settings.columns.filter((i:number)=>isCopy(activeHeaders.value[i]||'')))
  const kept=(item:any)=>Object.fromEntries(Object.entries(item.reviewChanges?.[id]||{}).filter(([i])=>!again||!copy.has(+i)))
  const rows=items.map(item=>({...payload(item),scope:settings,corrections:kept(item)}))
  const {data}=await post('review/queue'+(again?'?redo=true':''),rows)
  if(again)for(const item of items.filter(r=>data.submitted.includes(r.key)))if(item.reviewChanges?.[id])item.reviewChanges[id]=kept(item)
  redo.value=false
  for(const item of drafts.value.filter(r=>data.submitted.includes(r.key))){item.generationScopes??={};item.generationScopes[id]=settings}
  ElMessage.success('已提交 '+data.count+' 件商品，完成后可逐件审核')
  await refreshJobs()
 }catch(e:any){warning.value=typeof e.response?.data?.detail==='string'?e.response.data.detail:'提交失败，草稿已保留，请重试生成。'}
 finally{busy.value=''}
}
watch([project,layout,review],()=>{void refreshJobs()})
onMounted(async()=>{
 timer=window.setInterval(()=>{if(review.value)void refreshJobs()},4000)
 await refreshJobs()
 try{
  const {data}=await post('review/settings',{})
  builtinHeaders.value=data.headers;generic.value=data.generic
  configured.value=data.configured;model.value=data.model
  const saved=JSON.parse(localStorage.getItem(agentKey)||'{}')
  const choices=['local','codex',...(configured.value?['openai']:[])]
  reader.value=choices.includes(saved.reader)?saved.reader:data.provider==='openai'&&configured.value?'openai':'local'
  writer.value=[...choices,'hybrid'].includes(saved.writer)?saved.writer:data.provider
  agentsReady.value=!!data.agent_selection
 }catch{warning.value='无法读取 Agent 配置，请刷新后重试'}
})
onUnmounted(()=>window.clearInterval(timer))
function auditRows(items:any[]){
 if(items.length)audit.value?.start(items,layout.value?.name||template(group.value))
}
async function imported(data:any){
  warning.value=[data.warning,data.missing?.length?'收藏夹未找到 '+data.missing.join('、'):''].filter(Boolean).join('。')
  if(!data.items.length)return
  const id=data.items[0].key
  const title=(data.title||data.layout?.sheet||data.items[0].category)+' · '+new Date().toLocaleString('zh-CN',{hour12:false})
  for(const row of data.items){row.projectId=id;row.projectName=title}
  drafts.value.unshift(...data.items)
  project.value=id
  if(data.layout){
    layouts.value.push(data.layout)
    choose(data.layout.id)
  }
  review.value=true
  chosen.value=[]
  redo.value=false
  if(data.layout&&data.scope)await enqueue(data.items,data.scope)
  else configure(data.items)
}
async function generate(list:string[]){
  const ids=[...new Set(list.filter(Boolean))]
  if(!ids.length)return ElMessage.info('请添加 SKU')
  if(ids.length>200)return ElMessage.warning('每次最多导入 200 个 SKU')
  busy.value='import'
  warning.value=''
  try{
    const {data}=await post('import',{skus:ids})
    await imported(data)
    paste.value=false
    codes.value=data.missing.join('\n')
  }catch(e:any){ElMessage.error(e.response?.data?.detail||'生成失败，请检查产品表服务')}
  finally{busy.value=''}
}
async function save(kind:string){
  busy.value=kind
  try{
    const rows=targets.value.map(payload)
    const {data}=await post(kind,rows,true)
    const link=document.createElement('a')
    link.href=URL.createObjectURL(data)
    link.download=(layout.value?.name||'GIGA')+'_'+rows.length+'SKU_'+Date.now()+(kind==='images'?'_图库.zip':'_产品资料表.xlsx')
    link.click()
    setTimeout(()=>URL.revokeObjectURL(link.href),60000)
  }catch(e:any){
    const msg=await e.response?.data?.text?.()
    const detail=msg&&JSON.parse(msg).detail
    ElMessage.error(typeof detail==='string'?detail:'导出失败，请检查文案长度和服务连接')
  }finally{busy.value=''}
}
function edit(r:any){project.value=projectKey(r);r.specs??={};current.value=r;drawer.value=true}
function optimize(){
  const r=current.value
  const tidy=(s:string)=>s.replace(/\s+/g,' ').replace(/\s+([,.;])/g,'$1').trim()
  const unique=(a:string[])=>[...new Set(a.map(tidy).filter(Boolean))]
  r.title=tidy(r.title).replace(/\b(bathroom vanity|shower door),?\s+\1\b/ig,'$1')
  r.summary=tidy(r.summary)
  r.highlights=unique([...r.highlights,...r.facts.filter((f:string)=>f.length<=62)]).concat(['','','']).slice(0,3)
  r.bullets=unique([...r.bullets,...r.facts.filter((f:string)=>f.length<=r.limit)]).concat(Array(r.bullets.length).fill('')).slice(0,r.bullets.length)
  ElMessage.success('已整理标点、删除重复项，并用已有规格补空')
}
async function control(action:'pause'|'resume'|'delete',rows:any[],whole=false){
 if(!rows.length||busy.value)return
 const items=rows.slice(),id=projectKey(items[0])
 const keys=items.map(r=>r.key)
 const target=whole?'整张表「'+projects.value.find(t=>t.id===id)?.title+'」':items.length===1?items[0].sku:items.length+' 行'
 if(action==='delete'){
  try{await ElMessageBox.confirm('删除'+target+'的任务、草稿和审核修改？此操作不可撤销，云仓商品不受影响。','删除确认',{type:'warning',confirmButtonText:'删除',cancelButtonText:'取消'})}
  catch{return}
 }
 busy.value=action
 try{
  await post('review/control',{keys,template_id:layoutId(id),action})
  if(action==='delete'){
   const removed=new Set(keys)
   drafts.value=drafts.value.filter(r=>!removed.has(r.key))
   selected.value=selected.value.filter(r=>!removed.has(r.key))
   if(!projects.value.some(t=>t.id===id)){
    delete choices.value[id]
    localStorage.setItem(storage+'.choices',JSON.stringify(choices.value))
    if(project.value===id)project.value=projects.value[0]?.id||''
   }
  }
  await refreshJobs()
  ElMessage.success(({pause:'已暂停',resume:'已重新排队',delete:'已删除'})[action]+' · '+target)
 }catch(e:any){ElMessage.error(e.response?.data?.detail||'操作失败，请刷新后重试')}
 finally{busy.value=''}
}
async function rename(table:any){
 try{
  const {value}=await ElMessageBox.prompt('输入产品表名称','重命名',{inputValue:table.title,inputPattern:/^.{1,60}$/,inputErrorMessage:'请输入 1–60 个字符'})
  if(value.trim())for(const r of table.items)r.projectName=value.trim()
 }catch{}
}
</script>
<template>
  <div class="sheets">
    <el-dialog v-model="scopeDialog" title="选择制作列和文案版本" width="min(760px,94vw)" top="7vh" append-to-body destroy-on-close>
      <div>{{batch.length}} 个 SKU · {{layout?.name||template(group)}}</div>
      <ListingAgents v-model:reader="reader" v-model:writer="writer" :model="model" :configured="configured" :disabled="!!busy||!agentsReady"/>
      <el-alert v-if="redo" type="warning" :closable="false" title="将重新生成并替换现有结果。所选文案列里人工改过的内容会被新文案覆盖，规格列的修改保留。"/>
      <ListingScope v-if="scopeDialog" :headers="activeHeaders" :initial="initialScope" @change="scope=$event"/>
      <template #footer>
       <el-button @click="scopeDialog=false">取消</el-button>
       <el-button type="primary" :disabled="!scope?.columns.length||!!busy||!agentsReady" @click="enqueue(batch,scope)">确认并生成 ({{batch.length}})</el-button>
      </template>
    </el-dialog>
    <div class="bar tabs">
      <button :class="{active:!review}" @click="review=false">云仓选品</button>
      <button :class="{active:review}" @click="review=true">产品表草稿 <b>{{projects.length}} 张</b></button>
      <span class="grow"/>
      <ListingChat :disabled="!!busy||!agentsReady" @imported="imported"/>
      <ListingExcel :model="aiName" :disabled="!!busy||!agentsReady" @imported="imported"><ListingAgents v-model:reader="reader" v-model:writer="writer" :model="model" :configured="configured" :disabled="!!busy||!agentsReady"/></ListingExcel>
      <el-button :icon="Plus" @click="paste=true">批量粘贴 SKU</el-button>
    </div>
    <el-alert v-if="warning" type="warning" :title="warning" @close="warning=''"/>
    <ListingAgents v-model:reader="reader" v-model:writer="writer" :model="model" :configured="configured" :disabled="!!busy||!agentsReady"/>
    <p>仅对新提交的任务生效。读取 Agent 从商品详情和图片识别文字中补充缺失规格，文案 Agent 按商品详情和整合版 Skill 生成文案。</p>
    <template v-if="!review">
      <div class="bar">
        <el-select v-model="category" filterable clearable placeholder="全部类目" style="width:215px" @change="search()">
          <el-option v-for="c in categories" :key="c.name" :value="c.name" :label="c.name+' ('+c.count+')'"/>
        </el-select>
        <el-input v-model="query" class="grow" placeholder="搜索 SKU 或商品名称" :prefix-icon="Search" clearable @clear="search()" @keyup.enter="search()"/>
        <el-button @click="search()">查询</el-button>
        <el-button type="primary" :loading="busy==='import'" :disabled="!chosen.length" @click="generate(chosen.map(r=>r.sku))">导入并生成 ({{chosen.length}})</el-button>
      </div>
      <el-table v-loading="loading" :data="products" row-key="sku" @selection-change="chosen=$event">
        <el-table-column type="selection" reserve-selection :selectable="(r:any)=>!chosen.length||chosen[0].category===r.category" width="44"/>
        <el-table-column label="云仓商品" min-width="310"><template #default="{row:r}">
          <div class="prod"><ProductThumbnail :src="r.image_url"/><div><strong>{{r.sku}}</strong> <el-tag v-if="exists(r)" size="small">已导入</el-tag><div class="desc" :title="r.name">{{r.name}}</div></div></div>
        </template></el-table-column>
        <el-table-column label="资料表模板" width="140"><template #default="{row:r}">{{template(r.category)}}</template></el-table-column>
        <el-table-column label="库存" prop="stock" width="76"/>
        <el-table-column label="单价 ($)" width="92"><template #default="{row:r}">{{r.discounted_price??r.price??'—'}}</template></el-table-column>
        <el-table-column width="90"><template #default="{row:r}"><el-button link type="primary" :disabled="!!busy" @click="generate([r.sku])">{{exists(r)?'另建表':'生成草稿'}}</el-button></template></el-table-column>
      </el-table>
      <el-pagination background layout="total,prev,pager,next" :total="total" :page-size="20" :current-page="page" @current-change="search"/>
    </template>
    <template v-else>
      <div class="bar overview">
        <b>产品表任务</b><span class="grow">{{projects.length}} 张表 · {{drafts.length}} 个 SKU</span>
        <el-button type="primary" :icon="Plus" @click="review=false">新建产品表</el-button>
      </div>
      <div class="boards">
       <article v-for="t in boards" :key="t.id" :class="{picked:project===t.id}">
        <button class="pick" :disabled="!!busy" @click="project=t.id">
         <strong :title="t.title">{{t.title}}</strong>
         <small>{{t.category.startsWith('Excel · ')?'原表模板':t.category}} · {{t.items.length}} 个 SKU</small>
         <el-progress :stroke-width="6" :show-text="false" :percentage="Math.floor(100*t.done/t.items.length)"/>
         <span>完成 {{t.done}} / {{t.items.length}}　<span v-if="t.active">进行中 {{t.active}}</span> <span v-if="t.paused">暂停 {{t.paused}}</span> <em v-if="t.failed">失败 {{t.failed}}</em></span>
        </button>
        <div class="tools">
          <el-button link type="primary" :disabled="!!busy" @click="project=t.id">{{project===t.id?'当前表':'查看'}}</el-button>
          <el-button link :disabled="!!busy" @click="rename(t)">改名</el-button>
          <el-button v-if="t.active" link type="warning" :disabled="!!busy" @click="control('pause',t.items,true)">暂停整表</el-button>
          <el-button v-if="t.paused" link type="primary" :disabled="!!busy" @click="control('resume',t.items,true)">继续整表</el-button>
          <el-button link type="danger" :disabled="!!busy" @click="control('delete',t.items,true)">删除</el-button>
        </div>
       </article>
      </div>
      <div v-if="activeProject" class="scopebar">
        <div><small>当前产品表</small><b>{{activeProject.title}}</b></div>
        <div><small>当前表模板</small>
          <el-select :model-value="layout?.id||'builtin'" @change="choose" :disabled="!!busy||!!activeCount">
            <el-option value="builtin" :label="'默认 · '+template(group)"/>
            <el-option v-for="t in available" :key="t.id" :label="t.name+' · '+t.headers.length+' 列'" :value="t.id"/>
          </el-select>
        </div>
        <el-button :icon="Plus" type="primary" plain :disabled="!!busy||!!activeCount" @click="openImport">导入模板</el-button>
      </div>
      <div class="pipeline" v-if="targets.length">
        <div class="bar">
          <b>AI 生成进度　{{ready.length}} / {{targets.length}}</b>
          <span class="grow">{{running?running.sku+' · '+progress[running.key]?.step:queued.length?'等待处理':pending.length?'选择制作列和版本后开始生成':'已完成，等待人工审核'}}</span>
          <el-button v-if="queued.length" :disabled="!!busy" @click="control('pause',queued)">暂停排队 ({{queued.length}})</el-button>
          <el-button v-if="adjustable.length" :disabled="!!busy" @click="configure(adjustable)">Agent、列与版本 ({{adjustable.length}})</el-button>
        </div>
        <el-progress :percentage="Math.floor(ready.length/targets.length*100)" :show-text="false"/>
      </div>
      <div class="bar">
        <span class="grow">{{selected.length?'已选':'全部'}} {{targets.length}} 个 SKU · 浏览器本地保存</span>
        <template v-if="selected.length">
         <el-button v-if="selected.some(r=>['排队中','处理中'].includes(progress[r.key]?.status||''))" :disabled="!!busy" @click="control('pause',selected)">暂停所选</el-button>
         <el-button v-if="selected.some(r=>progress[r.key]?.status==='已暂停')" :disabled="!!busy" @click="control('resume',selected)">继续所选</el-button>
         <el-button text type="danger" :disabled="!!busy" @click="control('delete',selected)">删除所选</el-button>
        </template>
        <el-button :icon="Picture" :loading="busy==='images'" :disabled="!!busy||!targets.length" @click="save('images')">下载图包</el-button>
        <el-button v-if="ready.length" :disabled="!!busy||!agentsReady" @click="configure(ready,true)">重新生成{{selected.length?'所选':''}} ({{ready.length}})</el-button>
        <el-button type="primary" :disabled="!!busy||!ready.length" @click="auditRows(ready)">审核已生成 ({{ready.length}})</el-button>
      </div>
      <el-table :key="project" :data="visible" row-key="key" @selection-change="selected=$event">
        <el-table-column type="selection" width="44"/>
        <el-table-column label="SKU / 英文上架标题" min-width="300"><template #default="{row:r}">
          <div class="prod"><ProductThumbnail :src="r.images[0]"/><div><strong>{{r.sku}}</strong><div class="desc">{{r.title}}</div></div></div>
        </template></el-table-column>
        <el-table-column label="AI 处理状态" width="175"><template #default="{row:r}">
          <el-tag :type="progress[r.key]?.status==='完成'?'success':progress[r.key]?.status==='失败'?'danger':'info'">{{progress[r.key]?.status||'未生成'}}</el-tag>
          <div v-if="progress[r.key]?.reader" class="step">读 {{names[progress[r.key]!.reader!]}} · 写 {{names[progress[r.key]!.writer!]}}</div>
          <div class="step">{{progress[r.key]?.step}}</div>
        </template></el-table-column>
        <el-table-column width="220" label="操作" fixed="right"><template #default="{row:r}">
          <el-button v-if="progress[r.key]?.status==='完成'" link type="primary" @click="auditRows([r])">审核</el-button>
          <el-button v-else-if="['处理中','排队中'].includes(progress[r.key]?.status||'')" link type="warning" :disabled="!!busy" @click="control('pause',[r])">暂停</el-button>
          <el-button v-else-if="progress[r.key]?.status==='已暂停'" link type="primary" :disabled="!!busy" @click="control('resume',[r])">继续</el-button>
          <el-button v-else link type="primary" :disabled="!!busy" @click="configure([r])">生成</el-button>
          <el-button link @click="edit(r)">原稿</el-button>
          <el-button link type="danger" :disabled="!!busy" @click="control('delete',[r])">删除</el-button>
        </template></el-table-column>
        <template #empty><el-button link type="primary" @click="review=false">从云仓选择商品</el-button></template>
      </el-table>
      <p>每份产品表按 SKU 检查 RP 素材、说明书和证书链接，结果见「素材核验」与「素材链接」。价格取自本地库存记录。图包按 SKU 保存 API 图库原图及下载清单，不含 RR 专属素材。点击「审核已生成」逐件查看最终列值，审核修改优先于原草稿。</p>
    </template>
    <el-dialog v-model="paste" width="490px" title="从 GIGA 收藏夹批量导入">
      <el-input type="textarea" :rows="8" placeholder="输入 SKU，以换行、逗号或空格分隔，最多 200 条。已导入的草稿会保留。" v-model="codes"/>
      <template #footer><el-button type="primary" :loading="!!busy" @click="generate(codes.split(/[\s,，;；]+/))">导入并生成草稿</el-button></template>
    </el-dialog>
    <el-dialog v-model="importing" title="导入 Excel 模板" width="600px" destroy-on-close append-to-body :close-on-click-modal="false" :show-close="!reading" :close-on-press-escape="!reading">
      <p>{{group}} · 只提取所选行的表头和列位置，不复制商品、公式或样式。</p>
      <input type="file" accept=".xlsx" :disabled="reading" @change="preview"/>
      <div class="bar" v-if="sheets.length">
        <el-select class="grow" v-model="sheet" :disabled="reading" @change="preview()"><el-option v-for="w in sheets" :key="w" :value="w"/></el-select>
        表头行 <el-input-number v-model="headerRow" :disabled="reading" :min="1" :max="1000" :precision="0" @change="preview()"/>
      </div>
      <el-input v-model="name" placeholder="给模板命名" maxlength="80" show-word-limit style="margin:12px 0"/>
      <el-alert v-if="previewError" :title="previewError" type="warning" :closable="false"/>
      <div v-loading="reading" class="preview">
        <el-tag v-for="(h,i) in headers" :key="i" type="info">{{column(i)}} · {{h||'空列'}}</el-tag>
      </div>
      <template #footer><el-button :disabled="reading" @click="importing=false">取消</el-button>
        <el-button type="primary" :loading="reading" :disabled="!name.trim()||!headers.length||!!previewError" @click="storeLayout">保存并使用模板 ({{headers.length}} 列)</el-button>
      </template>
    </el-dialog>
    <ListingReview ref="audit" :post="post" :payload="payload" :column="column"/>
    <el-drawer v-model="drawer" size="640px" :title="current?.sku+' · 编辑 Listing'">
      <div v-if="current" class="editor">
        <div class="gallery"><el-image v-for="(url,i) in current.images" :key="url" :src="url" fit="contain" :preview-src-list="current.images" :initial-index="Number(i)" preview-teleported/></div>
        <p>云仓原标题 · {{current.original}}</p>
        <p>{{current.facts.join(' · ')}}</p>
        <el-alert v-if="current.notes.length" type="warning" :closable="false" :title="current.notes.join(' · ')"/>
        <div class="bar">
          <el-select class="grow" :model-value="layout?.id||'builtin'" @change="choose">
            <el-option value="builtin" :label="'默认 · '+template(group)"/>
            <el-option v-for="t in available" :key="t.id" :label="t.name+' · '+t.headers.length+' 列'" :value="t.id"/>
          </el-select>
          <el-button @click="openImport">导入模板</el-button>
        </div>
        <template v-if="layout && current.custom?.[layout.id]">
          <el-input v-model="filter" clearable placeholder="搜索表头" :prefix-icon="Search"/>
          <p>{{layout.sheet}} · 第 {{layout.header_row}} 行表头 · 修改仅保存在此 SKU 的当前模板下</p>
          <div v-loading="fetching" class="specs">
            <div v-for="f in fieldList" :key="layout.id+':'+f.i">
              <b>{{column(f.i)}}</b> {{f.label}}
              <el-button v-if="f.i in current.custom[layout.id]" link type="primary" @click="delete current.custom[layout.id][f.i]">还原</el-button>
              <el-input type="textarea" :autosize="{minRows:1,maxRows:5}" :model-value="String(current.custom[layout.id][f.i]??defaults[f.i]??'')" :placeholder="['图片','主图','产品图片','image'].includes(f.label.toLowerCase())?'默认嵌入主图':'待填写'" @input="(v:string)=>current.custom[layout!.id][f.i]=v"/>
            </div>
          </div>
        </template>
        <template v-else>
        <el-collapse v-if="specLabels[current.category]"><el-collapse-item title="对照图片补充规格 · 写入产品表对应列">
          <div class="specs"><div v-for="(label,col) in specLabels[current.category]" :key="col">
            <span>{{label}}</span><el-input v-model="current.specs[col]" maxlength="150" placeholder="未确认留空"/>
          </div></div>
        </el-collapse-item></el-collapse>
        <div class="bar"><b class="grow">英文文案</b><el-button type="primary" plain @click="optimize">去重并补充规格</el-button></div>
        <label>上架标题</label><el-input v-model="current.title" type="textarea" maxlength="120" show-word-limit/>
        <label>Highlights</label><el-input v-for="(_,i) in current.highlights" :key="'h'+i" v-model="current.highlights[i]" maxlength="62" show-word-limit :placeholder="'亮点 '+(Number(i)+1)"/>
        <label>总卖点</label><el-input type="textarea" :rows="5" v-model="current.summary" maxlength="4000"/>
        <label>分项卖点</label><el-input v-for="(_,i) in current.bullets" :key="'b'+i" v-model="current.bullets[i]" :maxlength="current.limit" show-word-limit :placeholder="'卖点 '+(Number(i)+1)"/>
        </template>
      </div>
      <template #footer><el-button type="primary" @click="drawer=false">完成编辑</el-button></template>
    </el-drawer>
  </div>
</template>
<style scoped>
.overview span{font-size:13px;color:#687d97}
.boards{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,300px),1fr));gap:12px;max-height:385px;overflow:auto}
.boards article{min-width:0;border:1px solid #dce4ef;border-radius:10px;padding:14px;background:white}
.boards .picked{background:#f5f8ff;border-color:#5376f5;box-shadow:inset 0 0 0 1px #5376f5}
.pick{cursor:pointer;display:grid;gap:9px;text-align:left;width:100%;background:none;border:0;padding:0;color:#253d5f;font:inherit;grid-template-columns:minmax(0,1fr)}
.pick strong{white-space:nowrap;text-overflow:ellipsis;overflow:hidden;font-size:14px}
.pick small,.pick span{font-size:12px;color:#59708b}
.pick em{font-style:normal;color:#be4b37}
.tools{display:flex;align-items:center;gap:12px;margin-top:12px;padding-top:10px;border-top:1px solid #e1e8f2;flex-wrap:wrap}
.tools .el-button{margin:0;font-size:13px}
.tools .el-button:last-child{margin-left:auto}
.scopebar b{overflow-wrap:anywhere}

.pipeline{padding:0 14px 14px;background:#f6f9ff;border-radius:9px;margin-top:12px}.step{font-size:12px;line-height:18px;margin-top:4px;color:#67778c}
.scopebar{display:flex;align-items:end;gap:16px;background:#f5f8fe;padding:16px;border-radius:8px;margin-top:16px;flex-wrap:wrap}
.scopebar>div{flex:1;min-width:205px}
.scopebar small{display:block;color:#526782;margin-bottom:8px;font-size:12px}
.preview{display:flex;gap:6px;flex-wrap:wrap;min-height:36px;max-height:220px;overflow:auto}
.specs>div{min-width:0;overflow-wrap:anywhere}
.specs b{color:#4669d5;margin-right:5px}
.specs .el-textarea{margin:5px 0 10px}

.sheets{background:white;border:1px solid #e1e7f0;border-radius:12px;padding:0 20px 20px;color:#344660}
.bar,.prod,.gallery{display:flex;align-items:center;gap:12px}
.bar{padding:18px 0;flex-wrap:wrap}
.bar .el-button{margin:0}
.tabs{padding:0;gap:28px;border-bottom:1px solid #e7edf4;margin-bottom:4px}
.tabs button:not(.el-button){cursor:pointer;background:none;border:none;border-bottom:3px solid transparent;padding:19px 2px 16px;font:bold 15px "Microsoft YaHei";color:#64748b}
.tabs button.active{color:#4166ed;border-color:#4166ed}
.tabs b{background:#eef2ff;padding:2px 8px;border-radius:12px;font-size:12px}
.grow{flex:1;min-width:140px}
.desc{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;color:#67778c;font-size:12px;line-height:18px;margin-top:4px}
.prod strong{color:#223653}
.prod :deep(button){flex:none}
.sheets :deep(.el-table th){background:#f5f8fc}
.sheets :deep(.el-table td){padding:13px 0}
.el-pagination{margin-top:20px;justify-content:end}
p{color:#697c94;font-size:13px;line-height:1.7}
.note{color:#99601c;font-size:12px}
.gallery{overflow:auto}
.gallery .el-image{flex:none;width:90px;height:90px;cursor:zoom-in}
.specs{display:grid;grid-template-columns:1fr 1fr;gap:6px 16px}.editor label{display:block;margin:18px 0 8px;font-weight:600}
.editor .el-input{margin-bottom:8px}
</style>
