<script setup lang="ts">
defineProps<{offer:any}>()
const money=(n:any)=>n==null?'—':(n<0?'−$':'$')+Math.abs(Number(n)).toFixed(2)
</script>
<template>
  <div class="facts">
    <p v-if="offer.profit"><b :class="{bad:!offer.viable}">单件利润 {{money(offer.profit.profit)}}（{{offer.profit.margin}}%）</b>
      ＝ 售价 {{money(offer.profit.sale)}} − 货价 {{money(offer.profit.cost)}} − 运费 {{money(offer.profit.freight)}} − 平台扣点 {{money(offer.profit.commission)}} − 退货破损 {{money(offer.profit.returns)}}<template v-if="offer.profit.other"> − 其他 {{money(offer.profit.other)}}</template>。
      保本价 {{money(offer.profit.break_even)}}<template v-if="offer.profit.estimated">。费用为默认估算，请在「AI 督导」确认</template></p>
    <p v-if="offer.verdict">{{offer.verdict.source}}核图：{{offer.verdict.verdict}}。{{offer.verdict.reason}}</p>
    <p v-if="offer.trend">云仓走势：{{offer.trend.label}}<template v-if="offer.trend.sold">，{{offer.trend.days}} 天快照共减少 {{offer.trend.sold}} 件（已排除补货和疑似调仓）</template></p>
    <p v-if="offer.on_sale?.exact||offer.on_sale?.likely">平台在售：同货源 {{offer.on_sale.exact}} 个，疑似 {{offer.on_sale.likely}} 个
      <a v-for="x in offer.on_sale.examples" :key="x.id" :href="x.url" target="_blank" rel="noopener">#{{x.id}} ↗ </a></p>
  </div>
</template>
<style scoped>
p{font-size:12px;color:#586b82;line-height:1.65;margin:4px 0}
b{color:#07765e}.bad{color:#b34533}
a{color:#174f91;text-decoration:none}
</style>
