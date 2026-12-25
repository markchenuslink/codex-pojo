"""Home Depot CSV/TSV snapshots and read-only historical replay."""
import argparse, csv, datetime, gzip, json, os, re, sqlite3, tempfile, urllib.request
from pathlib import Path
from decimal import Decimal

def history():
    src = sqlite3.connect("file:data.db?mode=ro", uri=True)
    try:
        for raw, category, created in src.execute("""
            select p.data,c.giga_category,c.created_at from competitor_capture_products p
            join competitor_captures c on p.capture_id=c.id order by coalesce(json_extract(p.data,'$.captured_at'),c.created_at),p.id"""):
            x = json.loads(raw)
            yield (x.get("captured_at") or created)[:10], category, x
    finally:
        src.close()

def feed(path, day):
    with open(path,"rb") as f:
        compressed = f.read(2)==b"\x1f\x8b"
    with (gzip.open if compressed else open)(path,"rt",encoding="utf-8-sig",newline="") as f:
        line=f.readline()
        f.seek(0)
        for row in csv.DictReader(f,delimiter=max(",\t|",key=line.count),strict=True):
            if None in row or None in row.values():
                raise ValueError("字段数异常")
            fields={re.sub(r"[ _#-]","",k.lower()):v.strip() for k,v in row.items()}
            def pick(*names):
                return next((fields[n] for n in names if fields.get(n)), "")
            url=pick("producturl","url","商品链接","landingpage")
            match=re.search(r"homedepot\.com/p/(?:[^/?]+/)?(\d{9})(?:[/?#]|$)",url)
            pid=pick("internet","internetnumber") or (match[1] if match else pick("productid","id"))
            if match and pid!=match[1]:
                raise ValueError("商品编号与链接冲突")
            yield day,pick("category","productcategory","categorypath","品类"),dict(
                product_id=pid,title=pick("name","title","productname","商品名","标题","商品名称"),
                model=pick("model","modelnumber","型号"),brand=pick("brand","品牌"),
                price=pick("saleprice","currentprice","price","程序价格美元","文本补读美元","美元价"),
                rating=pick("rating","评分"),reviews=pick("reviews","评论数"),url=url,
                image_url=pick("imageurl","image","主图"),source_fields=row)

def run(rows,folder,category=""):
    folder.mkdir(exist_ok=True,parents=True)
    db=sqlite3.connect(folder/"catalog.sqlite")
    try:
        sync(db,rows,folder,category)
    finally:
        db.close()

def sync(db,rows,folder,category,export=True):
    db.execute("create table if not exists snapshots(day,category,pid,price real,details,primary key(category,pid,day))")
    count=0
    with db:
        for day,cat,x in rows:
            if category.casefold() not in (cat or "").casefold():
                continue
            pid=str(x.get("product_id",""))
            if not re.fullmatch("[0-9]{9}",pid) or not cat or not x.get("title"):
                raise ValueError(f"缺编号、品类或标题，匹配行 {count+1}")
            price=str(x.get("price") or "").replace("$","").replace(",","").strip()
            if price and not re.fullmatch(r"\d+(?:\.\d+)?",price):
                raise ValueError(f"价格异常 {pid}")
            db.execute("insert or replace into snapshots values(?,?,?,?,?)",
                (day,cat,pid,float(Decimal(price)) if price else None,json.dumps(x,ensure_ascii=False)))
            count+=1
        if not count:
            raise ValueError("无匹配记录")
    if export:
        export_latest(db,folder,count)

def export_latest(db,folder,count):
    query="""with ranked as (select *,row_number() over w as rn,
        lead(price) over w as prev,lead(day) over w as prior from snapshots
        window w as (partition by category,pid order by day desc))
        select category,pid,day,price,prev,prior,details from ranked where rn=1 order by category,pid"""
    total=changes=0
    with (folder/"latest.tmp").open("w",encoding="utf-8-sig",newline="") as f:
        out=csv.writer(f)
        out.writerow("品类 Internet# 最近记录日 美元价 上次价格 上次日期 价差 品牌 型号 标题 评分 评论数 商品链接 主图".split())
        for cat,pid,day,price,prev,prior,raw in db.execute(query):
            diff=round(price-prev,2) if None not in (price,prev) else None
            x=json.loads(raw)
            values=[cat,pid,day,price,prev,prior,diff]+[x.get(k) for k in "brand model title rating reviews url image_url".split()]
            out.writerow(["'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v for v in values])
            total+=1
            changes+=bool(diff)
    db.close()
    (folder/"latest.tmp").replace(folder/"latest.csv")
    print("输入",count,"库内商品",total,"最近两次有价差",changes)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("source",help="history / download / CSV文件路径")
    p.add_argument("--category",default="")
    p.add_argument("--day",type=datetime.date.fromisoformat,default=datetime.date.today())
    p.add_argument("--out",type=Path)
    a=p.parse_args()
    folder=a.out or Path("hd_catalog")/("history" if a.source=="history" else "feed")
    if a.source=="history":
        run(history(),folder,a.category)
    elif a.source=="download":
        url=os.getenv("HD_FEED_URL","")
        if not url.startswith("https://"):
            p.error("需要授权的 HTTPS 文件地址 HD_FEED_URL")
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"feed"
            try:
                with urllib.request.urlopen(url,timeout=90) as response,path.open("wb") as dest:
                    while block:=response.read(1048576):
                        dest.write(block)
                    if response.headers.get("Content-Length") and dest.tell()!=int(response.headers["Content-Length"]):
                        raise IOError()
            except Exception:
                raise SystemExit("文件下载失败，已停止，保留原数据") from None
            run(feed(path,str(a.day)),folder,a.category)
    else:
        run(feed(a.source,str(a.day)),folder,a.category)



