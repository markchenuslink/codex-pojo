<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'
import { user } from '../team'
import ProductThumbnail from './ProductThumbnail.vue'

const isAdmin=computed(()=>!user.value||user.value.role==='admin')
const viewer=computed(()=>user.value?.role==='viewer')
const names:Record<string,string>={hd:'Home Depot',lowes:'Lowe’s'}
const view=ref<any>(null), advice=ref<any[]>([]), leads=ref<any[]>([]), error=ref(''), busy=ref(false)
const tab=ref('投入建议'), status=ref('待确认'), leadState=ref('无货源'), leadPage=ref(1), query=ref('')
const money=(n:any)=>n==null?'—':(n<0?'−$':'$')+Math.abs(Number(n)).toFixed(2)
const fail=(e:any)=>{const d=e.response?.data?.detail;ElMessage.error(typeof d==='string'?d:d?'请检查填写内容':'请求失败，请检查后端服务')}

let timer=0, version=0
async function load(){
  const current=++version
  try{
    const {data}=await api.get('/agent/overview',{timeout:60000})
    if(current!==version)return
    view.value=data
    error.value=''
    if(tab.value==='投入建议')advice.value=(await api.get('/agent/advice')).data
    if(tab.value==='找货源')leads.value=(await api.get('/agent/leads',{timeout:60000})).data
  }catch(e:any){if(current===version)error.value=e.response?.status===404?'后端版本较旧，请重启后端服务。':'读取失败，请检查后端服务。'}
}
async function act(run:()=>Promise<any>,done=''){
  busy.value=true
  try{await run();if(done)ElMessage.success(done);await load();return true}catch(e){fail(e);return false}finally{busy.value=false}
}
const run=(step='')=>act(()=>api.post('/agent/run',null,{params:{step}}),step?'已开始执行这一步':'已开始执行今日计划')
const decide=(r:any,to:string)=>act(()=>api.post('/agent/decide',{platform:r.platform,category:r.category,pid:r.pid,sku:r.sku,status:to}),to==='待确认'?'已撤回':'已'+to)

const tones:Record<string,any>={'投入':'success','小批试销':'primary','观望':'warning','放弃':'info'}
const stepTone:Record<string,string>={'完成':'good','进行中':'live','失败':'bad','部分完成':'warn','跳过':'warn','已停止':'warn'}
const fixes:Record<string,string>={sync:'同步库存',collect:'继续采集',drop:'查看名单',costs:'确认费用',review:'去找货源'}
function fix(action:string){
  if(action==='sync'||action==='collect')run(action)
  else if(action==='costs')open('费用参数')
  else if(action==='review')open('找货源')
  else if(action==='drop')open('运行情况')
}
const shownAdvice=computed(()=>advice.value.filter(r=>status.value==='全部'||r.status===status.value))
const states=['无货源','待核图','无利润','库存不足','规格不足']
const shownLeads=computed(()=>leads.value.filter(r=>r.state===leadState.value&&(r.id+' '+r.title).toLowerCase().includes(query.value.trim().toLowerCase())).sort((a,b)=>(b.reviews??0)-(a.reviews??0)))
function open(name:string){
  tab.value=name
  if(name==='费用参数')loadCosts()
  load()
}

const skuInput=ref<Record<string,string>>({})
async function assign(r:any,sku:string,verdict:string){
  if(!sku?.trim())return
  if(await act(()=>api.post('/agent/verdict',{platform:r.platform,pid:r.id,sku:sku.trim(),verdict}),'已记录，下次匹配时生效'))skuInput.value[r.id]=''
}

const setup=ref(false), cfg=ref<any>({})
function openSetup(){cfg.value={...view.value.config};setup.value=true}
async function saveSetup(){if(await act(()=>api.put('/agent/config',cfg.value),cfg.value.enabled?'已启用每日计划':'已保存'))setup.value=false}

