<script setup lang="ts">
import ProductThumbnail from './ProductThumbnail.vue'
import { computed, ref } from 'vue'
const props=defineProps<{data:any,library:boolean,platform:string,category:string}>()
const query=ref(''), only=ref(false)
const money=(n:any)=>n==null?'—':'$'+Number(n).toFixed(2)
const pct=(n:any)=>n==null?'—':n+'%'
const signed=(n:any)=>n==null?'—':(n>0?'+':'')+n
function trend(samples:any[]){
  const sorted=[...samples].sort((a,b)=>a.day.localeCompare(b.day))
  return sorted.map((s,i)=>{
    const prev=sorted[i-1]
    const consecutive=prev && Date.parse(s.day)-Date.parse(prev.day)===86400000
    return {...s,change:consecutive?signed(Number(((s.price/prev.price-1)*100).toFixed(2)))+'%':'—'}
  })
}
const match=(text:string)=>text.toLowerCase().includes(query.value.trim().toLowerCase())
const ready=(r:any)=>r.market.pressure==='竞争较低' && r.market.offers.length>0
const custom=props.category!=='Bathroom Vanities'
const sourceKey=props.platform==='Home Depot'?'homedepot':'lowes'
const review=ref<any>(null)
const preview=computed(()=>props.data.items.filter(ready))
function inspect(item:any,offer:any,admission?:any,current?:any){
  const market=admission?.market??item.market
  const samples=admission?Object.entries(admission.samples).map(([day,v])=>Object.assign({day},v)):item.samples
  const {id,title,url,image,price,high,started}=item
  review.value={
    status:'待人工或模型复核，尚未调用 AI',admissionDay:admission?.day??null,
    platform:props.platform,category:props.category,
    [sourceKey]:{id,title,url,image,price,high,started},
    giga:admission?current:offer,
    evidence:{daily:trend(samples),metrics:admission?.metrics??item.metrics,
      competition:market,match:offer,rules:admission?.rules??props.data.rules},
    checks:[
      custom?'核对当前 GIGA 类目、功能、规格、材料、配件和图片，标题相似不能确认同款。':'打开 '+props.platform+' 对应商品详情并按 SKU 调取 GIGA 详情。确认具体变体、宽深高、盆数、安装、台面材质、配件和图片；列出相符、冲突、未知及各自证据。关键规格冲突时不可判为同款。',
      '结合连续五日的评论增长、评分变化和每日价格，检查促销降价或多规格共用评论是否可能解释增长。不能把评论当作销量。',
      '逐个核对同价位竞品的实际配置和售价，判断替代性、差异化和样本覆盖。样本不足时保留不确定性。',
      '核对库存时点、供货价、运费、平台费和售后成本。成本不全时不得推断净利润。'
    ],
    output:'分别回答是否可替代、是否有销售潜力。列出支持证据、反证、来源链接或 SKU、采集日期、缺失项以及建议试销、暂缓或排除的理由。'
  }
}
function download(){
  const url=URL.createObjectURL(new Blob([JSON.stringify(review.value,null,2)],{type:'application/json'}))
  const a=document.createElement('a')
  a.href=url
  a.download=sourceKey+'-'+review.value[sourceKey].id+'-'+review.value.evidence.match.sku+'.json'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(url),1000)
}
const rows=computed(()=>props.data.items.filter((r:any)=>
  (!only.value||ready(r)) && match([r.title,r.id,...r.market.offers.map((p:any)=>p.sku+' '+p.name)].join(' ')))
  .sort((a:any,b:any)=>Number(ready(b))-Number(ready(a))||Number(b.metrics.approved)-Number(a.metrics.approved)||
    (b.metrics.growth_pct??-1)-(a.metrics.growth_pct??-1)||(b.metrics.delta??0)-(a.metrics.delta??0)))
