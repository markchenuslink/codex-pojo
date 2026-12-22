"""Apify TopAPI transport for Home Depot captures. No browser dependencies."""
import json
import os
import re
import time
from datetime import datetime, timezone
from decimal import Decimal

import requests

ROOT = "https://api.apify.com/v2"
ACTOR = "topapi~home-depot-scraper"


def provider():
    value = os.getenv("HD_CAPTURE_PROVIDER", "topapi").strip().lower()
    if value not in ("topapi","ziniao"):
        raise ValueError("HD_CAPTURE_PROVIDER 只能是 topapi 或 ziniao")
    return value


def token():
    return os.getenv("APIFY_TOKEN", "").strip() or os.getenv("APIFY_API_TOKEN", "").strip()


def budget():
    amount = Decimal(os.getenv("HD_TOPAPI_MAX_USD", "0.10"))
    if not amount.is_finite() or amount < Decimal("0.0004"):
        raise ValueError("请检查 HD_TOPAPI_MAX_USD")
    return amount


def request(method, path, **kwargs):
    if not token():
        raise ValueError("TopAPI 未配置 APIFY_TOKEN，请设置后重启后端，或选择紫鸟")
    try:
        r = requests.request(method, ROOT + path, headers={"Authorization": "Bearer " + token()},
                             timeout=(10, 40), allow_redirects=False, **kwargs)
        if not 200 <= r.status_code < 300:
            raise RuntimeError(f"Apify HTTP {r.status_code}，请检查授权、额度和运行记录")
        return r.json()
    except (requests.RequestException, ValueError):
        raise RuntimeError("Apify 网络或响应异常，请核对控制台运行记录后再试") from None


def payload(urls, ids, limit):
    data = dict(zipCode=os.getenv("HD_TOPAPI_ZIP","95131"), maxItems=limit,
                includeDetails=False, includeStoreAvailability=False, includeReviews=False,
                includeQuestions=False, includeFacets=False, monitorMode=False)
    if ids:
        data["productIds"] = ids[:limit]
    else:
        data.update(startUrls=urls, maxResultsPerQuery=min(3000,limit))
    return data


def normalize(raw, source, stamp):
    pid = str(raw.get("itemId",""))
    if not re.fullmatch(r"[0-9]{9}",pid) or not raw.get("title"):
        return None
    item = dict(product_id=pid, title=raw["title"], brand=raw.get("brand") or "",
                model=raw.get("modelNumber") or "", image_url=raw.get("thumbnail") or "",
                url=raw.get("url") or f"https://www.homedepot.com/p/{pid}",
                captured_at=stamp, source_category=source, provider="topapi")
    for key, field in (("price","price"),("rating","rating"),("reviews","reviewsCount"),
                       ("position","position"),("original_price","originalPrice"),
                       ("store_quantity","storeQuantity"),("online_quantity","onlineQuantity"),
                       ("store_id","storeId"),("store_sku","storeSku"),("in_stock","inStock"),
                       ("zip_code","zipCode"),("category_path","categoryPath")):
        item[key] = raw.get(field)
    return item


