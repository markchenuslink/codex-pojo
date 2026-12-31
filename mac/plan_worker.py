"""Run with the paired Mac's project Python. Only fixed local HD list API calls."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time

import requests
from mac import hd_budget
from mac.bridge_check import run


MAX_PAGES = 6          # 实测连续读 10 多页就会被 403，每天读到这里就收工


def bundle(ident, row, api, mode='scheduled'):
    records=api(f'items?job={ident}')
    if not records:
        return None
    return dict(schema='pojo-hd-trial-v1',node_id='mac-mini',platform='hd',category='bathroom-vanities',
                mode=mode,local_job=ident,local_state=row['state'],records=records,
                collected_at=datetime.now(timezone.utc).isoformat())


def deliver(data, post, upload):
    """Report the block first, then send whatever was collected."""
    if 'outcome' in data:
        post('mac/outcome',dict(ref=data['ref'],state=data['outcome']))
        if data.get('partial'):
            upload('partial-'+data['ref'],json.dumps(data['partial'],ensure_ascii=False).encode('utf8'))
    else:
        upload(data['ref'],None)


def queued(job, api, sleep, patience=5400, enough=3):
    """与插件的 SKU、轮换采集排队：等到没有别的采集、且本小时还有页数再开始。"""
    deadline=time.monotonic()+patience
    while True:
        with hd_budget.turn() as mine:
            pages=min(MAX_PAGES,hd_budget.left())
            if mine and pages>=enough:
                return collect(job,api,sleep,pages,lambda n: hd_budget.record('host',n))
        if time.monotonic()>=deadline or sleep(15):
            return '未启动'


def collect(job, api, sleep=time.sleep, max_pages=MAX_PAGES, opened=lambda n: None):
    cfg=job['plan']
    status=api('status')
    if status.get('cooldown') or (status.get('daily_new') or {}).get('hold'):
        return '受限停止'
    if status['plan'].get('at') or status['watch']['running'] or any(
            x['state'] in ('采集中','暂停中') for x in status['jobs']):
        return '未启动'
    ident=api('jobs',dict(provider='chrome',quantity=cfg['quantity'],max_minutes=cfg['minutes'],
                          daily=False,only_new=cfg['only_new']))['id']
    asked=False
    counted=0
    while True:
        stop=sleep(15)
        status=api('status')
        row=next((x for x in status['jobs'] if x['id']==ident),None)
        if not row:
            return '失败'
        attempts=(row.get('quality') or {}).get('attempts',0)
        if attempts>counted:
            opened(attempts-counted)
            counted=attempts
        if stop or status.get('cooldown') or any(t in str(row.get('message')) for t in ('403','429','验证码','访问受限','人机验证')):
            if row['state']=='采集中':
                try:
                    api(f'jobs/{ident}/pause',{})
                except requests.RequestException:
                    pass
            try:
                partial=bundle(ident,row,api,'partial')
            except (requests.RequestException,ValueError):
                partial=None
            return dict(outcome='受限停止',partial=partial) if partial else '受限停止'
        if not asked and row['state']=='采集中' and attempts>=max_pages:
            api(f'jobs/{ident}/pause',{})
            asked=True
        if row['state'] not in ('采集中','暂停中','运行中'):
            break
    return bundle(ident,row,api) or (row['state'] if row['state'] in ('失败','已暂停') else '无数据')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('host')
    parser.add_argument('pin')
    args=parser.parse_args()
    folder=Path.home()/'.config'/'pojo-node'
    pending=folder/'pending-hd.json'
    session=requests.Session()
    session.trust_env=False

    def api(path, data=None):
        r=session.request('GET' if data is None else 'POST','http://127.0.0.1:8000/api/hd/'+path,
                          json=data,timeout=90,allow_redirects=False)
        r.raise_for_status()
        return r.json()

    def cycle(post):
        if not pending.exists():
            job=post('tasks/claim')
            if job.get('task')!='hd-list':
                return
            try:
                def wait(seconds):
                    time.sleep(seconds)
                    try:
                        return post('mac/beat').get('stop',False)
                    except (OSError,RuntimeError):
                        pass
                result=queued(job,api,wait)
            except (requests.RequestException,ValueError,KeyError,TypeError) as exc:
                detail = ''
                if isinstance(exc, requests.HTTPError) and exc.response is not None:
                    detail = exc.response.text[:240]
                print(f"HD collect failed ({job['ref']}): {type(exc).__name__} {exc} {detail}", flush=True)
                result='失败'
            tmp=pending.with_suffix('.tmp')
            tmp.write_text(json.dumps(dict(ref=job['ref'],outcome=result) if isinstance(result,str) else dict(result,ref=job['ref']),ensure_ascii=False),encoding='utf8')
            tmp.replace(pending)
        raw=pending.read_bytes()
        data=json.loads(raw)
        def upload(key, body):
            if body is None:
                source,content=pending,raw
            else:
                source,content=folder/'partial-hd.json',body
                source.write_bytes(content)
            run(args.host,args.pin,folder,bundle=source,scheduled=body is None,key=key,sha256=hashlib.sha256(content).hexdigest())
            if body is not None:
                source.unlink()
        deliver(data,post,upload)
        pending.unlink()

    last=''
    while True:
        try:
            run(args.host,args.pin,folder,worker=cycle)
            state='connected'
        except Exception as exc:
            state=type(exc).__name__
        if state!=last:    # 同一情况只记一次日志
            print('Mac worker:',state,flush=True)
            last=state
        time.sleep(5)


if __name__=='__main__':
    main()
