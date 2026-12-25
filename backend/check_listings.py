"""Read-only live listing checks. Never create jobs or write product observations."""
import argparse
import json
import time

from backend.public_browser import AccessBlocked
from backend.chrome_reader import ChromeReader as Reader
from backend.collection_limits import reviewed


def check(site):
    from backend import main, competitors as hd, lowes
    start = time.monotonic()
    info = {"site":site, "ok":False}
    try:
        reader = Reader()
        if site == "hd":
            result = reader.hd(hd.VANITY_SEARCH)
            hd.validate_batch_page({"offset":0,"retries":0},result)
            rows, key = result["items"], "product_id"
        else:
            result = reader.lowes(lowes.CATEGORY, lowes.SCRIPT.decode(), lambda:False)
            if result.get("root") != lowes.CATEGORY or result["offset"] != 0:
                raise ValueError("类目或页码不符")
            rows, key = result["rows"], "id"
        eligible = {str(r[key]) for r in rows if reviewed(r) and r.get(key)}
        info.update(cards=len(rows), eligible=len(eligible), ok=bool(eligible),
                    status="ready" if eligible else "no_eligible_products")
    except ValueError as exc:
        info.update(status="blocked" if isinstance(exc,AccessBlocked) else "error", message=str(exc)[:220])
    info["seconds"] = round(time.monotonic()-start,1)
    return info


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", choices=["hd","lowes","both"], default="both")
    site=parser.parse_args().site
    checks=[check(s) for s in (["hd","lowes"] if site=="both" else [site])]
    print(json.dumps(checks,ensure_ascii=False))
    raise SystemExit(0 if all(r["ok"] for r in checks) else 1)
