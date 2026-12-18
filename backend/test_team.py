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
