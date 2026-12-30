<script setup lang="ts">
import {computed,ref,watch,onMounted,onUnmounted} from 'vue'
import {ElMessage} from 'element-plus'
import {ArrowDown,ArrowUp,Clock} from '@element-plus/icons-vue'
import {team} from '../team'
type Sku={pid:string,state:string,why:string,actor:string,updated:number}
type Rules={enabled:boolean,at:string,every:number,limit:number,source:string,rating:number,reviews:number,low:number|null,high:number|null,widths:number[],fixed:string[]}
const widths=[24,30,36,48,60,72]
const rules=ref<Rules>({enabled:false,at:'09:00',every:1,limit:12,source:'watch',rating:0,reviews:0,low:null,high:null,widths:[],fixed:[]})
const skus=ref<Sku[]>([]),note=ref(''),synced=ref(0),hourly=ref(6),alarm=ref('')
const loaded=ref(false),busy=ref(false),open=ref(false),records=ref(false),text=ref(''),error=ref('')
const match=ref<{total:number,count:number}|null>(null)
const stamp=(t:number)=>new Date(t*1000).toLocaleString('zh-CN',{hour12:false})
// Mac 每 15 分钟同步一次，超过 40 分钟算失联
const online=computed(()=>!!synced.value&&Date.now()/1000-synced.value<2400)
const waiting=computed(()=>skus.value.filter(s=>['待领取','待采'].includes(s.state)).length)
const names:Record<string,string>={'待领取':'等待 Mac 领取','待采':'Mac 排队中','完成':'已采集','采不到':'采不到'}
const ids=computed(()=>[...new Set(text.value.split(/[\s,，;；、]+/).filter(Boolean).map(x=>/^(?:https:\/\/www\.homedepot\.com\/p\/(?:[^/?#]+\/)?)?(\d{6,12})\/?(?:[?#].*)?$/.exec(x)?.[1]??''))])
const problem=computed(()=>{
  const r=rules.value
  if(ids.value.includes(''))return '指定编号里有无法识别的内容'
  if(ids.value.length>60)return '指定编号最多 60 个'
  if(r.low!=null&&r.high!=null&&r.low>r.high)return '最低价不能高于最高价'
  if(r.source==='none'&&!ids.value.length)return '请填写指定编号'
  if([r.limit,r.rating,r.reviews].some(x=>x==null))return '请填完整采集标准'
  return ''
})
const body=()=>({...rules.value,low:rules.value.low??null,high:rules.value.high??null,fixed:ids.value})
async function refresh(){
  try{
    const data=await team('mac-collect')
    if(!loaded.value){rules.value=data.directed;text.value=data.directed.fixed.join('\n')}
    loaded.value=true
    skus.value=data.skus
    note.value=data.directed_note
    synced.value=data.synced||0
    hourly.value=data.status?.hourly||6
    const s=data.status
    alarm.value=s?.hold?'Mac 已停止：'+s.hold+'，请在 Mac 上处理':s&&s.pause_until>Date.now()/1000?'多次 403，Mac 暂停到 '+stamp(s.pause_until):''
    error.value=''
  }catch(e){error.value=(e as Error).message}
}
async function run(job:()=>Promise<string>){
  busy.value=true
  try{ElMessage.success(await job())}
  catch(e){ElMessage.error((e as Error).message)}
  finally{busy.value=false;await refresh()}
}
const save=()=>run(async()=>{await team('mac-collect/directed',body());return '定向采集设置已保存'})
const start=()=>run(async()=>{
  const r=await team('mac-collect/run',body())
  return '已下单 '+r.added+' 个'+(r.skipped?'，'+r.skipped+' 个已在排队':'')
})
const cancel=(pid:string)=>run(async()=>{await team('mac-collect/cancel',{pid});return '已撤回 '+pid})
// 展开标准时才计算符合数量，改动停顿后再请求
let delay:ReturnType<typeof setTimeout>,turn=0
watch([rules,text,open],()=>{
  clearTimeout(delay)
  const mine=++turn
  match.value=null
  if(!open.value||!loaded.value||problem.value)return
  delay=setTimeout(async()=>{
    try{const r=await team('mac-collect/preview',body());if(mine===turn)match.value=r}catch{}
  },500)
},{deep:true})
let timer:ReturnType<typeof setInterval>
onMounted(()=>{refresh();timer=setInterval(refresh,15000)})
onUnmounted(()=>{clearInterval(timer);clearTimeout(delay)})
</script>
<template>
  <div class="directed">
    <div class="bar">
      <el-switch v-model="rules.enabled" active-text="Mac 定向采集"/>
      <el-icon><Clock/></el-icon>
      <el-time-picker v-model="rules.at" aria-label="定向采集时间" format="HH:mm" value-format="HH:mm" :clearable="false" :disabled="!rules.enabled"/>
      <el-select v-model="rules.every" aria-label="采集频率" :disabled="!rules.enabled">
        <el-option v-for="[n,t] in ([[1,'每天'],[2,'每 2 天'],[3,'每 3 天'],[7,'每 7 天']] as [number,string][])" :key="n" :value="n" :label="t"/>
      </el-select>
      <small>{{error||alarm||(online?note||'Mac 同步正常':synced?'Mac 同步中断，上次 '+stamp(synced):'等待 Mac 首次同步')}}</small>
      <el-button link type="primary" @click="records=true">采集队列{{waiting?' · 待采 '+waiting:''}}</el-button>
      <el-button :aria-expanded="open" @click="open=!open">{{open?'收起标准':'采集标准'}}<el-icon class="el-icon--right"><component :is="open?ArrowUp:ArrowDown"/></el-icon></el-button>
      <el-button type="primary" :disabled="busy||!loaded||!!problem" :title="problem" @click="save">保存设置</el-button>
    </div>
    <div v-if="open" class="panel">
      <div class="groups">
        <section>
          <h4>采集对象</h4>
          <el-radio-group v-model="rules.source" aria-label="采集对象">
            <el-radio value="watch">重点监测列表</el-radio><el-radio value="catalog">全部已采商品</el-radio><el-radio value="none">只采指定编号</el-radio>
          </el-radio-group>
          <div class="field"><span>每次最多（件）</span><el-input-number v-model="rules.limit" aria-label="每次最多件数" :min="1" :max="60" :precision="0" controls-position="right"/></div>
        </section>
        <section :class="{off:rules.source==='none'}">
          <h4>评分与价格</h4>
          <div class="field"><span>最低评分</span><el-input-number v-model="rules.rating" aria-label="最低评分" :min="0" :max="5" :step="0.1" controls-position="right" :disabled="rules.source==='none'"/></div>
          <div class="field"><span>最少评论</span><el-input-number v-model="rules.reviews" aria-label="最少评论" :min="0" :precision="0" controls-position="right" :disabled="rules.source==='none'"/></div>
          <div class="field"><span>价格 ($)</span><span class="range"><el-input-number v-model="rules.low" aria-label="最低价" :min="0" :controls="false" placeholder="不限" :disabled="rules.source==='none'"/> – <el-input-number v-model="rules.high" aria-label="最高价" :min="0" :controls="false" placeholder="不限" :disabled="rules.source==='none'"/></span></div>
        </section>
        <section :class="{off:rules.source==='none'}">
          <h4>宽度</h4>
          <el-checkbox-group v-model="rules.widths" aria-label="宽度" :disabled="rules.source==='none'"><el-checkbox v-for="n in widths" :key="n" :value="n">{{n}} 英寸</el-checkbox></el-checkbox-group>
          <small>不选表示不限宽度</small>
        </section>
        <section>
          <h4>指定编号</h4>
          <el-input v-model="text" type="textarea" :rows="4" aria-label="指定 HD 商品编号" placeholder="HD 商品编号或网址，每行一个。每次优先采，不受左侧标准限制"/>
        </section>
      </div>
      <div class="foot">
        <span v-if="problem" class="warn">{{problem}}</span>
        <span v-else-if="match">符合 {{match.total}} 件，本次采 {{match.count}} 件，最快约 {{Math.max(1,Math.ceil(match.count/hourly))}} 小时采完</span>
        <span v-else>正在计算符合数量…</span>
        <el-button :disabled="busy||!loaded||!!problem||!match?.count" @click="start">立即采一次</el-button>
      </div>
      <small>久未定向采集的商品优先。Mac 每 15 分钟领取一次，先采定向商品，再做尺寸轮换，合计每小时最多 {{hourly}} 页。启用时如已过当天时间，会在下次同步时补采。</small>
    </div>
    <el-dialog v-model="records" append-to-body title="Mac 定向采集队列" width="min(760px,95vw)">
      <el-table :data="skus" max-height="55vh" empty-text="暂无定向任务">
        <el-table-column label="商品编号" min-width="110"><template #default="{row}"><a :href="'https://www.homedepot.com/p/'+row.pid" target="_blank" rel="noopener noreferrer">{{row.pid}}</a></template></el-table-column>
        <el-table-column label="状态" min-width="150"><template #default="{row}">
          <el-tag size="small" :type="row.state==='完成'?'success':row.state==='采不到'?'danger':'info'">{{names[row.state]||row.state}}</el-tag> <small>{{row.why}}</small></template></el-table-column>
        <el-table-column label="来源" prop="actor" min-width="90"/>
        <el-table-column label="更新时间" min-width="165"><template #default="{row}">{{stamp(row.updated)}}</template></el-table-column>
        <el-table-column width="70" align="right"><template #default="{row}"><el-button v-if="row.state==='待领取'" link type="primary" :disabled="busy" @click="cancel(row.pid)">撤回</el-button></template></el-table-column>
      </el-table>
      <small>商品数据在「采集任务 → 采集记录」和商品库查看。</small>
    </el-dialog>
  </div>
</template>
<style scoped>
.directed{border-bottom:1px solid #e5ebf3;margin-bottom:18px;padding-bottom:16px}
.bar,.field,.foot{display:flex;align-items:center;gap:9px}
.bar,.foot{flex-wrap:wrap}
.bar :deep(.el-date-editor){width:110px}
.bar .el-select{width:100px}
.bar .el-button{margin:0}
small{color:#64748b;line-height:1.7}
.bar small{margin-right:auto}
.panel{background:#f5f8fd;padding:16px;margin-top:14px;border-radius:8px}
.groups{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,250px),1fr));gap:14px}
.groups section{background:white;padding:16px;border:1px solid #dfe7f0;border-radius:10px}
.off h4{opacity:.5}
h4{margin:0 0 12px;color:#183b65;font-size:15px}
.field{justify-content:space-between;margin-top:12px;color:#40536b}
.field .el-input-number{width:116px;flex-shrink:0}
.range{white-space:nowrap}.field .range .el-input-number{width:70px}
.foot{justify-content:space-between;margin:14px 0 8px;color:#40536b}
.warn{color:#91501a}
</style>
