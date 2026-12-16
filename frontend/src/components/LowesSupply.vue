<script setup lang="ts">
import { computed, ref } from 'vue'
const props=defineProps<{data:any,library:boolean}>()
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
    <p v-if="!library">可匹配云仓商品 {{data.stock}} 件。按宽度 ±1 英寸、盆数、安装方式与台面筛选，至少两项属性相符且匹配分 ≥65。规格来自标题或链接，款式和尺寸需复核。</p>
    <p v-if="!library">竞争只看已采 Lowe’s 同规格、价格区间与参考价 ±25% 重叠的商品。至少 {{data.rules.min_peers}} 件可比样本且相似款不超过 {{data.rules.max_similar}} 件才标记竞争较低。评论和评分变化仅作动销参考。</p>
    <p v-else>按 GIGA SKU 合并，显示最新同步库存及供货价。展开可查看入库时的竞品、五日指标和匹配依据。缺货或已下架的货源仅保留历史参考。</p>
    <el-table v-if="library" :data="picks" row-key="sku" empty-text="暂无符合条件的 GIGA 商品，可到云仓匹配查看进度">
      <el-table-column type="expand"><template #default="{row}">
        <div class="detail" v-for="ref in row.references" :key="ref.item.id">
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
      <el-table-column label="Lowe’s 参考" min-width="170"><template #default="{row}">
        <a v-for="r in row.references" :key="r.item.id" :href="r.item.url" target="_blank" rel="noopener">#{{r.item.id}} ↗ </a>
      </template></el-table-column>
    </el-table>
    <el-table v-else :data="rows" row-key="id" empty-text="暂无匹配记录，请先添加重点监测商品">
      <el-table-column type="expand"><template #default="{row}">
        <div class="detail">
          <b>{{row.market.spec.width?row.market.spec.width+' 英寸 · '+row.market.spec.source:'宽度未确认'}}　{{row.metrics.reason}}</b>
          <p v-for="s in trend(row.samples)" :key="s.day">{{s.day}}　{{money(s.price)}}　日涨跌 {{s.change}}　评分 {{s.rating}}　评论 {{s.reviews}}</p>
          <div v-for="p in row.market.offers" :key="p.sku" class="offer">
            <img v-if="p.image_url" :src="p.image_url" loading="lazy" referrerpolicy="no-referrer"/>
            <div><b>{{p.sku}} · {{p.width}} 英寸 · {{p.score}} 分</b>　{{p.seller}}　{{money(p.cost)}}　库存 {{p.stock}}<br/>{{p.name}}
              <p>相符　{{p.matches.join('、')}}　{{p.differences.length?'差异　'+p.differences.join('、'):''}}</p>
            </div>
          </div>
          <p v-for="x in row.market.examples" :key="x.id">同平台相似款 {{x.score}} 分　<a :href="x.url" target="_blank" rel="noopener">{{x.title}} ↗</a></p>
        </div>
      </template></el-table-column>
      <el-table-column label="Lowe’s 参考商品" min-width="210"><template #default="{row}">
        <a :href="row.url" target="_blank" rel="noopener">{{row.title}}</a>
        <p>#{{row.id}} · {{money(row.samples[0]?.price??row.price)}} · {{row.metrics.days}}/5 天</p>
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
.toolbar,.offer{display:flex;gap:18px;align-items:center;flex-wrap:wrap}
p{font-size:12px;color:#586b82;line-height:1.65;margin:5px 0 10px}
.detail{background:#f5f8fd;padding:18px 28px}
.offer{border-top:1px solid #dce6f0;padding:12px 0}
.offer div{flex:1}
img{width:80px;height:80px;object-fit:contain}
a{color:#174f91;text-decoration:none}
a:hover{text-decoration:underline}
</style>
