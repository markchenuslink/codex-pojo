"""Optional provider for the public product lookup service."""
import json
import os
import sqlite3
from datetime import datetime, timezone
from dotenv import dotenv_values
from fastapi import Path
from backend.hd_live import app, fail
from backend import hd_trial as trial

def lookup(pid):
    settings = dotenv_values(".env")
    key = next((os.getenv(k) or settings.get(k) for k in ("SERPAPI_API_KEY","SERPAPI_KEY")
                if os.getenv(k) or settings.get(k)), None)
    if not key:
        fail("serpapi_key_missing",code=503)
    params=dict(engine="home_depot_product",product_id=pid)
    try:
        account=trial.request("account",key)
        trial.ROOT.mkdir(exist_ok=True)
        db=sqlite3.connect(trial.ROOT/"free_usage.sqlite")
        try:
            trial.reserve(db,account,json.dumps(params,sort_keys=True))
        finally:
            db.close()
        data=trial.request("search", key, **params)
    except SystemExit as exc:
        if "接口连接" in str(exc):
            fail("provider_request_failed")
        fail(str(exc),code=429)
    except (ValueError, TypeError,sqlite3.Error):
        fail("quota_check_failed",code=503)
    raw=data.get("product_results")
    if not isinstance(raw,dict) or str(raw.get("product_id"))!=pid or not raw.get("title"):
        fail("provider_product_unverified",200)
    brand=raw.get("brand")
    return dict(product_id=pid,source="serpapi",source_url="https://www.homedepot.com/p/"+pid,
                title=raw["title"],model=raw.get("model_number"),price=raw.get("price"),
                brand=brand.get("name") if isinstance(brand,dict) else brand,
                specifications=raw.get("specifications"),reviews=raw.get("reviews"),
                rating=raw.get("rating"),images=raw.get("images"),
                description=raw.get("description"),fetched_at=datetime.now(timezone.utc).isoformat())

@app.post("/api/hd/serpapi/products/{pid}")
def provider_product(pid:str=Path(pattern=r"^[0-9]{9}$")):
    return lookup(pid)
