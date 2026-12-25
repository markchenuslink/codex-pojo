"""Local assistant entry point. Images and source snapshots stay in .team."""
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import BytesIO
from urllib.parse import urlsplit

import requests
from PIL import Image
from backend.dot_queue import ROOT, Pair, Verdict, connect, fetch, finish, jobs
from backend.giga_client import giga_post


def picture(task):
    path,url=task
    try:
        parts=urlsplit(url)
        host=parts.hostname or ''
        if parts.scheme!='https' or not host.endswith(('.lowes.com','.thdstatic.com','.homedepot.com',
                '.gigab2b.cn','.gigab2b.com','.giga-cloud.com')) or parts.port not in (None,443):
            return None
        with requests.get(url,timeout=14,stream=True,allow_redirects=False) as r:
            if r.status_code!=200:
                return None
            content=BytesIO()
            for chunk in r.iter_content(65536):
                content.write(chunk)
                if content.tell()>12000000:
                    return None
            with Image.open(content) as im:
                if im.width*im.height>24000000:
                    return None
                im.thumbnail((1600,1600))
                im.convert('RGB').save(path,quality=93)
                return path.name
    except (OSError,ValueError,requests.RequestException,Image.DecompressionBombError):
        return None


def prepare(job):
    with closing(connect()) as db:
        row=db.execute('SELECT * FROM reviews WHERE id=? AND result IS NULL',(job,)).fetchone()
    if not row:
        raise ValueError('没有该待复核任务')
    pair=Pair(**dict(row))
    folder=ROOT/'.team'/'dot'/str(job)
    folder.mkdir(parents=True,exist_ok=True)
    data=dict(pair=pair.model_dump(),submitted=row['created'],snapshot=json.loads(row['snapshot']))
    try:
        data['current']=fetch(pair)
    except Exception:
        data['current']=None
    snap=data['current'] or data['snapshot']
    offer=snap.get('offer') or {}
    try:
        raw=giga_post('/buyer/product/detailInfo/v1',{'skus':[pair.sku]})
        detail=next(d for d in (raw if isinstance(raw,list) else raw['records']) if d['sku']==pair.sku)
    except Exception:
        detail={}
    keys='sku productName mpn category mainMaterial mainColor characteristics description assembledLength assembledWidth assembledHeight assembledWeight assembledLengthUnit assembledWeightUnit attributes customList certificationList unAvailablePlatform skuAvailable returnRate comboInfo'
    data['giga']={k:detail[k] for k in keys.split() if k in detail}
    try:
        suppliers=requests.get('http://127.0.0.1:8000/api/suppliers',timeout=12).json()['items']
        supplier=next(r for r in suppliers if r['name']==offer.get('seller'))
        data['supplier']={k:v for k,v in supplier.items() if k in 'name composite upper score label activity days checked'.split()}
    except Exception:
        data['supplier']=None
    urls=list(dict.fromkeys(u for u in [detail.get('mainImageUrl'),*(detail.get('imageUrls') or []),offer.get('image_url')] if u))
    tasks=[(folder/'platform.jpg',snap['item'].get('image') or '')]
    tasks.extend((folder/f'giga-{i:02}.jpg',u) for i,u in enumerate(urls[:25],1))
    with ThreadPoolExecutor(max_workers=5) as pool:
        data['images']=[f for f in pool.map(picture,tasks) if f]
    (folder/'evidence.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    print(folder,len(data['images']),'images','GIGA detail:',bool(detail))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['pending','prepare','finish','schema'])
    parser.add_argument('job',type=int,nargs='?')
    args=parser.parse_args()
    if args.action=='pending':
        print(json.dumps(jobs(),ensure_ascii=False))
    elif args.action=='schema':
        print(json.dumps(Verdict.model_json_schema(),ensure_ascii=False))
    elif args.action=='prepare':
        prepare(args.job)
    else:
        report=Verdict.model_validate_json(sys.stdin.buffer.read().decode('utf-8-sig'))
        finish(args.job,report)
        print('Saved',args.job)
