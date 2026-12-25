"""Run from project root. Local sample and free live searches use separate databases."""
import argparse
import datetime
import json
import os
import re
import sqlite3
from pathlib import Path
import requests
from dotenv import load_dotenv
from backend import hd_catalog, hd_feed_check

ROOT = Path("hd_catalog")

def request(endpoint, key, **params):
    try:
        response = requests.get("https://serpapi.com/"+endpoint+".json",
                                params=dict(params, api_key=key), timeout=25, allow_redirects=False)
        if response.status_code != 200:
            raise ValueError()
        data = response.json()
        if not isinstance(data, dict) or data.get("error"):
            raise ValueError()
        return data
    except (requests.RequestException, ValueError):
        raise SystemExit("接口连接或响应异常，停止请求。请检查网络、证书和账号。") from None

def reserve(db, account, token):
    if (account.get("plan_monthly_price") != 0 or
        "free" not in str(account.get("plan_name","")).lower() or
        int(account.get("plan_searches_left") or 0) <= 0):
        raise SystemExit("未确认免费计划或无剩余免费额度，停止。")
    today = datetime.date.today().isoformat()
    with db:
        db.execute("begin immediate")
        db.execute("create table if not exists attempts(day,token,primary key(day,token))")
        used=db.execute("select count(*) from attempts where day like ?",(today[:7]+"%",)).fetchone()[0]
        if used >= 250:
            raise SystemExit("本地月度上限已到")
        if not db.execute("insert or ignore into attempts values(?,?)",(today,token)).rowcount:
            raise SystemExit("今日已尝试相同请求，跳过")
    print("本月本地请求次数",used+1,"/ 250")

def rows(data, category, day, target=None):
    products=[data.get("product_results")] if target else data.get("products")
    if not isinstance(products,list) or not products:
        raise ValueError("未返回商品")
    for item in products:
        if not isinstance(item,dict):
            raise ValueError("商品格式异常")
        pid=str(item.get("product_id") or "")
        if not re.fullmatch("[0-9]{9}",pid) or (target and pid!=target):
            raise ValueError("商品编号异常")
        image=item.get("thumbnails") or item.get("images") or ""
        while isinstance(image,list) and image:
            image=image[0]
        yield day,category,dict(product_id=pid,title=item.get("title"),brand=item.get("brand"),
            model=item.get("model_number"),price=item.get("price"),rating=item.get("rating"),
            reviews=item.get("reviews"),image_url=image if isinstance(image,str) else "",
            url=item.get("link") or "https://www.homedepot.com/p/"+pid,source_fields=item)

def main():
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--sample",type=Path)
    group.add_argument("--search")
    group.add_argument("--product")
    parser.add_argument("--offset",type=int,default=0)
    parser.add_argument("--compare",action="store_true")
    a=parser.parse_args()
    if a.offset<0 or (a.product and not re.fullmatch("[0-9]{9}",a.product)):
        parser.error("参数不正确")
    category=a.search or ("商品详情" if a.product else "文档样例")
    folder=ROOT/("offline_demo" if a.sample else "serp_detail" if a.product else "serp_search")
    if a.sample:
        data=json.loads(a.sample.read_text(encoding="utf-8-sig"))
    else:
        load_dotenv(".env")
        key=os.getenv("SERPAPI_API_KEY") or os.getenv("SERPAPI_KEY")
        if not key:
            raise SystemExit("缺少 SERPAPI_API_KEY，未发送请求")
        params=(dict(engine="home_depot_product",product_id=a.product) if a.product else
                dict(engine="home_depot",q=a.search,nao=a.offset,page_size=24))
        account=request("account",key)
        ROOT.mkdir(exist_ok=True)
        db=sqlite3.connect(ROOT/"free_usage.sqlite")
        try:
            reserve(db,account,json.dumps(params,sort_keys=True))
        finally:
            db.close()
        data=request("search",key,**params)
    day="demo" if a.sample else datetime.date.today().isoformat()
    hd_catalog.run(rows(data,category,day,a.product),folder)
    if a.compare:
        print(hd_feed_check.compare(folder/"latest.csv","Bathroom Vanities",ROOT/"history/catalog.sqlite"))

if __name__=="__main__":
    main()
