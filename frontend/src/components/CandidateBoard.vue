<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {Search,ArrowDown} from '@element-plus/icons-vue'
import SupplierScore from './SupplierScore.vue'
import {suppliersByName} from '../supplierScores'
import ProductThumbnail from './ProductThumbnail.vue'
import {candidate,compareCandidates,groups,type Candidate} from '../candidate'
const props=defineProps<{items:any[],platform:string}>()
defineEmits<{inspect:[row:any,offer:any]}>()
const query=ref(''),sort=ref('优先级'),filter=ref(-1),page=ref(1),only=ref(false)
const expanded=ref(new Set<string>())
function toggle(id:string){
  if(expanded.value.has(id))expanded.value.delete(id)
  else expanded.value.add(id)
}
const money=(v:any)=>v==null?'—':'$'+Number(v).toFixed(2)
const all=computed<Candidate[]>(()=>props.items.map(candidate))
const counts=computed(()=>groups.map((_,i)=>all.value.filter(c=>c.group===i).length))
const options=['优先级','单件利润','日均新增评论','匹配分','供应商综合分','库存']
function metric(c:Candidate){
  switch(sort.value){
    case '匹配分':return c.best?.score
    case '日均新增评论':return c.row.metrics.daily
    case '单件利润':return c.profit
    case '供应商综合分':{
      const supplier=suppliersByName.value.get(c.best?.seller)
      return supplier?.upper?null:supplier?.composite
    }
    case '库存':return c.best?.stock
  }
}
const results=computed(()=>{
  const q=query.value.trim().toLowerCase()
  return all.value.filter(c=>(filter.value<0||c.group===filter.value)
    &&(!only.value||c.best?.viable&&['竞争较低','竞争适中'].includes(c.row.market.pressure))
    &&(!q||[c.row.id,c.row.title,...c.offers.flatMap((p:any)=>[p.sku,p.name,p.seller])].join(' ').toLowerCase().includes(q)))
    .sort((a,b)=>(metric(b)??-Infinity)-(metric(a)??-Infinity)||compareCandidates(a,b))
})
const shown=computed(()=>results.value.slice((page.value-1)*20,page.value*20))
watch([query,sort,filter,only],()=>page.value=1)
watch(results,r=>page.value=Math.min(page.value,Math.max(1,Math.ceil(r.length/20))))
function select(i:number){filter.value=filter.value===i?-1:i;only.value=false}
function reset(){filter.value=-1;query.value='';only.value=false;sort.value='优先级'}
</script>
<template>
  <div class="board">
    <div class="tiers">
      <button v-for="(name,i) in ['全部竞品',...groups]" :key="name" :class="'level'+(i-1)" :aria-pressed="filter===i-1" @click="select(i-1)">
        <span>{{name}}</span><strong>{{i?counts[i-1]:all.length}}</strong>
      </button>
    </div>
    <div class="controls">
      <el-input v-model="query" clearable :prefix-icon="Search" aria-label="搜索竞品" placeholder="搜索标题、编号、SKU 或供应商" style="width:248px"/>
      <el-checkbox v-model="only">有利润且竞争不高</el-checkbox>
      <span class="count">{{results.length}} 件</span>
      <el-button link @click="reset">重置</el-button>
      <el-select v-model="sort" aria-label="排序依据" style="width:195px"><el-option v-for="s in options" :key="s" :value="s" :label="s==='优先级'?'按优先级排序':s+'从高到低'"/></el-select>
    </div>
    <div class="grid headings"><span>对标建议</span><span>{{platform}} 参考商品</span><span>GIGA 建议核对货源</span><span>云仓供应商</span><span>单件利润</span><span>监测与竞争</span><span>操作</span></div>
    <article v-for="c in shown" :key="c.row.id" :class="'level'+c.group">
      <div class="grid record">
        <div class="decision">
          <strong>{{groups[c.group]}}</strong><span>{{c.reason}}</span>
          <small v-if="c.row.admitted">已入库</small>
          <small v-else>{{c.row.metrics.stage}}</small>
        </div>
        <div class="pair">
          <ProductThumbnail :src="c.row.image" :alt="c.row.title"/>
          <div>
            <a :href="c.row.url" target="_blank" rel="noopener" :title="c.row.title">{{c.row.title}}</a>
            <div><b>{{money(c.price)}}</b> · 评分 {{c.row.samples[0]?.rating??c.row.rating??'—'}} · {{c.row.samples[0]?.reviews??c.row.reviews??'—'}} 评</div>
            <small>#{{c.row.id}}</small>
          </div>
        </div>
        <div v-if="c.best" class="pair">
          <ProductThumbnail :src="c.best.image_url" :alt="c.best.name"/>
          <div>
            <b class="sku" :title="c.best.name">{{c.best.sku}}</b>
            <div><b>{{money(c.best.cost)}}</b> · 库存 {{c.best.stock}}</div>
            <div class="match"><b>匹配 {{c.best.score}} 分</b><meter min="0" max="100" :value="c.best.score"/></div>
            <small v-if="c.best.verdict">{{c.best.verdict.source}}核图：{{c.best.verdict.verdict}}</small>
            <small v-else-if="c.best.needs_check" class="negative">需看图核对{{c.best.unknown.join('、')}}</small>
            <small v-if="c.best.on_sale?.exact" class="negative">同货源已有 {{c.best.on_sale.exact}} 个在售</small>
          </div>
        </div>
        <span v-else>未找到匹配 SKU</span>
        <div class="vendor"><SupplierScore v-if="c.best" :seller="c.best.seller"/><span v-else>—</span></div>
        <div class="gap">
          <b :class="{negative:c.profit!=null&&!c.best.viable}">{{money(c.profit)}}</b>
          <small v-if="c.best?.profit">利润率 {{c.best.profit.margin}}%{{c.best.profit.estimated?' · 估算':''}}</small>
        </div>
        <div class="signals">
          <b :class="{good:c.row.metrics.daily>0}">日均新增评论 {{c.row.metrics.daily??'—'}}</b>
          <div>{{c.row.market.pressure}} · 相似 {{c.row.market.similar}} / 可比 {{c.row.market.peers}}</div>
          <small :title="c.row.metrics.reason">观察 {{c.row.metrics.span}} 天，近 7 天有效 {{c.row.metrics.days}} 天</small>
        </div>
        <div class="actions">
          <el-button v-if="c.best" type="primary" plain size="small" @click="$emit('inspect',c.row,c.best)">复核依据</el-button>
          <button class="more" :aria-expanded="expanded.has(c.row.id)" @click="toggle(c.row.id)">{{c.offers.length?c.offers.length+' 个货源':'查看详情'}} <el-icon><ArrowDown/></el-icon></button>
        </div>
      </div>
      <slot v-if="expanded.has(c.row.id)" :row="c.row"/>
    </article>
    <el-empty v-if="!shown.length" :description="all.length?'没有符合筛选条件的竞品':'请先添加重点监测商品'"><el-button v-if="all.length" @click="reset">查看全部</el-button></el-empty>
    <el-pagination v-if="results.length>20" v-model:current-page="page" :page-size="20" :total="results.length" layout="prev,pager,next"/>
  </div>
