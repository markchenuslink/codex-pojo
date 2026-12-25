"""Read-only Home Depot connector. No local price fallback."""
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit
import re
import requests
from fastapi import FastAPI, HTTPException, Path
from backend.hd_site import ROOT, PID, parse

app = FastAPI(title="Home Depot 公开商品实时查询")

def fail(reason, status=None, code=502):
    raise HTTPException(code, {"reason":reason,"upstream_status":status})

def fetch(pid):
    url = ROOT + "/p/" + pid
    with requests.Session() as session:
        for _ in range(4):
            parts = urlsplit(url)
            match = PID.fullmatch(parts.path)
            if parts.scheme != "https" or parts.netloc != "www.homedepot.com" or not match or match[1] != pid:
                fail("redirect_rejected")
            with session.get(url, timeout=(10,20), allow_redirects=False,stream=True) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers["Location"])
                    continue
                if r.status_code != 200:
                    fail("access_denied" if r.status_code in (401,403,429) else "upstream_http",r.status_code)
                body = bytearray()
                for block in r.iter_content(65536):
                    body.extend(block)
                    if len(body)>12000000:
                        fail("response_too_large",200)
                return url, body.decode("utf-8","replace")
    fail("too_many_redirects")

@app.get("/api/hd/live/products/{pid}")
def product(pid:str=Path(pattern=r"^[0-9]{9}$")):
    try:
        url,html = fetch(pid)
    except requests.exceptions.SSLError:
        fail("tls_error")
    except requests.Timeout:
        fail("upstream_timeout",code=504)
    except requests.exceptions.ProxyError:
        fail("proxy_error")
    except requests.RequestException:
        fail("connection_error")
    return decode_product(pid,url,html)

def decode_product(pid,url,html):
    if re.search(r"<title[^>]*>\s*(Access Denied|Just a moment|Robot Check)",html,re.I):
        fail("access_denied",200)
    try:
        category,x=parse(html,pid,url)
        raw=x["structured_data"]
        offer=raw.get("offers") or {}
        if isinstance(offer,list):
            offer=offer[0]
        ids=set()
        for key in ("url","@id"):
            hit=PID.fullmatch(urlsplit(str(raw.get(key,""))).path)
            if hit:
                ids.add(hit[1])
        if re.fullmatch("[0-9]{9}",str(raw.get("productID"))):
            ids.add(str(raw["productID"]))
        if ids and ids!={pid}:
            fail("product_mismatch",200)
        if not ids and str(raw.get("sku"))!=pid:
            fail("identity_unverified",200)
        return dict(x,category=category,source_url=url,source="homedepot.com",currency=offer.get("priceCurrency"),
                    availability=offer.get("availability"),specifications=raw.get("additionalProperty"),
                    fetched_at=datetime.now(timezone.utc).isoformat())
    except (ValueError,TypeError,KeyError,IndexError,AttributeError):
        fail("product_jsonld_unavailable",200)
