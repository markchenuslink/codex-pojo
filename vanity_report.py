"""Merge local Lowe's captures by product ID without changing the live database."""
import csv,json,sqlite3
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parent
OUT=ROOT/'浴室柜采集'
KEYS='id brand title price high rating reviews image url'.split()
FIELDS=KEYS+['at','source','status','filled']
def dump(name,fields,items):
    path=OUT/(name+'.csv')
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fields,extrasaction='ignore')
        w.writeheader()
        for item in items:
            w.writerow({k:("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@')) else v) for k,v in item.items()})
    with path.open(encoding='utf-8-sig',newline='') as f:
        rows=list(csv.DictReader(f))
        assert len(rows)==len(items)
        if 'id' in fields:
            assert len({x['id'] for x in rows})==len(rows)
            assert all(x['url'].rstrip('/').endswith('/'+x['id']) for x in rows)
def pages():
    return sorted((json.loads(f.read_text(encoding='utf8')) for f in ROOT.glob('vanities_20*/*.json')),key=lambda r:r['at'])
def main():
    OUT.mkdir(exist_ok=True)
    data={}
    def add(x,at,src):
        pid=x['id']
        old=data.get(pid,{})
        obj=dict(x,at=at,source=src)
        carried=[]
        for group in [('brand',),('image',),('title',),('price','high'),('reviews','rating')]:
            if all(obj.get(k) in ('',None) for k in group):
                for k in group:
                    if old.get(k) not in ('',None):
                        obj[k]=old[k]
                        carried.append(k)
        obj['filled']=','.join(carried)
        data[pid]=obj
    with sqlite3.connect((ROOT/'lowes.db').as_uri()+'?mode=ro',uri=True) as db:
        for job,at,body in db.execute('select job,started,body from observations join jobs on job=jobs.id order by started,job'):
            add(json.loads(body),at,'job '+str(job))
    base=set(data)
    stats=[]
    groups={}
    for r in pages():
        kind='Most Popular' if r.get('popular') else r.get('sortLabel') or 'default'
        src=f"{kind} / {r['label']} / {r['page']}"
        rows={x['id']:x for x in r['rows']}
        new=rows.keys()-data.keys()
        hist=rows.keys()-base
        s=groups.setdefault(kind,[set(),0,0])
        s[0].update(hist)
        s[1]+=r['seconds']
        s[2]+=len(rows)
        stats.append(dict(source=src,at=r['at'],count=len(rows),outside_history=len(hist),net_new=len(new),
            price_new=sum(rows[k].get('price') is not None for k in new),seconds=r['seconds'],
            new_per_min=round(len(new)*60/r['seconds'],2),total=r.get('total'),root=r['root']))
        for x in rows.values(): add(x,r['at'],src)
    for pid,x in data.items(): x['status']='历史' if pid in base else '新增'
    fresh=[x for k,x in data.items() if k not in base]
    dump('去重全表',FIELDS,list(data.values()))
    dump('本次新增',FIELDS,fresh)
    dump('逐页收益',list(stats[0]),stats)
    print(len(base),len(data),len(fresh),{k:sum(x.get(k) not in ('',None) for x in fresh) for k in KEYS})
    for k,(ids,t,n) in groups.items(): print(k,len(ids),round(t),n)
    for x in stats: print(x['source'],x['count'],x['outside_history'],x['net_new'],x['seconds'])
if __name__=='__main__': main()
