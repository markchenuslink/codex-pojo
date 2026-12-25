"""Small shared database for the selection agent. Both platform services open it."""
from contextlib import closing, contextmanager
from datetime import datetime
import json
from pathlib import Path
import sqlite3

DB = Path(__file__).resolve().parent.parent/'agent.db'
SCHEMA = """
CREATE TABLE IF NOT EXISTS config(key TEXT PRIMARY KEY, body TEXT);
CREATE TABLE IF NOT EXISTS verdicts(pid TEXT, sku TEXT, verdict TEXT, reason TEXT, differences TEXT, source TEXT, at TEXT,
  platform TEXT DEFAULT '', PRIMARY KEY(platform,pid,sku));
CREATE TABLE IF NOT EXISTS leads(platform TEXT, category TEXT, pid TEXT, state TEXT, body TEXT, day TEXT, note TEXT DEFAULT '',
  PRIMARY KEY(platform,category,pid));
CREATE TABLE IF NOT EXISTS advice(platform TEXT, category TEXT, pid TEXT, sku TEXT, day TEXT, decision TEXT, body TEXT,
  status TEXT DEFAULT '待确认', PRIMARY KEY(platform,category,pid,sku));
CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, day TEXT, at TEXT, kind TEXT, state TEXT, message TEXT, seconds REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS reports(day TEXT PRIMARY KEY, body TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS sales(day TEXT, sku TEXT, units INTEGER, revenue REAL, returns INTEGER, PRIMARY KEY(day,sku));
CREATE TABLE IF NOT EXISTS budget(site TEXT PRIMARY KEY, quota INTEGER, day TEXT, blocked INTEGER DEFAULT 0, used INTEGER DEFAULT 0);
"""


@contextmanager
def connect():
    with closing(sqlite3.connect(DB,timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.executescript(SCHEMA)
        with db: yield db


def now(): return datetime.now().isoformat(timespec='seconds')


def load(key,default):
    if not DB.exists(): return default
    with connect() as db:
        row = db.execute('SELECT body FROM config WHERE key=?',(key,)).fetchone()
    return json.loads(row[0]) if row else default


def store(key,value):
    with connect() as db:
        db.execute('INSERT OR REPLACE INTO config VALUES(?,?)',(key,json.dumps(value,ensure_ascii=False)))


def log(kind,state,message,seconds=0):
    with connect() as db:
        db.execute('INSERT INTO runs(day,at,kind,state,message,seconds) VALUES(?,?,?,?,?,?)',
                   (now()[:10],now(),kind,state,message[:500],round(seconds,1)))


def verdicts(platform):
    """Human verdicts replace AI verdicts because they share one row."""
    if not DB.exists(): return {}
    with connect() as db:
        return {(r['pid'],r['sku']):dict(r) for r in db.execute('SELECT * FROM verdicts WHERE platform=?',(platform,))}


def judge(platform,pid,sku,verdict,reason,differences=(),source='AI'):
    with connect() as db:
        old = db.execute('SELECT source FROM verdicts WHERE platform=? AND pid=? AND sku=?',(platform,pid,sku)).fetchone()
        if old and old[0]=='人工' and source!='人工': return
        db.execute('INSERT OR REPLACE INTO verdicts(pid,sku,verdict,reason,differences,source,at,platform) VALUES(?,?,?,?,?,?,?,?)',
                   (pid,sku,verdict,reason[:600],json.dumps(list(differences),ensure_ascii=False),source,now(),platform))