def collect(db, row, cp, items, seen):
    from backend import competitors as c, focus, hd_daily

    def save(message):
        row.checkpoint = json.dumps(cp)
        row.error = "TopAPI · " + message
        db.commit()

    def interrupted():
        db.refresh(row,["status"])
        return (row.status=="暂停中" or (cp.get("deadline") and datetime.now().isoformat() >= cp["deadline"])
                or (cp.get("day") and cp["day"] != str(datetime.now().date())))

    category = cp["category"]
    target = cp.get("daily_target")
    if not cp.get("api_run"):
        ids = cp.get("pending",[])
        if cp.get("details_only"):
            pool = c.daily_pool(db,row.giga_category)
            ids = [pid for pid,days in pool.items() if not c.complete(days.get(datetime.now().date(),{}))]
        if (cp.get("focus") or cp.get("details_only")) and not ids:
            row.status="完成"
            cp["url"]=None
            return save("没有待补商品")
        urls = [cp.get("partition_url") or c.CATEGORIES[category][1]]
        if category=="bathroom-vanities":
            urls.append(c.CATEGORIES["without-tops"][1])
            urls.extend(u for u in c.latest_scan(db).get("queue",[]) if c.branch_for(u))
            urls=list(dict.fromkeys(urls))
        amount=budget()
        wanted=len(ids) or (target-len(seen) if target else 3000*len(urls))
        limit=min(wanted,int(amount/Decimal("0.0004")),len(ids) or 3000*len(urls))
        if limit<=0:
            raise ValueError("本次无可执行额度")
    else:
        urls,ids,wanted,amount,limit=[],[],cp["api_wanted"],None,cp["api_limit"]
    state=remote(cp,save,interrupted,urls,ids,wanted,amount,limit)
    if not state:
        row.status="已暂停" if cp.get("aborted") else "失败"
        db.commit()
        return
    past=set()
    if cp.get("mode")=="new":
        past=set(hd_daily.first_dates(db))
    source=focus.SOURCE if cp.get("focus") else c.CATEGORIES[category][0]
    while cp.get("api_offset",0)<cp["api_limit"]:
        if interrupted():
            row.status="已暂停"
            return save("暂停读取，已保留云端运行编号")
        off=cp.get("api_offset",0)
        batch=request("GET","/datasets/"+state["defaultDatasetId"]+"/items",
                      params={"offset":off,"limit":min(250,cp["api_limit"]-off),"clean":"true"})
        if not isinstance(batch,list):
            raise ValueError("TopAPI 数据集格式异常")
        if not batch:
            break
        new=[]
        for raw in batch:
            item=normalize(raw,source,cp["api_stamp"])
            if not item:
                continue
            pid=item["product_id"]
            if target and len(seen)>=target:
                break
            if pid in seen or pid in past or pid in items or (target and not c.reviewed(item)):
                continue
            if cp.get("focus") and (pid not in cp["pending"] or not focus.valid(item) or not item["rating"]):
                continue
            items[pid]=item
            seen.add(pid)
            new.append(item)
        cp.update(api_offset=off+len(batch),pages=cp.get("pages",0)+1,
                  added=len(items),daily_count=len(seen))
        if cp.get("daily_new") and new:
            db.execute(c.sqlite_insert(hd_daily.FirstSeen).on_conflict_do_nothing(index_elements=["pid"]),
                       [dict(pid=x["product_id"],day=cp["day"]) for x in new])
        c.save_page(db,row.id,"topapi-"+str(off),row.url,off+1,cp["api_offset"],
                    batch[0].get("totalResults") or cp["api_limit"],new)
        row.data=json.dumps(list(items.values()),ensure_ascii=False)
        save(f"读取 {cp['api_offset']} 条，入库 {len(items)} 款")
    if cp.get("focus"):
        cp["failed"]=[pid for pid in cp["pending"] if pid not in items]
        cp["pending"]=[]
    cp["url"]=None
    row.status="完成" if (len(seen)>=target if target else len(items)>=cp["api_wanted"]) else "不完整"
    save(f"返回 {cp.get('api_offset',0)} 条，入库 {len(items)} 款，目标 {cp['api_wanted']}，单次上限 {cp['api_limit']} · {cp['api_run']}")

def info():
    return dict(hd_provider=provider(),topapi_ready=bool(token()),topapi_budget=str(budget()))


