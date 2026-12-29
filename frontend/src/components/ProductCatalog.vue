<script setup lang="ts">
import {ref,onMounted,computed} from 'vue'
import {team} from '../team'
import ProductThumbnail from './ProductThumbnail.vue'
const props=defineProps<{site:string,category:string,categories:any[]}>()
defineEmits<{category:[name:string]}>()
type Option=[string,number]
const labels:Record<string,string>={width:'宽度（英寸）',color:'柜体颜色',sink:'盆数',mount:'安装方式',top:'台面配置',material:'台面材质',style:'风格',brand:'品牌'}
const selected=ref<Record<string,string[]>>({})
const low=ref(''),high=ref(''),stars=ref(0),order=ref('latest')
const vanity=computed(()=>props.category==='Bathroom Vanities')
const groups=computed(()=>vanity.value?Object.keys(labels):['brand'])
function options(k:string){
  const rows:Option[]=[...(data.value.facets[k]||[])]
  for(const v of selected.value[k]||[])if(!rows.some(([x])=>x===v))rows.push([v,0])
  if(k==='width')rows.sort(([a],[b])=>(parseFloat(a)||999)-(parseFloat(b)||999))
  return rows
}
function toggle(k:string,v:string){
  const list=selected.value[k]||[]
  selected.value[k]=list.includes(v)?list.filter(x=>x!==v):[...list,v]
  load()
}
function reset(){
  q.value=source.value=low.value=high.value=''
  selected.value={}
  stars.value=0
  order.value='latest'
  load()
}
const widths=computed(()=>options('width').filter(([v])=>['18″','24″','30″','36″','42″','48″','60″','72″'].includes(v)))
const data=ref<{facets:Record<string,Option[]>,items:any[],total:number,active:number,mac:number}>({facets:{},items:[],total:0,active:0,mac:0})
const page=ref(1),q=ref(''),source=ref(''),busy=ref(false),error=ref('')
let request=0
async function load(n=1){
  const id=++request
  busy.value=true
  error.value=''
  try{
    const params=new URLSearchParams({site:props.site,category:props.category,q:q.value,source:source.value,page:String(n)})
    params.set('filters',JSON.stringify(selected.value))
    params.set('stars',String(stars.value))
    params.set('order',order.value)
    if(low.value!=='')params.set('low',low.value)
    if(high.value!=='')params.set('high',high.value)
    if(low.value!==''&&high.value!==''&&Number(low.value)>Number(high.value))throw Error('最低价不能高于最高价')
    const result=await team('catalog?'+params)
    if(id===request){
      data.value=result
      page.value=n
    }
  }catch(e){if(id===request)error.value=(e as Error).message}
  finally{if(id===request)busy.value=false}
}
onMounted(()=>load())
</script>
<template>
  <section class="catalog">
    <div class="toolbar">
      <h2>{{site==='hd'?'Home Depot':'Lowe’s'}} · 商品库</h2>
      <el-select :model-value="category" filterable style="width:255px" @change="$emit('category',$event)">
        <el-option v-for="c in categories" :key="c.name" :label="c.name" :value="c.name"/>
      </el-select>
    </div>
    <el-card shadow="never">
      <div class="toolbar">
        <strong>{{data.active.toLocaleString()}} 件商品</strong>
        <span v-if="site==='hd'">最新采自 Mac {{data.mac}} 件</span>
        <span>按商品编号保留最新记录，超过 60 天未采到自动移出，再次采到自动恢复。</span>
      </div>
      <div class="toolbar">
        <el-input v-model="q" clearable maxlength="160" placeholder="搜索商品编号、品牌、型号或标题" style="width:280px" @keyup.enter="load()" @clear="load()"/>
        <el-select v-if="site==='hd'" v-model="source" style="width:150px" @change="load()">
          <el-option label="全部来源" value=""/><el-option label="Mac" value="Mac"/><el-option label="Windows" value="Windows"/>
        </el-select>
        <el-button type="primary" @click="load()">查询</el-button>
        <el-button @click="reset">清空筛选</el-button>
      </div>
      <div v-if="vanity && widths.length" class="sizes">
        <b>常用宽度</b>
        <button v-for="[v,num] in widths" :key="v" :aria-pressed="!!selected.width?.includes(v)" @click="toggle('width',v)">{{v}} <small>{{num}}</small></button>
      </div>
      <div class="filters">
        <label v-for="k in groups" :key="k">{{labels[k]}}
          <el-select v-model="selected[k]" multiple filterable clearable collapse-tags collapse-tags-tooltip placeholder="不限" @change="load()">
            <el-option v-for="[v,num] in options(k)" :key="v" :value="v" :label="v" :disabled="!num&&!selected[k]?.includes(v)">{{v}} · {{num}}</el-option>
          </el-select>
        </label>
      </div>
      <div class="toolbar range">
        <span>售价 USD</span>
        <el-input v-model="low" type="number" min="0" placeholder="最低价" @keyup.enter="load()" @change="load()"/>
        至
        <el-input v-model="high" type="number" min="0" placeholder="最高价" @keyup.enter="load()" @change="load()"/>
        <el-select v-model="stars" style="width:145px" @change="load()">
          <el-option label="评分不限" :value="0"/>
          <el-option v-for="n in [3,4,4.5,5]" :key="n" :label="n+' 星及以上'" :value="n"/>
        </el-select>
        <el-select v-model="order" style="width:165px" @change="load()">
          <el-option v-for="(v,k) in {latest:'最近采集',cheap:'价格从低到高',expensive:'价格从高到低',rating:'评分最高',reviews:'评论最多'}" :key="k" :label="v" :value="k"/>
        </el-select>
        <strong>匹配 {{data.total.toLocaleString()}} 件</strong>
      </div>
      <p v-if="vanity" class="hint">同一项可多选，不同项同时满足。规格从标题识别，宽度按标注值匹配，未识别的规格可单独筛选。</p>
      <el-alert v-if="error" type="error" :title="error"/>
      <el-table v-else v-loading="busy" :data="data.items" row-key="pid" max-height="65vh" empty-text="近 60 天暂无符合条件的商品">
        <el-table-column width="94" label="图片"><template #default="{row}"><ProductThumbnail :src="row.image" :alt="row.title"/></template></el-table-column>
        <el-table-column min-width="275" label="商品 / 编号"><template #default="{row}">
          <b>{{row.brand}} · {{row.pid}}</b><div>{{row.title}}</div>
          <div v-if="vanity" class="attributes">{{groups.filter(k=>k!=='brand'&&row.specs[k]!=='未识别').map(k=>row.specs[k]).join(' · ')}}</div><small>{{row.model}}</small>
        </template></el-table-column>
        <el-table-column width="115" label="售价 (USD)"><template #default="{row}">{{row.price??'—'}}</template></el-table-column>
        <el-table-column width="75" label="评分" prop="rating"/>
        <el-table-column width="85" label="评论数" prop="reviews"/>
        <el-table-column width="175" label="最近采集"><template #default="{row}">
          <el-tag size="small" :type="row.source==='Mac'?'success':'info'">{{row.source}}</el-tag>
          <div>{{new Date(row.seen*1000).toLocaleString('zh-CN',{hour12:false})}}</div>
        </template></el-table-column>
      </el-table>
      <el-pagination :current-page="page" :page-size="40" :total="data.total" layout="total, prev, pager, next, jumper" @current-change="load"/>
    </el-card>
  </section>
</template>
<style scoped>
.filters{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:14px;margin-bottom:18px}
.filters label,.range,.sizes,.hint{font-size:13px;color:#4b6178}
.filters .el-select{margin-top:6px}
.sizes{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:0 0 18px}
.sizes button{cursor:pointer;border:1px solid #d9e2ed;background:white;color:#263f5a;border-radius:6px;padding:7px 12px;font-weight:600}
.sizes button[aria-pressed=true]{background:#eaf1ff;border-color:#4361ef;color:#254ed4}
.sizes small{font-weight:400;margin-left:4px}
.range .el-input{width:110px}.range strong{margin-left:auto;color:#145e68}
.attributes{color:#14635f;font-size:12px;margin-top:4px}

.toolbar{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:18px}
.toolbar h2{margin:0 auto 0 0}.toolbar span,small{color:#63758c;font-size:13px}
.catalog :deep(.thumbnail-button),.catalog :deep(.product-thumb){width:68px;height:68px;object-fit:contain}
.el-pagination{margin-top:16px}
</style>
