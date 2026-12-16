(() => {
  if (location.origin !== 'https://www.lowes.com' || !location.pathname.endsWith('/4294684461'))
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
  cards.at(-1)?.scrollIntoView()
  const offset = Number(new URL(location.href).searchParams.get('offset')||0)
  const next = [...document.querySelectorAll('a[href*="offset="]')].find(a=>
    a.origin===location.origin && a.pathname===location.pathname &&
    Number(new URL(a.href).searchParams.get('offset'))===offset+24)
  return {rows,offset,next:next?.href||null}
})()
