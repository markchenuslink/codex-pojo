<script setup lang="ts">
import { computed, ref } from 'vue'
import ListingCopy from './ListingCopy.vue'
import { ElMessage } from 'element-plus'

const props=defineProps<{post:(path:string,body:any,download?:boolean)=>Promise<any>,payload:(r:any)=>any,column:(i:number)=>string}>()
const open=ref(false), rows=ref<any[]>([]), index=ref(0), name=ref(''), search=ref(''), mode=ref('全部')
const active=computed(()=>rows.value[index.value])
const approved=computed(()=>rows.value.filter(x=>x.checked).length)
const saving=ref(false)
const value=(r:any,f:any)=>String(r.changes[f.i]??f.value??'')
const missing=(r:any,f:any)=>!f.skipped&&!value(r,f).trim()&&f.source!=='导出时嵌入首图'
const checks=(r:any,f:any)=>f.role&&(!f.skipped||f.i in r.changes)?(r.checks?.[f.role]||[]):[]
const openChecks=(r:any,f:any)=>checks(r,f).filter((x:any)=>x.level==='block'||x.level==='reason'&&!released(r,f))
const released=(r:any,f:any)=>{const w=r.waivers[f.role];return !!w&&w.text===value(r,f).trim()&&w.reason.trim().length>1}
const releasable=(r:any,f:any)=>{const c=checks(r,f);return c.some((x:any)=>x.level==='reason')&&!c.some((x:any)=>x.level==='block')}
function release(r:any,f:any,reason:string){r.waivers[f.role]={text:value(r,f).trim(),reason};r.checked=false}
const waivers=(r:any)=>Object.fromEntries(Object.entries(r.waivers).filter(([,w]:any)=>w.reason.trim().length>1))
const body=(r:any)=>({...r.body,corrections:r.changes,waivers:waivers(r)})
async function verify(r:any){
 const id=r.checkId=(r.checkId||0)+1
 const {data}=await props.post('review/check',body(r))
 if(id===r.checkId){r.checks=data.issues;r.base=data.base;r.stale=false}
}
let pendingCheck:number|undefined
function recheck(r:any){
 r.stale=true
 window.clearTimeout(pendingCheck)
 pendingCheck=window.setTimeout(()=>verify(r).catch(()=>{}),700)
}
function problem(r:any,f:any){
 if(f.skipped&&!(f.i in r.changes))return ''
 const s=value(r,f)
 if(s.length>f.limit)return '超出字符上限'
 if(f.role==='title'&&!s.trim())return '标题必填'
 const held=openChecks(r,f)[0]
 if(held)return held.message+(held.level==='reason'?'。请修改，或填写理由放行':'。必须修改')
 if(f.label==='Drain Pipe'&&r.item.category==='Bathroom Vanities'&&!['Y','N','N/A'].includes(s))return '请填 Y、N 或 N/A'
 return ''
}
function issues(r:any){return r.fields.filter((f:any)=>problem(r,f)).length}
const fields=computed(()=>active.value?.fields.filter((f:any)=>{
 const r=active.value
 if(!f.label.toLowerCase().includes(search.value.toLowerCase().trim()))return false
 if(mode.value==='缺项')return missing(r,f)
 if(mode.value==='文案')return f.role
 if(mode.value==='已修改')return f.i in r.changes
 return true
})||[])
function update(r:any,f:any,v?:string){
 if(v===undefined)delete r.changes[f.i]
 else r.changes[f.i]=v
 r.checked=false
 recheck(r)
}
function go(i:number){
 index.value=i;mode.value='全部';search.value=''
 if(!active.value.loaded&&!active.value.loading)identify(active.value)
 else if(active.value.loaded&&active.value.next>=0&&!active.value.scanning&&!active.value.checked&&!active.value.paused)void scan(active.value)
}
function start(items:any[],template:string){
 name.value=template
 rows.value=items.map(item=>{
  const body=props.payload(item)
  const id=body.template_id||'builtin'
  item.reviewChanges??={}
  item.reviewChanges[id]??={}
  item.copyVersions??={}
  item.copyVersions[id]??=[]
  item.copyWaivers??={}
  item.copyWaivers[id]??={}
  return {item,body,versions:item.copyVersions[id],changes:item.reviewChanges[id],waivers:item.copyWaivers[id],checks:{},base:'',fields:[],checked:false,lines:[],matches:[],read:0}
 })
 open.value=true
 go(0)
}
defineExpose({start})
async function identify(r:any){
 r.loading=true;r.error=''
 try{
  const {data}=await props.post('review/identify',r.body)
  const {versions=[],...report}=data
  Object.assign(r,report)
  await verify(r)
  r.loaded=true
  if(data.automatic){
   r.versions=[...versions,...r.item.copyVersions[r.body.template_id||'builtin']]
   r.next=-1
   if(r.read<r.images.length)r.scanError='部分图片未能读取，请对照原图。'
   return
  }
  r.next=Math.floor((r.images.length-1)/6)*6
  if(r.images.length)void scan(r)
 }catch{r.error='识别失败，请检查服务或重新导入该商品'}
 finally{r.loading=false}
}
async function scan(r:any){
 r.scanning=true
 const start=r.next
 try{
  const {data}=await props.post('review/ocr?start='+start,r.body)
  r.lines.push(...data.lines);r.matches.push(...data.matches)
  r.read+=data.read
  r.next=start-6
  if(data.read<Math.min(6,r.images.length-start))r.scanError='部分图片无法读取，请对照原图。'
 }catch{r.scanError='OCR 暂不可用，请对照原图。'}
 finally{r.scanning=false}
 if(r.next>=0&&!r.paused&&open.value&&active.value===r&&!r.checked&&r.next!==start)void scan(r)
}
function apply(r:any,m:any){
 const f=r.fields.find((x:any)=>x.label===m.label)
 if(!f)return ElMessage.info('当前模板没有对应表头')
 update(r,f,m.value);mode.value='全部';search.value=m.label
}
function adopt(r:any,values:Record<string,string>){
 for(const f of r.fields)if(!f.skipped&&f.role&&values[f.role])update(r,f,values[f.role])
 mode.value='文案';search.value=''
}
async function approve(){
 const r=active.value
 try{await verify(r)}catch{return ElMessage.error('文案检查失败，请检查服务后重试')}
 if(issues(r)){mode.value='全部';search.value='';return ElMessage.warning('请先处理标红的字段')}
 r.checked=true;r.paused=true
 const next=rows.value.findIndex(x=>!x.checked)
 if(next>=0)go(next)
}
async function save(){
 if(approved.value!==rows.value.length)return
 saving.value=true
 try{
  const payload=rows.value.map(r=>({...body(r),checked:r.checked,preview:r.fields.map((f:any)=>f.value)}))
  const {data}=await props.post('review/export',payload,true)
  const a=document.createElement('a')
  a.href=URL.createObjectURL(data);a.download=name.value+'_'+payload.length+'SKU_'+Date.now()+'.xlsx';a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),60000)
  open.value=false
 }catch(e:any){
  let msg='导出失败，请核对审核内容或服务连接'
  try{const detail=JSON.parse(await e.response.data.text()).detail;if(typeof detail==='string')msg=detail}catch{}
  ElMessage.error(msg)
 }finally{saving.value=false}
}
</script>
<template>
 <el-dialog v-model="open" width="94%" top="4vh" title="AI 生成结果 · 导出前审核" append-to-body destroy-on-close :close-on-click-modal="false">
  <template v-if="active">
   <div class="actions">
    <el-select :model-value="index" @change="go" style="width:270px" filterable>
     <el-option v-for="(r,i) in rows" :key="r.item.key" :label="(i+1)+' · '+r.item.sku+(r.checked?'  ✓ 已审核':'  待审核')" :value="i"/>
    </el-select>
    <b>{{name}}</b><span v-if="active.base">主表文案 · {{active.base}}</span><span>已确认 {{approved}} / {{rows.length}}</span>
    <el-button :disabled="!index" @click="go(index-1)">上一个</el-button><el-button :disabled="index===rows.length-1" @click="go(index+1)">下一个</el-button>
   </div>
   <div class="work" v-loading="active.loading" :key="active.item.key">
    <div v-if="active.error">{{active.error}} <el-button @click="identify(active)">重试</el-button></div>
    <template v-if="active.loaded">
     <aside>
      <b>云仓原标题</b><p>{{active.item.original}}</p>
      <el-alert v-if="active.originalBook" type="info" :closable="false" title="按原表导出，包含所有原始行与工作表。只回填本次审核的商品，新增字段见附表。"/>
      <div v-if="active.assets" class="asset-check">
        <strong>云仓素材核验</strong>
        <div v-for="entry in active.assets" :key="entry.label">
          <el-tag :type="entry.status==='有'?'success':'warning'" size="small">{{entry.label}} · {{entry.status}}</el-tag>
          <small>{{entry.origin}} {{entry.time}} {{entry.note}}</small>
          <details v-if="entry.links.length"><summary>{{entry.links.length}} 个链接</summary>
            <a v-for="([title,url],i) in entry.links" :key="i" :href="url" target="_blank" rel="noopener noreferrer">{{Number(i)+1}}. {{title}}</a>
          </details>
        </div>
        <small>仅核对资料记录。历史链接可能过期，证书适用范围需另行核实。</small>
      </div>
      <el-alert v-for="w in active.warnings" :key="w" type="warning" :title="w" :closable="false"/>
      <p>商品图与详情图 · 点击放大核对</p>
      <div class="gallery"><div v-for="(url,i) in active.images" :key="url"><el-image :src="url" fit="contain" :preview-src-list="active.images" :initial-index="Number(i)" preview-teleported/><small>{{Number(i)+1}}</small></div></div>
      <p>图片文字识别 · 已读 {{active.read}} / {{active.images.length}} 张，{{active.automatic?'已完成后台扫描':'自动分组扫描'}}</p>
      <el-button v-if="active.scanning&&!active.paused" size="small" @click="active.paused=true">暂停识别</el-button>
      <el-button v-else-if="active.next>=0" size="small" :loading="active.scanning" @click="active.paused=false;scan(active)">继续识别</el-button>
      <p>{{active.scanError}}</p>
      <div class="candidate" v-for="m in active.matches" :key="m.image+m.label+m.value">
       <el-image :src="active.images[m.image]" fit="contain" :preview-src-list="[active.images[m.image]]" preview-teleported/>
       <span>图 {{m.image+1}} · {{m.label}}<br>{{m.value}}</span>
       <el-button v-if="!m.value.startsWith('请核对')" link type="primary" @click="apply(active,m)">采用</el-button>
      </div>
      <details><summary>OCR 原文 ({{active.lines.length}})</summary><p v-for="l in active.lines" :key="l.image">图 {{l.image+1}} · {{l.text}}</p></details>
      <details v-if="active.copyEvidence" open><summary>文案依据 · {{active.copyEvidence.origin}}</summary>
       <small>{{active.item.sku}} · {{active.copyEvidence.time}}</small>
       <p>{{active.copyEvidence.title}}</p><p>{{active.copyEvidence.features}}</p><p>{{active.copyEvidence.details}}</p>
      </details>
      <details><summary>原表与云仓资料</summary><p>{{active.chars}}</p><p>{{active.desc}}</p></details>
     </aside>
     <section>
      <ListingCopy :row="active" :post="post" @adopt="adopt"/>
      <div class="actions pinned">
       <el-input placeholder="搜索列名" v-model="search" clearable style="width:150px"/>
       <el-radio-group v-model="mode" size="small"><el-radio-button v-for="s in ['全部','文案','缺项','已修改']" :key="s" :value="s">{{s}}</el-radio-button></el-radio-group>
       <span>{{fields.length}} 列</span>
      </div>
      <div v-for="f in fields" :key="f.i" class="field" :class="{bad:problem(active,f)}">
       <div><b>{{column(f.i)}} · {{f.label}}</b><small>{{f.source}}</small>
        <details v-if="f.original!=null&&String(f.original)!==value(active,f)">
         <summary>对照原表</summary><small>{{f.original}}</small>
         <el-button link type="primary" @click="update(active,f,String(f.original))">用原表值</el-button>
        </details></div>
       <div>
        <el-input type="textarea" :autosize="{minRows:1,maxRows:8}" :model-value="value(active,f)" @input="(v:string)=>update(active,f,v)" :placeholder="missing(active,f)?'待核对，可留空':f.source"/>
        <small v-if="f.limit<32767">{{value(active,f).length}} / {{f.limit}}</small>
        <strong>{{problem(active,f)}}</strong>
        <small v-for="c in checks(active,f).filter((x:any)=>x.level==='hint')" :key="c.message">建议：{{c.message}}</small>
        <el-input v-if="releasable(active,f)" size="small" maxlength="300" placeholder="放行理由，如：说明书第 3 页写明承重 90 lb" :model-value="active.waivers[f.role]?.text===value(active,f).trim()?active.waivers[f.role].reason:''" @input="(v:string)=>release(active,f,v)"/>
        <el-button link type="primary" v-if="f.i in active.changes" @click="update(active,f)">还原识别值</el-button>
       </div>
      </div>
      <el-empty v-if="!fields.length" description="没有匹配字段"/>
     </section>
    </template>
   </div>
  </template>
  <template #footer>
   <div class="actions" v-if="active">
    <span style="flex:1;text-align:left">修改自动保存在本机 · {{active.fields.filter((f:any)=>missing(active,f)).length}} 项留空 · {{issues(active)}} 项错误</span>
    <el-button @click="open=false">稍后继续</el-button>
    <el-button type="primary" plain :disabled="!active.loaded||active.checked||saving||(active.scanning&&!active.paused)" @click="approve">{{active.checked?'本件已确认':'已核对本件，保留空项'}}</el-button>
    <el-button type="primary" :loading="saving" :disabled="approved!==rows.length" @click="save">导出 Excel ({{approved}}/{{rows.length}})</el-button>
   </div>
  </template>
 </el-dialog>
