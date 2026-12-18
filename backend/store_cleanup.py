"""Coordinate Ziniao browser release across the two local marketplace services."""
import logging
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

from backend.ziniao_client import cli, nested

ROOT = Path(__file__).resolve().parent.parent
HD = '27090304716803'
LOWES = '27509020952222'
QUIET = 20
LOG = logging.getLogger(__name__)
enabled = False


def activity(root):
    active = set()
    waiting = False
    stores=[('data.db',HD),('lowes.db',LOWES)]
    stores.extend((p, HD if p.name.startswith('hd-') else LOWES)
                  for p in (root/'market_categories').glob('*.db'))
    for name,store in stores:
        path = root / name
        if not path.exists():
            continue
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
            if name=='data.db':
                if db.execute("SELECT 1 FROM competitor_captures WHERE status IN ('运行中','暂停中') LIMIT 1").fetchone():
                    active.add(HD)
                if db.execute("SELECT 1 FROM competitor_focus_plans WHERE queued=1").fetchone():
                    waiting = True
            else:
                if db.execute("SELECT 1 FROM jobs WHERE state IN ('采集中','暂停中') LIMIT 1").fetchone():
                    active.add(store)
                if db.execute("SELECT 1 FROM jobs WHERE state='待续采'").fetchone():
                    waiting = True
                watch = db.execute('SELECT running,queued FROM watch_config WHERE id=1').fetchone()
                if watch and watch[0]: active.add(store)
                if watch and watch[1]: waiting = True
    return active,waiting


def connect(root):
    db = sqlite3.connect(root/'store_cleanup.db',timeout=125)
    db.execute("""CREATE TABLE IF NOT EXISTS pending(
        store TEXT PRIMARY KEY, idle_since REAL, attempts INTEGER DEFAULT 0, last_error TEXT)""")
    return db


def barrier():
    # New tasks have already committed their running state. Wait for any close in flight.
    if not enabled: return
    with closing(connect(ROOT)) as db:
        db.execute('BEGIN IMMEDIATE')
        db.commit()


def remember(store,root=ROOT):
    if not enabled: return
    if store not in (HD,LOWES): return
    with closing(connect(root)) as db, db:
        db.execute('INSERT OR REPLACE INTO pending(store) VALUES(?)',(store,))


def close_store(store):
    if store not in (HD,LOWES): raise ValueError('店铺超出配置范围')
    session=nested(cli('session','start','--agent','codex','--model','gpt-6',
                       '--summary','两个平台任务结束，释放店铺浏览器',timeout=25),'cli_session_id')
    try:
        cli('store','close','--id',store,'--session',session,'--request-timeout','45s',
            timeout=55,json_result=False)
    finally:
        try: cli('session','end',session,timeout=15,json_result=False)
        except Exception: LOG.warning('关闭店铺后结束 CLI 会话未确认')


def check(root=ROOT,now=None,observe=False):
    now=time.time() if now is None else now
    with closing(connect(root)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        active,waiting=activity(root)
        if observe:
            for store in active:
                db.execute('INSERT OR IGNORE INTO pending(store) VALUES(?)',(store,))
        if active or waiting:
            db.execute('UPDATE pending SET idle_since=NULL WHERE idle_since IS NOT NULL')
            return
        db.execute('UPDATE pending SET idle_since=? WHERE idle_since IS NULL',(now,))
        row=db.execute("""SELECT store,attempts FROM pending WHERE attempts<3
            AND idle_since<=? ORDER BY attempts,store LIMIT 1""",(now-QUIET,)).fetchone()
        if not row: return
        store,attempts=row
        # Legacy workers do not pass the startup barrier. Prevent a new job from
        # committing between the final idle check and the store close.
        from contextlib import ExitStack
        with ExitStack() as locks:
            if observe:
                for filename in ('data.db','lowes.db'):
                    path=root/filename
                    if path.exists():
                        conn=locks.enter_context(closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,timeout=1)))
                        conn.execute('BEGIN IMMEDIATE')
            if any(activity(root)):
                db.execute('UPDATE pending SET idle_since=NULL')
                return
            try:
                close_store(store)
            except Exception as exc:
                LOG.warning('紫鸟店铺 %s 关闭未确认 (%s)',store,type(exc).__name__)
                db.execute('UPDATE pending SET attempts=?,idle_since=?,last_error=? WHERE store=?',
                           (attempts+1,now+30,type(exc).__name__,store))
            else:
                db.execute('DELETE FROM pending WHERE store=?',(store,))
                LOG.info('已释放紫鸟店铺 %s',store)


def loop(observe=False):
    while True:
        try: check(observe=observe)
        except Exception: LOG.exception('无法核实双方任务状态，本次不关闭店铺')
        time.sleep(5)


def start():
    global enabled
    if enabled: return
    enabled=True
    threading.Thread(target=loop,name='ziniao-cleanup',daemon=True).start()


if __name__=='__main__':
    logging.basicConfig(level=logging.INFO)
    loop(observe=True)