const categories=computed<string[]>(()=>Array.from(new Set<string>((view.value?.sources??[]).map((s:any)=>s.category))))
const costCategory=ref('Bathroom Vanities'), costs=ref<any>(null)
async function loadCosts(){try{costs.value=(await api.get('/agent/costs',{params:{category:costCategory.value}})).data}catch(e){fail(e)}}
const costFields=[['commission','平台扣点','%'],['returns','退货破损','%'],['discount','比竞品低卖','%'],['other','每单其他费用','$'],['freight','默认大件运费','$'],['min_profit','单件最低利润','$'],['min_margin','最低利润率','%']]
const saveCosts=()=>act(()=>api.put('/agent/costs',{...costs.value,confirmed:true,freight_tiers:costs.value.freight_tiers.filter((t:any)=>t[0]>0&&t[1]!=null)},{params:{category:costCategory.value}}),'已确认费用，利润会重新计算').then(ok=>{if(ok)loadCosts()})

async function importSales(file:File){
  const lines=(await file.text()).replace(/^\uFEFF/,'').split(/\r?\n/).filter(x=>x.trim())
  const heads=(lines.shift()??'').split(',').map(x=>x.trim())
  if(!['day','sku','units'].every(k=>heads.includes(k))){ElMessage.error('首行需包含 day、sku、units');return}
  const rows=lines.map(line=>{
    const cells=line.split(','),row:any={}
    heads.forEach((h,i)=>{const v=cells[i]?.trim();if(v&&['day','sku','units','revenue','returns'].includes(h))row[h]=['day','sku'].includes(h)?v:Number(v)})
    return row
  })
  act(()=>api.post('/agent/sales',rows),'已导入 '+rows.length+' 行销量')
}
function pickFile(e:Event){const input=e.target as HTMLInputElement;if(input.files?.[0])importSales(input.files[0]);input.value=''}