</template>
<style scoped>
.board{container-type:inline-size;font-size:13px;color:#52657b;font-variant-numeric:tabular-nums;--ink:#20344e;--tone:#325ac2;--tint:#edf3ff}
.level0{--tone:#07765e;--tint:#e4f6ef}.level1{--tone:#99600c;--tint:#fff5df}.level2{--tone:#a04532;--tint:#fff0eb}.level3{--tone:#627189;--tint:#edf1f6}
.tiers{display:grid;grid-template-columns:repeat(5,1fr);gap:10px}
button{cursor:pointer;font:inherit}
.tiers button{border-radius:9px;border:1px solid #dce4ee;background:white;padding:15px 17px;display:flex;align-items:center;justify-content:space-between;color:var(--ink);font-weight:600;gap:6px;flex-wrap:wrap}
.tiers span:before{content:'';display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--tone);margin-right:8px}
.tiers strong{font-size:23px;color:var(--tone)}
.tiers button[aria-pressed=true],.tiers button:hover{border-color:var(--tone);background:var(--tint)}
.controls{display:flex;align-items:center;flex-wrap:wrap;gap:14px;padding:16px 0}
.count{margin-left:auto}
.grid{display:grid;grid-template-columns:1fr 2.48fr 2fr 1.14fr 1.08fr 1.56fr 88px;align-items:center;gap:15px;padding:16px 14px}
.headings{background:#f1f5fa;color:#455975;font-weight:600;padding-block:12px;border-radius:7px}
.headings span:last-child{text-align:center}
article{border-bottom:1px solid #e5ebf3}
.record{line-height:1.7;border-left:3px solid transparent}
.level0 .record{border-color:#26aa88;background:#f7fcfa}
.record:hover{background:#f6f9ff}
.decision strong{display:inline-block;padding:2px 9px;border-radius:5px;color:var(--tone);background:var(--tint);font-size:14px}
.decision span,small{display:block;font-size:12px;color:#61758b;margin-top:4px}
.pair{display:flex;gap:12px;align-items:center;min-width:0;overflow-wrap:anywhere}
.pair>div{min-width:0}
.pair :deep(.thumbnail-button),.pair :deep(.thumb-empty){width:76px;height:76px;flex:none;border:1px solid #e3e9f0;border-radius:8px;overflow:hidden}
b{color:var(--ink)}
.pair a{font-weight:600;color:#204b81;line-height:1.5;text-decoration:none;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;margin-bottom:4px}
a:hover{text-decoration:underline}
.match{display:flex;align-items:center;gap:8px;font-size:12px}
.match b{color:#285aba;white-space:nowrap}meter{width:54px;max-width:35%;height:11px}
meter::-webkit-meter-optimum-value{background:#4774d6}
.gap b{font-size:17px;display:block}
.negative{color:#b34533}.good{color:#07765e}
.actions{text-align:center}
.more{display:flex;align-items:center;justify-content:center;gap:4px;background:none;border:none;margin:7px auto 0;font-size:12px;color:#305f9b;padding:2px}
.more[aria-expanded=true] .el-icon{transform:rotate(180deg)}
.el-pagination{margin:18px 0 0;justify-content:flex-end}
@container(max-width:1170px){
.grid{grid-template-columns:88px 2fr 1.75fr 105px 100px 133px 82px;gap:10px;padding-inline:8px}
.pair{gap:7px}.pair :deep(.thumbnail-button),.pair :deep(.thumb-empty){width:54px;height:58px}
.tiers button{padding:10px}
}
@container(max-width:950px){
.headings{display:none}.record{grid-template-columns:1fr 1fr;gap:14px}
.decision,.actions{grid-column:1/-1;display:flex;align-items:center;gap:12px}
.more{margin:0}.signals{grid-column:1/-1}.gap:before{content:'单件利润'}.tiers button{flex-direction:column}.tiers span:before{display:none}
}
@container(max-width:560px){.tiers{grid-template-columns:repeat(3,1fr)}.record{grid-template-columns:1fr}.count{margin-left:0}}
</style>
