import json
import sqlite3
from contextlib import closing
from pathlib import Path
from fastapi import FastAPI, HTTPException, Query

app = FastAPI(title="Home Depot 历史商品库", description="按商品及品类返回本地快照，非实时门店报价。")
DB = Path(__file__).resolve().parents[1] / "hd_catalog/history/catalog.sqlite"


def read(sql, params=()):
    with closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute(sql, params)]


def product(row):
    data = json.loads(row.pop("details"))
    return {**row, **{k: data.get(k) for k in (
        "brand", "model", "title", "rating", "reviews", "url", "image_url", "captured_at")}}


latest = """
SELECT pid AS internet_number,category,day AS observed_on,price AS price_usd,details
FROM snapshots JOIN (
    SELECT category,pid,max(day) AS day FROM snapshots GROUP BY category,pid
) USING(category,pid,day)
"""


@app.get("/v1/categories")
def categories():
    return read("""SELECT category,count(distinct pid) AS products,max(day) AS last_observed
                   FROM snapshots GROUP BY category ORDER BY category""")


@app.get("/v1/products")
def search(q: str = Query("", max_length=150), category: str = "",
           limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    rows = read(latest + """
        WHERE (?='' OR category=?) AND
        (?='' OR pid=? OR instr(lower(coalesce(json_extract(details,'$.title'),'') || ' ' ||
        coalesce(json_extract(details,'$.model'),'') || ' ' ||
        coalesce(json_extract(details,'$.brand'),'')),lower(?))>0)
        ORDER BY day DESC,pid,category LIMIT ? OFFSET ?""",
        (category, category, q, q, q, limit+1, offset))
    return {"items": [product(r) for r in rows[:limit]],
            "next_offset": offset+limit if len(rows)>limit else None}


@app.get("/v1/products/{pid}")
def detail(pid: str):
    rows = read(latest + " WHERE pid=? ORDER BY day DESC,category", (pid,))
    if not rows:
        raise HTTPException(404, "本地商品库无记录")
    return [product(r) for r in rows]


@app.get("/v1/products/{pid}/prices")
def prices(pid: str):
    rows = read("""SELECT day AS observed_on,category,price AS price_usd FROM snapshots
                   WHERE pid=? ORDER BY day,category""", (pid,))
    if not rows:
        raise HTTPException(404, "本地商品库无记录")
    return rows
