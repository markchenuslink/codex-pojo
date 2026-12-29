<script setup lang="ts">
import {computed,ref,watch} from 'vue'
const props=defineProps<{headers:string[],initial?:any}>()
const emit=defineEmits<{change:[value:any]}>()
const groups=['title','highlight','summary','bullet'] as const
type Group=typeof groups[number]
const labels={title:'上架标题',highlight:'Highlight',summary:'总卖点',bullet:'分卖点'}
function group(label:string):Group|''{
 const key=label.toLowerCase().replace(/[\s_-]+/g,'')
 if(/^(title|标题|上架标题|优化后标题|产品名称|productname)$/.test(key))return 'title'
 if(/^(总卖点|总|description|产品描述)$/.test(key))return 'summary'
 if(/^(h|highlight|hightlight|亮点)[123]$/.test(key))return 'highlight'
 if(/^(卖点?|bullet|bulletpoint)[1-9]$/.test(key))return 'bullet'
 return ''
}
function letter(i:number):string{return (i>=26?letter(Math.floor(i/26)-1):'')+String.fromCharCode(65+i%26)}
const all=computed(()=>props.headers.map((label,i)=>({label,i,group:group(label)})).filter(c=>c.label.trim()))
const query=ref(''),columns=ref<number[]>([])
const versions=ref<Record<Group,number>>({title:1,highlight:1,summary:1,bullet:1})
const filtered=computed(()=>all.value.filter(c=>c.label.toLowerCase().includes(query.value.trim().toLowerCase())))
const inGroup=(key:Group)=>all.value.filter(c=>c.group===key)
const count=(key:Group)=>inGroup(key).filter(c=>columns.value.includes(c.i)).length
function toggle(ids:number[],on:boolean){
 columns.value=on?[...new Set([...columns.value,...ids])]:columns.value.filter(i=>!ids.includes(i))
}
function fast(){
 for(const key of groups)versions.value[key]=1
}
function preset(mode:string){
 columns.value=all.value.filter(c=>mode==='all'||(mode==='copy'&&c.group)||(mode==='spec'&&!c.group)).map(c=>c.i)
}
watch(()=>props.headers,()=>{
 const initial=props.initial
 query.value=''
 columns.value=initial?.columns?.slice()??all.value.map(c=>c.i)
 for(const key of groups)versions.value[key]=initial?.[key]??1
},{immediate:true})
watch([columns,versions],()=>emit('change',{columns:columns.value.slice(),...versions.value}),{immediate:true,deep:true})
</script>
<template>
 <div class="scope-picker">
  <div class="line"><strong>制作列 · 已选 {{columns.length}} / {{all.length}}</strong>
   <el-button link type="primary" @click="preset('all')">全选</el-button>
   <el-button link type="primary" @click="preset('copy')">仅文案</el-button>
   <el-button link type="primary" @click="preset('spec')">仅非文案</el-button>
   <el-button link @click="preset('none')">清空</el-button>
  </div>
  <div class="line">
   <el-button size="small" type="primary" plain @click="fast">快速生成 · 每组 1 版</el-button>
   <span>默认 1 版，不合格的文案会自动重写并复核。仅选文案时跳过读图识别。最多同时处理 2 款。</span>
  </div>
  <div class="grid">
   <div v-for="key in groups" :key="key" class="setting">
    <el-checkbox :disabled="!inGroup(key).length" :model-value="count(key)>0" :indeterminate="count(key)>0&&count(key)<inGroup(key).length" @change="(v:unknown)=>toggle(inGroup(key).map(c=>c.i),!!v)">{{labels[key]}}</el-checkbox>
    <el-select v-model="versions[key]" :disabled="!count(key)" size="small" style="width:84px">
     <el-option v-for="n in 5" :key="n" :label="n+' 版'" :value="n"/>
    </el-select>
   </div>
  </div>
  <el-input v-model="query" clearable placeholder="搜索制作列，如材质、包装、卖点" size="small"/>
  <el-checkbox-group v-model="columns" class="checks">
   <el-checkbox v-for="c in filtered" :key="c.i" :value="c.i" :title="c.label"><small>{{letter(c.i)}}</small>{{c.label}}</el-checkbox>
   <span v-if="!filtered.length">没有匹配的列</span>
  </el-checkbox-group>
  <div class="note">未选列保留原值。缺少可靠依据的字段不补写。规格只处理一次，文案按组生成，版本越多耗时和额度用量越高。</div>
 </div>
</template>
<style scoped>
.scope-picker{margin:12px 0;color:#223b58}
.line,.setting{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.line strong{margin-right:auto}
.grid,.checks{display:grid;grid-template-columns:repeat(auto-fit,minmax(205px,1fr));gap:4px 16px;margin:10px 0}
.setting{background:#f3f7ff;border-radius:6px;justify-content:space-between;padding:3px 10px}
.scope-picker .el-checkbox{margin:0;min-width:0}
.checks{max-height:176px;overflow:auto;grid-template-columns:repeat(auto-fit,minmax(168px,1fr));gap:0 10px}
.checks :deep(.el-checkbox__label){text-overflow:ellipsis;overflow:hidden;font-size:13px}
small{color:#798ca3;margin-right:6px}
.note{font-size:13px;color:#5e718c;line-height:1.6}
</style>
