"""Read public Home Depot category HTML without a browser or paid API."""
import argparse
import datetime
import json
import re
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from backend.hd_catalog import run

DEFAULT = "https://www.homedepot.com/b/Bath-Bathroom-Vanities-Bathroom-Vanities-with-Tops/N-5yc1vZcfw5"


def validate(url):
    u = urlsplit(url)
    if u.scheme != "https" or u.netloc != "www.homedepot.com" or not u.path.startswith("/b/"):
        raise ValueError("仅接受美国站 HTTPS 类目链接")
    return url


def product_id(url):
    u = urlsplit(url)
    if u.hostname != "www.homedepot.com":
        return None
    match = re.fullmatch(r"/p/(?:[^/]+/)?([0-9]{9})/?", u.path)
    return match[1] if match else None


class Listing(HTMLParser):
    def __init__(self, url):
        super().__init__()
        self.url = url
        self.items = {}
        self.next_url = self.link = self.script = None
        self.label = []

    def add(self, link, title, **extras):
        url = urljoin(self.url, link)
        pid = product_id(url)
        if not pid:
            return
        row = self.items.setdefault(pid, dict(product_id=pid, url=url, title=""))
        if len(title.strip()) > len(row["title"]):
            row["title"] = title.strip()
        row.update({k:v for k,v in extras.items() if v is not None and v != ""})

    def structured(self, obj):
        if isinstance(obj, list):
            for x in obj:
                self.structured(x)
        if not isinstance(obj, dict):
            return
        if obj.get("@type") == "Product":
            offer = obj.get("offers") or {}
            if isinstance(offer, list):
                offer = offer[0] or {}
            if not isinstance(offer, dict):
                offer = {}
            rating = obj.get("aggregateRating") or {}
            brand = obj.get("brand")
            price = str(offer.get("price",""))
            self.add(obj.get("url") or offer.get("url") or "", obj.get("name") or "",
                     price=price if offer.get("priceCurrency","USD")=="USD" and re.fullmatch(r"[0-9]+(?:[.][0-9]+)?",price) else None,
                     brand=brand.get("name") if isinstance(brand,dict) else brand,
                     model=obj.get("model"), rating=rating.get("ratingValue"),
                     reviews=rating.get("reviewCount"), image_url=obj.get("image"))
        for key in ("@graph","mainEntity","itemListElement","item"):
            self.structured(obj.get(key))

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script" and a.get("type") == "application/ld+json":
            self.script = []
        if tag in ("a","link") and a.get("href"):
            link = urljoin(self.url,a["href"])
            if "next" in (a.get("rel") or "").split() or (a.get("aria-label") or "").lower() in ("next","next page"):
                self.next_url = link
            if tag == "a":
                self.link, self.label = link, []
        if tag == "img" and self.link:
            self.add(self.link,a.get("alt") or "",image_url=a.get("src"))

    def handle_data(self, data):
        if self.script is not None:
            self.script.append(data)
        elif self.link:
            self.label.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.link:
            self.add(self.link," ".join(self.label))
            self.link = None
        if tag == "script" and self.script is not None:
            try:
                self.structured(json.loads("".join(self.script)))
            except json.JSONDecodeError:
                pass
            self.script = None


def collect(url, pages, folder, get=requests.get):
    seen, visited = set(), set()
    day = datetime.date.today().isoformat()
    category = urlsplit(url).path.split("/")[2]
    for i in range(pages):
        validate(url)
        if url in visited:
            raise ValueError("分页链接重复")
        visited.add(url)
        if i:
            time.sleep(3)
        resp = get(url, timeout=25, allow_redirects=False)
        if resp.status_code != 200:
            raise ValueError(f"HTTP {resp.status_code}，本次已保存 {len(seen)} 款")
        body = resp.content.decode("utf-8","replace")
        if re.search(r"access denied|verify you are human|please complete the captcha",body,re.I):
            raise ValueError("页面要求验证")
        parser = Listing(url)
        parser.feed(body)
        parser.close()
        rows = [x for k,x in parser.items.items() if x["title"] and k not in seen]
        if not rows:
            raise ValueError("未读到新的公开商品，页面可能需要脚本渲染")
        run(((day,category,x) for x in rows),folder)
        seen.update(x["product_id"] for x in rows)
        print("页",i+1,"新增",len(rows),"含价格",sum(bool(x.get("price")) for x in rows),"累计",len(seen))
        if not parser.next_url or urlsplit(parser.next_url).path != urlsplit(url).path:
            print("未找到同类目下一页，无法确认全量覆盖")
            break
        url = parser.next_url
    return seen


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("url",nargs="?",default=DEFAULT)
    p.add_argument("--pages",type=int,default=1)
    args = p.parse_args()
    if args.pages < 1:
        p.error("--pages 至少为 1")
    try:
        collect(args.url,args.pages,Path("hd_catalog/direct"))
    except (ValueError, requests.RequestException) as exc:
        raise SystemExit(f"停止采集：{exc}")
