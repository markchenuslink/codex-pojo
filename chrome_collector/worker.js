importScripts('parsers.js')
const endpoint='http://127.0.0.1:18765/'
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms))
let busy=false, active=null, denied=0
chrome.webRequest.onCompleted.addListener(event=>{
  if(event.tabId===active && [401,403,429].includes(event.statusCode)) denied=event.statusCode
},{urls:['https://www.homedepot.com/*','https://www.lowes.com/*'],types:['main_frame']})

async function post(path,data){
  const response=await fetch(endpoint+path,{method:'POST',headers:{'X-Collector':'1','Content-Type':'application/json'},
    body:JSON.stringify(data),signal:AbortSignal.timeout(4000)})
  if(!response.ok) throw Error('本机任务不可用')
  return response.json()
}

async function collect(job){
  const url=new URL(job.url)
  const rules={
    hd:['https://www.homedepot.com',/^\/(s|b)\//,hdList],
    hd_detail:['https://www.homedepot.com',/^\/p\//,hdDetail],
    lowes:['https://www.lowes.com',/^\/(pl\/|search$)/,lowesList],
    lowes_detail:['https://www.lowes.com',/^\/pd\//,lowesDetail]
  }
  const [origin,path,func]=rules[job.kind]
  if(url.origin!==origin || !path.test(url.pathname) || url.username || url.password) throw Error('目标地址无效')
  denied=0
  const tab=await chrome.tabs.create({url:'about:blank',active:true})
  active=tab.id
  try {
    await chrome.tabs.update(active,{url:job.url})
    const start=Date.now()
    let last={}
    while(Date.now()-start<75000){
      await wait(1500)
      if(denied===403){
        const current=await chrome.tabs.get(active)
        if(current.status==='loading')continue
        let challenge=true
        try {
          const [frame]=await chrome.scripting.executeScript({target:{tabId:active},func:()=>{
            const text=document.title+' '+(document.body?.innerText||'')
            return !text.trim() || /captcha|verify|verification|challenge|press (and|&) hold|are you human|robot|access denied|blocked|验证/i.test(text) ||
              !!document.querySelector('iframe, [class*="captcha"], [id*="challenge"]')
          }})
          challenge=frame?.result!==false
        }catch{}
        return {blocked:true,error:'HTTP 403',challenge}
      }
      if(denied)return {blocked:true,error:'HTTP '+denied}
      if(Date.now()-start<(job.minViewMs??12000))continue
      const current=await chrome.tabs.get(active)
      if(!current.url || current.url==='about:blank')continue
      const actual=new URL(current.url)
      if(actual.origin!==origin || !path.test(actual.pathname))throw Error('页面跳转到目标之外')
      if(current.status==='loading' && Date.now()-start<12000)continue
      let frame
      try {
        [frame]=await chrome.scripting.executeScript({target:{tabId:active},func,args:[job.offset]})
      } catch(e) {
        // 切换排序会刷新页面，旧框架消失时等下一轮；受限状态仍由循环开头检查
        if(/Frame with ID 0 was removed|No frame with id 0/i.test(e.message))continue
        throw e
      }
      const r=frame?.result
      if(!r)continue
      if(r.blocked || r.nav?.challenge || r.nav?.denied || /访问受限|验证/.test(r.error||''))return {blocked:true}
      if(r.error)throw Error(r.error.replaceAll('紫鸟','Chrome'))
      if(job.kind==='hd') {
        if(r.items?.length || r.interrupted || r.wrongSort)return {result:r}
      } else if(job.kind==='lowes'){
        if(r.popular && r.rows?.length){
          const expected=r.total?Math.min(24,r.total-job.offset):24
          const priced=r.rows.filter(x=>x.price!=null).length/r.rows.length
          const ids=r.rows.map(x=>x.id).join()
          // 卡片先出现、价格后加载：多数有价且连续两次商品一致才算就绪
          // 有些商品本来就不显示价格：初始数据已对上全部商品且价格数连续 3 次不变，也算就绪
          r.same=ids===last.ids && priced===last.priced?(last.same||0)+1:0
          const settled=r.described>=r.rows.length && r.same>=3
          const ready=ids===last.ids && (priced>=0.9 || priced>=0.5 && (settled || Date.now()-start>40000))
          r.ids=ids
          r.priced=priced
          if(!ready)r.waiting='等待 Lowe’s 价格加载'
          else if(r.rows.length>=expected || (!r.total && Date.now()-start>25000))return {result:r}
        }
      } else if(r.id && r.rating!=null && r.reviews!=null && r.price!=null)return {result:r}
      last=r
    }
    if(denied)return {blocked:true,error:'HTTP '+denied,challenge:true}
    if(job.kind.endsWith('_detail'))return {result:last}
    throw Error(last.waiting||'列表加载不完整，保留断点')
  } finally {
    const id=active
    active=null
    await chrome.tabs.remove(id).catch(()=>{})
  }
}

async function poll(){
  if(busy)return
  busy=true
  let idle=Date.now()
  try{
    for(;;){
      let job
      // 后端两页之间会关闭端口；空闲 60 秒内每秒询问，避免等下一次 30 秒闹钟
      try{job=await post('take',{});idle=Date.now()}catch{if(Date.now()-idle>60000)return;await wait(1000);continue}
      let body
      try{body=await collect(job)}catch(e){body={error:e.message}}
      await post('done',{id:job.id,...body})
      if(body.blocked || body.error)return
      await wait(1500)
    }
  } finally {busy=false}
}
function setup(){
  chrome.alarms.create('collect',{periodInMinutes:0.5})
  poll().catch(console.warn)
}
chrome.runtime.onInstalled.addListener(setup)
chrome.runtime.onStartup.addListener(setup)
chrome.alarms.onAlarm.addListener(()=>poll().catch(console.warn))
chrome.action.onClicked.addListener(()=>poll().catch(console.warn))
