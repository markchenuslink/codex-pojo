"""Run from project root with python -m backend.hd_site --seed --limit 20."""
import argparse, datetime, gzip, json, re, sqlite3, time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree as ET
import requests
from backend import hd_catalog as catalog

ROOT = "https://www.homedepot.com"
OUT = Path("hd_catalog/site")
PID = re.compile(r"/p/(?:[^/]+/)?([0-9]{9})/?$")
BOT = "CatalogCollector"

def seeds():
    yield from catalog.history()
    for file in Path("market_categories").glob("hd-*.db"):
        db = sqlite3.connect(file.resolve().as_uri()+"?mode=ro", uri=True)
        try:
            source = db.execute("select * from source").fetchone()
            if source:
                for body,stamp in db.execute("select body,started from observations join jobs on job=jobs.id"):
                    x=json.loads(body)
                    x.update(product_id=x["id"],image_url=x.get("image"))
                    yield stamp[:10],source[1],x
        finally:
            db.close()
    if Path("HD商品样本.csv").exists():
        yield from catalog.feed("HD商品样本.csv","2026-12-17")
    if Path("hd70.json").exists():
        for c,m,t,p,o,r,n,u,i in json.loads(Path("hd70.json").read_text(encoding="utf8")):
            if re.fullmatch("[0-9]{9}",str(i)):
                yield "2026-12-21",c,dict(product_id=i,model=m,title=t,price=p,original_price=o,
                    rating=r,reviews=n,source_category=u,url=ROOT+"/p/"+str(i))

def parse(html,pid,url):
    nodes=[]
    for raw in re.findall(r'<script\b[^>]*application/ld\+json[^>]*>(.*?)</script>',html,re.I|re.S):
        try:
            obj=json.loads(raw)
        except ValueError:
            continue
        nodes.extend(obj if isinstance(obj,list) else [obj])
    items=[]
    category=""
    for x in nodes:
        if not isinstance(x,dict):
            continue
        nodes.extend(x.get("@graph") or [])
        if x.get("@type")=="BreadcrumbList":
            category=" > ".join(str(a.get("name") or a.get("item",{}).get("name","")) for a in x["itemListElement"] if a.get("name") or isinstance(a.get("item"),dict))
        if x.get("@type")=="Product" and x.get("name"):
            items.append(x)
    matches=[x for x in items if str(x.get("productID"))==pid or PID.search(urlsplit(x.get("url") or "").path) and x["url"].split("?")[0].rstrip("/").endswith("/"+pid)]
    x,=matches or items
    offer=x.get("offers") or {}
    if isinstance(offer,list):
        offer=offer[0]
    rating=x.get("aggregateRating") or {}
    brand=x.get("brand")
    img=x.get("image")
    return category or x.get("category") or "待分类",dict(product_id=pid,title=x["name"],url=url,
        brand=brand.get("name") if isinstance(brand,dict) else brand,model=x.get("model") or x.get("mpn"),
        image_url=img[0] if isinstance(img,list) else img,price=offer.get("price"),
        rating=rating.get("ratingValue"),reviews=rating.get("reviewCount"),structured_data=x)

def crawl(db,limit):
    def fetch(url):
        if urlsplit(url).netloc!="www.homedepot.com" or not url.startswith(ROOT+"/"):
            raise ValueError("外部地址")
        r=requests.get(url,headers={"User-Agent":BOT},timeout=25,allow_redirects=False)
        if r.status_code!=200:
            raise RuntimeError(f"HTTP {r.status_code} {url}")
        return r.content
    rules=RobotFileParser()
    rules.parse(fetch(ROOT+"/robots.txt").decode().splitlines())
    def enqueue(url,kind):
        if url.startswith(ROOT+"/") and rules.can_fetch(BOT,url):
            db.execute("insert or ignore into queue(url,kind) values(?,?)",(url,kind))
    for url in rules.site_maps() or [ROOT+"/sitemap.xml"]:
        enqueue(url,"map")
    db.commit()
    for _ in range(limit):
        task=db.execute("select url,kind from queue where state='pending' order by rowid limit 1").fetchone()
        if not task:
            break
        url,kind=task
        time.sleep(max(3,rules.crawl_delay(BOT) or 0))
        data=fetch(url)
        with db:
            if kind=="map":
                root=ET.fromstring(gzip.decompress(data) if data.startswith(b"\x1f\x8b") else data)
                for node in root:
                    loc=(node.findtext("{*}loc") or "").strip()
                    if node.tag.endswith("sitemap"):
                        enqueue(loc,"map")
                    elif PID.fullmatch(urlsplit(loc).path):
                        enqueue(loc,"product")
            else:
                try:
                    cat,x=parse(data.decode("utf8"),PID.fullmatch(urlsplit(url).path)[1],url)
                    catalog.sync(db,[(str(datetime.date.today()),cat,x)],OUT,"",export=False)
                except (ValueError,KeyError,TypeError,AttributeError,IndexError):
                    db.execute("update queue set state='review' where url=?",(url,))
                    continue
            db.execute("update queue set state='done' where url=?",(url,))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--seed",action="store_true")
    p.add_argument("--limit",type=int,default=0)
    a=p.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    if a.seed:
        catalog.run(seeds(),OUT)
    db=sqlite3.connect(OUT/"catalog.sqlite")
    db.execute("create table if not exists queue(url text primary key,kind text,state text default 'pending')")
    db.execute('create index if not exists queue_state on queue(state)')
    if a.limit:
        try:
            crawl(db,a.limit)
        except (RuntimeError,requests.RequestException) as e:
            raise SystemExit(str(e))
        finally:
            print(db.execute("select kind,state,count(*) from queue group by 1,2").fetchall())
            if db.execute("select 1 from sqlite_master where name='snapshots'").fetchone():
                catalog.export_latest(db,OUT,0)