onMounted(()=>{load();timer=window.setInterval(()=>{if(!busy.value)load()},15000)})
onUnmounted(()=>{version++;window.clearInterval(timer)})
</script>
<template>
<div class="agent">
  <div class="headline">
    <div><h1>AI 督导</h1><p v-if="view">{{view.config.enabled?'每天 '+view.config.at+' 自动执行':'每日计划未启用'}}　·　{{view.provider?'AI '+view.provider:'本机没有可用的 AI 命令'}}　·　今日 AI {{view.ai_used}} / {{view.config.ai_limit}} 次</p></div>
    <div v-if="view&&isAdmin" class="line">
      <el-button @click="openSetup">计划设置</el-button>
      <el-button v-if="view.running" :disabled="busy" @click="act(()=>api.post('/agent/stop'),'当前这一步做完即停')">停止</el-button>
      <el-button v-else type="primary" :disabled="busy" @click="run()">执行今日计划</el-button>
    </div>
  </div>
  <el-alert v-if="error" type="error" :title="error" :closable="false" style="margin-bottom:14px"/>
  <template v-if="view">
    <section v-if="view.report" class="box report">
      <h2>{{view.report.day===view.day?'今日日报':view.report.day+' 日报'}}<small>{{view.report.source==='AI'?'AI 撰写':'规则生成'}} · {{view.report.at.slice(11,16)}}</small></h2>
      <p class="lead">{{view.report.summary}}</p>
      <div class="columns">
        <div v-for="[key,title] in [['todo','需要你处理'],['risks','风险'],['tomorrow','明天重点']]" v-show="view.report[key!]?.length" :key="key">
          <b>{{title}}</b><ul><li v-for="x in view.report[key!]" :key="x">{{x}}</li></ul>
        </div>
      </div>
    </section>
    <div class="split">
      <section class="box">
        <h2>今日计划</h2>
        <ol class="steps">
          <li v-for="s in view.steps" :key="s.key" :class="stepTone[s.state]">
            <span class="dot"/>
            <div><b>{{s.name}}</b><span class="state">{{s.state}}{{s.at&&s.state!=='进行中'?' '+s.at:''}}</span><p v-if="s.message">{{s.message}}</p></div>
            <el-button v-if="isAdmin&&!view.running" link type="primary" :disabled="busy" @click="run(s.key)">单独执行</el-button>
          </li>
        </ol>
      </section>
      <section class="box">
        <h2>发现的问题<small>{{view.issues.length}} 项</small></h2>
        <ul class="issues">
          <li v-for="x in view.issues" :key="x.text"><el-tag size="small" :type="x.level==='严重'?'danger':'warning'">{{x.level}}</el-tag><span>{{x.text}}</span>
            <el-button v-if="fixes[x.action]&&(isAdmin||!['sync','collect'].includes(x.action))" link type="primary" :disabled="busy||view.running&&['sync','collect'].includes(x.action)" @click="fix(x.action)">{{fixes[x.action]}}</el-button></li>
        </ul>
        <p v-if="!view.issues.length">没有发现问题。</p>
      </section>
    </div>
    <section class="box">
      <el-tabs :model-value="tab" @tab-change="open(String($event))">
        <el-tab-pane v-for="t in ['投入建议','找货源','运行情况','费用参数','销量回流']" :key="t" :name="t" :label="t"/>
      </el-tabs>

      <template v-if="tab==='投入建议'">
        <div class="line top"><el-radio-group v-model="status" size="small"><el-radio-button v-for="s in ['待确认','采纳','否决','全部']" :key="s" :value="s">{{s}} {{s==='全部'?advice.length:advice.filter(r=>r.status===s).length}}</el-radio-button></el-radio-group>
          <p>利润、库存和趋势由规则计算，AI 只能给出相同或更保守的结论。采纳后再安排上架。</p></div>
        <article v-for="r in shownAdvice" :key="r.platform+r.category+r.pid+r.sku">
          <div class="pics"><ProductThumbnail :src="r.body.item.image" :alt="r.body.item.title"/><ProductThumbnail :src="r.body.offer.image_url" :alt="r.body.offer.name"/></div>
          <div class="body">
            <div class="line"><el-tag :type="tones[r.decision]" effect="dark">{{r.decision}}</el-tag><b class="title">{{r.body.headline}}</b></div>
            <p><a :href="r.body.item.url" target="_blank" rel="noopener">{{names[r.platform]}} · {{r.body.item.title}} ↗</a></p>
            <p>货源 <b>{{r.sku}}</b> · {{r.body.offer.name}}</p>
            <el-alert v-if="r.current&&r.current!=='可做'" type="warning" :closable="false" :title="'这条建议写于 '+r.day+'，目前状态已变为“'+r.current+'”'"/>
            <div class="columns">
              <div><b>理由</b><ul><li v-for="x in r.body.reasons" :key="x">{{x}}</li></ul></div>
              <div v-if="r.body.risks.length"><b>风险</b><ul><li v-for="x in r.body.risks" :key="x">{{x}}</li></ul></div>
              <div v-if="r.body.plan"><b>下一步</b><p>{{r.body.plan}}</p></div>
            </div>
            <p v-if="r.body.unverified.length" class="bad">以下金额在数据里找不到出处，请核对：{{r.body.unverified.map((x:string)=>'$'+x).join('、')}}</p>
          </div>
          <div class="side-info">
            <span>单件利润{{r.body.facts.单件利润.estimated?'（估算）':''}}</span><strong :class="{bad:!r.body.facts.单件利润.viable}">{{money(r.body.facts.单件利润.profit)}}</strong>
            <span>售价 {{money(r.body.item.price)}} · 货价 {{money(r.body.offer.cost)}} · 库存 {{r.body.offer.stock}}</span>
            <div v-if="!viewer" class="line">
              <template v-if="r.status==='待确认'"><el-button type="primary" size="small" :disabled="busy" @click="decide(r,'采纳')">采纳</el-button><el-button size="small" :disabled="busy" @click="decide(r,'否决')">否决</el-button></template>
              <template v-else><el-tag :type="r.status==='采纳'?'success':'info'">已{{r.status}}</el-tag><el-button link :disabled="busy" @click="decide(r,'待确认')">撤回</el-button></template>
            </div>
          </div>
        </article>
        <el-empty v-if="!shownAdvice.length" :description="advice.length?'没有这个状态的建议':'还没有投入建议。执行今日计划后，有货源且有利润的商品会出现在这里。'"/>
      </template>

      <template v-else-if="tab==='找货源'">
        <div class="line top"><el-radio-group v-model="leadState" size="small" @change="leadPage=1"><el-radio-button v-for="s in states" :key="s" :value="s">{{s}} {{leads.filter(r=>r.state===s).length}}</el-radio-button></el-radio-group>
          <el-input v-model="query" clearable placeholder="搜索标题或编号" style="width:210px" @input="leadPage=1"/></div>
        <el-table :data="shownLeads.slice((leadPage-1)*15,leadPage*15)" empty-text="没有这类商品">
          <el-table-column label="平台热款" min-width="300"><template #default="{row}"><div class="product"><ProductThumbnail :src="row.image" :alt="row.title"/><div><a :href="row.url" target="_blank" rel="noopener">{{row.title}}</a><small>{{names[row.platform]}} · {{row.category}} · #{{row.id}}</small></div></div></template></el-table-column>
          <el-table-column label="售价" width="95"><template #default="{row}">{{money(row.price)}}</template></el-table-column>
          <el-table-column label="评分 / 评论" width="110"><template #default="{row}">{{row.rating??'—'}} / {{row.reviews??'—'}}</template></el-table-column>
          <el-table-column label="AI 与人工判断" min-width="250"><template #default="{row}">
            <p v-if="row.note">{{row.note}}</p>
            <p v-for="v in row.verdicts" :key="v.sku"><b>{{v.sku}}</b> {{v.source}}：{{v.verdict}}。{{v.reason}}</p>
            <span v-if="!row.note&&!row.verdicts.length">等待 AI 处理</span></template></el-table-column>
          <el-table-column v-if="!viewer" label="指定货源" width="230"><template #default="{row}"><div class="line"><el-input v-model="skuInput[row.id]" size="small" placeholder="云仓 SKU" :aria-label="'为 '+row.id+' 指定云仓 SKU'" style="width:120px"/><el-button size="small" :disabled="busy||!skuInput[row.id]?.trim()" @click="assign(row,skuInput[row.id]!,'同款')">设为同款</el-button></div></template></el-table-column>
        </el-table>
        <el-pagination v-if="shownLeads.length>15" v-model:current-page="leadPage" :page-size="15" :total="shownLeads.length" layout="total,prev,pager,next"/>
      </template>

      <template v-else-if="tab==='运行情况'">
        <el-table :data="view.sources" empty-text="还没有类目">
          <el-table-column label="类目" min-width="190"><template #default="{row}"><b>{{row.category}}</b><small>{{names[row.platform]}}</small></template></el-table-column>
          <el-table-column label="已采商品" prop="listings" width="100"/>
          <el-table-column label="今日有效 / 可推进 / 监测" width="190"><template #default="{row}">{{row.measured}} / {{row.workable}} / {{row.members}}</template></el-table-column>
          <el-table-column label="观察阶段" min-width="190"><template #default="{row}">{{Object.entries(row.stages).map(([k,v])=>k+' '+v).join('、')||'—'}}</template></el-table-column>
          <el-table-column label="货源状态" min-width="210"><template #default="{row}">{{Object.entries(row.states).map(([k,v])=>k+' '+v).join('、')||'—'}}</template></el-table-column>
          <el-table-column label="选品库" prop="picks" width="85"/>
          <el-table-column type="expand"><template #default="{row}"><div class="detail"><p v-if="row.job">最近列表采集：{{row.job.state}}，{{row.job.count}} / {{row.job.quantity}} 件。{{row.job.message}}</p><p v-if="row.message">监测：{{row.message}}</p>
            <template v-if="row.drop.length"><b>观察满期但增长太慢，建议在重点监测中移出</b><p v-for="x in row.drop" :key="x.id">#{{x.id}} {{x.title}}：{{x.reason}}</p></template></div></template></el-table-column>
        </el-table>
        <p>详情额度　<template v-for="(b,k) in view.budget" :key="k">{{names[k]}} 今日 {{b.used}} / {{b.quota}} 页{{b.blocked?'，今天受限 '+b.blocked+' 次':''}}　　</template>跑满且没有受限，第二天加 20 页；受限则减半。</p>
        <h3>执行记录</h3>
        <el-table :data="view.runs" max-height="300" empty-text="还没有执行记录"><el-table-column label="时间" width="165"><template #default="{row}">{{row.at.replace('T',' ')}}</template></el-table-column><el-table-column prop="kind" label="步骤" width="165"/><el-table-column prop="state" label="状态" width="95"/><el-table-column prop="message" label="结果"/></el-table>
      </template>

      <template v-else-if="tab==='费用参数'&&costs">
        <div class="line top"><el-select v-model="costCategory" aria-label="费用类目" style="width:230px" @change="loadCosts"><el-option v-for="x in categories" :key="x" :value="x"/></el-select>
          <el-tag :type="costs.confirmed?'success':'warning'">{{costs.confirmed?'已确认':'默认估算，尚未确认'}}</el-tag></div>
        <p>单件利润 ＝ 售价 − 货价 − 大件运费 − 平台扣点 − 退货破损 − 其他。确认前 AI 不会给出“投入”结论。</p>
        <div class="form">
          <label v-for="[key,label,unit] in costFields" :key="key">{{label}}（{{unit}}）<el-input-number v-model="costs[key!]" :aria-label="label" :min="0" :disabled="!isAdmin" controls-position="right"/></label>
        </div>
        <b>按宽度的运费</b>
        <div v-for="(t,i) in costs.freight_tiers" :key="i" class="line tier">不超过 <el-input-number v-model="t[0]" :min="0" :controls="false" aria-label="宽度上限"/> 英寸，运费 $ <el-input-number v-model="t[1]" :min="0" :controls="false" aria-label="运费"/><el-button v-if="isAdmin" link type="danger" @click="costs.freight_tiers.splice(i,1)">删除</el-button></div>
        <div v-if="isAdmin" class="line" style="margin-top:14px"><el-button @click="costs.freight_tiers.push([0,0])">添加宽度档</el-button><el-button type="primary" :disabled="busy" @click="saveCosts">保存并确认</el-button></div>
      </template>

      <template v-else-if="tab==='销量回流'">
        <p>导入上架后的真实销量，用来核对退货率假设和选品准不准。CSV 首行为 <code>day,sku,units,revenue,returns</code>，日期写成 2026-01-31，SKU 用云仓 SKU。同一天同一 SKU 重复导入会覆盖。</p>
        <div class="cards"><div>有销量的 SKU<strong>{{view.sales.skus}}</strong></div><div>销量<strong>{{view.sales.units}}</strong></div><div>销售额<strong>{{money(view.sales.revenue)}}</strong></div><div>实际退货率<strong>{{view.sales.return_rate==null?'—':view.sales.return_rate+'%'}}</strong></div></div>
        <p v-for="x in view.sales.adopted" :key="x.decision">采纳的“{{x.decision}}”建议 {{x.n}} 个，累计售出 {{x.units??0}} 件</p>
        <label v-if="isAdmin" class="upload">选择 CSV 文件<input type="file" accept=".csv,text/csv" @change="pickFile"/></label>
      </template>
    </section>
  </template>
  <el-dialog v-model="setup" title="计划设置" width="min(520px,94vw)">
    <div class="form single">
      <label>每天自动执行<el-switch v-model="cfg.enabled"/></label>
      <label>开始时间<input v-model="cfg.at" type="time"/></label>
      <label>使用的 AI<el-select v-model="cfg.provider" style="width:190px"><el-option value="auto" label="自动选择"/><el-option value="claude" label="Claude Code"/><el-option value="codex" label="Codex"/></el-select></label>
      <label>模型（留空用默认）<el-input v-model="cfg.model" style="width:190px"/></label>
      <label>每天 AI 次数上限<el-input-number v-model="cfg.ai_limit" :min="0" :max="500" :precision="0"/></label>
    </div>
    <p>使用后端电脑上已登录的 AI 命令，不需要填写密钥，次数计入该账号的用量。后端电脑需要保持开机，Chrome 和采集扩展保持运行。</p>
    <template #footer><el-button @click="setup=false">取消</el-button><el-button type="primary" :disabled="busy||!cfg.at||cfg.ai_limit==null" @click="saveSetup">保存</el-button></template>
  </el-dialog>
