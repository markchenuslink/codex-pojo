"""Python 3.9+ Mac acceptance client. Does not open any marketplace."""
import argparse
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
from pathlib import Path
import ssl


def run(host, pin, folder, port=8743, *, bundle=None, key=None, sha256=None, collect_cache=False, worker=None, scheduled=False):
    ipaddress.IPv4Address(host)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    # Private self-signed server. Pin the whole DER certificate before sending HTTP.
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    file = folder/'POJO_NODE_TOKEN'
    token = os.environ.get('POJO_NODE_TOKEN') or (file.read_text().strip() if file.exists() else '')

    def post(path, body=None, expected=200):
        conn = http.client.HTTPSConnection(host,port,context=context,timeout=15)
        try:
            conn.connect()
            actual = hashlib.sha256(conn.sock.getpeercert(binary_form=True)).hexdigest()
            if not hmac.compare_digest(actual,pin.lower().replace(':','')):
                raise RuntimeError('TLS fingerprint mismatch')
            headers = {'Content-Type':'application/json'}
            if token:
                headers['Authorization']='Bearer '+token
            if isinstance(body,bytes):
                headers.update({'Idempotency-Key':key,'X-Content-SHA256':sha256,
                                'X-Pojo-Schema':'pojo-hd-trial-v1'})
                payload = body
            else:
                payload = json.dumps(body or {})
            conn.request('POST','/v1/'+path,payload,headers)
            response = conn.getresponse()
            if response.status != expected:
                raise RuntimeError(f'{path}: HTTP {response.status}')
            return json.loads(response.read()) if expected==200 else None
        finally:
            conn.close()

    if worker:
        if not token:
            raise RuntimeError('Pair first')
        return worker(post)
    if collect_cache:
        if not token or bundle is None:
            raise RuntimeError('Pair first and specify --bundle')
        post('heartbeat')
        job = post('claim/cached-hd')
        if job['task'] is None:
            print('No queued cache task')
            return
        if job['task'] != 'cached-hd' or bundle.name != 'hd_trial_upload_bundle.json':
            raise RuntimeError('Only the local HD trial bundle is supported')
        key,sha256 = job['key'],job['sha256']
    if bundle is not None:
        if not token or not key or not sha256:
            raise RuntimeError('Pair first, then provide --key and --sha256')
        raw = bundle.read_bytes()
        if hashlib.sha256(raw).hexdigest() != sha256:
            raise RuntimeError('Local file digest mismatch')
        count = len(json.loads(raw.decode('utf-8-sig'))['records'])
        if collect_cache and (len(raw),count) != (job['size'],job['total']):
            raise RuntimeError('Unexpected file size or record count')
        receipt = post('tasks/result' if scheduled else 'hd-trials',raw)
        if (receipt['sha256'],receipt['bytes'],receipt['record_count'],receipt['idempotency_key'],
            receipt['status']) != (sha256,len(raw),count,key,'pending_review'):
            raise RuntimeError('Unexpected receipt. Keep queued file.')
        print(json.dumps(receipt))
        return receipt

    if not token:
        with open(file,'x',opener=lambda name,flags: os.open(name,flags,0o600)) as out:
            try:
                token = post('pair')['POJO_NODE_TOKEN']
            except Exception:
                out.close()
                file.unlink()
                raise
            out.write(token)
    os.environ['POJO_NODE_TOKEN']=token
    info = post('heartbeat')
    if info['node']!='mac-mini' or info['mode']!='simulation':
        raise RuntimeError('Unexpected node or mode')
    print('TLS, authentication, heartbeat OK')
    post('claim/disabled',expected=403)
    post('claim/cooldown',expected=423)
    print('Simulated disabled and cooldown blocks OK')
    task = post('claim/mock')
    if task['task']!='acceptance-v1' or 'MOCK-001' not in task['prompt']:
        raise RuntimeError('Unexpected task')
    data = dict(task=task['task'],receipt=task['receipt'],pid='MOCK-001',price_cents=1234)
    first = post('result',data)
    again = post('result',data)
    state = post('status')
    if first['count']!=1 or again!={'duplicate':True,'count':1} or not state['done']:
        raise RuntimeError('Result verification failed')
    print('Mock prompt, result, deduplication and server receipt OK',state)


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('host')
    parser.add_argument('pin')
    parser.add_argument('--collect-cache',action='store_true')
    parser.add_argument('--bundle',type=Path)
    parser.add_argument('--key')
    parser.add_argument('--sha256')
    args = parser.parse_args()
    run(args.host,args.pin,Path.home()/'.config'/'pojo-node',
        bundle=args.bundle,key=args.key,sha256=args.sha256,collect_cache=args.collect_cache)
