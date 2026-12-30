"""Single-flight local transport for the installed Chrome extension."""
from contextlib import ExitStack
from threading import Lock
import base64
import os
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
MIN_VIEW = 12
ERROR_GAP = 60
HD_ZINIAO_GAP = 60
HD_ZINIAO_403_RETRIES = 5
GAP = (30, 40)          # 同一站点两页之间的随机间隔（秒）
# Only explicit operator holds delay new jobs.
COOLDOWN_FILE = Path(__file__).resolve().parent.parent / ".collector-manual-hold.json"
_last = {}
_channel = Lock()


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


def block(site, *, seconds):
    data = cooldowns()
    data[site] = time.time() + seconds
    temp = COOLDOWN_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(data), encoding="utf8")
    temp.replace(COOLDOWN_FILE)


def pace(site):
    if site in _last:
        remaining = _last[site] - time.monotonic()
        if remaining > 0: time.sleep(remaining)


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


class MonitorConnectionError(ValueError):
    """Local transport failed, without an HTTP denial."""


class PlainForbidden(AccessBlocked):
    """An HTTP 403 with no detected verification prompt."""


class TemporaryReadError(ValueError):
    pass


def request(kind, url, *, transport=None):
    with _channel:
        hd_store = site_of(kind) == "hd" and isinstance(getattr(transport, "__self__", None), ZiniaoReader)
        retries = HD_ZINIAO_403_RETRIES if hd_store else 1
        for attempt in range(retries + 1):
            try:
                return _request(kind, url, transport or exchange)
            except PlainForbidden as exc:
                if attempt >= retries:
                    pacing.denied(site_of(kind))
                    raise AccessBlocked(f"原页复查 {retries} 次仍为 HTTP 403，访问受限，已停止，无法判断是否为 IP 限制") from exc
            except (TemporaryReadError, TimeoutError, ConnectionResetError) as exc:
                if kind != "hd":
                    raise
                if attempt:
                    raise ValueError(f"HD 列表重载后仍失败，已停止采集：{exc}") from exc


def _request(kind, url, transport):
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
    hd_store = site == "hd" and isinstance(getattr(transport, "__self__", None), ZiniaoReader)
    gap = max(ERROR_GAP, HD_ZINIAO_GAP) if hd_store else ERROR_GAP
    try:
        result = transport(kind, url, parsed)
        gap = HD_ZINIAO_GAP if hd_store else random.uniform(*GAP)
        return result
    except PlainForbidden:
        raise
    except AccessBlocked:
        pacing.denied(site)
        raise
    finally:
        _last[site] = time.monotonic() + gap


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
        server.job = dict(minViewMs=MIN_VIEW*1000,id=secrets.token_urlsafe(),kind=kind,url=url,
                          offset=int(parse_qs(parsed.query).get("offset",["0"])[0]))
        started = time.monotonic()
        while server.result is None:
            server.handle_request()
            if time.monotonic()-started > (155 if server.claimed else 50):
                if server.claimed:
                    raise TemporaryReadError("Chrome 页面超时，保留断点")
                raise ValueError("未连接普通 Chrome，请打开浏览器并启用前台分层采集扩展")
        data = server.result
        if data.get("blocked"):
            if data.get("error")=="HTTP 403" and data.get("challenge") is False:
                raise PlainForbidden("HTTP 403")
            raise AccessBlocked("Chrome 访问受限或需要验证，已停止 " + str(data.get("error",""))[:100])
        if not isinstance(data.get("result"),dict) or data.get("error"):
            error = str(data.get("error",""))[:160]
            if error in ("列表加载不完整，保留断点", "net::ERR_CONNECTION_RESET",
                          "net::ERR_TIMED_OUT", "net::ERR_CONNECTION_CLOSED"):
                raise TemporaryReadError(error)
            raise ValueError("Chrome 读取失败 " + error)
        return data["result"]


class ChromeReader(Reader):
    detail_transport = None

    def hd(self,url):
        from backend.competitors import listing_url
        result = request("hd",listing_url(url),transport=getattr(self,"listing_transport",None))
        if result.get("wrongSort") or result.get("interrupted"):
            raise ValueError("Chrome 排序未生效或页面跳转")
        return result

    def lowes(self,url,script,stop):
        if stop():
            return None
        result = request("lowes",url,transport=getattr(self,"listing_transport",None))
        if not result.get("popular"):
            raise ValueError("Lowe’s 排序未确认")
        return result

    def detail(self,item,hd):
        pid = str(item.get("product_id") or item.get("id"))
        url = item.get("url") or ""
        if not pid.isdigit() or urlsplit(url).path.rstrip("/").split("/")[-1] != pid:
            return {}
        kind = "hd_detail" if hd else "lowes_detail"
        result = request(kind,url,transport=self.detail_transport) if self.detail_transport else request(kind,url)
        return result if result.get("id")==pid else {}


