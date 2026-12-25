<script setup lang="ts">
import { computed,ref,watch } from 'vue'
import { ElMessage } from 'element-plus'
import { team,user } from '../team'
const props=defineProps<{platform:string,category:string,pid?:string,sku?:string}>()
const rows=ref<any[]>([]),busy=ref(false),error=ref(''),selected=ref<any>()
const scope=computed(()=>({platform:props.platform==='Home Depot'?'hd':'lowes',category:props.category}))
const visible=computed(()=>rows.value.filter(r=>!props.sku || r.sku===props.sku&&r.pid===String(props.pid)))
const pending=computed(()=>visible.value.filter(r=>!r.result))
let sequence=0
async function refresh(){
  const seq=++sequence
  try{
    const data=await team('reviews?'+new URLSearchParams(scope.value))
    if(seq===sequence){rows.value=data;error.value=''}
  }catch{if(seq===sequence)error.value='复核列表暂不可用，请刷新重试'}
}
watch(scope,()=>{rows.value=[];selected.value=null;refresh()},{immediate:true})
async function submit(){
  busy.value=true
  try{
    const {id}=await team('reviews',{...scope.value,pid:String(props.pid),sku:props.sku})
    ElMessage.success('已加入复核队列 #'+id)
    await refresh()
  }catch(e:any){ElMessage.error(e.message)}
  finally{busy.value=false}
}
const labels={comparison:'规格与功能对比',images:'图片核对',market:'销售前景与竞争',readiness:'上架条件与成本',next_step:'下一步'}
</script>
<template>
  <section class="dot">
    <div class="top">
      <b>Dot 选品复核</b><span>待处理 {{pending.length}} · 已完成 {{visible.length-pending.length}}</span>
      <el-button link type="primary" @click="refresh">刷新结果</el-button>
      <el-button v-if="sku && user && user.role!=='viewer'" type="primary" size="small" :disabled="!!pending.length" :loading="busy" @click="submit">{{pending.length?'等待复核':visible.length?'重新提交复核':'提交 Dot 复核'}}</el-button>
    </div>
    <p v-if="error">{{error}}</p>
    <p v-else>每天 10:00（北京时间）处理已提交的商品。{{sku?'仅评估当前竞品与 SKU 的组合。':'在「云仓匹配 → 复核依据」提交商品，本页按平台和类目显示报告。'}}最终上架由人工决定。</p>
    <div v-if="visible.length" class="list">
      <div class="row" v-for="r in visible" :key="r.id">
        <div><b>{{r.sku}}</b> · #{{r.pid}}<br/><small>{{r.owner}} · {{r.created}}</small></div>
        <span v-if="!r.result">等待复核</span>
        <template v-else>
          <span>{{r.result.decision}} · 前景{{r.result.potential}}</span>
          <el-button link type="primary" @click="selected=r">查看报告</el-button>
        </template>
      </div>
    </div>
    <el-dialog append-to-body :model-value="!!selected" title="Dot 商品复核报告" width="min(780px,94vw)" @close="selected=null">
      <div class="report" v-if="selected">
        <b>{{platform}} · {{category}} · #{{selected.pid}} ↔ {{selected.sku}}</b>
        <p>{{selected.title}}</p>
        <el-tag :type="selected.result.decision==='建议试销'?'success':'warning'">{{selected.result.decision}}</el-tag>
        <strong>　销售前景 · {{selected.result.potential}}</strong>　{{selected.finished}}
        <div v-for="(label,key) in labels" :key="key"><h4>{{label}}</h4>{{selected.result[key]}}</div>
        <h4>核对来源</h4>
        <div v-for="source in selected.result.sources" :key="source">
          <a v-if="/^https:\/\/(www\.)?(lowes|homedepot)\.com\//.test(source)" :href="source" target="_blank" rel="noopener noreferrer">打开竞品详情 ↗</a>
          <span v-else>{{source}}</span>
        </div>
      </div>
    </el-dialog>
  </section>
</template>
<style scoped>
.dot{margin:14px 0;padding:16px;background:#f3f7ff;border:1px solid #dae5f5;border-radius:10px;color:#233855}
.top,.row{display:flex;align-items:center;flex-wrap:wrap;gap:10px}
.top>span,p,small{font-size:12px;color:#526888}p{line-height:1.7;margin:7px 0}
.top .el-button{margin-left:auto}.list{max-height:300px;overflow:auto}
.row{border-top:1px solid #dce3f0;padding:9px 0;font-size:13px}.row>div{flex:1;min-width:165px;overflow-wrap:anywhere}
.report{line-height:1.75;overflow-wrap:anywhere}.report h4{margin:15px 0 3px;color:#214774}.report p{font-size:14px}
</style>