</div>
</template>
<style scoped>
.agent{color:#52657b;font-size:13px;font-variant-numeric:tabular-nums}
.box{background:white;border:1px solid #dfe7f0;border-radius:12px;padding:20px;margin-bottom:14px}
h2{font-size:16px;color:#163865;margin:0 0 14px;display:flex;align-items:baseline;gap:10px}h3{font-size:14px;color:#163865;margin:20px 0 10px}
h2 small{font-weight:400}small{color:#64748b;font-size:12px}
p{line-height:1.7;margin:4px 0}b{color:#20344e}
ul{margin:4px 0;padding-left:18px;line-height:1.75}
a{color:#164887;text-decoration:none}a:hover{text-decoration:underline}
.lead{font-size:15px;color:#20344e;margin-bottom:12px}
.line{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.line .el-button{margin:0}.top{margin-bottom:14px}
.columns{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px 26px;margin-top:8px}
.split{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.steps,.issues{list-style:none;padding:0;margin:0}
.steps li{display:flex;gap:12px;padding:9px 0;align-items:flex-start}.steps li>div{flex:1;min-width:0}
.dot{width:9px;height:9px;border-radius:50%;background:#c3cddb;margin-top:6px;flex:none}
.good .dot{background:#26aa88}.live .dot{background:#4b70f2}.bad .dot{background:#d0513b}.warn .dot{background:#dc9a2b}
.state{margin-left:10px}
.issues li{display:flex;gap:10px;align-items:flex-start;padding:8px 0;line-height:1.6}.issues span:not(.el-tag):not(.el-tag *){flex:1;min-width:0;overflow-wrap:anywhere}
article{display:grid;grid-template-columns:174px minmax(0,1fr) 210px;gap:20px;border-top:1px solid #e5ebf3;padding:20px 0}
.pics{display:flex;gap:8px}.pics :deep(.thumbnail-button),.pics :deep(.thumb-empty){width:83px;height:83px;border:1px solid #e3e9f0;border-radius:8px;overflow:hidden}
.title{font-size:15px;flex:1}
.side-info span{display:block;line-height:1.7}.side-info .el-tag :deep(span){display:inline}.side-info strong{display:block;font-size:22px;color:#07765e;margin:3px 0}.side-info .line{margin-top:12px}
p.bad,strong.bad{color:#b34533}
.product{display:flex;gap:12px;align-items:center}.product :deep(.thumbnail-button),.product :deep(.thumb-empty){flex:none;width:60px;height:64px}
.product small,td small{display:block}
.detail{padding:10px 24px}
.el-pagination{margin-top:14px}
.form{display:grid;grid-template-columns:repeat(auto-fill,minmax(290px,1fr));gap:12px 30px;margin:16px 0}.form.single{grid-template-columns:1fr}
.form label{display:flex;align-items:center;justify-content:space-between;gap:12px}
.tier{margin:9px 0}.tier .el-input-number{width:90px}
input[type=time]{padding:6px;border:1px solid #ccd7e4;border-radius:6px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px;margin:16px 0}.cards strong{display:block;font-size:21px;color:#163865;margin-top:6px}
.upload{display:inline-block;padding:8px 16px;border-radius:5px;background:#4b70f2;color:white;cursor:pointer;margin-top:10px}.upload input{position:absolute;opacity:0;width:1px}
.upload:focus-within{outline:2px solid #163865;outline-offset:2px}
@media(max-width:1150px){.split{grid-template-columns:1fr}article{grid-template-columns:1fr}}
</style>
