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
    def test_background_start(self):
        """无窗口启动时输出进日志；端口已有人听时能看出来。"""
        with tempfile.TemporaryDirectory() as folder, patch.object(node_bridge,'STATE',Path(folder)), \
                patch('sys.stdout',None), patch('sys.stderr',None):
            node_bridge.background_log()
            import sys
            print('started')
            uvicorn.Config(None).configure_logging()
            sys.stdout.close()
            self.assertIn('started',(Path(folder)/'bridge.log').read_text(encoding='utf8'))
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port=sock.getsockname()[1]
            self.assertFalse(node_bridge.occupied('127.0.0.1',port))
            sock.listen()
            self.assertTrue(node_bridge.occupied('127.0.0.1',port))

    def test_protocol(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict('os.environ',{'POJO_NODE_TOKEN':''}):
            state = Path(folder)
            self.enterContext(patch('backend.agent_store.DB',state/'agent.db'))
            self.enterContext(patch('backend.chrome_reader.COOLDOWN_FILE',state/'cooldown.json'))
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
                    return post('tasks/claim')
                def claim():
                    return run('127.0.0.1',pin,state,port,worker=poll)
                self.assertIsNone(claim()['task'])
                with sqlite3.connect(state/'bridge.db') as cfg:
                    cfg.execute('INSERT INTO mac_plan VALUES(1,?,?,?)',(json.dumps(dict(enabled=True,at='00:00',quantity=1000)),'tester',time.time()))
                cfg.close()
                with patch('backend.chrome_reader.cooling',return_value=60), patch('requests.Session.get',side_effect=AssertionError('Windows collector dependency')), patch('backend.pacing.status',side_effect=sqlite3.OperationalError('offline')):
                    from concurrent.futures import ThreadPoolExecutor
                    with ThreadPoolExecutor(4) as pool:
                        replies=list(pool.map(lambda _:claim(),range(4)))
                    self.assertEqual(sum(bool(r['task']) for r in replies),1)
                    plan=next(r for r in replies if r['task'])
                    self.assertEqual(plan['list_allowance'],1000)
                    self.assertEqual(plan['task'],'hd-list')
                    self.assertIsNone(claim()['task'])
                self.assertEqual(collect(plan,lambda path:dict(cooldown=15)),'受限停止')
                def fake(path,data=None):
                    if path=='status':
                        return dict(plan={},watch=dict(running=False),jobs=[dict(id=7,state='完成')])
                    if path=='jobs':
                        self.assertEqual(data['quantity'],1000)
                        return dict(id=7)
                    self.assertEqual(path,'items?job=7')
                    return [dict(id=i+1,title='test'*300) for i in range(1000)]
                record=collect(plan,fake,lambda n:None)
                record['ref']=plan['ref']
                bundle.write_text(json.dumps(record))
                digest=hashlib.sha256(bundle.read_bytes()).hexdigest()
                ack=run('127.0.0.1',pin,state,port,bundle=bundle,key=plan['ref'],sha256=digest,scheduled=True)
                self.assertEqual(ack['record_count'],1000)
                self.assertTrue(run('127.0.0.1',pin,state,port,bundle=bundle,key=plan['ref'],
                                    sha256=digest,scheduled=True)['duplicate'])
                from backend import mac_plan
                from fastapi import FastAPI, HTTPException
                app=FastAPI()
                mac_plan.install_admin(app,state,lambda req:'admin')
                start=next(r.endpoint for r in app.routes if r.path=='/team/mac-plan/start')
                with sqlite3.connect(state/'bridge.db') as cfg:
                    cfg.execute('DELETE FROM mac_plan')
                cfg.close()
                settings=mac_plan.Plan(quantity=1000,only_new=False)
                with patch('backend.chrome_reader.cooling',return_value=60):
                    start(None,settings)
                with self.assertRaises(HTTPException):
                    start(None,settings)
                manual=claim()
                self.assertIn('-manual-',manual['ref'])
                self.assertFalse(manual['plan']['only_new'])
                self.assertIsNone(claim()['task'])
                record['ref']=manual['ref']
                bundle.write_text(json.dumps(record))
                ack=run('127.0.0.1',pin,state,port,bundle=bundle,key=manual['ref'],
                        sha256=hashlib.sha256(bundle.read_bytes()).hexdigest(),scheduled=True)
                self.assertEqual(ack['record_count'],1000)
                self.assertEqual(claim()['note'],'计划已停用')
                for path in ('tasks/claim','tasks/result','blocks'):
                    self.assertEqual(status(path),401)
                ref='mac-hd-20000101-list'
                with sqlite3.connect(state/'bridge.db') as cfg:
                    cfg.execute("INSERT INTO mac_runs VALUES(?,?,1,'已领取')",(ref,time.time()))
                cfg.close()
                def checks(post):
                    report=dict(ref=ref,platform='hd',reason='429')
                    first=post('blocks',report)
                    self.assertFalse(first['duplicate'])
                    self.assertEqual(first['cooldown_seconds'],0)
                    self.assertFalse((state/'cooldown.json').exists())
                    self.assertTrue(post('blocks',report)['duplicate'])
                    self.assertFalse(post('mac/beat')['stop'])
                    self.assertIsNone(post('tasks/claim')['detail_budget'])
                    post('blocks',dict(report,ref=plan['ref']),expected=409)
                    with patch('backend.chrome_reader.cooling',return_value=0):
                        beat=post('mac/beat')
                        self.assertFalse(beat['stop'])
                        self.assertIsNone(beat['detail_budget'])
                run('127.0.0.1',pin,state,port,worker=checks)
                db.execute("INSERT INTO node_state VALUES('mac-mini',0)")
                db.commit()
                self.assertEqual(status('claim/mock'),403)
            finally:
                server.should_exit=True
                thread.join(5)
                db.close()
