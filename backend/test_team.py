"""Exercise the gateway over TLS with a temporary DB and fake business services."""
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import requests
import uvicorn
from backend import team, team_start


class TeamTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for module, attr, value in [(team, 'DB', root/'test.db'), (team_start, 'STATE', root)]:
            replacement = patch.object(module, attr, value)
            replacement.start()
            self.addCleanup(replacement.stop)
        cert, key = team_start.certificate('10.168.1.249')
        sock = socket.socket()
        sock.bind(('127.0.0.1', 0))
        self.url = 'https://127.0.0.1:'+str(sock.getsockname()[1])
        app = team.create_app('10.168.1.249/24')
        server = uvicorn.Server(uvicorn.Config(app, ssl_certfile=cert, ssl_keyfile=key,
                                               proxy_headers=False, log_level='error'))
        thread = threading.Thread(target=server.run, kwargs={'sockets':[sock]}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(setattr, server, 'should_exit', True)
        for _ in range(100):
            if server.started:
                break
            time.sleep(.025)
        self.cert = cert

    def client(self):
        client = requests.Session()
        client.trust_env = False
        client.verify = self.cert
        client.headers.update(Host='127.0.0.1:8443', Origin='https://127.0.0.1:8443')
        self.addCleanup(client.close)
        return client

    def test_permissions(self):
        admin, staff, guest = self.client(), self.client(), self.client()
        url = self.url
        login, member = url+'/team/login', url+'/team/member'
        password = 'temporary-test-only'
        self.assertEqual(guest.get(url+'/api/products').status_code, 401)
        self.assertEqual(guest.get(url+'/team/me',headers={'Host':'foreign'}).status_code,403)
        self.assertEqual(admin.post(login,json=dict(name='owner',password=password)).status_code,200)
        self.assertEqual(admin.get(url+'/team/me').json()['user']['role'],'admin')
        for client, role in [(staff,'operator'),(guest,'viewer')]:
            data = dict(name=role,password=password,role=role,enabled=True,create=True)
            self.assertEqual(admin.post(member,json=data).status_code,200)
            self.assertEqual(client.post(login,json=data).status_code,200)
            self.assertEqual(client.get(url+'/team/manage').status_code,403)
            self.assertEqual(client.put(url+'/lowes/plan').status_code,403)
            self.assertEqual(client.delete(url+'/api/competitors/captures/1').status_code,403)
            self.assertEqual(client.post(url+'/api/sheets/review/configure').status_code,403)
        with patch.object(team,'forward',return_value=team.Response('ok')) as proxy:
            self.assertEqual(guest.get(url+'/api/overview').status_code,200)
            self.assertEqual(guest.post(url+'/lowes/jobs').status_code,403)
            self.assertEqual(staff.post(url+'/lowes/jobs').status_code,200)
            self.assertEqual(staff.post(url+'/api/sheets/xlsx').status_code,200)
            self.assertEqual(staff.post(url+'/lowes/jobs',headers={'Origin':'https://foreign'}).status_code,403)
            self.assertEqual(proxy.call_count,3)
        data.update(enabled=False,create=False,password='')
        self.assertEqual(admin.post(member,json=data).status_code,200)
        self.assertEqual(guest.get(url+'/api/overview').status_code,401)
        logs=admin.get(url+'/team/manage').json()['logs']
        self.assertTrue(any(l['action']=='POST /lowes/jobs' and l['status']==403 for l in logs))
        self.assertNotIn(password,str(logs))
        self.assertEqual(staff.post(url+'/team/logout').status_code,200)
        self.assertIsNone(staff.get(url+'/team/me').json()['user'])

    def test_member_grants_and_session_revocation(self):
        admin, staff = self.client(), self.client()
        login = self.url+'/team/login'
        member = self.url+'/team/member'
        auth = dict(name='staff',password='temporary-test-only')
        self.assertEqual(admin.post(login,json={**auth,'name':'owner'}).status_code,200)
        data = dict(**auth,role='operator',enabled=True,create=True,permissions=['watch'])
        self.assertEqual(admin.post(member,json=data).status_code,200)
        self.assertEqual(staff.post(login,json=auth).json()['permissions'],['watch'])
        self.assertEqual(staff.post(member,json=data).status_code,403)
        with patch.object(team,'forward',return_value=team.Response('ok')):
            for path in ['/api/hd/watch/run','/lowes/categories/watch/run']:
                self.assertEqual(staff.post(self.url+path).status_code,200)
            for path in ['/lowes/jobs','/api/agent/decide','/api/sheets/xlsx']:
                self.assertEqual(staff.post(self.url+path).status_code,403)
            self.assertEqual(staff.get(self.url+'/api/export/listings.csv').status_code,403)
            data.update(create=False,password='',permissions=['invalid'])
            self.assertEqual(admin.post(member,json=data).status_code,400)
            data.update(permissions=['collect','export'])
            self.assertEqual(admin.post(member,json=data).status_code,200)
            self.assertEqual(staff.get(self.url+'/api/overview').status_code,401)
            self.assertEqual(staff.post(login,json=auth).status_code,200)
            self.assertEqual(staff.post(self.url+'/lowes/jobs').status_code,200)
            self.assertEqual(staff.post(self.url+'/lowes/watch/run').status_code,403)
            self.assertEqual(staff.get(self.url+'/api/export/listings.csv').status_code,200)
            self.assertEqual(admin.post(member,json={**data,'name':'owner'}).status_code,400)

    def test_local_login(self):
        sock = socket.socket()
        sock.bind(('127.0.0.1',0))
        url = 'http://127.0.0.1:'+str(sock.getsockname()[1])
        server = uvicorn.Server(uvicorn.Config(team.create_app('127.0.0.1/32',local_only=True),
            proxy_headers=False,log_level='error'))
        thread = threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True)
        thread.start()
        self.addCleanup(thread.join,5)
        self.addCleanup(setattr,server,'should_exit',True)
        for _ in range(100):
            if server.started: break
            time.sleep(.025)
        local = self.client()
        local.headers.update(Host='127.0.0.1:5173',Origin='http://127.0.0.1:5173')
        auth = dict(name='owner',password='temporary-test-only')
        self.assertEqual(local.post(url+'/team/login',json=auth,headers={'Origin':'http://other'}).status_code,403)
        self.assertEqual(local.post(url+'/team/login',json=auth).status_code,200)
        self.assertEqual(local.get(url+'/team/manage').json()['members'][0]['role'],'admin')
        self.assertEqual(local.post(url+'/team/logout',json={}).status_code,200)
        self.assertIsNone(local.get(url+'/team/me').json()['user'])
        self.assertEqual(self.client().post(self.url+'/team/login',json=auth).status_code,200)

    def test_node_control(self):
        from backend import nodes
        (team.DB.parent/'nodes.json').write_text('{"test":{"name":"Mac","ip":"100.100.1.2","user":"mark"}}')
        owner, staff = self.client(), self.client()
        url = self.url+'/team/nodes'
        self.assertEqual(owner.get(url).status_code,401)
        auth = dict(name='owner',password='temporary-test-only')
        owner.post(self.url+'/team/login',json=auth).raise_for_status()
        auth.update(name='staff')
        owner.post(self.url+'/team/member',json=dict(**auth,role='operator',enabled=True,create=True)).raise_for_status()
        staff.post(self.url+'/team/login',json=auth).raise_for_status()
        self.assertEqual(staff.get(url).status_code,403)
        self.assertEqual(staff.post(url+'/test/ping').status_code,403)
        self.assertEqual(owner.post(url+'/test/shell').status_code,404)
        self.assertEqual(owner.post(url+'/unknown/ping').status_code,404)
        owner.post(url+'/test/disable').raise_for_status()
        self.assertEqual(owner.post(url+'/test/ping').status_code,409)
        owner.post(url+'/test/enable').raise_for_status()
        def check(peer, data):
            self.assertEqual(len(data),65536)
            self.assertEqual(owner.post(url+'/test/ping').status_code,409)
            return '通过'
        with patch.object(nodes,'verify',side_effect=check):
            self.assertEqual(owner.post(url+'/test/verify').json()['result'],'通过')
        state = owner.get(url).json()
        self.assertEqual(state['nodes'][0]['last']['actor'],'owner')
        self.assertEqual(len(state['logs']),3)

    def test_collection_instructions(self):
        owner, staff = self.client(), self.client()
        url = self.url+'/team/instructions'
        key = dict(market='hd',category='Bathroom Vanities')
        self.assertEqual(owner.get(url,params=key).status_code,401)
        auth = dict(name='owner',password='temporary-test-only')
        owner.post(self.url+'/team/login',json=auth).raise_for_status()
        auth.update(name='staff')
        member = dict(**auth,role='operator',enabled=True,create=True,permissions=['collect'])
        owner.post(self.url+'/team/member',json=member).raise_for_status()
        staff.post(self.url+'/team/login',json=auth).raise_for_status()
        data = dict(**key,kind='list',prompt='核对价格',revision=0)
        self.assertEqual(staff.post(url,json=data).status_code,403)
        self.assertEqual(owner.post(url,json=data).json()['revision'],1)
        self.assertEqual(owner.post(url,json=data).status_code,409)
        self.assertEqual(staff.get(url,params=key).json()['list']['prompt'],'核对价格')
        for change in [dict(market='lowes'),dict(category='Other')]:
            self.assertEqual(owner.get(url,params={**key,**change}).json(),{})
        self.assertEqual(owner.post(url,json=dict(data,kind='review')).status_code,200)
        self.assertEqual(owner.post(url,json=dict(data,prompt='',revision=1)).json()['prompt'],'')
        owner.post(self.url+'/team/member',json=dict(member,create=False,permissions=[])).raise_for_status()
        staff.post(self.url+'/team/login',json=auth).raise_for_status()
        self.assertEqual(staff.get(url,params=key).status_code,403)

    def test_trial_inbox(self):
        from backend import node_bridge, hd_trials
        import sqlite3
        from contextlib import closing
        state=team.DB.parent
        node_bridge.create(state,'127.0.0.1')
        with closing(sqlite3.connect(state/'bridge.db')) as db, db:
            db.execute("INSERT INTO pull_jobs VALUES('pending','abc',88,88,NULL)")
            db.execute("INSERT INTO hd_trials VALUES('done','xyz',1,3,'{}')")
            hd_trials.index_records(db,'done',[{'pid':'7'},{'pid':'7'},{'title':'test'}])
        admin=self.client()
        url=self.url+'/team/hd-trials'
        self.assertEqual(admin.get(url).status_code,401)
        admin.post(self.url+'/team/login',json=dict(name='owner',password='temporary-test-only')).raise_for_status()
        plan_url=self.url+'/team/mac-plan'
        self.assertEqual(self.client().post(plan_url,json={}).status_code,401)
        self.assertFalse(admin.get(plan_url).json()['plan']['enabled'])
        self.assertEqual(admin.post(plan_url,json=dict(quantity=1001)).status_code,422)
        admin.post(plan_url,json=dict(enabled=True,at='08:35',quantity=1000)).raise_for_status()
        self.assertEqual(admin.get(plan_url).json()['plan']['quantity'],1000)
        result=admin.get(url,params={'ref':'done'}).json()
        self.assertEqual(result['batches'][0]['ref'],'pending')
        self.assertEqual(result['batches'][1]['flagged'],2)
        self.assertEqual(len(result['items']),3)

    def test_hd_compare(self):
        import json,sqlite3
        from contextlib import closing
        from backend.nodes import compare_trials
        path=team.DB.parent/'test-compare.db'
        with closing(sqlite3.connect(path)) as db,db:
            db.execute('CREATE TABLE competitor_captures(id INTEGER PRIMARY KEY,created_at TEXT,data TEXT,giga_category TEXT)')
            for n in (2,1):
                db.execute('INSERT INTO competitor_captures(created_at,data,giga_category) VALUES(?,?,?)',
                           (f'2026-12-0{n}',json.dumps([dict(product_id='7',price=n)]),'Bathroom Vanities'))
        items=[dict(pid=pid,body=json.dumps(dict(price=price)),issue='') for pid,price in [('7',2),('7',3),('8',1)]]
        compare_trials(path,items)
        self.assertEqual([i['comparison'] for i in items],['指标一致','指标有差异','库中未见'])
        self.assertEqual(items[1]['changes']['price'],[2,3])
