from backend import lowes as l
import json,time,sqlite3
from pathlib import Path
from datetime import datetime
def run():
    out=Path('vanities_'+datetime.now().strftime('%Y%m%d_%H%M%S'))
    out.mkdir()
    with sqlite3.connect(l.DB.as_uri()+'?mode=ro',uri=True) as db:
        seen={str(x[0]) for x in db.execute('select distinct pid from observations')}
    print(out,len(seen),flush=True)
    session=l.nested(l.cli('session','start','--agent','codex','--model','gpt-6','--summary','Lowe’s 浴室柜分区采集对比'),'cli_session_id')
    try:
        l.cli('store','open','--id',l.STORE,'--expected-name',l.NAME,'--session',session,'--request-timeout','90s',json_result=False)
        args=('--store-id',l.STORE,'--session',session)
        l.paused=lambda job:False
        l.SCRIPT=l.SCRIPT.replace(b'return {rows,offset',b"""return {filters:[...new Set([...document.links].map(a=>a.href).filter(h=>h.startsWith('https://www.lowes.com/pl/bathroom-vanities-vanity-tops/bathroom-vanities/')&&h.includes('/4294684461-')))],rows,offset""")
        def fetch(i,page=1,tab=None):
            label,root=roots[i]
            t=time.monotonic()
            r,tab=l.listing(None,args,tab,l.page_url(root,page),page,set(),1)
            ids={x['id'] for x in r['rows']}
            new=ids-seen
            seen.update(ids)
            r.update(label=label,page=page,new=sorted(new),seconds=round(time.monotonic()-t,1),at=datetime.now().isoformat())
            (out/f'{i}_{page}.json').write_text(json.dumps(r,ensure_ascii=False),encoding='utf8')
            print(label,page,len(ids),len(new),r['seconds'],flush=True)
            return r,tab
        roots=l.ROOTS.copy()
        scores=[]
        tab=None
        for i in [0,9,8,7,1,2,3,4,5,6]:
            r,tab=fetch(i,1,tab)
            scores.append((len(r['new']),i))
        for _,i in sorted(scores,reverse=True)[:2]:
            tab=None
            for p in range(2,5):
                r,tab=fetch(i,p,tab)
                if not r['next'] and not r['last']: break
    finally:
        l.cli('session','end',session,timeout=30,json_result=False)
if __name__=='__main__': run()