class HeadlessFocusReader(ChromeReader):
    """One browser per HD monitoring batch, launched only after the access checks."""
    def __enter__(self):
        self.stack = ExitStack()
        self.context = None
        return self

    def __exit__(self, *exc):
        self.stack.close()

    def _context(self):
        if self.context is None:
            from playwright.sync_api import sync_playwright
            engine = self.stack.enter_context(sync_playwright())
            browser = engine.chromium.launch(channel="chrome", headless=True, timeout=25000)
            self.stack.callback(browser.close)
            self.context = browser.new_context()
            self.stack.callback(self.context.close)
        return self.context

    def detail_transport(self, kind, url, parsed):
        from backend.competitors import DETAIL, METRICS
        from playwright.sync_api import Error, TimeoutError as PageTimeout
        if kind != "hd_detail":
            raise ValueError("仅支持 Home Depot 重点监测")
        try:
            page = self._context().new_page()
            try:
                page.on("popup", lambda popup: popup.close())
                try:
                    response = page.goto(url, wait_until="domcontentloaded", timeout=45000)
                except PageTimeout as exc:
                    raise TimeoutError("商品详情加载超时") from exc
                if response and response.status in (401, 403, 429):
                    raise AccessBlocked(f"主页面访问受限 HTTP {response.status}")
                if not response or response.status >= 400:
                    raise ValueError("商品详情页面加载失败")
                earliest = time.monotonic() + MIN_VIEW
                deadline = time.monotonic() + 22
                while True:
                    dest = urlsplit(page.url)
                    if dest.scheme != "https" or dest.netloc != parsed.netloc or not dest.path.startswith("/p/"):
                        raise AccessBlocked("商品详情跳转异常，访问受限或需要验证")
                    data = page.evaluate(DETAIL)
                    if data.get("blocked") or page.evaluate(
                        r"() => /press & hold|press and hold|verify you are human/i.test(document.body.innerText.slice(0,900))"
                    ):
                        raise AccessBlocked("商品详情访问受限或需要验证")
                    if time.monotonic() >= earliest and (all(data.get(k) is not None for k in METRICS) or time.monotonic() >= deadline):
                        return data
                    page.wait_for_timeout(1000)
            finally:
                page.close()
        except Error as exc:
            raise ValueError("无头 Chrome 读取失败，已保留断点 " + str(exc)[:140]) from exc


def ziniao_monitor():
    from dotenv import dotenv_values
    if os.getenv("HD_NO_SCHEDULER")=="1" and "POJO_MONITOR_BROWSER" not in os.environ: return False
    setting=os.getenv("POJO_MONITOR_BROWSER")
    if setting is None:
        setting=dotenv_values(Path(__file__).resolve().parent.parent/".env").get("POJO_MONITOR_BROWSER","chrome")
    return setting=="ziniao"


