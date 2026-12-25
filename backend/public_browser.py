"""One disposable Chrome instance per public listing page. No account profile."""
from contextlib import contextmanager
from urllib.parse import urlsplit
import os
import time


class AccessBlocked(ValueError):
    """Do not retry a denial as an empty or slow listing."""


@contextmanager
def listing_page(url, host):
    dest = urlsplit(url)
    if dest.scheme != "https" or dest.netloc != host:
        raise ValueError("采集地址不属于目标平台")
    try:
        from playwright.sync_api import sync_playwright, Error
    except ImportError as exc:
        raise ValueError("请在后端环境安装 playwright") from exc
    try:
        with sync_playwright() as engine:
            browser = engine.chromium.launch(channel="chrome", headless=os.getenv("MARKET_HEADLESS") == "1", timeout=25000)
            try:
                ctx = browser.new_context(locale="en-US", viewport={"width":1440,"height":1000})
                ctx.route("**/*", lambda route: route.abort() if route.request.resource_type in
                          ("media","font") else route.continue_())
                page = ctx.new_page()
                ctx.on("page", lambda other: other.close() if other != page else None)
                response = page.goto(url, wait_until="domcontentloaded", timeout=45000)
                if not response or urlsplit(page.url).netloc != host:
                    raise ValueError(f"{host} 未返回页面或跳转到其他站点")
                if response.status in (401, 403, 429):
                    raise AccessBlocked(f"{host} 主文档 HTTP {response.status}，访问受限")
                if response.status >= 400:
                    raise ValueError(f"{host} 主文档 HTTP {response.status}")
                page.wait_for_selector("body", state="attached")
                body = page.locator("body").inner_text()[:900].lower()
                if any(marker in body for marker in ("access denied","verify you are human","press & hold","captcha")):
                    raise AccessBlocked(f"{host} HTTP {response.status} 页面显示访问受限或需要验证")
                yield page
            finally:
                browser.close()
    except Error as exc:
        raise ValueError("Playwright 页面异常，已保留断点 " + str(exc)[:150]) from exc


class Reader:
    def hd(self, url):
        from backend import competitors as c
        with listing_page(c.listing_url(url), "www.homedepot.com") as page:
            page.wait_for_selector('a[href*="/p/"] h3, [data-testid="product-pod"]', timeout=22000)
            result = page.evaluate(c.LISTING_BATCH)
            if result.get("wrongSort"):
                raise ValueError("Home Depot 排序未确认")
            if result.get("interrupted"):
                nav = result.get("nav") or {}
                if nav.get("challenge") or nav.get("denied") or nav.get("status") in (401,403,429):
                    raise AccessBlocked("Home Depot 加载期间访问受限或需要验证")
                raise ValueError("Home Depot 采集时页面跳转，已保留断点")
            return result

    def lowes(self, url, script, stop):
        with listing_page(url, "www.lowes.com") as page:
            deadline = time.monotonic() + 75
            result = {}
            while time.monotonic() < deadline:
                if stop():
                    return None
                page.wait_for_timeout(1500)
                result = page.evaluate(script)
                if result.get("error"):
                    if "访问受限" in result["error"]:
                        raise AccessBlocked("Lowe’s 加载后显示访问受限或需要验证")
                    raise ValueError(result["error"].replace("紫鸟", "Chrome"))
                if result.get("popular") and result.get("rows"):
                    total = result.get("total")
                    needed = min(24, max(1, total-result["offset"])) if total else 24
                    if len(result["rows"]) >= needed:
                        return result
                    if not total and time.monotonic() > deadline-50:
                        return result
            raise ValueError(result.get("waiting") or "Lowe’s 排序或商品未就绪，保留断点")

