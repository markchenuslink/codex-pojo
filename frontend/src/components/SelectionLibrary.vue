<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import axios from 'axios'
import { ElMessage } from 'element-plus'
import { ArrowRight, Search } from '@element-plus/icons-vue'
import { api } from '../api'
import { protect, user } from '../team'
import { choose, firstStage, money, sorts, sourceUrl, stages, type Row } from '../library'
import OfferFacts from './OfferFacts.vue'
import ProductThumbnail from './ProductThumbnail.vue'
import SupplierScore from './SupplierScore.vue'

const emit=defineEmits<{open:[name:string]}>()
const isAdmin=computed(()=>!user.value||user.value.role==='admin'), viewer=computed(()=>user.value?.role==='viewer')
const names:Record<string,string>={hd:'Home Depot',lowes:'Lowe’s'}
const data=ref<any>(null), error=ref(''), busy=ref(false), opened=ref('')
const stage=ref(''), platform=ref(''), category=ref(''), query=ref(''), reason=ref(''), sort=ref(''), page=ref(1)
const picked=ref<Record<string,string>>({}), skuInput=ref<Record<string,string>>({})
const PAGE=12

let version=0, timer=0
async function load(fresh=false){
  const current=++version
  try{
    const found=(await api.get('/agent/library',{params:{fresh},timeout:90000})).data
    if(current!==version)return
    data.value=found
    if(!stage.value)stage.value=firstStage(found.counts)
    error.value=''
  }catch(e:any){if(current===version)error.value=e.response?.status===404?'后端版本较旧，请重启后端服务。':'读取失败，请检查后端服务是否在运行。'}
}
async function act(run:()=>Promise<any>,done:string){
  busy.value=true
  try{await run();ElMessage.success(done);await load(true)}
  catch(e:any){const d=e.response?.data?.detail;ElMessage.error(typeof d==='string'?d:'操作失败，请检查后端服务')}
  finally{busy.value=false}
}
const judge=(r:Row,sku:string,verdict:string)=>act(()=>api.post('/agent/verdict',{platform:r.platform,pid:r.id,sku,verdict}),verdict==='不同款'?'已排除这个货源':'已确认为'+verdict)
const decide=(r:Row,status:string)=>act(()=>api.post('/agent/decide',{platform:r.platform,category:r.category,pid:r.id,sku:r.advice.sku,status}),status==='待确认'?'已撤回':'已'+status)
const run=(step:string,text:string)=>act(()=>api.post('/agent/run',null,{params:{step}}),text)
function follow(r:Row){
  const custom=r.category!=='Bathroom Vanities'
  const base=import.meta.env.PROD?(r.platform==='hd'?'/api/hd':'/lowes'):r.platform==='hd'?'http://127.0.0.1:8000/api/hd':'http://127.0.0.1:8002'
  const site=axios.create({baseURL:base+(custom?'/categories':''),timeout:15000})
  protect(site)
  return act(()=>site.put('/watch/member/'+r.id,null,{params:{selected:true,...(custom?{category:r.category}:{})}}),'已加入监测，下次采集时开始记录')
}

