import json
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import requests
import uvicorn
from fastapi import FastAPI

from backend import mac_collect


class MacCollectTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        folder = self.root/'.team'
        folder.mkdir()
        self.connect = lambda: sqlite3.connect(folder/'bridge.db')
        app = FastAPI()
        mac_collect.install_admin(app, folder, lambda req: 'owner')
        mac_collect.install_bridge(app, self.connect, folder)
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

    def test_manual_orders_marked_first(self):
        self.add('313522975')
        with closing(self.connect()) as db, db:
            mac_collect.enqueue(db, ['330023052'], '定时')
        self.assertEqual({s['id']: s['first'] for s in self.sync()['skus']}, {'313522975': True, '330023052': False})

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

    def test_directed(self):
        with closing(sqlite3.connect(self.root/'data.db')) as db, db:
            db.executescript('''CREATE TABLE competitor_focus_plans(id INTEGER, members TEXT);
                CREATE TABLE competitor_captures(id INTEGER, created_at TEXT, giga_category TEXT);
                CREATE TABLE competitor_capture_products(id INTEGER PRIMARY KEY, capture_id INTEGER, data TEXT);
                INSERT INTO competitor_captures VALUES(1,'2026-12-29T09:00:00','Bathroom Vanities');''')
            db.execute('INSERT INTO competitor_focus_plans VALUES(1,?)', (json.dumps({'100001': '自动', '100002': '自动', '100009': '手动'}),))
            for pid, width, price, rating, reviews in (('100001', 24, 300, 4.5, 50), ('100002', 48, 900, 4.8, 10), ('100003', 24, 400, 4.9, 99)):
                db.execute('INSERT INTO competitor_capture_products(capture_id,data) VALUES(1,?)', (json.dumps(dict(
                    product_id=pid, title=f'Test {width} in. Single Sink Vanity', price=price, rating=rating, reviews=reviews)),))

        def pick(**kw):
            with closing(self.connect()) as db:
                return mac_collect.choose(self.root, db, mac_collect.Directed(full=False, **kw))
        self.assertEqual(pick(), (['100001', '100002', '100009'], 3))        # 没设标准：监测列表全部
        self.assertEqual(pick(rating=4), (['100001', '100002'], 2))          # 没有评分记录的不算达标
        self.assertEqual(pick(reviews=20, widths=[24])[0], ['100001'])
        self.assertEqual(pick(low=500)[0], ['100002'])
        self.assertEqual(pick(source='catalog', high=500, limit=1), (['100003'], 2))
        self.assertEqual(pick(source='none', fixed=['200001', '200001']), (['200001'], 1))
        self.assertEqual(pick(fixed=['100002'], limit=2), (['100002', '100001'], 3))
        for bad in (dict(low=9, high=1), dict(fixed=['abc']), dict(every=5), dict(enabled=True, full=False, source='none')):
            self.assertIn(self.post('/team/mac-collect/directed', json=bad).status_code, (400, 422))

        plan = dict(enabled=True, full=False, at='08:30', every=2, rating=4, limit=1)
        self.post('/team/mac-collect/directed', json=plan).raise_for_status()
        self.assertEqual(self.post('/team/mac-collect/preview', json=plan).json(), dict(total=2, count=1))
        tick = lambda *a: mac_collect.run_due(self.connect, self.root, datetime(2026, 12, *a))
        tick(29, 8, 29)
        self.assertEqual(self.state(), {})
        tick(29, 8, 31)
        self.assertEqual(self.state(), {'100001': '待领取'})
        tick(29, 9, 0)
        tick(30, 9, 0)                                                       # 隔 2 天，第二天不采
        self.assertEqual(self.state(), {'100001': '待领取'})
        tick(31, 9, 0)                                                       # 没采过的优先
        self.assertEqual(self.state(), {'100001': '待领取', '100002': '待领取'})

    def test_daily_full_round(self):
        with closing(sqlite3.connect(self.root/'data.db')) as db, db:
            db.execute('CREATE TABLE competitor_focus_plans(id INTEGER, members TEXT)')
            db.execute('INSERT INTO competitor_focus_plans VALUES(1,?)', (json.dumps(dict.fromkeys(['100001', '100002', '100003', '100004'], '')),))
        base = datetime(2026, 12, 29, 9)

        def tick(minutes):
            mac_collect.run_due(self.connect, self.root, base+timedelta(minutes=minutes))

        def mark(pid, state, minutes, why=''):
            with closing(self.connect()) as db, db:
                db.execute('UPDATE mac_skus SET state=?,why=?,updated=? WHERE pid=?', (state, why, (base+timedelta(minutes=minutes)).timestamp(), pid))

        def lap(minutes):
            now = base+timedelta(minutes=minutes)
            with closing(self.connect()) as db:
                return mac_collect.round_summary(mac_collect.round_state(self.root, db, mac_collect.directed(db)[0], now), now)
        self.add('100004')
        mark('100004', '完成', -60)                          # 当天开始前手动采过，不重复采
        self.post('/team/mac-collect/directed', json=dict(enabled=True, at='09:00', limit=1)).raise_for_status()
        tick(-1)
        self.assertEqual(self.state(), {'100004': '完成'})
        tick(0)
        self.assertEqual(self.state(), {'100001': '待领取', '100002': '待领取', '100003': '待领取', '100004': '完成'})
        self.assertEqual((lap(1)['total'], lap(1)['done'], lap(1)['left']), (4, 1, 3))
        mark('100001', '完成', 5)
        mark('100002', '采不到', 5, '页面卡住')
        mark('100003', '采不到', 5, '商品不存在')
        tick(10)
        self.assertEqual(self.state()['100002'], '采不到')     # 半小时后才补采
        for minutes in (40, 80):
            tick(minutes)
            self.assertEqual(self.state()['100002'], '待领取')
            self.assertEqual(self.state()['100003'], '采不到')
            mark('100002', '采不到', minutes+1, '页面卡住')
        tick(200)
        self.assertEqual(self.state()['100002'], '采不到')     # 补过两次就不再试
        self.assertEqual({k: lap(200)[k] for k in ('done', 'gone', 'failed', 'left')}, dict(done=2, gone=1, failed=1, left=0))
        with closing(sqlite3.connect(self.root/'data.db')) as db, db:
            db.execute('UPDATE competitor_focus_plans SET members=?', (json.dumps(dict.fromkeys(['100001', '100005'], '')),))
        tick(201)                                            # 中途加入的当天补上
        self.assertEqual(self.state()['100005'], '待领取')
        self.assertEqual(lap(201)['total'], 2)
        tick(24*60)                                          # 第二天全部再来一轮，没采完的不重复下单
        self.assertEqual([self.state()[p] for p in ('100001', '100005')], ['待领取', '待领取'])
        self.assertEqual(lap(24*60)['left'], 2)

    def test_full_round_now(self):
        self.assertEqual(self.post('/team/mac-collect/run', json={}).status_code, 400)
        with closing(sqlite3.connect(self.root/'data.db')) as db, db:
            db.execute('CREATE TABLE competitor_focus_plans(id INTEGER, members TEXT)')
            db.execute('INSERT INTO competitor_focus_plans VALUES(1,?)', (json.dumps({'100001': '', '100002': ''}),))
        self.assertEqual(self.post('/team/mac-collect/preview', json={}).json(), dict(total=2, count=2))
        self.assertEqual(self.post('/team/mac-collect/run', json={}).json(), dict(added=2, skipped=0))
        self.assertEqual(self.post('/team/mac-collect/run', json={}).json(), dict(added=0, skipped=2))
        self.assertEqual([s['first'] for s in self.sync()['skus']], [False, False])
        page = requests.get(self.url+'/team/mac-collect', timeout=5).json()
        self.assertEqual((page['round']['total'], page['round']['left']), (2, 2))


if __name__ == '__main__':
    unittest.main()