def remote(cp,save,interrupted,urls,ids,wanted,amount,limit):
    if not cp.get("api_run"):
        if not token():
            raise ValueError("请设置 APIFY_TOKEN 或选择紫鸟")
        if cp.get("api_starting"):
            raise ValueError("提交结果未知，请先核对 Apify 控制台")
        if interrupted():
            cp["aborted"]=True
            return save("启动前已暂停")
        cp.update(api_limit=limit,api_budget=str(amount),api_starting=True,api_wanted=wanted)
        save(f"正在提交，最多 {limit} 条，费用上限 ${amount}")
        body=payload(urls,ids,limit)
        if cp.get("mode")=="new" and not ids:
            body["sortBy"]="newest"
        result=request("POST",f"/actors/{ACTOR}/runs",params={"maxTotalChargeUsd":str(amount)},
                       json=body)["data"]
        cp.update(api_run=result["id"],api_starting=False)
        save("运行中 "+cp["api_run"])
    path="/actor-runs/"+cp["api_run"]
    while True:
        state=request("GET",path,params={"waitForFinish":3})["data"]
        if state["status"]=="SUCCEEDED":
            break
        if state["status"] not in ("READY","RUNNING","TIMING-OUT","ABORTING"):
            cp["url"]=None
            cp["terminal"]=True
            return save("远端任务 "+state["status"]+"，请核对 "+cp["api_run"])
        if interrupted():
            request("POST",path+"/abort")
            cp["aborted"]=True
            cp["url"]=None
            return save("已请求终止远端任务，已处理部分可能计费")
        time.sleep(1)
    cp.setdefault("api_stamp",state.get("finishedAt") or datetime.now(timezone.utc).isoformat())
    return state


def fetch_scope(cp,save,stop,urls,ids,wanted):
    amount=budget()
    limit=min(wanted,int(amount/Decimal("0.0004")),len(ids) or 3000)
    state=remote(cp,save,stop,urls,ids,wanted,amount,limit)
    if not state:
        raise ValueError("TopAPI 已停止，请检查远端任务")
    offset=0
    while offset<cp["api_limit"]:
        if stop():
            raise ValueError("TopAPI 已停止读取")
        batch=request("GET","/datasets/"+state["defaultDatasetId"]+"/items",
                      params={"offset":offset,"limit":min(250,cp["api_limit"]-offset),"clean":"true"})
        if not batch:
            break
        for raw in batch:
            x=normalize(raw,"TopAPI",cp["api_stamp"])
            if x:
                yield dict(x,id=x["product_id"],image=x["image_url"],started=x["captured_at"])
        offset+=len(batch)


def scoped(task,url,seen,remaining):
    from backend import lowes as l
    job=task["id"]
    cp=json.loads(task["quality"])
    if task["only_new"]:
        cp["mode"]="new"
    def save(message):
        with l.database() as db:
            db.execute("UPDATE jobs SET quality=?,message=? WHERE id=?",(json.dumps(cp),message,job))
    def stop():
        return (l.paused(job) or (task["deadline"] and time.time()>=task["deadline"])
                or task["started"][:10]!=str(datetime.now().date()))
    rows={}
    try:
        for x in fetch_scope(cp,save,stop,[url],[],remaining):
            if x["id"] not in seen and l.reviewed(x):
                rows[x["id"]]=x
                if len(rows)>=remaining:
                    break
        l.save(job,1,list(rows.values()))
        l.state(job,"完成" if len(rows)>=remaining else "不完整",
                f"TopAPI · 新增 {len(rows)} 款 · 返回上限 {cp['api_limit']} · {cp['api_run']}")
    except (RuntimeError,ValueError) as exc:
        l.state(job,"已暂停" if l.paused(job) else "中断",str(exc))


def watch(database,todo,day,record):
    def stop():
        with database() as db:
            return day!=datetime.now().date() or db.execute("SELECT running FROM watch_config").fetchone()[0]!=1
    ids=[item["id"] for item in todo]
    count=0
    for x in fetch_scope({},lambda _:None,stop,[],ids,len(ids)):
        if x["id"] in ids and not stop():
            with database() as db:
                count+=int(record(db,x["id"],x,day))
    return f"TopAPI · 已监测 {count} 款"
