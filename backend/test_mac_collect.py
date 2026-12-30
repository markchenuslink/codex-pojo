import socket
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path

import requests
import uvicorn
from fastapi import FastAPI

from backend import mac_collect


class MacCollectTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        app = FastAPI()
        mac_collect.install_admin(app, folder, lambda req: 'owner')
        mac_collect.install_bridge(app, lambda: sqlite3.connect(folder/'bridge.db'))
        sock = socket.socket()
        sock.bind(('127.0.0.1', 0))
        self.url = f'http://127.0.0.1:{sock.getsockname()[1]}'
        server = uvicorn.Server(uvicorn.Config(app, log_level='error'))
        thread = threading.Thread(target=server.run, kwargs=dict(sockets=[sock]), daemon=True)
        thread.start()
        self.addCleanup(sock.close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(setattr, server, 'should_exit', True)
        while not server.started:
            time.sleep(.02)

    def post(self, path, **kw):
        return requests.post(self.url+path, timeout=5, **kw)

    def sync(self, *rows):
        r = self.post('/v1/mac/sync', json=dict(rows=list(rows), status=dict(left=4, hourly=6)))
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def add(self, text):
        return self.post('/team/mac-collect/skus', json=dict(text=text))

    def state(self):
        return {s['pid']: s['state'] for s in requests.get(self.url+'/team/mac-collect', timeout=5).json()['skus']}

    def test_sku_round_trip(self):
        self.assertEqual(self.add('313522975, 330023052\nhttps://www.homedepot.com/p/Some-Vanity/335581044?x=1 313522975').json(),
                         dict(added=3, skipped=0))
        self.assertEqual(self.add('313522975').json(), dict(added=0, skipped=1))
        self.assertEqual(self.add('313522975 abc').status_code, 400)
        jobs = self.sync()['skus']
        self.assertEqual([j['id'] for j in jobs], ['313522975', '330023052', '335581044'])
        self.assertEqual(self.sync()['skus'], jobs)              # 回执丢失会原样再发
        first, second, third = jobs
        self.assertEqual(self.sync(dict(first, state='待采'), dict(second, state='采不到', why='商品不存在'))['skus'], [third])
        self.assertEqual(self.post('/team/mac-collect/cancel', json=dict(pid=first['id'])).status_code, 409)
        self.assertEqual(self.post('/team/mac-collect/cancel', json=dict(pid=third['id'])).status_code, 200)
        self.sync(dict(first, state='完成'))
        self.assertEqual(self.state(), {'313522975': '完成', '330023052': '采不到'})
        # 重新下单后，旧单的迟到回报不能覆盖新单
        self.add('313522975')
        self.sync(dict(first, state='完成'))
        self.assertEqual(self.state()['313522975'], '待领取')
        self.sync(dict(id='312129135', ticket='local', state='待采'))
        self.assertEqual(self.state()['312129135'], '待采')

    def test_settings(self):
        self.assertIsNone(self.sync()['settings'])               # 没保存过就不改 Mac 的设置
        self.assertEqual(self.post('/team/mac-collect', json=dict(sizes=[], pages=3)).status_code, 422)
        self.assertEqual(self.post('/team/mac-collect', json=dict(sizes=[42])).status_code, 422)
        self.assertEqual(self.post('/team/mac-collect', json=dict(pages=9)).status_code, 422)
        self.post('/team/mac-collect', json=dict(rotate=False, sizes=[60, 24, 24], pages=2, depth=4)).raise_for_status()
        self.assertEqual(self.sync()['settings'], dict(rotate=False, sizes=[24, 60], pages=2, depth=4))


if __name__ == '__main__':
    unittest.main()
