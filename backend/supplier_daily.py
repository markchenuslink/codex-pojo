"""Daily supplier collection. Run with python -m backend.supplier_daily."""
import json
import os
from datetime import datetime

from backend.main import ROOT, SessionLocal, sync_inventory
from backend.suppliers import report


def publish(session):
    # Allow already running desktop servers with the previous API to read the report.
    target = ROOT/'frontend'/'supplier-report.local'
    temporary = target.with_suffix(f'.{os.getpid()}.local')
    data = report(session)
    temporary.write_text(json.dumps(data, ensure_ascii=False),encoding='utf8')
    temporary.replace(target)
    return data


def run():
    with SessionLocal() as session:
        sync_inventory(session,daily=True)
        publish(session)


if __name__=='__main__':
    try:
        run()
    except Exception as error:
        with (ROOT/'supplier-daily.local').open('a',encoding='utf8') as log:
            log.write(f'{datetime.now().isoformat()} {type(error).__name__} daily sync failed\n')
        raise
