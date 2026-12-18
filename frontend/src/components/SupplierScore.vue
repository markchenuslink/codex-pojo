<script setup lang="ts">
import {computed} from 'vue'
import {suppliersByName,points,scoreHint} from '../supplierScores'
const props=defineProps<{seller?:string}>()
const supplier=computed(()=>suppliersByName.value.get(props.seller??''))
const giga=computed(()=>supplier.value?.score?.toFixed(2)??(supplier.value?.label==='<60'?'<60':'—'))
</script>
<template>
  <el-tooltip placement="top" :content="scoreHint(supplier)+' · 综合分按 GIGA 评分 60% 和库存活跃度 40% 计算，< 表示上限'">
    <div class="supplier-score" tabindex="0">
      <strong>{{seller||'供应商未知'}}</strong>
      <span>综合 <b>{{points(supplier)}}</b> / 100</span>
      <span>GIGA 评分 {{giga}}</span>
    </div>
  </el-tooltip>
</template>
<style scoped>
.supplier-score{display:flex;flex-direction:column;align-items:flex-start;line-height:1.65;font-size:12px;color:#52657b;min-width:0;cursor:help}
strong{color:#20344e;font-size:13px;overflow-wrap:anywhere}
b{font-size:15px;color:#345bd8}
</style>