const picks=computed(()=>props.data.library.filter((r:any)=>match([r.sku,r.product?.name,...r.references.map((ref:any)=>ref.item.title)].join(' '))))
</script>
<template>
  <div class="supply">
    <div class="toolbar">
      <b>{{library?'GIGA 选品库':'重点商品与云仓匹配'}} · {{library?picks.length:rows.length}}</b>
      <el-checkbox v-if="!library" v-model="only">仅看竞争较低且有货源</el-checkbox>
      <el-input v-model="query" placeholder="搜索 SKU、标题或竞品" clearable style="width:225px"/>
    </div>
    <p v-if="!library">{{category}} 可匹配云仓商品 {{data.stock}} 件。<template v-if="custom">按标题词、尺寸和颜色比对，排除已知尺寸或颜色不相符的商品。至少两项相符且得分 ≥65，需人工复核。</template><template v-else>按宽度 ±1 英寸、盆数、安装方式与台面筛选，至少两项属性相符且匹配分 ≥65。规格来自标题或链接，款式和尺寸需复核。</template></p>
    <el-alert v-if="!library && !data.peer_metrics" type="warning" :closable="false" title="相似款为本地预览快照。重启 Lowe’s 服务后，实时匹配和自动入库将使用新规则。"/>
    <p v-if="!library">可比样本为规格可比、价格区间与参考价 ±25% 重叠且有评分和评论的 {{platform}} 商品。相似款还需规格 ≥65 分、起售价差 ≤10%、评论数差 ≤20%、评分差 ≤0.3 分。至少 {{data.rules.min_peers}} 件可比样本且相似款不超过 {{data.rules.max_similar}} 件才标记竞争较低。评论和评分变化仅作动销参考。</p>
    <p v-else>按 GIGA SKU 合并，显示最新同步库存及供货价。展开可查看入库时的竞品、五日指标和匹配依据。缺货或已下架的货源仅保留历史参考。</p>
    <div v-if="library" class="detail">
      <b>AI 复核准备 · 尚未接入模型</b>
      <p>重点监测 {{data.items.length}} 件，其中 {{preview.length}} 件竞争较低且有相似货源，{{preview.filter((r:any)=>r.metrics.days===5).length}} 件已有连续五日数据。候选仅作预览，不计入选品库。</p>
      <el-button v-if="preview.length" type="primary" plain @click="inspect(preview[0],preview[0].market.offers[0])">查看候选复核示例</el-button>
      <p>在「云仓匹配」展开任意商品，可按 SKU 查看并导出复核依据。</p>
    </div>
    <el-drawer :model-value="!!review" title="竞品与销售潜力复核依据" size="min(680px,95vw)" @close="review=null">
      <template v-if="review">
        <el-tag type="info">{{review.status}}</el-tag>
        <h3>商品是否可替代</h3>
        <a :href="review[sourceKey].url" target="_blank" rel="noopener">{{platform}} #{{review[sourceKey].id}} · {{review[sourceKey].title}} ↗</a>
        <p>GIGA {{review.evidence.match.sku}} · {{review.evidence.match.name}}</p>
        <div class="offer"><img v-if="review[sourceKey].image" :src="review[sourceKey].image" :alt="platform+' 商品'"  referrerpolicy="no-referrer"/><img v-if="review.evidence.match.image_url" :src="review.evidence.match.image_url" alt="GIGA 商品" referrerpolicy="no-referrer"/></div>
        <p>规则匹配 {{review.evidence.match.score}} 分 · 推断相符 {{review.evidence.match.matches.join('、')}}。差异 {{review.evidence.match.differences.join('、')||'未检出，仍需核实双方详情'}}。</p>
        <h3>是否有销售潜力</h3>
        <p>可比 {{review.evidence.competition.peers}} 件 · 相似 {{review.evidence.competition.similar}} 件 · {{review.evidence.competition.pressure}}</p>
        <p v-for="x in review.evidence.competition.examples" :key="x.id"><a :href="x.url" target="_blank" rel="noopener">{{x.title}} ↗</a></p>
        <p>有效 {{review.evidence.metrics.days}} / 5 天 · 评论净增 {{signed(review.evidence.metrics.delta)}}（{{pct(review.evidence.metrics.growth_pct)}}） · 评分变化 {{signed(review.evidence.metrics.gain)}} · 最大单日涨跌幅 {{pct(review.evidence.metrics.daily_max)}}</p>
        <p v-for="s in review.evidence.daily" :key="s.day">{{s.day}}　{{money(s.price)}}　{{s.change}}　评分 {{s.rating}}　评论 {{s.reviews}}</p>
        <p>GIGA 本地同步 {{review.giga?.updated||'时间待核实'}} · 供应商库存 {{review.giga?.stock??'不可用'}} · 供货价 {{money(review.giga?.cost)}}</p>
        <h3>模型需要核实的证据</h3>
        <ol><li v-for="q in review.checks" :key="q">{{q}}</li></ol>
        <p>{{review.output}}</p>
        <el-button type="primary" @click="download">导出本地复核资料 JSON</el-button>
      </template>
    </el-drawer>
    <el-table v-if="library" :data="picks" row-key="sku" empty-text="暂无符合条件的 GIGA 商品，可到云仓匹配查看进度">
      <el-table-column type="expand"><template #default="{row}">
        <div class="detail" v-for="ref in row.references" :key="ref.item.id">
          <el-button link type="primary" @click="inspect(ref.item,ref.match,ref,row.product)">查看复核依据</el-button>
          <a :href="ref.item.url" target="_blank" rel="noopener">{{ref.item.title}}</a>
          <p>{{ref.day}} 入库 · {{ref.match.score}} 分 · {{ref.match.matches.join('、')}} · 参考价 {{money(ref.samples[ref.day].price)}} · 当时供货价 {{money(ref.match.cost)}}</p>
          <p>评论净增 {{signed(ref.metrics.delta)}}（{{pct(ref.metrics.growth_pct)}}） · 评分变化 {{signed(ref.metrics.gain)}} · 最大单日波动 {{pct(ref.metrics.daily_max)}} · 五日波动 {{pct(ref.metrics.swing)}} · 相似款 {{ref.market.similar}} / 可比 {{ref.market.peers}}</p>
          <p v-for="s in trend(Object.entries(ref.samples).map(([day,v])=>Object.assign({day},v)))" :key="s.day">{{s.day}}　{{money(s.price)}}　日涨跌 {{s.change}}　评分 {{s.rating}}　评论 {{s.reviews}}</p>
        </div>
      </template></el-table-column>
      <el-table-column label="GIGA 货源" min-width="300"><template #default="{row}">
        <b>{{row.sku}}</b> · {{row.product?.seller}}<br/>{{row.product?.name || row.references[0].match.name}}
      </template></el-table-column>
      <el-table-column label="供货价" width="110"><template #default="{row}">{{money(row.product?.cost)}}</template></el-table-column>
      <el-table-column label="供应商可用" width="115"><template #default="{row}">{{row.product?.stock??'不可用'}}</template></el-table-column>
      <el-table-column :label="platform+' 参考'"  min-width="170"><template #default="{row}">
        <a v-for="r in row.references" :key="r.item.id" :href="r.item.url" target="_blank" rel="noopener">#{{r.item.id}} ↗ </a>
      </template></el-table-column>
    </el-table>
    <el-table v-else :data="rows" row-key="id" empty-text="暂无匹配记录，请先添加重点监测商品">
      <el-table-column type="expand"><template #default="{row}">
        <div class="detail">
          <b>{{custom?category:row.market.spec.width?row.market.spec.width+' 英寸 · '+row.market.spec.source:'宽度未确认'}}　{{row.metrics.reason}}</b>
          <p v-for="s in trend(row.samples)" :key="s.day">{{s.day}}　{{money(s.price)}}　日涨跌 {{s.change}}　评分 {{s.rating}}　评论 {{s.reviews}}</p>
          <div v-for="p in row.market.offers" :key="p.sku" class="offer">
            <el-button link type="primary" @click="inspect(row,p)">复核依据</el-button>
            <img v-if="p.image_url" :src="p.image_url" loading="lazy" referrerpolicy="no-referrer"/>
            <div><b>{{p.sku}} · <template v-if="!custom">{{p.width}} 英寸 · </template>{{p.score}} 分</b>　{{p.seller}}　{{money(p.cost)}}　库存 {{p.stock}}<br/>{{p.name}}
              <p>相符　{{p.matches.join('、')}}　{{p.differences.length?'差异　'+p.differences.join('、'):''}}</p>
            </div>
          </div>
          <p v-if="!row.market.similar">暂无同时符合规格、价格、评论数和评分条件的同平台相似款</p>
          <div v-for="x in row.market.examples" :key="x.id" class="offer">
            <ProductThumbnail :src="x.image" :alt="x.title"/>
            <div>同平台相似款 · 规格 {{x.score}} 分　<a :href="x.url" target="_blank" rel="noopener">{{x.title}} ↗</a>
              <p>起售价 {{money(x.price)}} · 评分 {{x.rating}} · 评论 {{x.reviews}}</p>
            </div>
          </div>
        </div>
      </template></el-table-column>
      <el-table-column :label="platform+' 参考商品'"  min-width="210"><template #default="{row}">
        <div class="reference"><ProductThumbnail :src="row.image" :alt="row.title"/><div><a :href="row.url" target="_blank" rel="noopener">{{row.title}}</a>
        <p>#{{row.id}} · {{money(row.samples[0]?.price??row.price)}} · {{row.metrics.days}}/5 天<br/>评分 {{row.samples[0]?.rating ?? row.rating ?? '—'}} · 评论 {{row.samples[0]?.reviews ?? row.reviews ?? '—'}}</p></div></div>
      </template></el-table-column>
      <el-table-column label="动销参考" width="175"><template #default="{row}">
        评论 {{signed(row.metrics.delta)}} / {{pct(row.metrics.growth_pct)}}<br/>评分 {{signed(row.metrics.gain)}}<br/>单日最大 {{pct(row.metrics.daily_max)}}<br/>区间波动 {{pct(row.metrics.swing)}}
      </template></el-table-column>
      <el-table-column label="同平台竞争" width="135"><template #default="{row}">
        <el-tag :type="row.market.pressure==='竞争较低'?'success':'info'">{{row.market.pressure}}</el-tag><p>相似 {{row.market.similar}} / 可比 {{row.market.peers}}</p>
      </template></el-table-column>
      <el-table-column label="GIGA 相似货源" min-width="170"><template #default="{row}">
        <div v-for="p in row.market.offers" :key="p.sku"><b>{{p.sku}}</b> · {{p.score}} 分<p>{{money(p.cost)}} · 库存 {{p.stock}}</p></div>
        <span v-if="!row.market.offers.length">暂无可信匹配</span>
      </template></el-table-column>
      <el-table-column label="入库状态" width="125"><template #default="{row}">
        {{row.admitted?'已入库':!ready(row)?(row.market.pressure!=='竞争较低'?row.market.pressure:'缺少货源'):row.metrics.approved?'待复核':row.metrics.reason}}
      </template></el-table-column>
    </el-table>
  </div>
</template>
<style scoped>
.supply{background:white;padding:20px;border:1px solid #dfe7f0;border-radius:12px}
.reference{display:flex;align-items:center;gap:12px}
.reference>div:last-child{flex:1;min-width:0}
.toolbar,.offer{display:flex;gap:18px;align-items:center;flex-wrap:wrap}
p{font-size:12px;color:#586b82;line-height:1.65;margin:5px 0 10px}
.detail{background:#f5f8fd;padding:18px 28px}
.offer{border-top:1px solid #dce6f0;padding:12px 0}
.offer div{flex:1}
img{width:80px;height:80px;object-fit:contain}
a{color:#174f91;text-decoration:none}
a:hover{text-decoration:underline}
</style>
