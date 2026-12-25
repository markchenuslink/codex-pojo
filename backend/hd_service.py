"""Single-process local collector. Run with python -m backend.hd_service."""
import os
import re
import secrets
import time
from collections import deque
from contextlib import closing
from datetime import date
from threading import Lock
from urllib.parse import quote, urlsplit

import requests
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend import hd_live, hd_read_api as catalog
from backend.hd_catalog import sync
from backend.hd_public_listing import Listing
from backend.hd_site import ROOT, PID

folder = catalog.DB.parents[1] / "api"
original = catalog.DB
lock = Lock()
calls = deque()


def authorize(x_api_key: str = Header("")):
    key = os.getenv("HD_LOCAL_API_KEY")
    if key and not secrets.compare_digest(key.encode(), x_api_key.encode()):
        raise HTTPException(401, "API Key 无效")
    with lock:
        now = time.monotonic()
        while calls and calls[0] < now - 60:
            calls.popleft()
        if len(calls) >= 60:
            raise HTTPException(429, "每分钟最多 60 次调用")
        calls.append(now)


app = FastAPI(title="Home Depot 商品数据中心", version="1.1")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost","127.0.0.1"])
app.include_router(catalog.app.router, dependencies=[Depends(authorize)])
from fastapi import APIRouter
api = APIRouter(prefix="/v1", dependencies=[Depends(authorize)])


@app.on_event("startup")
def initialize():
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "catalog.db"
    if not target.exists():
        with closing(catalog.sqlite3.connect(original.as_uri()+"?mode=ro", uri=True)) as src, closing(catalog.sqlite3.connect(folder/"seed.db")) as dst:
            src.backup(dst)
        (folder/"seed.db").replace(target)
    catalog.DB = target


def identify(url):
    try:
        u = urlsplit(url.strip())
        m = PID.fullmatch(u.path)
        if u.scheme == "https" and u.netloc == "www.homedepot.com" and m:
            return m[1]
    except ValueError:
        pass
    raise HTTPException(422, "请输入美国站 https://www.homedepot.com/p/ 商品链接")


class Item(BaseModel):
    url: str
    zipcode: str | None = None


class Saved(Item):
    html: str = Field(max_length=12000000)
    observed_on: date


class Batch(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=10)


def save(x, day):
    raw = x.pop("structured_data")
    x.update(description=raw.get("description"), images=raw.get("image"),
             variants=raw.get("hasVariant") or raw.get("isVariantOf"),
             manuals=raw.get("subjectOf"), observed_on=day)
    if x["currency"] != "USD":
        x["price"] = None
    with closing(catalog.sqlite3.connect(catalog.DB)) as db:
        try:
            sync(db, [(day, str(x["category"]), x)], folder, "", export=False)
        except ValueError as err:
            raise HTTPException(422, str(err))
    return x


@api.post("/scrape")
def scrape(item: Item):
    if item.zipcode:
        raise HTTPException(422, "暂不支持地区报价")
    x = hd_live.product(identify(item.url))
    return save(x, x["fetched_at"][:10])


@api.post("/import")
def saved(item: Saved):
    if item.zipcode or item.observed_on > date.today():
        raise HTTPException(422, "不支持地区报价或未来日期")
    pid = identify(item.url)
    x = hd_live.decode_product(pid,ROOT+"/p/"+pid,item.html)
    x["source"] = "saved_html"
    x["imported_at"] = x.pop("fetched_at")
    return save(x,item.observed_on.isoformat())


@api.post("/batch")
def batch(data: Batch):
    ids = list(dict.fromkeys(map(identify,data.urls)))
    rows = []
    for i,pid in enumerate(ids):
        if i:
            time.sleep(2)
        try:
            rows.append(scrape(Item(url=ROOT+"/p/"+pid)))
        except HTTPException as e:
            rows.append(dict(product_id=pid,error=e.detail))
            if isinstance(e.detail,dict) and e.detail.get("reason")=="access_denied":
                break
    return dict(results=rows, skipped=ids[len(rows):])


@api.get("/search")
def live_search(q: str = catalog.Query(min_length=1,max_length=120)):
    url = ROOT+"/s/"+quote(q,safe="")
    try:
        with requests.get(url,timeout=(8,20),allow_redirects=False,stream=True) as r:
            if r.status_code!=200:
                hd_live.fail("upstream_http",r.status_code)
            parser = Listing(url)
            body = r.raw.read(12000001,decode_content=True)
            if len(body)>12000000:
                hd_live.fail("response_too_large")
            parser.feed(body.decode("utf8","replace"))
            parser.close()
    except requests.RequestException:
        hd_live.fail("connection_error")
    rows = [x for x in parser.items.values() if x["title"]]
    if not rows:
        hd_live.fail("no_public_results")
    return dict(source_url=url,items=rows)


@api.get("/snapshots/{pid}")
def snapshots(pid: str):
    rows = catalog.read("select day,category,details from snapshots where pid=? order by day desc",(pid,))
    if not rows:
        raise HTTPException(404,"无记录")
    for row in rows:
        row["details"]=catalog.json.loads(row["details"])
    return rows


app.include_router(api)


@app.get("/",include_in_schema=False)
def home():
    return FileResponse(catalog.Path(__file__).with_name("hd_service.html"))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app,host="127.0.0.1",port=18763)
