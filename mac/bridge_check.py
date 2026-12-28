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


def run(host, pin, folder, port=8743):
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
            conn.request('POST','/v1/'+path,json.dumps(body or {}),headers)
            response = conn.getresponse()
            if response.status != expected:
                raise RuntimeError(f'{path}: HTTP {response.status}')
            return json.loads(response.read()) if expected==200 else None
        finally:
            conn.close()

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
    args = parser.parse_args()
    run(args.host,args.pin,Path.home()/'.config'/'pojo-node')
