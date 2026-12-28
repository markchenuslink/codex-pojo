import hashlib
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
                db.execute("INSERT INTO node_state VALUES('mac-mini',0)")
                db.commit()
                self.assertEqual(status('claim/mock'),403)
            finally:
                server.should_exit=True
                thread.join(5)
                db.close()