const info=computed(()=>stages.find(s=>s.key===stage.value))
const rows=computed(()=>data.value?choose(data.value.rows,{stage:stage.value,platform:platform.value,category:category.value,query:query.value,reason:reason.value,sort:sort.value}):[])
const shown=computed(()=>rows.value.slice((page.value-1)*PAGE,page.value*PAGE))
const categories=computed(()=>Array.from(new Set<string>((data.value?.rows??[]).map((r:Row)=>r.category))))
const reasons=computed<[string,number][]>(()=>data.value?.reasons[stage.value]??[])
const detail=computed<Row|null>(()=>data.value?.rows.find((r:Row)=>r.key===opened.value)??null)
const missing=computed(()=>stage.value==='缺货源')
const steps=computed(()=>{
  const all=data.value?.steps??[],top=Math.max(1,all[0]?.count??1)
  return all.map((s:any,i:number)=>({...s,width:s.count?Math.max(2,100*s.count/top):0,pending:i>2,lost:i?all[i-1].count-s.count:0}))
})
// 一句话说明现在卡在哪
const verdict=computed(()=>{
  const c=data.value?.counts;if(!c)return ''
  if(!data.value.steps[0].count)return '还没有采集数据。先到「类目机会」开启类目，或在采集任务里开始采集。'
  if(c['待确认'])return `有 ${c['待确认']} 款等你决定做不做。`
  if(c['待核图'])return `还没有可以定的款。先看 ${c['待核图']} 款的图片，确认是不是同款，这是目前最快的一步。`
  if(c['观察中'])return `${c['观察中']} 款在观察，等评论数据积累够就能定。`
  return '目前没有能做的款，主要缺合适的货源。可以在「类目机会」开启云仓有货的类目。'
})
watch([stage,platform,category,query,reason,sort],()=>page.value=1)
watch(stage,()=>reason.value='')
const best=(r:Row)=>[r.offer,...r.others].find((o:any)=>o?.sku===picked.value[r.key])??r.offer
const options=(r:Row)=>[r.offer,...r.others].filter(Boolean)
const spots=(r:Row)=>Array.from({length:5},(_,i)=>i<(r.metrics?.days??0))
const points=(r:Row)=>[...r.samples].sort((a:any,b:any)=>a.day.localeCompare(b.day))
function curve(r:Row){
  const p=points(r);if(p.length<2)return ''
  const v=p.map((x:any)=>x.reviews),low=Math.min(...v),span=Math.max(1,Math.max(...v)-low)
  return v.map((x:number,i:number)=>`${(i*300/(v.length-1)).toFixed(1)},${(56-48*(x-low)/span).toFixed(1)}`).join(' ')
}
onMounted(()=>{load();timer=window.setInterval(()=>{if(!busy.value)load()},60000)})
onUnmounted(()=>{version++;window.clearInterval(timer)})
</script>
<template>
<div class="library">
  <div class="headline">
    <div><h1>选品库</h1><p>两个平台采到的热款都在这里：能不能做，卡在哪一步，下一步做什么。</p></div>
    <el-button :loading="busy" @click="load(true)">刷新</el-button>
  </div>
  <el-alert v-if="error" type="error" :title="error" :closable="false" style="margin-bottom:14px"/>
  <el-skeleton v-if="!data&&!error" :rows="8" animated/>
  <template v-if="data">
    <el-alert v-if="data.failed.length" type="warning" :closable="false" :title="'这些类目读取失败，下面的数字不含它们：'+data.failed.join('、')" style="margin-bottom:14px"/>
    <section class="overview">
      <p class="verdict">{{verdict}}</p>
      <ol class="funnel">
        <li v-for="s in steps" :key="s.name"><span>{{s.name}}</span><div class="bar"><i :style="{width:s.width+'%'}"/></div><b>{{s.count}}</b><small>{{s.lost?(s.pending?'待完成 ':'淘汰 ')+s.lost:''}}</small></li>
      </ol>
    </section>

    <div class="tabs" role="tablist" aria-label="选品阶段">
      <button v-for="s in stages" :key="s.key" role="tab" :class="s.tone" :aria-selected="stage===s.key" @click="stage=s.key"><span>{{s.key}}</span><strong>{{data.counts[s.key]}}</strong></button>
    </div>
    <div class="bar-line">
      <p>{{info?.hint}}</p>
      <el-select v-model="platform" clearable placeholder="全部平台" aria-label="平台" style="width:130px"><el-option v-for="(n,k) in names" :key="k" :value="k" :label="n"/></el-select>
      <el-select v-if="categories.length>1" v-model="category" clearable filterable placeholder="全部类目" aria-label="类目" style="width:180px"><el-option v-for="c in categories" :key="c" :value="c"/></el-select>
      <el-select v-model="sort" clearable placeholder="默认排序" aria-label="排序" style="width:145px"><el-option v-for="(_,k) in sorts" :key="k" :value="k" :label="k+'从高到低'"/></el-select>
      <el-input v-model="query" clearable :prefix-icon="Search" placeholder="标题、编号或 SKU" aria-label="搜索" style="width:190px"/>
    </div>
    <div v-if="reasons.length>1" class="reasons"><button v-for="[name,n] in reasons" :key="name" :aria-pressed="reason===name" @click="reason=reason===name?'':name">{{name}} {{n}}</button></div>

    <section v-if="missing&&data.gaps.length&&!reason&&!query" class="gaps">
      <div><h2>找供应商可以优先问这些规格</h2><p>平台上在卖、评论不少，但云仓没有合适的货。</p></div>
      <ul><li v-for="g in data.gaps.slice(0,8)" :key="g.category+g.label"><b>{{g.label}}</b><span>{{g.count}} 款 · {{g.reviews.toLocaleString()}} 评 · 约 {{money(g.price)}}</span></li></ul>
    </section>

    <div class="cards">
      <article v-for="r in shown" :key="r.key">
        <div class="tag"><span>{{names[r.platform]}} · {{r.category}}</span><b v-if="r.label">{{r.label}}</b></div>
        <div class="pair">
          <figure><ProductThumbnail :src="r.image" :alt="r.title"/><figcaption>平台在卖 {{money(r.price)}}</figcaption></figure>
          <figure v-if="best(r)"><ProductThumbnail :src="best(r).image_url" :alt="best(r).name"/><figcaption>云仓货源 {{money(best(r).cost)}}</figcaption></figure>
          <figure v-else-if="r.why?.near.length" class="faded"><ProductThumbnail :src="r.why.near[0].image_url" :alt="r.why.near[0].name"/><figcaption>最接近的货源 {{money(r.why.near[0].cost)}}</figcaption></figure>
          <div v-else class="none">云仓没有<br/>接近的货</div>
        </div>
        <a class="title" :href="r.url" target="_blank" rel="noopener" :title="r.title">{{r.title}}</a>
        <p class="meta">评分 {{r.rating??'—'}} · {{(r.reviews??0).toLocaleString()}} 条评论<template v-if="r.metrics?.daily!=null"> · 每天新增 {{r.metrics.daily}}</template></p>

        <template v-if="best(r)?.profit">
          <div class="profit" :class="{bad:!best(r).viable}"><strong>{{money(best(r).profit.profit)}}</strong><span>每件利润{{best(r).profit.estimated?'（估算）':''}} · 利润率 {{best(r).profit.margin}}%<br/>库存 {{best(r).stock}} · SKU {{best(r).sku}}</span></div>
        </template>
        <div v-if="missing" class="why"><b>{{r.why?.code??r.state}}</b><p>{{r.why?.text}}</p>
          <ul v-if="r.why?.near.length"><li v-for="n in r.why.near" :key="n.sku"><a :href="sourceUrl(n.sku)" target="_blank" rel="noopener">{{n.sku}}</a><span v-if="n.blockers.length">{{n.blockers.map((b:any)=>b.name+'：要'+b.want+'，货源是'+b.have).join('；')}}</span><span v-else>没有写明的冲突，可以看图</span></li></ul>
          <p v-if="r.note" class="note">{{r.note}}</p></div>
        <div v-if="stage==='观察中'" class="days"><span v-for="(on,i) in spots(r)" :key="i" :class="{on}"/><small>近 7 天有效 {{r.metrics?.days??0}}/5 天 · 共观察 {{r.metrics?.span??0}}/{{r.need}} 天</small></div>
        <p v-if="r.advice&&stage!=='缺货源'" class="advice"><el-tag size="small" :type="r.advice.decision==='投入'?'success':r.advice.decision==='小批试销'?'primary':'info'">AI：{{r.advice.decision}}</el-tag>{{r.advice.headline}}</p>
        <div v-if="['待核图','观察中'].includes(stage)&&!r.offer.verdict&&options(r).length>1" class="others"><span>候选</span><button v-for="o in options(r)" :key="o.sku" :aria-label="'换看 '+o.sku" :aria-pressed="best(r).sku===o.sku" @click="picked[r.key]=o.sku"><img :src="o.image_url" :alt="o.sku" referrerpolicy="no-referrer"/></button></div>
        <p v-if="stage!=='待核图'&&!missing" class="next"><el-icon><ArrowRight/></el-icon>{{r.next}}</p>
        <p v-if="stage==='待核图'" class="next"><el-icon><ArrowRight/></el-icon>没写清：{{best(r).unknown.join('、')||'外观'}}</p>

        <footer>
          <template v-if="!viewer">
            <template v-if="stage==='待核图'||stage==='观察中'&&r.monitored&&!best(r).verdict"><el-button type="primary" size="small" :disabled="busy" @click="judge(r,best(r).sku,'同款')">是同款</el-button><el-button size="small" :disabled="busy" @click="judge(r,best(r).sku,'相似款')">可替代</el-button><el-button size="small" :disabled="busy" @click="judge(r,best(r).sku,'不同款')">不是</el-button></template>
            <template v-else-if="missing"><el-input v-model="skuInput[r.key]" size="small" placeholder="云仓 SKU" :aria-label="'为 '+r.id+' 指定云仓 SKU'" style="width:130px"/><el-button size="small" :disabled="busy||!skuInput[r.key]?.trim()" @click="judge(r,skuInput[r.key].trim(),'相似款')">指定货源</el-button></template>
            <template v-else-if="r.advice&&stage==='待确认'"><el-button type="primary" size="small" :disabled="busy" @click="decide(r,'采纳')">决定做</el-button><el-button size="small" :disabled="busy" @click="decide(r,'否决')">不做</el-button></template>
            <el-button v-else-if="r.advice&&r.advice.status!=='待确认'" size="small" :disabled="busy" @click="decide(r,'待确认')">撤回决定</el-button>
            <el-button v-else-if="stage==='观察中'&&!r.monitored" type="primary" size="small" :disabled="busy" @click="follow(r)">加入监测</el-button>
          </template>
          <el-button link type="primary" size="small" @click="opened=r.key">完整依据</el-button>
        </footer>
      </article>
    </div>
    <el-empty v-if="!rows.length" :description="data.counts[stage]?'没有符合筛选条件的商品':stage==='待确认'?'还没有走完全部检查的款':'这一栏目前是空的'">
      <el-button v-if="data.counts[stage]" @click="platform='';category='';query='';reason=''">清除筛选</el-button>
      <el-button v-else-if="stage!==firstStage(data.counts)&&data.steps[0].count" type="primary" @click="stage=firstStage(data.counts)">去看「{{firstStage(data.counts)}}」</el-button>
      <el-button v-else type="primary" @click="emit('open','类目机会')">去开启类目</el-button>
    </el-empty>
    <div v-if="rows.length" class="foot">
      <p v-if="isAdmin&&stage==='待核图'">不想逐个看？<el-button link type="primary" :disabled="busy" @click="run('image','AI 已开始看图，完成后刷新')">让 AI 先看一遍</el-button></p>
      <p v-else-if="isAdmin&&missing"><el-button link type="primary" :disabled="busy" @click="run('rescue','AI 已开始找货源，完成后刷新')">让 AI 从云仓里找替代货源</el-button></p>
      <span/><el-pagination v-if="rows.length>PAGE" v-model:current-page="page" :page-size="PAGE" :total="rows.length" layout="total,prev,pager,next"/>
    </div>
  </template>

  <el-drawer :model-value="!!detail" :title="detail?.label||'完整依据'" size="min(720px,96vw)" @close="opened=''">
    <div v-if="detail" class="detail">
      <p class="next big"><el-icon><ArrowRight/></el-icon>{{detail.next}}</p>
      <a :href="detail.url" target="_blank" rel="noopener">{{names[detail.platform]}} #{{detail.id}} · {{detail.title}} ↗</a>
      <template v-if="detail.why"><h3>为什么没过</h3><p>{{detail.why.text}}</p></template>
      <h3 v-if="options(detail).length">货源对比</h3>
      <div v-for="o in options(detail)" :key="o.sku" class="source">
        <ProductThumbnail :src="o.image_url" :alt="o.name"/>
        <div><a :href="sourceUrl(o.sku)" target="_blank" rel="noopener"><b>{{o.sku}}</b> ↗</a>　库存 {{o.stock}}　匹配 {{o.score}} 分<p>{{o.name}}</p>
          <p><span v-if="o.matches.length" class="ok">相符：{{o.matches.join('、')}}</span><span v-if="o.differences.length" class="no">不同：{{o.differences.join('、')}}</span><span v-if="o.unknown.length" class="ask">没写清：{{o.unknown.join('、')}}</span></p>
          <OfferFacts :offer="o"/><SupplierScore :seller="o.seller"/>
        </div>
      </div>
      <template v-if="detail.advice"><h3>AI 建议：{{detail.advice.decision}}</h3><p>{{detail.advice.headline}}</p>
        <ul><li v-for="x in detail.advice.reasons" :key="x">{{x}}</li></ul><b v-if="detail.advice.risks?.length">风险</b><ul><li v-for="x in detail.advice.risks" :key="x">{{x}}</li></ul>
        <p v-if="detail.advice.plan">下一步：{{detail.advice.plan}}</p><p class="faint">写于 {{detail.advice.day}}，状态：{{detail.advice.status}}</p></template>
      <template v-if="detail.metrics"><h3>评论走势</h3>
        <svg v-if="curve(detail)" viewBox="-4 0 308 64" role="img" :aria-label="'评论数从 '+points(detail)[0].reviews+' 到 '+points(detail).at(-1).reviews"><polyline :points="curve(detail)" fill="none" stroke="#325ac2" stroke-width="2.5" stroke-linejoin="round"/></svg>
        <p>{{points(detail).length<2?'只有 '+points(detail).length+' 天数据，还看不出走势。':`${points(detail)[0].day} 有 ${points(detail)[0].reviews} 条，${points(detail).at(-1).day} 有 ${points(detail).at(-1).reviews} 条。`}}{{detail.metrics.reason==='达标'?'已达到定品标准。':detail.metrics.reason+'。'}}评论增长不等于销量。</p></template>
      <h3>竞争</h3><p>{{detail.pressure}}：规格和价格都接近的有 {{detail.similar}} 款，可比商品 {{detail.peers}} 款。</p>
      <p v-for="x in detail.examples" :key="x.id"><a :href="x.url" target="_blank" rel="noopener">{{x.title}} ↗</a>　{{money(x.price)}} · {{x.reviews}} 评</p>
      <template v-if="detail.verdicts.length"><h3>看图结论</h3><p v-for="v in detail.verdicts" :key="v.sku"><b>{{v.sku}}</b> {{v.source}}判为{{v.verdict}}。{{v.reason}}</p></template>
    </div>
  </el-drawer>
