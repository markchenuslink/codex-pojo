<script setup lang="ts">
import SupplierScore from './SupplierScore.vue'
import CandidateBoard from './CandidateBoard.vue'
import OfferFacts from './OfferFacts.vue'
import ProductThumbnail from './ProductThumbnail.vue'
import { computed, ref } from 'vue'
const props=defineProps<{data:any,library:boolean,platform:string,category:string}>()
const query=ref('')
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
const ready=(r:any)=>r.market.state==='可做' && ['竞争较低','竞争适中'].includes(r.market.pressure)
const latest=(samples:any)=>Object.entries<any>(samples).sort((a,b)=>b[0].localeCompare(a[0]))[0]?.[1]??{}
const custom=props.category!=='Bathroom Vanities'
const sourceKey=props.platform==='Home Depot'?'homedepot':'lowes'
const review=ref<any>(null)
const preview=computed(()=>props.data.items.filter(ready))
function inspect(item:any,offer:any,admission?:any,current?:any){
  const market=admission?.market??item.market
  const samples=admission?Object.entries(admission.samples).map(([day,v])=>Object.assign({day},v)):item.samples
  const {id,title,url,image,price,high,started}=item
  review.value={
    status:'复核依据',admissionDay:admission?.day??null,
    platform:props.platform,category:props.category,
    [sourceKey]:{id,title,url,image,price,high,started},
    giga:admission?current:offer,
    evidence:{daily:trend(samples),metrics:admission?.metrics??item.metrics,
      competition:market,match:offer,rules:admission?.rules??props.data.rules},
    checks:[
      custom?'核对当前 GIGA 类目、功能、规格、材料、配件和图片，标题相似不能确认同款。':'打开 '+props.platform+' 对应商品详情并按 SKU 调取 GIGA 详情。确认具体变体、宽深高、盆数、安装、台面材质、配件和图片；列出相符、冲突、未知及各自证据。关键规格冲突时不可判为同款。',
      '结合近 14–30 天的日均新增评论、评分和每日价格，检查促销降价或多规格共用评论是否可能解释增长。不能把评论当作销量。',
      '逐个核对同价位竞品的实际配置和售价，判断替代性、差异化和样本覆盖。样本不足时保留不确定性。',
      '核对库存时点、供货价、大件运费、平台扣点和退货破损。费用参数未确认时，利润只能当估算。'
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
const picks=computed(()=>props.data.library.filter((r:any)=>match([r.sku,r.product?.name,...r.references.map((ref:any)=>ref.item.title)].join(' '))))
</script>
<template>
  <div class="supply">
    <div v-if="library" class="toolbar">
      <b>GIGA 选品库 · {{picks.length}}</b>
      <el-input v-model="query" placeholder="搜索 SKU、标题或竞品" clearable style="width:225px"/>
    </div>
    <div v-else class="intro">
      <div><h2>竞品对标优先级</h2><p>先看有没有货源、赚不赚钱，再用 14–30 天的评论增长定品。评论增长不等于销量。</p></div>
      <el-popover placement="bottom-end" trigger="click" :width="380">
        <template #reference><el-button link type="primary">如何判断优先级？</el-button></template>
        <b>分组依据</b>
        <p>可以推进：规格相符、有库存、扣完费用仍有利润，且竞争不高。待核图：标题没写颜色或材质，需要看图。暂不合适：无利润、库存不足或竞争偏高。</p>
        <p>供应商综合分按 GIGA 评分 60% 和库存活跃度 40% 计算。按综合分排序时，仅有上限或缺分的货源排在已知分数之后。供应商评分不影响默认优先级。</p>
        <p>组内先看观察阶段，再看日均新增评论、利润和匹配分。</p>
    <p v-if="!library">{{category}} 可匹配云仓商品 {{data.stock}} 件。<template v-if="custom">按标题词、尺寸和颜色比对，排除已知尺寸或颜色不相符的商品。至少两项相符且得分 ≥65，需人工复核。</template><template v-else>宽度相差超过 1 英寸，或盆数、安装、台面、柜色、材质、是否含镜有冲突的直接排除。至少两项相符且匹配分 ≥65。标题没写清的要看图核对。</template></p>
    <p v-if="!library">可比样本为规格可比、价格区间与参考价 ±25% 重叠且有评分和评论的 {{platform}} 商品。相似款只看规格（≥65 分）和价格（相差 ≤15%），不看评论多少。相似款超过 {{data.rules.max_similar}} 件算竞争偏高，可比样本少于 {{data.rules.min_peers}} 件算样本不足。同一款的不同颜色合并计算。</p>
      </el-popover>
    </div>
    <el-alert v-if="!library && !data.peer_metrics" type="warning" :closable="false" title="相似款为本地预览快照。重启 Lowe’s 服务后，实时匹配和自动入库将使用新规则。"/>
    <p v-if="library">按 GIGA SKU 合并，显示最新同步库存及供货价。展开可查看入库时的竞品、观察指标、利润和匹配依据。缺货或已下架的货源仅保留历史参考。</p>
    <div v-if="library" class="detail">
      <b>入库后由人工确认是否上架</b>
      <p>重点监测 {{data.items.length}} 件，其中 {{preview.length}} 件有利润且竞争不高，{{preview.filter((r:any)=>r.metrics.screened).length}} 件已过初筛。投入建议在「AI 督导」查看。</p>
      <el-button v-if="preview.length" type="primary" plain @click="inspect(preview[0],preview[0].market.offers[0])">查看候选复核示例</el-button>
      <p>在「云仓匹配」展开任意商品，可查看利润明细并导出复核依据。</p>
    </div>
    <el-drawer :model-value="!!review" title="竞品与销售潜力复核依据" size="min(680px,95vw)" @close="review=null">
      <template v-if="review">
        <el-tag type="info">{{review.status}}</el-tag>
        <h3>商品是否可替代</h3>
        <a :href="review[sourceKey].url" target="_blank" rel="noopener">{{platform}} #{{review[sourceKey].id}} · {{review[sourceKey].title}} ↗</a>
        <p>GIGA {{review.evidence.match.sku}} · {{review.evidence.match.name}}</p>
        <SupplierScore :seller="review.giga?.seller??review.evidence.match.seller"/>
        <div class="offer"><img v-if="review[sourceKey].image" :src="review[sourceKey].image" :alt="platform+' 商品'"  referrerpolicy="no-referrer"/><img v-if="review.evidence.match.image_url" :src="review.evidence.match.image_url" alt="GIGA 商品" referrerpolicy="no-referrer"/></div>
        <p>规则匹配 {{review.evidence.match.score}} 分 · 推断相符 {{review.evidence.match.matches.join('、')}}。差异 {{review.evidence.match.differences.join('、')||'未检出，仍需核实双方详情'}}。</p>
        <h3>是否有销售潜力</h3>
        <p>可比 {{review.evidence.competition.peers}} 件 · 相似 {{review.evidence.competition.similar}} 件 · {{review.evidence.competition.pressure}}</p>
        <p v-for="x in review.evidence.competition.examples" :key="x.id"><a :href="x.url" target="_blank" rel="noopener">{{x.title}} ↗</a></p>
        <p>{{review.evidence.metrics.stage??'旧规则入库'}} · 观察 {{review.evidence.metrics.span??review.evidence.metrics.days}} 天 · 评论净增 {{signed(review.evidence.metrics.delta)}} · 日均 {{review.evidence.metrics.daily??'—'}} · 评分变化 {{signed(review.evidence.metrics.gain)}} · 最大单日涨跌幅 {{pct(review.evidence.metrics.daily_max)}}</p>
        <OfferFacts :offer="review.evidence.match"/>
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
          <p>{{ref.day}} 入库 · {{ref.match.score}} 分 · {{ref.match.matches.join('、')}} · 参考价 {{money((ref.samples[ref.day]??latest(ref.samples)).price)}} · 当时供货价 {{money(ref.match.cost)}}</p>
          <OfferFacts :offer="ref.match"/>
          <p>评论净增 {{signed(ref.metrics.delta)}} · 日均 {{ref.metrics.daily??'—'}} · 评分变化 {{signed(ref.metrics.gain)}} · 最大单日波动 {{pct(ref.metrics.daily_max)}} · 期间波动 {{pct(ref.metrics.swing)}} · 相似款 {{ref.market.similar}} / 可比 {{ref.market.peers}}</p>
          <p v-for="s in trend(Object.entries(ref.samples).map(([day,v])=>Object.assign({day},v)))" :key="s.day">{{s.day}}　{{money(s.price)}}　日涨跌 {{s.change}}　评分 {{s.rating}}　评论 {{s.reviews}}</p>
        </div>
      </template></el-table-column>
      <el-table-column label="GIGA 货源" min-width="300"><template #default="{row}">
        <b>{{row.sku}}</b><br/>{{row.product?.name || row.references[0].match.name}}
      </template></el-table-column>
      <el-table-column label="云仓供应商" width="168"><template #default="{row}"><SupplierScore :seller="row.product?.seller??row.references[0].match.seller"/></template></el-table-column>
      <el-table-column label="供货价" width="110"><template #default="{row}">{{money(row.product?.cost)}}</template></el-table-column>
      <el-table-column label="供应商可用" width="115"><template #default="{row}">{{row.product?.stock??'不可用'}}</template></el-table-column>
      <el-table-column :label="platform+' 参考'"  min-width="170"><template #default="{row}">
        <a v-for="r in row.references" :key="r.item.id" :href="r.item.url" target="_blank" rel="noopener">#{{r.item.id}} ↗ </a>
      </template></el-table-column>
    </el-table>
    <CandidateBoard v-else :items="data.items" :platform="platform" @inspect="inspect" v-slot="{row}">
        <div class="detail">
          <b>{{custom?category:row.market.spec.width?row.market.spec.width+' 英寸 · '+row.market.spec.source:'宽度未确认'}}　{{row.metrics.reason}}</b>
          <p v-for="s in trend(row.samples)" :key="s.day">{{s.day}}　{{money(s.price)}}　日涨跌 {{s.change}}　评分 {{s.rating}}　评论 {{s.reviews}}</p>
          <div v-for="p in row.market.offers" :key="p.sku" class="offer">
            <el-button link type="primary" @click="inspect(row,p)">复核依据</el-button>
            <img v-if="p.image_url" :src="p.image_url" loading="lazy" referrerpolicy="no-referrer"/>
            <div><b>{{p.sku}} · <template v-if="!custom">{{p.width}} 英寸 · </template>{{p.score}} 分</b>　{{money(p.cost)}}　库存 {{p.stock}}<br/>{{p.name}}
              <SupplierScore :seller="p.seller"/>
              <p>相符　{{p.matches.join('、')}}　{{p.differences.length?'差异　'+p.differences.join('、'):''}}{{p.unknown.length?'　标题未写明　'+p.unknown.join('、'):''}}</p>
              <OfferFacts :offer="p"/>
            </div>
          </div>
          <p v-if="!row.market.similar">暂无规格和价格都接近的同平台相似款</p>
          <div v-for="x in row.market.examples" :key="x.id" class="offer">
            <ProductThumbnail :src="x.image" :alt="x.title"/>
            <div>同平台相似款 · 规格 {{x.score}} 分　<a :href="x.url" target="_blank" rel="noopener">{{x.title}} ↗</a>
              <p>起售价 {{money(x.price)}} · 评分 {{x.rating}} · 评论 {{x.reviews}}</p>
            </div>
          </div>
        </div>
    </CandidateBoard>
  </div>
</template>
<style scoped>
.supply{background:white;padding:20px;border:1px solid #dfe7f0;border-radius:12px}
.intro{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:14px}
.intro h2{font-size:18px;margin:0;color:#182c47}
.intro p{margin-bottom:0;font-size:13px}
.toolbar,.offer{display:flex;gap:18px;align-items:center;flex-wrap:wrap}
p{font-size:12px;color:#586b82;line-height:1.65;margin:5px 0 10px}
.detail{background:#f5f8fd;padding:18px 28px}
.offer{border-top:1px solid #dce6f0;padding:12px 0}
.offer div{flex:1}
img{width:80px;height:80px;object-fit:contain}
a{color:#174f91;text-decoration:none}
a:hover{text-decoration:underline}
</style>
