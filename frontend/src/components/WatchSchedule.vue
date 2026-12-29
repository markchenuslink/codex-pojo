<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowDown, ArrowUp, Clock } from '@element-plus/icons-vue'
const rules=defineModel<Record<string,any>>({required:true})
const props=defineProps<{busy:boolean,hd?:boolean,hot?:boolean}>()
defineEmits<{save:[]}>()
const open=ref(false)
type Field={key:string,label:string,min?:number,max?:number,step?:number,integer?:boolean}
const groups:{title:string,fields:Field[]}[]=[
  {title:'评分与评论',fields:[
    {key:'rating',label:'最低评分',max:5,step:0.1},
    {key:'reviews',label:'最少评论',integer:true},
    {key:'growth',label:'近 7 天新增评论 ≥',integer:true},
    {key:'pace',label:'日均新增评论 ≥',max:1000,step:0.1},
  ]},
  {title:'价格与竞争',fields:[
    {key:'swing',label:'价格波动 ≤ (%)',max:500},
    {key:'daily_limit',label:'单日涨跌幅 ≤ (%)',max:500},
    {key:'min_peers',label:'最少可比款',min:3,max:500,integer:true},
    {key:'max_similar',label:'最多相似款',max:500,integer:true},
  ]},
  {title:'定品与补查',fields:[
    {key:'decide_days',label:'定品观察天数',min:7,max:30,integer:true},
    {key:'min_stock',label:'云仓库存 ≥',max:100000,integer:true},
    {key:'detail_limit',label:'每天补查详情 ≤',max:200,integer:true},
  ]},
  {title:'新品入围',fields:[
    {key:'new_reviews',label:'新品最少评论',min:1,max:1000,integer:true},
    {key:'new_slots',label:'新品每次入围 ≤',max:200,integer:true},
  ]},
]
const visibleGroups=computed(()=>groups.map(group=>({
  ...group,fields:group.fields.filter(f=>f.key!=='detail_limit'||!props.hd||!props.hot)
})))
const digits=(n:number)=>String(n).padStart(2,'0')
function setTime(index:number,value:string){
  const parts=rules.value.at.split(':')
  parts[index]=value
  rules.value.at=parts.join(':')
}
</script>
<template>
  <div class="schedule">
    <div class="bar">
      <el-switch v-model="rules.enabled" active-text="每日监测"/>
      <el-icon><Clock/></el-icon>
      <template v-for="(unit,i) in ['时','分']" :key="unit">
        <el-select :model-value="rules.at.split(':')[i]" :aria-label="'监测'+unit" :disabled="!rules.enabled" @change="setTime(i,$event)">
          <el-option v-for="n in (i?60:24)" :key="n" :value="digits(n-1)"/>
        </el-select>{{unit}}
      </template>
      <small>本机时间</small>
      <el-button :aria-expanded="open" @click="open=!open">{{open?'收起条件':'入库条件'}}<el-icon class="el-icon--right"><component :is="open?ArrowUp:ArrowDown"/></el-icon></el-button>
      <el-button type="primary" :disabled="busy||visibleGroups.some(g=>g.fields.some(f=>rules[f.key]==null))" @click="$emit('save')">保存设置</el-button>
    </div>
    <div v-if="open" class="panel">
      <div class="intro">近 7 天至少 5 天有效才初筛。定品还需评估利润、库存和竞争，上架由人工确认。</div>
      <div class="groups">
        <section v-for="group in visibleGroups" :key="group.title">
          <h4>{{group.title}}</h4>
          <div v-for="f in group.fields" :key="f.key" class="field">
            <span>{{f.label}}</span>
            <el-input-number v-model="rules[f.key]" controls-position="right" :aria-label="f.label" :min="f.min??0" :max="f.max" :step="f.step??1" :precision="f.integer?0:undefined"/>
          </div>
        </section>
      </div>
      <details><summary>查看采集规则与受限处理</summary>
      <small>{{hot?'每天读热门榜（'+(hd?'4 星以上':'第三方卖家')+'，全部及 24/30/36 英寸），自动加入评分和评论达标的非自有品牌款，同款只留一个。近期新出现、评论在增长的商品走新品通道。':'每天读一次详情。'}}评分只作门槛，不要求上涨，但不能下跌。{{hd && hot?'按待测名单逐款补查，不设每日详情数量上限。缺少数据时重试一次，仍失败则跳过该商品。':'详情额度从每天 40 页开始，跑满且没有受限就逐日增加，受限则减半。'}}遇到 403、429 或验证时，系统暂停访问该站点。</small></details>
    </div>
  </div>
</template>
<style scoped>
.schedule{border-bottom:1px solid #e5ebf3;margin-bottom:18px;padding-bottom:16px}
.bar,.field{display:flex;align-items:center;gap:9px}
.bar{flex-wrap:wrap}
.bar .el-select{width:78px}
.bar .el-button{margin:0}
small{color:#64748b;line-height:1.7}
.bar small{margin-right:auto}
.panel{background:#f5f8fd;padding:16px;margin-top:14px;border-radius:8px}
.intro{line-height:1.7;color:#415673}
.groups{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,284px),1fr));gap:14px;margin:14px 0}
.groups section{background:white;padding:16px;border:1px solid #dfe7f0;border-radius:10px}
h4{margin:0 0 14px;color:#183b65;font-size:15px}
.field{justify-content:space-between;margin-top:12px;flex-wrap:wrap;color:#40536b}
.field .el-input-number{width:116px;flex-shrink:0}
summary{cursor:pointer;color:#315fa8;font-size:13px}
details[open] summary{margin-bottom:8px}
</style>
