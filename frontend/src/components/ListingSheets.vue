<script setup lang="ts">
import { ref, watch, computed, onMounted, onUnmounted } from 'vue'
import { ElMessage } from 'element-plus'
import { Search, Picture, Plus } from '@element-plus/icons-vue'
import { post } from '../sheetsApi'
import { api } from '../api'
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
const group=ref<string>(drafts.value[0]?.category||'')
const groups=computed(()=>Array.from(new Set<string>(drafts.value.map(r=>r.category))))
const visible=computed(()=>drafts.value.filter(r=>r.category===group.value))
const targets=computed(()=>selected.value.length?selected.value:visible.value)
const choices=ref<Record<string,string>>(JSON.parse(localStorage.getItem(storage+'.choices')||'{}'))
const available=computed(()=>layouts.value.filter(t=>t.category===group.value))
const layout=computed(()=>available.value.find(t=>t.id===choices.value[group.value]))
const importing=ref(false), file=ref<File>(), reading=ref(false), previewError=ref('')
const headers=ref<string[]>([]), sheets=ref<string[]>([]), sheet=ref(''), headerRow=ref(1), name=ref('')
const defaults=ref<any[]>([]), fetching=ref(false), filter=ref('')
const fieldList=computed(()=>(layout.value?.headers||[]).map((label,i)=>({label,i})).filter(f=>f.label.trim()&&f.label.toLowerCase().includes(filter.value.trim().toLowerCase())))
function column(i:number):string{return (i>=26?column(Math.floor(i/26)-1):'')+String.fromCharCode(65+i%26)}
function choose(id:string){
  choices.value[group.value]=id
  localStorage.setItem(storage+'.choices',JSON.stringify(choices.value))
}
watch(group,()=>{selected.value=[]},{flush:'sync'})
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
  return {key,title,highlights,summary,bullets,specs,template_id:id,overrides:r.custom?.[id]||{}}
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
const progress=ref<Record<string,{status:string,step:string}>>({})
const ready=computed(()=>targets.value.filter(r=>progress.value[r.key]?.status==='完成'))
const pending=computed(()=>targets.value.filter(r=>['未生成','失败','已暂停'].includes(progress.value[r.key]?.status||'未生成')))
const queued=computed(()=>targets.value.filter(r=>progress.value[r.key]?.status==='排队中'))
const running=computed(()=>visible.value.find(r=>progress.value[r.key]?.status==='处理中'))
const aiName=ref('读取中')
let timer:number|undefined,revision=0
async function refreshJobs(pause=false){
 const n=++revision
 const keys=visible.value.map(r=>r.key)
 if(!keys.length){progress.value={};return}
 try{
  const {data}=await post('review/progress'+(pause?'?pause=true':''),{keys:pause?queued.value.map(r=>r.key):keys,template_id:layout.value?.id||''})
  if(pause){await refreshJobs();return}
  if(n===revision)progress.value=data
 }catch{warning.value='暂时无法获取 AI 任务进度，请检查产品表服务。'}
}
async function enqueue(items:any[]){
 if(!items.length)return
 busy.value='queue'
 try{
  const id=layout.value?.id||'builtin'
  const rows=items.map(item=>({...payload(item),corrections:item.reviewChanges?.[id]||{}}))
  await post('review/queue',rows)
  ElMessage.success('已提交 '+items.length+' 件商品，完成后可逐件审核')
  await refreshJobs()
 }catch(e:any){warning.value=typeof e.response?.data?.detail==='string'?e.response.data.detail:'提交失败，草稿已保留，请重试生成。'}
 finally{busy.value=''}
}
watch([group,layout,review],()=>{progress.value={};void refreshJobs()})
onMounted(async()=>{
 timer=window.setInterval(()=>{if(review.value)void refreshJobs()},4000)
 await refreshJobs()
 try{const {data}=await post('review/settings',{});aiName.value=data.provider==='local'?'本机 Qwen 4B':'OpenAI · '+data.model+'（按量计费）'}catch{aiName.value='模型未连接'}
})
onUnmounted(()=>window.clearInterval(timer))
function auditRows(items:any[]){
 if(items.length)audit.value?.start(items,layout.value?.name||template(group.value))
}
async function generate(list:string[]){
  const ids=[...new Set(list.filter(s=>s&&!exists({sku:s})))]
  if(!ids.length)return ElMessage.info('请添加尚未导入的 SKU')
  if(ids.length>200)return ElMessage.warning('每次最多导入 200 个 SKU')
  busy.value='import'
  warning.value=''
  try{
    const {data}=await post('import',{skus:ids})
    if(data.missing.length)warning.value='收藏夹未找到 '+data.missing.join('、')
    if(data.items.length){
      group.value=data.items[0].category
      drafts.value.unshift(...data.items)
      review.value=true
      chosen.value=[]
      await enqueue(data.items)
    }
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
function edit(r:any){group.value=r.category;r.specs??={};current.value=r;drawer.value=true}
function optimize(){
  const r=current.value
  const tidy=(s:string)=>s.replace(/\s+/g,' ').replace(/\s+([,.;])/g,'$1').trim()
  const unique=(a:string[])=>[...new Set(a.map(tidy).filter(Boolean))]
  r.title=tidy(r.title).replace(/\b(bathroom vanity|shower door),?\s+\1\b/ig,'$1')
  r.summary=tidy(r.summary)
  r.highlights=unique([...r.highlights,...r.facts.filter((f:string)=>f.length<=62)]).concat(['','','']).slice(0,3)
  r.bullets=unique([...r.bullets,...r.facts.filter((f:string)=>f.length<=r.limit)]).concat(Array(8).fill('')).slice(0,8)
  ElMessage.success('已整理标点、删除重复项，并用已有规格补空')
}
function removeRows(){
  drafts.value=drafts.value.filter(r=>!selected.value.includes(r))
  selected.value=[]
  if(!visible.value.length)group.value=groups.value[0]||''
  if(!drafts.value.length)review.value=false
}
</script>
<template>
  <div class="sheets">
    <div class="bar tabs">
      <button :class="{active:!review}" @click="review=false">云仓选品</button>
      <button :class="{active:review}" @click="review=true">产品表草稿 <b>{{drafts.length}}</b></button>
      <span class="grow"/>
      <el-button :icon="Plus" @click="paste=true">批量粘贴 SKU</el-button>
    </div>
    <el-alert v-if="warning" type="warning" :title="warning" @close="warning=''"/>
    <p>平台模型 · {{aiName}}　导入后按本类目已选模板自动读图、识别字段并生成 A / B 文案。可在「设置」切换模型。</p>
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
        <el-table-column type="selection" reserve-selection :selectable="(r:any)=>!exists(r)&&(!chosen.length||chosen[0].category===r.category)" width="44"/>
        <el-table-column label="云仓商品" min-width="310"><template #default="{row:r}">
          <div class="prod"><ProductThumbnail :src="r.image_url"/><div><strong>{{r.sku}}</strong> <el-tag v-if="exists(r)" size="small">已导入</el-tag><div class="desc" :title="r.name">{{r.name}}</div></div></div>
        </template></el-table-column>
        <el-table-column label="资料表模板" width="140"><template #default="{row:r}">{{template(r.category)}}</template></el-table-column>
        <el-table-column label="库存" prop="stock" width="76"/>
        <el-table-column label="单价 ($)" width="92"><template #default="{row:r}">{{r.discounted_price??r.price??'—'}}</template></el-table-column>
        <el-table-column width="90"><template #default="{row:r}"><el-button link type="primary" :disabled="!!busy" @click="exists(r)?edit(drafts.find(x=>x.sku===r.sku)):generate([r.sku])">{{exists(r)?'编辑':'生成草稿'}}</el-button></template></el-table-column>
      </el-table>
      <el-pagination background layout="total,prev,pager,next" :total="total" :page-size="20" :current-page="page" @current-change="search"/>
    </template>
    <template v-else>
      <div v-if="groups.length" class="scopebar">
        <div><small>产品类目 · 每次仅处理同类商品</small>
          <el-select v-model="group" :disabled="!!busy" filterable>
            <el-option v-for="g in groups" :key="g" :label="g+' ('+drafts.filter(r=>r.category===g).length+')'" :value="g"/>
          </el-select>
        </div>
        <div><small>本类目使用的产品表模板</small>
          <el-select :model-value="layout?.id||'builtin'" @change="choose" :disabled="!!busy">
            <el-option value="builtin" :label="'默认 · '+template(group)"/>
            <el-option v-for="t in available" :key="t.id" :label="t.name+' · '+t.headers.length+' 列'" :value="t.id"/>
          </el-select>
        </div>
        <el-button :icon="Plus" type="primary" plain @click="openImport">导入模板</el-button>
      </div>
      <div class="pipeline" v-if="targets.length">
        <div class="bar">
          <b>AI 生成进度　{{ready.length}} / {{targets.length}}</b>
          <span class="grow">{{running?running.sku+' · '+progress[running.key]?.step:queued.length?'等待处理':pending.length?'旧草稿或更换模板后可补生成':'已完成，等待人工审核'}}</span>
          <el-button v-if="queued.length" :disabled="!!busy" @click="refreshJobs(true)">暂停排队 ({{queued.length}})</el-button>
          <el-button v-if="pending.length" :disabled="!!busy" @click="enqueue(pending)">生成待处理项 ({{pending.length}})</el-button>
        </div>
        <el-progress :percentage="Math.floor(ready.length/targets.length*100)" :show-text="false"/>
      </div>
      <div class="bar">
        <span class="grow">{{selected.length?'已选':'全部'}} {{targets.length}} 个 SKU · 浏览器本地保存</span>
        <el-popconfirm title="移除选中的草稿和修改？" @confirm="removeRows"><template #reference><el-button text :disabled="!selected.length||!!busy||!!queued.length||targets.some(x=>progress[x.key]?.status==='处理中')">移除</el-button></template></el-popconfirm>
        <el-button :icon="Picture" :loading="busy==='images'" :disabled="!!busy||!targets.length" @click="save('images')">下载图包</el-button>
        <el-button type="primary" :disabled="!!busy||!ready.length" @click="auditRows(ready)">审核已生成 ({{ready.length}})</el-button>
      </div>
      <el-table :key="group" :data="visible" row-key="key" @selection-change="selected=$event">
        <el-table-column type="selection" width="44"/>
        <el-table-column label="SKU / 英文上架标题" min-width="300"><template #default="{row:r}">
          <div class="prod"><ProductThumbnail :src="r.images[0]"/><div><strong>{{r.sku}}</strong><div class="desc">{{r.title}}</div></div></div>
        </template></el-table-column>
        <el-table-column label="模板 / 图库" width="142"><template #default="{row:r}">{{layout?.name||template(r.category)}}<br>{{r.images.length}} 张</template></el-table-column>
        <el-table-column label="AI 处理状态" width="175"><template #default="{row:r}">
          <el-tag :type="progress[r.key]?.status==='完成'?'success':progress[r.key]?.status==='失败'?'danger':'info'">{{progress[r.key]?.status||'未生成'}}</el-tag>
          <div class="step">{{progress[r.key]?.step}}</div>
        </template></el-table-column>
        <el-table-column width="120" label="操作"><template #default="{row:r}">
          <el-button v-if="progress[r.key]?.status==='完成'" link type="primary" @click="auditRows([r])">审核</el-button>
          <el-button v-else-if="!['处理中','排队中'].includes(progress[r.key]?.status||'')" link type="primary" :disabled="!!busy" @click="enqueue([r])">生成</el-button>
          <el-button link @click="edit(r)">原稿</el-button>
        </template></el-table-column>
        <template #empty><el-button link type="primary" @click="review=false">从云仓选择商品</el-button></template>
      </el-table>
      <p>价格取自本地库存记录。图包按 SKU 保存 API 图库原图及下载清单，不含 RR 专属素材。点击「审核已生成」逐件查看最终列值，审核修改优先于原草稿。</p>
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
