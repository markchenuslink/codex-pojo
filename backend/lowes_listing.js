(() => {
  if (location.origin !== 'https://www.lowes.com' || !location.pathname.startsWith('/pl/bathroom-vanities-vanity-tops/bathroom-vanities/'))
    return {error:'未进入 Lowe’s 买家类目页，请检查紫鸟页面'}
  if ([401,403,429].includes(performance.getEntriesByType('navigation')[0]?.responseStatus) ||
      /access denied|verify you are human|press & hold|captcha/i.test(document.body.innerText.slice(0,600)))
    return {error:'买家页访问受限，请在紫鸟查看'}
  const cards = [...document.querySelectorAll('[data-testid="splp-prd-brd-nm"]')]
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
  if(rows.length<24)cards.at(-1)?.scrollIntoView({block:'start'})
  const offset = Number(new URL(location.href).searchParams.get('offset')||0)
  const pages = [...document.querySelectorAll('a[href*="offset="]')].filter(a=>
    a.origin===location.origin && a.pathname===location.pathname && !a.hash)
  const offsets = pages.map(a=>Number(new URL(a.href).searchParams.get('offset')))
  const next = pages.find((a,i)=>offsets[i]===offset+24)
  const sort=document.querySelector('option[value="sortBy_newestArrivals"]')
  const total=number(document.body.innerText.match(/\b([\d,]+)\s+results\b/i)?.[1]?.replaceAll(',',''))
  return {rows,offset,next:next?.href||null,last:Math.max(0,...offsets),total,filled:rows.length-before,
    root:location.origin+location.pathname,newest:sort?.selected??null,cards:Math.max(rows.length,cards.length)}
})()
