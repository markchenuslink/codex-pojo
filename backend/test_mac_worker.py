import hashlib
import socket
import sqlite3
import ssl
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import uvicorn
from backend import chrome_reader, node_bridge, pacing, team_start
from mac import plan_worker as worker
from mac.bridge_check import run

JOB = dict(ref='mac-hd-20261228-list',plan=dict(quantity=100,minutes=30,only_new=True))


class Site:
    """Local HD backend. Each poll reads two more pages; deny_at stops with a 403."""
    def __init__(self, deny_at=None, items=3): self.pages=0; self.deny_at=deny_at; self.items=items; self.state='采集中'; self.paused=0; self.started=False

    def __call__(self, path, data=None):
        if path=='jobs': self.started=True; return dict(id='1')
        if path=='jobs/1/pause': self.state='已暂停'; self.paused+=1; return {}
        if path.startswith('items'): return [dict(product_id=str(i)) for i in range(self.items)]
        message=''
        if self.started and self.state=='采集中':
            self.pages+=2
            if self.deny_at and self.pages>=self.deny_at: self.state,message='已暂停','访问受限 HTTP 403'
        rows=[dict(id='1',state=self.state,message=message,quality=dict(attempts=self.pages))] if self.started else []
        return dict(cooldown=0,daily_new=None,plan=dict(at=''),watch=dict(running=False),jobs=rows)


class WorkerTest(unittest.TestCase):
    def test_stops_at_page_cap_and_uploads(self):
        site=Site()
        result=worker.collect(JOB,site,lambda s:None)
        self.assertEqual((site.pages,site.paused,len(result['records'])),(worker.MAX_PAGES,1,3))

    def test_denial_keeps_what_was_collected(self):
        result=worker.collect(JOB,Site(deny_at=4),lambda s:None)
        self.assertEqual((result['outcome'],len(result['partial']['records'])),('受限停止',3))
        self.assertEqual(worker.collect(JOB,Site(deny_at=2,items=0),lambda s:None),'受限停止')

    def test_windows_cools_down_and_stores_partial(self):
        folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict('os.environ',{'POJO_NODE_TOKEN':''}))
        with patch.object(team_start,'STATE',folder): cert,key=team_start.certificate('127.0.0.1')
        sock=socket.socket(); sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(node_bridge.create(folder,'127.0.0.1'),proxy_headers=False,ssl_keyfile=key,ssl_certfile=cert,log_level='error'))
        thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True); thread.start()
        def stop(): server.should_exit=True; thread.join(5)
        self.addCleanup(stop)
        while not server.started and thread.is_alive(): time.sleep(.03)
        pin=hashlib.sha256(ssl.PEM_cert_to_DER_cert(Path(cert).read_text())).hexdigest()
        run('127.0.0.1',pin,folder,port)
        with closing(sqlite3.connect(folder/'bridge.db')) as db, db:
            db.execute("INSERT INTO mac_runs VALUES(?,1,100,'已领取')",(JOB['ref'],))
        def post(path,body): return run('127.0.0.1',pin,folder,port,worker=lambda send:send(path,body))
        def upload(key,body):
            file=folder/'partial.json'; file.write_bytes(body)
            run('127.0.0.1',pin,folder,port,bundle=file,key=key,sha256=hashlib.sha256(body).hexdigest())
        data=dict(worker.collect(JOB,Site(deny_at=4),lambda s:None),ref=JOB['ref'])
        with patch.object(chrome_reader,'cooling',return_value=0),patch.object(chrome_reader,'block') as block,patch.object(pacing,'denied') as denied:
            worker.deliver(data,post,upload)
            worker.deliver(data,post,upload)          # 断线重试不会重复入库
        block.assert_called_once_with('hd'); denied.assert_called_once_with('hd')
        with closing(sqlite3.connect(folder/'bridge.db')) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM trial_items').fetchone()[0],3)
            self.assertEqual(db.execute('SELECT state FROM mac_runs').fetchone()[0],'受限停止')


if __name__=='__main__': unittest.main()
