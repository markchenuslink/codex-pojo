"""Loopback-only gateway for the local Vite UI. Exit when its parent closes stdin."""
import sys
import threading
import uvicorn
from backend.team import create_app

if __name__ == '__main__':
    server = uvicorn.Server(uvicorn.Config(create_app('127.0.0.1/32', local_only=True),
        host='127.0.0.1', port=8173, proxy_headers=False, access_log=False))

    def wait_for_parent():
        sys.stdin.buffer.read()
        server.should_exit = True

    threading.Thread(target=wait_for_parent, daemon=True).start()
    server.run()