class ZiniaoReader(ChromeReader):
    """One fixed store per monitoring batch. Never take over an existing tab."""
    def __init__(self,site):
        from backend import store_cleanup
        self.site=site
        self.store,self.name={"hd":(store_cleanup.HD,"Homedepot-D28(+D59)-IDM"),
                              "lowes":(store_cleanup.LOWES,"LOWE'S1P-TOOLCAT")}[site]
        self.session=None
        self.target=None
        self.owned=False

    def open(self):
        from backend.ziniao_client import cli,nested
        self.session=nested(cli("session","start","--agent","codex","--model","gpt-6",
                                "--summary",self.name+" 游客重点监测"),"cli_session_id")
        self.args=("--store-id",self.store,"--session",self.session)
        try:
            opened=cli("store","open","--id",self.store,"--expected-name",self.name,
                "--privacy","--session",self.session,"--request-timeout","90s",timeout=105)
            self.owned=opened.get("data",{}).get("reused") is False
        except Exception:
            self.close()
            raise
        return self

    __enter__=open

    def close(self):
        from backend.ziniao_client import cli
        if self.session:
            if self.owned:
                from backend import store_cleanup
                store_cleanup.remember(self.store)
            if self.target:
                import logging
                args=(*self.args,"--target-id",self.target)
                try:
                    cli("page","close",*args,json_result=False)
                except (ValueError,TimeoutError) as exc:
                    if "不支持 close_page" in str(exc):
                        try:
                            code=base64.b64encode(b'(()=>{setTimeout(()=>window.close(),200);return true})()').decode()
                            cli("page","exec",*args,"--base64",code)
                        except (ValueError,TimeoutError):
                            logging.warning("紫鸟专用标签页未关闭")
                    else: logging.warning("紫鸟清理失败 %s",exc)
                self.target=None
            session,self.session=self.session,None
            try: cli("session","end",session,json_result=False,timeout=30)
            except (ValueError,TimeoutError):
                import logging
                logging.warning("紫鸟监测会话收尾失败")

    def __exit__(self,*exc):
        self.close()

    def listing_transport(self,kind,url,parsed):
        from backend.ziniao_client import cli,nested,ZiniaoFailure,access_blocked
        from backend import lowes,lowes_watch
        if not self.session or site_of(kind)!=self.site:
            raise AccessBlocked("紫鸟店铺与监测平台不匹配")
        if self.site=="hd":
            from backend import competitors
            script=competitors.DETAIL if kind.endswith("_detail") else competitors.LISTING_BATCH
        elif kind=="lowes":
            script=lowes.SCRIPT.decode()
        else:
            script=base64.b64decode(lowes_watch.DETAIL).decode()
        def read(js):
            code=base64.b64encode(js.encode()).decode()
            for delay in (0,5,12):
                if delay: time.sleep(delay)
                try:
                    return nested(cli("page","exec",*args,"--base64",code,"--timeout","30000"),"result")
                except ZiniaoFailure as exc:
                    # Never repeat a navigation or a script that can change the sort order.
                    if delay==12 or not exc.retryable or "session_error" not in str(exc) or (js!=probe and not kind.endswith("_detail")):
                        raise
        probe=r"""(() => ({
          host:location.host,path:location.pathname,href:location.href,
          inspected:document.readyState==='complete' && !!document.body?.innerText.trim(),
          status:performance.getEntriesByType('navigation')[0]?.responseStatus,
          blocked:/access denied|verify you are human|captcha|press (and|&) hold|request blocked|sign in to continue/i.test(
            document.title+' '+(document.body?.innerText||'').slice(0,1000)) ||
            /verify (that )?you|human verification|security check|challenge required|验证码|人机验证/i.test(document.body?.innerText||'') ||
            [...document.querySelectorAll('iframe[src*="captcha"],iframe[src*="challenges.cloudflare.com"]')]
              .some(f=>f.offsetWidth>0 && f.offsetHeight>0 && getComputedStyle(f).visibility!=='hidden')
        }))()"""
        try:
            dest=("--target-id",self.target) if self.target else ("--new-page",)
            try:
                visit=cli("page","visit",*self.args,*dest,"--url",url,
                          "--wait-until","domcontentloaded","--timeout","45000",json_result=not self.target)
            except ZiniaoFailure as exc:
                if not self.target or not exc.retryable or "session_error" not in str(exc): raise
                time.sleep(5)
                pages=nested(cli("page","list",*self.args),"pages")
                if not any(p.get("targetId")==self.target and p.get("url")==url for p in pages): raise
                visit=None
            target=self.target=self.target or nested(visit,"targetId")
            if not target: raise AccessBlocked("紫鸟未返回独立页签")
            args=(*self.args,"--target-id",target)
            time.sleep(MIN_VIEW)
            partial=None
            for attempt in range(5):
                state=read(probe)
                if not isinstance(state,dict): raise AccessBlocked("紫鸟无法验证页面")
                status=state.get("status") or 0
                if (status==403 and self.site=="hd" and state.get("blocked") is False
                        and state.get("inspected") is True and state.get("href")==url):
                    raise PlainForbidden("HTTP 403，未发现验证提示")
                if status in (401,403,429) or state.get("blocked"):
                    raise AccessBlocked(f"紫鸟访问受限或需要验证 HTTP {status}")
                if state.get("host")!=parsed.netloc or not state.get("path","").startswith(
                    {"hd":("/b/","/s/"),"hd_detail":("/p/",),"lowes":("/pl/","/search"),"lowes_detail":("/pd/",)}[kind]):
                    raise AccessBlocked("紫鸟跳转到非目标买家页，已停止")
                if status>=400: raise ValueError(f"紫鸟 HTTP {status}")
                data=read(script)
                if not isinstance(data,dict): raise ValueError("紫鸟未返回商品数据")
                nav=data.get("nav") or {}
                if data.get("blocked") or nav.get("denied") or nav.get("challenge") or nav.get("status") in (401,403,429) or access_blocked(str(data.get("error",""))) or "访问受限" in str(data.get("error","")):
                    raise AccessBlocked("紫鸟访问受限，已停止")
                if data.get("error"): raise ValueError("紫鸟页面解析失败")
                if kind.endswith("_detail"):
                    # Re-read only the current document, never navigate or spend again.
                    if state["path"].rstrip("/").split("/")[-1]!=parsed.path.rstrip("/").split("/")[-1]:
                        return {}
                    if lowes_watch.valid(data) or attempt>=2: return data
                    time.sleep(3)
                    continue
                if kind!="lowes": return data
                if data.get("popular") and data.get("rows"):
                    # Lazy-rendered cards can arrive in groups of eight on the same page.
                    expected=min(24,data.get("total") or 24)
                    score=(sum(lowes_watch.valid(r) for r in data["rows"]),len(data["rows"]))
                    if score[0]>=expected: return data
                    if partial is None or score>best:
                        partial,best=data,score
                if attempt<4: time.sleep(3)
            if partial is not None: return partial
            raise ValueError("紫鸟未读到有效榜单")
        except ZiniaoFailure as exc:
            raise MonitorConnectionError("紫鸟连接失败 · "+str(exc)) from exc

    detail_transport=listing_transport