</div>
</template>
<style scoped>
.library{color:#52657b;font-size:13px;font-variant-numeric:tabular-nums;--ink:#1d3150}
p{margin:4px 0;line-height:1.65}b,strong{color:var(--ink)}a{color:#1f4f8f;text-decoration:none}a:hover{text-decoration:underline}button{font:inherit;cursor:pointer}
.overview{display:grid;grid-template-columns:minmax(220px,5fr) 7fr;gap:36px;align-items:center;background:white;border:1px solid #dfe7f0;border-radius:12px;padding:20px 24px;margin-bottom:18px}
.verdict{font-size:18px;line-height:1.55;color:var(--ink);font-weight:600;margin:0}
.funnel{list-style:none;margin:0;padding:0;display:grid;gap:5px}
.funnel li{display:grid;grid-template-columns:84px 1fr 42px 74px;gap:12px;align-items:center}
.bar{height:12px;background:#f0f4f9;border-radius:3px}.bar i{display:block;height:100%;background:#5b7fd8;border-radius:3px}
.funnel b{text-align:right;font-size:14px}.funnel small{color:#7b8a9d}
.tabs{display:grid;grid-template-columns:repeat(6,1fr);gap:8px}
.tabs button{display:flex;align-items:baseline;justify-content:space-between;gap:6px;padding:12px 15px;border:1px solid #dce4ee;border-radius:9px;background:white;color:var(--ink);font-weight:600}
.tabs strong{font-size:20px;color:var(--tone)}.tabs .good{--tone:#07765e;--tint:#e8f7f1}.tabs .blue{--tone:#325ac2;--tint:#edf3ff}.tabs .warn{--tone:#99600c;--tint:#fff6e3}.tabs .mute{--tone:#627189;--tint:#eef2f7}
.tabs button:hover,.tabs button[aria-selected=true]{border-color:var(--tone);background:var(--tint)}
.bar-line{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:14px 0}.bar-line p{flex:1;min-width:220px;font-size:14px}
.reasons{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px}.reasons button{border:1px solid #d5deea;background:white;border-radius:99px;padding:5px 13px;color:#455975}.reasons button[aria-pressed=true]{background:#325ac2;border-color:#325ac2;color:white}
.gaps{background:#f8f5ec;border-radius:12px;padding:16px 20px;margin-bottom:16px}.gaps h2{font-size:15px;color:var(--ink);margin:0}
.gaps ul{list-style:none;margin:12px 0 0;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(235px,1fr));gap:10px 24px}.gaps li span{display:block;font-size:12px}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(310px,1fr));gap:16px;align-items:stretch}
article{display:flex;flex-direction:column;gap:9px;background:white;border:1px solid #dfe7f0;border-radius:12px;padding:16px}
.tag{font-size:12px;line-height:1.6}.tag b{display:block;font-size:14px}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:10px}figure{margin:0;min-width:0}figcaption{font-size:12px;text-align:center;margin-top:5px;color:var(--ink)}
.pair :deep(.thumbnail-button),.pair :deep(.thumb-empty),.none{width:100%;height:150px;border:1px solid #e6ebf2;border-radius:8px;overflow:hidden;background:white}
.none{display:grid;place-items:center;text-align:center;background:#f5f7fa;color:#6c7b8f;line-height:1.6}.faded :deep(img){opacity:.5}
.title{font-weight:600;line-height:1.5;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.meta{margin:0;font-size:12px}
.profit{display:flex;align-items:center;gap:14px;font-size:12px;line-height:1.6}.profit strong{font-size:25px;color:#07765e}.profit.bad strong{color:#b34533}
.why{background:#f6f8fb;border-radius:8px;padding:10px 13px;font-size:12px}.why ul{margin:7px 0 0;padding:0;list-style:none;display:grid;gap:4px}.why li a{margin-right:8px}.note{border-top:1px solid #e1e8f0;padding-top:6px;margin-top:8px}
.days{display:flex;align-items:center;gap:5px;flex-wrap:wrap}.days span{width:20px;height:7px;border-radius:3px;background:#e0e7f0}.days .on{background:#325ac2}.days small{margin-left:6px}
.advice{display:flex;gap:8px;align-items:flex-start}.advice .el-tag{flex:none}
.next{display:flex;gap:6px;align-items:flex-start;color:var(--ink);font-weight:600}.next .el-icon{margin-top:4px;color:#325ac2;flex:none}.next.big{font-size:16px;margin-bottom:12px}
.others{display:flex;align-items:center;gap:7px;font-size:12px}.others button{padding:0;width:44px;height:44px;border:1px solid #dce4ee;border-radius:6px;background:white;overflow:hidden}.others button[aria-pressed=true]{outline:2px solid #325ac2}.others img{width:100%;height:100%;object-fit:contain}
article footer{display:flex;align-items:center;gap:8px;margin-top:auto;padding-top:5px;flex-wrap:wrap}article footer .el-button{margin:0}article footer .is-link{margin-left:auto}
.foot{display:flex;align-items:center;justify-content:space-between;margin-top:16px;gap:12px;flex-wrap:wrap}
.detail h3{font-size:14px;color:var(--ink);margin:24px 0 8px}.detail ul{margin:6px 0;padding-left:18px;line-height:1.75}.detail svg{width:100%;max-width:460px;display:block}
.source{display:flex;gap:16px;border-top:1px solid #e5ebf3;padding:14px 0}.source>div{flex:1;min-width:0}.source :deep(.thumbnail-button),.source :deep(.thumb-empty){width:108px;height:108px;flex:none}
.source p span{display:block}.ok{color:#07765e}.no{color:#b34533}.ask{color:#8a5a10}.faint{font-size:12px}
@media(max-width:1150px){.overview{grid-template-columns:1fr;gap:16px}.tabs{grid-template-columns:repeat(3,1fr)}}
</style>
