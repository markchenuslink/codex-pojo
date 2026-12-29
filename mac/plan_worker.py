"""Run with the paired Mac's project Python. Only fixed local HD list API calls."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time

import requests
from mac.bridge_check import run


def collect(job, api, sleep=time.sleep):
    cfg=job['plan']
    status=api('status')
    if status.get('cooldown') or (status.get('daily_new') or {}).get('hold'):
        return '受限停止'
    if status['plan'].get('at') or status['watch']['running'] or any(
            x['state'] in ('采集中','暂停中') for x in status['jobs']):
        return '未启动'
    ident=api('jobs',dict(provider='chrome',quantity=cfg['quantity'],max_minutes=cfg['minutes'],
                          daily=False,only_new=cfg['only_new']))['id']
    while True:
        stop=sleep(15)
        status=api('status')
        row=next((x for x in status['jobs'] if x['id']==ident),None)
        if not row:
            return '失败'
        if stop or status.get('cooldown') or any(t in str(row.get('message')) for t in ('403','429','验证码','访问受限','人机验证')):
            if row['state']=='采集中':
                try:
                    api(f'jobs/{ident}/pause',{})
                except requests.RequestException:
                    pass
            return '受限停止'
        if row['state'] not in ('采集中','暂停中','运行中'):
            break
    records=api(f'items?job={ident}')
    if not records:
        return row['state'] if row['state'] in ('失败','已暂停') else '无数据'
    return dict(schema='pojo-hd-trial-v1',node_id='mac-mini',platform='hd',category='bathroom-vanities',
                mode='scheduled',local_job=ident,local_state=row['state'],records=records,
                collected_at=datetime.now(timezone.utc).isoformat())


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
                result=collect(job,api,wait)
            except (requests.RequestException,ValueError,KeyError,TypeError):
                result='失败'
            tmp=pending.with_suffix('.tmp')
            tmp.write_text(json.dumps(dict(ref=job['ref'],outcome=result) if isinstance(result,str) else dict(result,ref=job['ref']),ensure_ascii=False),encoding='utf8')
            tmp.replace(pending)
        raw=pending.read_bytes()
        data=json.loads(raw)
        if data.get('outcome')=='受限停止':
            post('blocks',dict(ref=data['ref'],platform='hd',reason='restricted'))
        elif 'outcome' in data:
            post('mac/outcome',dict(ref=data['ref'],state=data['outcome']))
        else:
            run(args.host,args.pin,folder,bundle=pending,scheduled=True,key=data['ref'],sha256=hashlib.sha256(raw).hexdigest())
        pending.unlink()

    while True:
        try:
            run(args.host,args.pin,folder,worker=cycle)
        except Exception as exc:
            print('Mac worker:',type(exc).__name__,flush=True)
        time.sleep(60)


if __name__=='__main__':
    main()
