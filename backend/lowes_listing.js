(() => {
  if (location.origin !== 'https://www.lowes.com' || (!location.pathname.startsWith('/pl/') && location.pathname!=='/search'))
    return {error:'未进入 Lowe’s 买家类目页，请检查紫鸟页面'}
  if ([401,403,429].includes(performance.getEntriesByType('navigation')[0]?.responseStatus) ||
      /access denied|verify you are human|press & hold|captcha/i.test(document.body.innerText.slice(0,600)))
    return {error:'买家页访问受限，请在紫鸟查看'}
  const cards = [...document.querySelectorAll('[data-testid="splp-prd-brd-nm"]')]
  // The desktop menu renders its buttons outside the select. Its value can
  // change before the tiles update, and the address may never change.
  const current=new URL(location.href)
  const pending={popular:false,root:location.origin+location.pathname,term:current.searchParams.get('searchTerm')}
  const isPopular=text=>/^most popular$/i.test(text.trim())
  const sort=[...document.querySelectorAll('select')].find(s=>
    s.getClientRects().length && [...s.options].some(o=>isPopular(o.text)))
  if(!sort || sort.disabled) return pending
  const state=document.__gigaLowesSort ||= {}
  const requested=/*requested*/0
  const offset=Number(current.searchParams.get('offset')||0)
  const head=cards.slice(0,6).map(c=>c.closest('a')?.pathname).join('|')
  if(state.moving){
    if(offset!==state.moving.to || !head || head===state.moving.before)
      return {...pending,waiting:'等待下一页商品更新'}
    delete state.moving
    delete state.stable
    return pending
  }
  if(!isPopular(sort.selectedOptions[0]?.text||'')){
    delete state.stable
    const button=[...document.querySelectorAll('ul li button')].find(b=>
      b.getClientRects().length && isPopular(b.innerText))
    if(state.changed) return {...pending,waiting:'等待 Most Popular 生效'}
    const option=[...sort.options].find(o=>isPopular(o.text))
    if(button){
      state.changed=true
      button.click()
    }else if(option.hidden===false){
      state.changed=true
      sort.value=option.value
      sort.dispatchEvent(new Event('input',{bubbles:true}))
      sort.dispatchEvent(new Event('change',{bubbles:true}))
    }else if(!state.opened){
      state.opened=true
      sort.focus()
      sort.dispatchEvent(new MouseEvent('mousedown',{bubbles:true,cancelable:true,view:window}))
      sort.click()
    }else if(!state.changed){
      sort.click()
    }
    return pending
  }
  if(requested && offset!==requested){
    const links=[...document.querySelectorAll('a[href*="offset="]')].filter(a=>
      a.origin===location.origin && a.pathname===location.pathname && !a.hash &&
      new URL(a.href).searchParams.get('searchTerm')===pending.term)
    const dest=a=>Number(new URL(a.href).searchParams.get('offset'))
    const link=links.find(a=>dest(a)===requested) ||
      links.filter(a=>dest(a)>offset && dest(a)<requested).sort((a,b)=>dest(b)-dest(a))[0]
    if(!link){
      cards.at(-1)?.scrollIntoView({block:'start'})
      return {...pending,waiting:'等待分页链接'}
    }
    state.moving={to:dest(link),before:head}
    state.clicked=true
    link.click()
    return {...pending,turnTo:state.moving.to,waiting:'等待下一页商品更新'}
  }
  if(state.changed || state.clicked){
    if(!head || document.querySelector('.tile_group[aria-busy="true"]')){
      delete state.stable
      return pending
    }
    if(state.stable!==head){state.stable=head;return pending}
  }
  const rows = []
  for (const title of cards) {
    const group = title.closest('.tile_group')
    const link = title.closest('a')
    if (!group || !link || link.origin !== location.origin || !link.pathname.startsWith('/pd/')) continue
    const id = link.pathname.split('/').filter(Boolean).pop()
    if (!/^\d+$/.test(id)) continue
    let node = title
    while (node.parentElement !== group) node = node.parentElement
    const parts = []
    let image = ''
    for (let prev=node.previousElementSibling;prev;prev=prev.previousElementSibling) {
      if (prev.querySelector('[data-testid="splp-prd-brd-nm"]')) break
      const img = [...prev.querySelectorAll('a[href*="/pd/"] img')].find(i=>i.closest('a').pathname===link.pathname)
      if (img?.src && !image) image = img.src
    }
    for (let next=node.nextElementSibling;next;next=next.nextElementSibling) {
      if (next.querySelector('[data-testid="splp-prd-brd-nm"],[aria-label="save to list"]')) break
      parts.push(next.innerText.trim())
    }
    const priceText = parts.find(s=>s.startsWith('$'))?.replace(/[,\s]/g,'') || ''
    const prices = priceText.match(/^\$([\d.]+)(?:[-–]\$([\d.]+))?/)
    const rating = parts.map(s=>s.match(/^([0-5](?:\.\d+)?)\s+\(?([\d,]+)\)?$/)).find(Boolean)
    rows.push({id,url:link.origin+link.pathname,title:title.innerText.replace(/\s+/g,' ').trim(),
      image:image.startsWith('https://mobileimages.lowes.com/')?image:'',
      price:prices?Number(prices[1]):null, high:prices?.[2]?Number(prices[2]):null,
      rating:rating?Number(rating[1]):null,reviews:rating?Number(rating[2].replaceAll(',','')):null})
  }
  // Background tabs may render only the first eight tiles. Restrict structured
  // products to this page's public ItemList, never the recommendation carousel.
  const schema=[...document.querySelectorAll('script[type="application/ld+json"]')].flatMap(s=>{
    try {return JSON.parse(s.textContent)} catch {return []}
  }).filter(Boolean)
  const listed=new Set((schema.find(p=>p['@type']==='ItemList')?.itemListElement||[])
    .map(x=>x?.url?.split('?')[0]).filter(Boolean))
  // After a client-side reorder the server's original ItemList may be stale.
  if((state.changed || state.clicked) && (!rows.length || rows.some((r,i)=>[...listed][i]!==r.url))) listed.clear()
  const visible=new Map(rows.map(x=>[x.id,x]))
  const number=v=>v!=null && v!=='' && Number.isFinite(+v)?+v:null
  const before=rows.length
  for(const p of schema){
    if(p['@type']!=='Product'||!p.name)continue
    const offer=[p.offers].flat().find(o=>o?.url && listed.has(o.url.split('?')[0]))
    if(!offer)continue
    const url=offer.url.split('?')[0]
    const id=url.match(/^https:\/\/www\.lowes\.com\/pd\/[^/?#]+\/(\d+)\/?$/)?.[1]
    if(!id)continue
    const a=p.aggregateRating
    const price=number(offer.price??offer.lowPrice)
    const image=[p.image].flat()[0]
    const brand=p.brand?.name||''
    const row=visible.get(id)
    if(row){
      row.brand=brand
      row.price??=price
      row.rating??=number(a?.ratingValue)
      row.reviews??=number(a?.reviewCount)
      continue
    }
    const item={id,url,brand,title:(brand+' '+p.name).trim(),price,high:number(offer.highPrice),
      rating:number(a?.ratingValue),reviews:number(a?.reviewCount),
      image:typeof image==='string' && image.startsWith('https://mobileimages.lowes.com/')?image:''}
    visible.set(id,item)
    rows.push(item)
  }
  // 第三方卖家商品的上架时间与品牌只在页面初始数据里，用商品链接编号对应，并补齐缺失的售价
  let described=0
  const boot=[...(document.scripts||[])].find(s=>s.textContent.startsWith("window['__PRELOADED_STATE__']"))
  if(boot && rows.length){
    try{
      const text=boot.textContent
      const data=JSON.parse(text.slice(text.indexOf('{'),text.lastIndexOf('}')+1))
      for(const {product:p,location:where} of data.itemList||[]){
        const row=visible.get(p?.pdURL?.split('?')[0].split('/').filter(Boolean).pop())
        if(!row)continue
        described++
        row.price??=number(where?.price?.sellingPrice)
        row.brand||=p.brand||''
        if(p.marketplace && p.programType?.startDate>0)row.listed_at=p.programType.startDate
      }
    }catch{}
  }
  if(rows.length<24)cards.at(-1)?.scrollIntoView({block:'start'})
  const pages = [...document.querySelectorAll('a[href*="offset="]')].filter(a=>
    a.origin===location.origin && a.pathname===location.pathname && !a.hash)
  const offsets = pages.map(a=>Number(new URL(a.href).searchParams.get('offset')))
  const next = pages.find((a,i)=>offsets[i]===offset+24)
  const total=number(document.body.innerText.match(/\b([\d,]+)\s+results\b/i)?.[1]?.replaceAll(',',''))
  return {rows,offset,term:new URL(location.href).searchParams.get('searchTerm'),next:next?.href||null,last:Math.max(0,...offsets),total,filled:rows.length-before,
    root:location.origin+location.pathname,popular:true,described,clicked:!!state.clicked,cards:Math.max(rows.length,cards.length)}
})()