</template>
<style scoped>
.asset-check{background:#f1f7fa;border:1px solid #d8e5ef;border-radius:8px;padding:12px;color:#204b63;line-height:1.7;margin-bottom:10px}
.asset-check>div{margin:6px 0}.asset-check small{margin-left:6px;color:#52687e}
.asset-check summary{cursor:pointer;font-size:13px}.asset-check a{display:block;overflow-wrap:anywhere;color:#285bb1}

.actions{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.actions .el-button{margin:0}
.work{display:grid;grid-template-columns:34% 1fr;height:62vh;gap:20px;margin-top:15px}
.work>aside,.work>section{overflow:auto;min-width:0;overflow-wrap:anywhere;padding:0 12px}
aside{background:#f6f8fc;border-radius:10px;line-height:1.65}
aside>b{display:block;margin-top:12px}
.gallery{display:flex;gap:6px;overflow:auto}
.gallery>div{flex:none;text-align:center}
.el-image{width:92px;height:90px;cursor:zoom-in}
.pinned{position:sticky;top:0;background:white;z-index:2;padding:10px 0}
.field{display:grid;grid-template-columns:33% 1fr;gap:10px;padding:12px 6px;border-bottom:1px solid #e9eef5}
small{display:block;color:#73849c;margin:4px 0}
.bad{background:#fff3f2}strong{color:#bc3535}
.candidate{display:flex;align-items:center;gap:8px;padding:6px;background:white;margin-bottom:6px}.candidate .el-image{width:58px;height:56px;flex:none}.candidate span{flex:1}
summary{cursor:pointer;color:#355bbe;font-weight:600}
</style>
