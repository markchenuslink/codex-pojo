"""Single-flight local transport for the installed Chrome extension."""
import json
import random
import secrets
import socket
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from backend import pacing
from backend.public_browser import AccessBlocked, Reader

ADDRESS = ("127.0.0.1", 18765)
ORIGIN = "chrome-extension://pkfehpcjfojhoicokjhhcndimopaadlp"
GAP = (8, 12)          # 同一站点两页之间的随机间隔（秒）
COOLDOWN = 60 * 60     # 受限后同站点暂停访问的时长（秒）
COOLDOWN_FILE = Path(__file__).resolve().parent.parent / ".collector-cooldown.json"
_last = {}


def site_of(kind):
    return "hd" if kind.startswith("hd") else "lowes"


def cooldowns():
    try:
        data = json.loads(COOLDOWN_FILE.read_text(encoding="utf8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def cooling(site):
    """Seconds left before this site may be opened again."""
    return max(0, int(cooldowns().get(site, 0) - time.time()))


def block(site):
    data = cooldowns()
    data[site] = time.time() + COOLDOWN
    temp = COOLDOWN_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(data), encoding="utf8")
    temp.replace(COOLDOWN_FILE)


def pace(site):
    if site in _last:
        time.sleep(max(0, _last[site] + random.uniform(*GAP) - time.monotonic()))


class Bridge(HTTPServer):
    # Windows 用独占绑定；macOS/Linux 需允许复用，否则每页要等约 30 秒端口释放
    allow_reuse_address = not hasattr(socket, "SO_EXCLUSIVEADDRUSE")

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class Handler(BaseHTTPRequestHandler):
    timeout = 4

    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.headers.get("Origin") != ORIGIN or self.headers.get("X-Collector") != "1":
            return self.send_error(403)
        server = self.server
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 <= n <= 2000000:
                return self.send_error(413)
            data = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(data, dict):
                return self.send_error(400)
        except (ValueError, OSError):
            return self.send_error(400)
        if self.path == "/take" and not server.claimed:
            server.claimed = True
            payload = server.job
        elif self.path == "/done" and server.claimed and data.get("id") == server.job["id"]:
            server.result = data
            payload = {"ok":True}
        else:
            return self.send_error(409)
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def request(kind, url):
    parsed = urlsplit(url)
    host = "www.homedepot.com" if kind.startswith("hd") else "www.lowes.com"
    paths = {"hd":("/b/","/s/"),"lowes":("/pl/","/search"),"hd_detail":("/p/",),"lowes_detail":("/pd/",)}
    if parsed.scheme != "https" or parsed.netloc != host or not parsed.path.startswith(paths[kind]):
        raise ValueError("Chrome 目标站点或路径不符")
    site = site_of(kind)
    left = cooling(site)
    if left:
        raise AccessBlocked(f"访问受限冷却中，约 {left // 60 + 1} 分钟后可再试，本次未打开网页")
    pace(site)
    if kind.endswith("_detail"):
        pacing.spend(site)
    try:
        return exchange(kind, url, parsed)
    except AccessBlocked:
        block(site)
        pacing.denied(site)
        raise
    finally:
        _last[site] = time.monotonic()


def exchange(kind, url, parsed):
    limit = time.monotonic()+180
    while True:
        try:
            server = Bridge(ADDRESS, Handler)
            break
        except OSError as exc:
            if time.monotonic() >= limit:
                raise ValueError("Chrome 采集通道忙，请检查本机端口 18765") from exc
            time.sleep(0.5)
    with server:
        server.timeout = 1
        server.claimed = False
        server.result = None
        server.job = dict(id=secrets.token_urlsafe(),kind=kind,url=url,
                          offset=int(parse_qs(parsed.query).get("offset",["0"])[0]))
        started = time.monotonic()
        while server.result is None:
            server.handle_request()
            if time.monotonic()-started > (155 if server.claimed else 50):
                raise ValueError("Chrome 页面超时，保留断点" if server.claimed else
                                 "未连接普通 Chrome，请打开浏览器并启用前台分层采集扩展")
        data = server.result
        if data.get("blocked"):
            raise AccessBlocked("Chrome 访问受限或需要验证，已停止 " + str(data.get("error",""))[:100])
        if not isinstance(data.get("result"),dict) or data.get("error"):
            raise ValueError("Chrome 读取失败 " + str(data.get("error",""))[:160])
        return data["result"]


class ChromeReader(Reader):
    def hd(self,url):
        from backend.competitors import listing_url
        result = request("hd",listing_url(url))
        if result.get("wrongSort") or result.get("interrupted"):
            raise ValueError("Chrome 排序未生效或页面跳转")
        return result

    def lowes(self,url,script,stop):
        if stop():
            return None
        result = request("lowes",url)
        if not result.get("popular"):
            raise ValueError("Lowe’s 排序未确认")
        return result

    def detail(self,item,hd):
        pid = str(item.get("product_id") or item.get("id"))
        url = item.get("url") or ""
        if not pid.isdigit() or urlsplit(url).path.rstrip("/").split("/")[-1] != pid:
            return {}
        result = request("hd_detail" if hd else "lowes_detail",url)
        return result if result.get("id")==pid else {}
