<script setup lang="ts">
import {ref} from 'vue'
import ListingScope from './ListingScope.vue'
const scope=ref<any>()
import {Upload} from '@element-plus/icons-vue'
import {post} from '../sheetsApi'
defineProps<{model:string,disabled:boolean}>()
const emit=defineEmits<{imported:[data:any]}>()
const open=ref(false),busy=ref(false),file=ref<File>(),preview=ref<any>(),error=ref('')
const keepLayout=ref(false)
const extras=ref(''),applied=ref('')
const sheet=ref(''),header=ref(0),sheets=ref<string[]>([])
function pick(e:Event){
 const input=e.target as HTMLInputElement
 file.value=input.files?.[0]
 input.value=''
 keepLayout.value=false
 extras.value=applied.value=''
 sheet.value='';header.value=0;sheets.value=[];preview.value=null
 if(file.value)void read(false)
}
async function read(commit:boolean){
 if(!file.value||busy.value)return
 if(commit&&applied.value!==extras.value.trim()){error.value="请先更新制作列";return}
 busy.value=true;error.value=''
 if(!commit)preview.value=null
 try{
  const body=new FormData()
  body.append('file',file.value)
  const params=new URLSearchParams({keep_layout:String(keepLayout.value),attributes:extras.value.trim(),sheet:sheet.value,header:String(header.value||0),commit:String(commit)})
  const {data}=await post('excel?'+params,body)
  if(commit){
   if(!preview.value.simple)data.scope=scope.value
   emit('imported',data);open.value=false;file.value=undefined;preview.value=null
  }else{
   applied.value=extras.value.trim();preview.value=data;sheets.value=data.sheets;sheet.value=data.sheet;header.value=data.header
  }
 }catch(e:any){
  const msg=e.response?.data?.detail
  error.value=typeof msg==='string'?msg:'导入失败，请检查文件和产品表服务'
 }finally{busy.value=false}
}
</script>
<template>
 <el-button type="primary" plain :icon="Upload" :disabled="disabled" @click="open=true">导入 Excel</el-button>
 <el-dialog v-model="open" title="从 Excel 生成产品表草稿" width="min(760px,94vw)" top="5vh" append-to-body :before-close="(done:()=>void)=>{if(!busy)done()}">
  <p>支持 .xlsx，每批最多 200 款。自动识别前 30 行中的 SKU、Item、商品编码或产品编码。</p>
  <input type="file" accept=".xlsx" :disabled="busy" @change="pick"/>
  <p v-if="file">{{file.name}}</p>
  <div v-if="file" class="controls">
   <el-select v-model="sheet" placeholder="自动识别工作表" filterable allow-create clearable :disabled="busy" @change="header=0;read(false)">
    <el-option v-for="n in sheets" :key="n" :value="n"/>
   </el-select>
   表头行 <el-input-number v-model="header" :min="0" :max="1000" :precision="0" :disabled="busy" @change="preview=null"/>
   <el-button :loading="busy&&!preview" :disabled="busy" @click="read(false)">重新识别</el-button>
  </div>
  <el-alert v-if="error" type="error" :closable="false" :title="error"/>
  <section v-if="preview">
   <strong>{{preview.column}} · 识别 {{preview.skus.length}} 款，云仓匹配 {{preview.matched}} 款。本次新建独立产品表，不覆盖已有草稿。</strong>
   <p>{{preview.skus.slice(0,4).join('　')}}{{preview.skus.length>4?' …':''}}</p>
   <p v-if="preview.skipped.length">跳过空编号或重复编号，原表行号 {{preview.skipped.slice(0,20).join('、')}}</p>
   <div style="display:flex;gap:8px;align-items:center;margin:10px 0">
    <el-input v-model="extras" maxlength="480" clearable :disabled="busy" placeholder="补充属性（选填），如 光源类型、色温、安装方式" @keyup.enter="read(false)"/>
    <el-button :disabled="busy||applied===extras.trim()" @click="read(false)">更新制作列</el-button>
   </div>
   <p v-if="applied!==extras.trim()">请先更新制作列，再勾选需要补充的属性。</p>
   <el-checkbox v-if="preview.headers.filter((v:string)=>v.trim()).length===1" v-model="keepLayout" :disabled="busy" @change="read(false)">仅编号表也保留原格式，新增内容放入附表</el-checkbox>
   <p v-if="preview.simple">仅有编号，将按云仓类目生成。未匹配的编号会跳过。</p>
   <template v-else>
    <details><summary>查看原表 {{preview.headers.length}} 列</summary>{{preview.headers.map((h:string,i:number)=>(i+1)+' '+(h||'空列')).join(' · ')}}</details>
    <p>按原行回填选中的文案和空白属性，保留图片、公式、样式及其他工作表。没有对应列的内容放入「补充文案与属性」。导出包含原文件的所有行，未选商品不改动。</p>
   </template>
   <p>使用 {{model}} 识别属性并按商品详情按所选版本数生成文案，审核后导出。</p>
  </section>
  <slot v-if="preview&&!busy"/>
  <ListingScope v-if="preview&&!preview.simple" :headers="preview.generation" @change="scope=$event"/>
  <template #footer>
   <el-button :disabled="busy" @click="open=false">取消</el-button>
   <el-button type="primary" :loading="busy&&!!preview" :disabled="!preview?.skus.length||busy||disabled||applied!==extras.trim()||(!preview?.simple&&!scope?.columns.length)" @click="read(true)">导入并生成草稿</el-button>
  </template>
 </el-dialog>
</template>
<style scoped>
.controls{display:flex;align-items:center;gap:10px;white-space:nowrap;margin:16px 0;flex-wrap:wrap}
.controls .el-select{width:210px}
section{background:#f4f8ff;padding:16px;border-radius:8px;line-height:1.7;overflow-wrap:anywhere}
summary,strong{color:#2458bd}summary{cursor:pointer}details{max-height:160px;overflow:auto}
</style>
