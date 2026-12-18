from backend import lowes as l
import json,time,sqlite3
from pathlib import Path
from datetime import datetime
import argparse
from vanity_report import pages, main as report

def score(r):
    # Useful new listings per minute. Keep partial rows for later enrichment.
    new=set(r['new'])
    good={x['id'] for x in r['rows'] if x['id'] in new and x.get('price') is not None
          and all(x.get(k) for k in ('title','image','url'))}
    return 60*len(good)/max(1,r['seconds'])

def following(r):
    page=r['page']
    if page>=25 or (r.get('total') and r['total']<=page*24):
        return None
    expected=l.page_url(r['root'],page+1)
    if r.get('next') and r['next']!=expected:
        return None
    if r.get('next') or (len(r['rows'])>=24 and (r.get('total') or 0)>24*page):
        return expected

def run(budget):
    out=Path('vanities_'+datetime.now().strftime('%Y%m%d_%H%M%S'))
    out.mkdir()
    with sqlite3.connect(l.DB.as_uri()+'?mode=ro',uri=True) as db:
        seen={str(x[0]) for x in db.execute('select distinct pid from observations')}
    previous={}
    for r in pages():
        seen.update(x['id'] for x in r['rows'])
        if r.get('sortLabel')=='Top Sellers':
            previous.setdefault(r['label'],{})[r['page']]=r
    print(out,len(seen),flush=True)
    session=l.nested(l.cli('session','start','--agent','codex','--model','gpt-6','--summary','Lowe’s 浴室柜分区采集对比'),'cli_session_id')
    try:
        l.cli('store','open','--id',l.STORE,'--expected-name',l.NAME,'--session',session,'--request-timeout','90s',json_result=False)
        args=('--store-id',l.STORE,'--session',session)

        script=l.SCRIPT.replace(b'return {rows,offset',b"""return {filters:[...new Set([...document.links].map(a=>a.href).filter(h=>h.startsWith('https://www.lowes.com/pl/bathroom-vanities-vanity-tops/bathroom-vanities/')&&h.includes('/4294684461-')))],rows,offset""")
        js=script.decode()
        js=js[:js.index('  const pending=')]+"""  const offset=Number(current.searchParams.get('offset')||0)
  const state={}
  const sortLabel=[...document.querySelectorAll('select')].find(s=>[...s.options].some(o=>/most popular/i.test(o.text)))?.selectedOptions[0]?.text
"""+js[js.index('  const rows ='):]
        js=js.replace('popular:true','sortLabel')
        def fetch(label,url):
            nonlocal tab
            t=time.monotonic()
            dest=('--target-id',tab) if tab else ('--new-page',)
            v=l.cli('page','visit',*args,*dest,'--url',url,'--wait-until','domcontentloaded','--timeout','45000',json_result=tab is None)
            if tab is None: tab=l.nested(v,'targetId')
            for attempt in range(4):
                time.sleep(2)
                r=l.nested(l.cli('page','exec',*args,'--target-id',tab,'--base64',l.base64.b64encode(js.encode()).decode()),'result')
                if r.get('error'): raise ValueError(r['error'])
                if r['root']!=url.split('?')[0] or r['offset']!=int(l.parse_qs(l.urlsplit(url).query).get('offset',[0])[0]): raise ValueError('URL mismatch')
                if r.get('sortLabel') and (len(r['rows'])>=24 or len(r['rows']) and r.get('total')==r['offset']+len(r['rows'])): break
            if r.get('sortLabel')!='Top Sellers': raise ValueError('默认排序变化，已停止')
            if not r['rows']: raise ValueError('empty page')
            ids={x['id'] for x in r['rows']}
            new=ids-seen
            seen.update(ids)
            r.update(label=label,page=r['offset']//24+1,new=sorted(new),seconds=round(time.monotonic()-t,1),at=datetime.now().isoformat())
            (out/f"{label}_{r['page']}.json").write_text(json.dumps(r,ensure_ascii=False),encoding='utf8')
            print(label,r['page'],len(ids),len(new),r['seconds'],flush=True)
            return r
        tab=None
        base=previous.get('all',{}).get(1)
        if not base:
            base=fetch('all',l.CATEGORY)
            budget-=1
        import re
        links={u.split('/')[-2]:u for u in base['filters'] if re.fullmatch(
            re.escape(l.CATEGORY.rsplit('/',1)[0])+r'/[a-z0-9-]+/4294684461-[0-9]+',u)}
        queue={}
        for label,root in links.items():
            history=previous.get(label,{})
            if not history:
                queue[label]=(float('inf'),root)
            else:
                r=history[max(history)]
                url=following(r)
                if url and r['root']==root:
                    queue[label]=(score(r),url)
        while budget>0 and queue:
            k=max(queue,key=lambda key:queue[key][0])
            _,url=queue.pop(k)
            r=fetch(k,url)
            budget-=1
            hist=previous.setdefault(k,{})
            if any({x['id'] for x in r['rows']}=={x['id'] for x in old['rows']} for old in hist.values()):
                continue
            last=hist.get(r['page']-1)
            hist[r['page']]=r
            url=following(r)
            if url and not (last and not last['new'] and not r['new']):
                queue[k]=(score(r),url)
    finally:
        l.cli('session','end',session,timeout=30,json_result=False)
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--pages',type=int,default=12)
    n=parser.parse_args().pages
    if n<1: parser.error('pages must be positive')
    try:
        run(n)
    finally:
        if pages(): report()
