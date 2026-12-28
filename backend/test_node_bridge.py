import hashlib
import json
import os
import socket
import sqlite3
import ssl
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import requests
import uvicorn
from backend import team_start, node_bridge
from mac.bridge_check import run


class BridgeTest(unittest.TestCase):
    def test_protocol(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict('os.environ',{'POJO_NODE_TOKEN':''}):
            state = Path(folder)
            with patch.object(team_start,'STATE',state):
                cert,key=team_start.certificate('127.0.0.1')
            db=sqlite3.connect(state/'accounts.db')
            db.execute('CREATE TABLE node_state(id TEXT,enabled INTEGER)')
            sock=socket.socket()
            sock.bind(('127.0.0.1',0))
            port=sock.getsockname()[1]
            config=uvicorn.Config(node_bridge.create(state,'127.0.0.1'),proxy_headers=False,
                ssl_keyfile=key,ssl_certfile=cert,log_level='error')
            server=uvicorn.Server(config)
            thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True)
            thread.start()
            try:
                for i in range(100):
                    if server.started: break
                    time.sleep(.03)
                pin=hashlib.sha256(ssl.PEM_cert_to_DER_cert(Path(cert).read_text())).hexdigest()
                with self.assertRaisesRegex(RuntimeError,'fingerprint'):
                    run('127.0.0.1','invalid',state,port)
                run('127.0.0.1',pin,state,port)
                url=f'https://127.0.0.1:{port}/v1/'
                def status(path):
                    return requests.post(url+path,verify=cert,timeout=4).status_code
                self.assertEqual(status('pair'),409)
                self.assertEqual(status('heartbeat'),401)
                bundle=state/'hd_trial_upload_bundle.json'
                raw=json.dumps(dict(schema='pojo-hd-trial-v1',records=[dict(pid=n) for n in range(88)])).encode().ljust(127375)
                bundle.write_bytes(raw)
                key='a'*32
                sha=hashlib.sha256(raw).hexdigest()
                with sqlite3.connect(state/'bridge.db') as setup:
                    setup.execute('INSERT INTO pull_jobs VALUES(?,?,?,?,NULL)',(key,sha,len(raw),88))
                setup.close()
                ack=run('127.0.0.1',pin,state,port,bundle=bundle,collect_cache=True)
                self.assertFalse(ack['duplicate'])
                self.assertIsNone(run('127.0.0.1',pin,state,port,bundle=bundle,collect_cache=True))
                for repeat in (True,):
                    ack=run('127.0.0.1',pin,state,port,bundle=bundle,key=key,sha256=sha)
                    self.assertEqual(ack['duplicate'],repeat)
                with sqlite3.connect(state/'bridge.db') as store:
                    self.assertEqual(store.execute('SELECT count(*) FROM trial_items').fetchone()[0],88)
                    self.assertEqual(store.execute('SELECT payload FROM hd_trials').fetchall(),[(raw,)])
                store.close()
                def upload(data,claimed=None):
                    return requests.post(url+'hd-trials',data=data,verify=cert,timeout=4,
                        headers={'Authorization':'Bearer '+os.environ['POJO_NODE_TOKEN'],
                                 'Content-Type':'application/json','X-Pojo-Schema':'pojo-hd-trial-v1',
                                 'Idempotency-Key':key,'X-Content-SHA256':claimed or hashlib.sha256(data).hexdigest()}).status_code
                self.assertEqual(upload(raw+b' '),409)
                self.assertEqual(upload(raw,'0'*64),422)
                self.assertEqual(upload(b'{"records":[]}'),422)
                self.assertEqual(upload(b' '*(2**21+1)),413)
                self.assertEqual(status('hd-trials'),401)
                from mac.plan_worker import collect
                def poll(post):
                    return post('mac/poll')
                def claim():
                    return run('127.0.0.1',pin,state,port,worker=poll)
                self.assertIsNone(claim()['task'])
                with sqlite3.connect(state/'bridge.db') as cfg:
                    cfg.execute('INSERT INTO mac_plan VALUES(1,?,?,?)',(json.dumps(dict(enabled=True,at='00:00')),'tester',time.time()))
                cfg.close()
                with patch('backend.mac_plan.central_gate',return_value='cooldown'):
                    self.assertIsNone(claim()['task'])
                with patch('backend.mac_plan.central_gate',return_value=''):
                    plan=claim()
                    self.assertEqual(plan['task'],'hd-list')
                    self.assertIsNone(claim()['task'])
                self.assertEqual(collect(plan,lambda path:dict(cooldown=15)),'受限停止')
                def fake(path,data=None):
                    if path=='status':
                        return dict(plan={},watch=dict(running=False),jobs=[dict(id=7,state='完成')])
                    if path=='jobs': return dict(id=7)
                    self.assertEqual(path,'items?job=7')
                    return [dict(id=45,title='test')]
                record=collect(plan,fake,lambda n:None)
                bundle.write_text(json.dumps(record))
                digest=hashlib.sha256(bundle.read_bytes()).hexdigest()
                ack=run('127.0.0.1',pin,state,port,bundle=bundle,key=plan['ref'],sha256=digest)
                self.assertEqual(ack['record_count'],1)
                db.execute("INSERT INTO node_state VALUES('mac-mini',0)")
                db.commit()
                self.assertEqual(status('claim/mock'),403)
            finally:
                server.should_exit=True
                thread.join(5)
                db.close()
