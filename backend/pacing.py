"""Daily detail visit and denial counters per site."""
from datetime import date
from backend import agent_store as store

def _row(db,site):
    today = str(date.today())
    db.execute('INSERT OR IGNORE INTO budget(site,quota,day) VALUES(?,0,?)',(site,today))
    db.execute('UPDATE budget SET day=?,blocked=0,used=0 WHERE site=? AND day<>?',(today,site,today))
    return dict(db.execute('SELECT used,blocked FROM budget WHERE site=?',(site,)).fetchone())


def status(site):
    with store.connect() as db: return _row(db,site)


def spend(site):
    with store.connect() as db:
        _row(db,site)
        db.execute('UPDATE budget SET used=used+1 WHERE site=?',(site,))


def denied(site):
    with store.connect() as db:
        _row(db,site)
        db.execute('UPDATE budget SET blocked=blocked+1 WHERE site=?',(site,))
