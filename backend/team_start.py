"""Start one gateway and reuse or launch the local business services."""
import ipaddress
import os
import shutil
import socket
import subprocess
import sys
import time

import uvicorn
from backend.team import ROOT, STATE, create_app


def certificate(ip):
    STATE.mkdir(exist_ok=True)
    cert, key = STATE / f'{ip}.crt', STATE / f'{ip}.key'
    openssl = shutil.which('openssl') or r'C:\Program Files\Git\usr\bin\openssl.exe'
    if not cert.exists() or not key.exists() or subprocess.call(
            [openssl, 'x509', '-in', cert, '-checkend', '86400', '-noout']):
        subprocess.run([openssl, 'req', '-x509', '-newkey', 'ec', '-pkeyopt',
                        'ec_paramgen_curve:prime256v1', '-nodes', '-days', '365',
                        '-subj', '/CN=GIGA Team', '-addext', f'subjectAltName=IP:127.0.0.1,IP:{ip}',
                        '-addext', 'basicConstraints=critical,CA:FALSE',
                        '-addext', 'extendedKeyUsage=serverAuth',
                        '-keyout', key, '-out', cert], check=True)
    subprocess.run([openssl, 'x509', '-in', cert, '-noout', '-sha256', '-fingerprint'], check=True)
    return str(cert), str(key)


def listening(port):
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(('127.0.0.1', port)) == 0


def start(address):
    os.chdir(ROOT)
    interface = ipaddress.ip_interface(address)
    if not any(interface.network.subnet_of(ipaddress.ip_network(net))
               for net in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')):
        raise ValueError('Use a private IPv4 subnet')
    ip = str(interface.ip)
    sockets = []
    for host in ('127.0.0.1', ip):
        sock = socket.socket()
        sock.bind((host, 8443))
        sockets.append(sock)
    STATE.mkdir(exist_ok=True)
    identity = subprocess.check_output(['whoami', '/user', '/fo', 'csv', '/nh']).split(b',')[-1].strip().strip(b'"').decode('ascii')
    subprocess.run(['icacls', STATE, '/inheritance:r', '/grant:r', f'*{identity}:(OI)(CI)F',
                    '*S-1-5-18:(OI)(CI)F', '*S-1-5-32-544:(OI)(CI)F'], check=True)
    cert, key = certificate(ip)
    app = create_app(address, ROOT/'frontend'/'team-dist')
    for port, module in [(8000, 'main'), (8002, 'lowes')]:
        if listening(port):
            continue
        log = STATE / f'{port}.log'
        with log.open('ab') as out:
            proc = subprocess.Popen([sys.executable, '-m', 'uvicorn', f'backend.{module}:app',
                                     '--host', '127.0.0.1', '--port', str(port)],
                                    stdout=out, stderr=out, creationflags=subprocess.CREATE_NO_WINDOW)
        for _ in range(120):
            if listening(port):
                break
            if proc.poll() is not None:
                raise RuntimeError(str(log))
            time.sleep(.5)
        else:
            raise TimeoutError(str(log))
    print(f'Local https://127.0.0.1:8443   LAN https://{ip}:8443', flush=True)
    config = uvicorn.Config(app, ssl_certfile=cert, ssl_keyfile=key,
                            proxy_headers=False, access_log=False)
    uvicorn.Server(config).run(sockets=sockets)


if __name__ == '__main__':
    start(sys.argv[1])
