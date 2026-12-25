<script setup lang="ts">
import type { Ranges } from '../marketFilters'
defineProps<{monitoring:boolean,fields:Record<string,string>,sorts:Record<string,string>,invalid:boolean,count:number}>()
defineEmits<{reset:[]}>()
const ranges=defineModel<Ranges>('ranges',{required:true})
const expanded=defineModel<boolean>('expanded',{required:true})
const state=defineModel<string>('state',{required:true})
const sortKey=defineModel<string>('sortKey',{required:true})
const asc=defineModel<boolean>('asc',{required:true})
function setBound(field:string,side:'min'|'max',value:number|null|undefined){
  ranges.value={...ranges.value,[field]:{...ranges.value[field],[side]:value}}
}
</script>
<template>
  <div class="controls">
    <div class="line">
      <el-select v-model="state" aria-label="监测状态" placeholder="全部监测状态" clearable style="width:152px">
        <el-option v-for="s in monitoring?['待监测','今日已测','已确认','初筛通过','积累中','初筛未过','建议移出','已入库']:['已加入监测','未加入监测']" :key="s" :value="s"/>
      </el-select>
      <el-button :type="count?'primary':'default'" plain @click="expanded=!expanded">{{expanded?'收起筛选':'数值筛选'}}{{count?' ('+count+')':''}}</el-button>
      <el-button link type="primary" @click="$emit('reset')">重置</el-button>
      <slot/>
      <template v-if="!monitoring">
      <span class="space"/>
      <el-select v-model="sortKey" aria-label="排序字段" placeholder="默认排序" clearable style="width:158px">
        <el-option v-for="(label,key) in sorts" :key="key" :label="label" :value="key"/>
      </el-select>
      <el-radio-group :model-value="!sortKey?'':asc?'up':'down'" @change="(v:unknown)=>{if(!sortKey)sortKey=monitoring?'metrics.days':'reviews';asc=v==='up'}">
        <el-radio-button value="up">↑ 升序</el-radio-button>
        <el-radio-button value="down">↓ 降序</el-radio-button>
      </el-radio-group>
      </template>
    </div>
    <div v-if="expanded" class="bounds">
      <div v-for="(label,k) in fields" :key="k">
        <label>{{label}}</label>
        <div class="line">
          <el-input-number :aria-label="label+'最低值'" :controls="false" placeholder="最低" :model-value="ranges[k]?.min" @update:model-value="setBound(k,'min',$event)"/>
          至
          <el-input-number :aria-label="label+'最高值'" :controls="false" placeholder="最高" :model-value="ranges[k]?.max" @update:model-value="setBound(k,'max',$event)"/>
        </div>
      </div>
    </div>
    <small v-if="invalid">最低值不能大于最高值，请调整筛选范围。</small>
  </div>
</template>
<style scoped>
.controls{background:#f5f8fd;padding:12px;border-radius:8px;margin:0 0 14px;color:#52647c;font-size:13px}
.line{display:flex;align-items:center;gap:9px;flex-wrap:wrap}
.line .el-button{margin:0}
.space{flex:1}
.bounds{display:grid;grid-template-columns:repeat(auto-fit,minmax(188px,1fr));gap:12px;margin-top:14px}
.bounds .el-input-number{flex:1;min-width:68px;width:80px}
label,small{display:block;margin:0 0 6px}
small{margin:10px 0 0;color:#b93820}
</style>

