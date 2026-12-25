"""Daily detail-page allowance per site. Grows after clean full days, halves after a denial."""
from datetime import date
from backend import agent_store as store

START, STEP, FLOOR = 40, 20, 10


def _row(db,site):
    today = str(date.today())
    row = db.execute('SELECT * FROM budget WHERE site=?',(site,)).fetchone()
    if not row:
        db.execute('INSERT INTO budget(site,quota,day) VALUES(?,?,?)',(site,START,today))
    elif row['day']!=today:
        quota = row['quota']
        if not row['blocked'] and row['used']>=quota: quota += STEP
        db.execute('UPDATE budget SET quota=?,day=?,blocked=0,used=0 WHERE site=?',(min(200,quota),today,site))
    return dict(db.execute('SELECT * FROM budget WHERE site=?',(site,)).fetchone())


def status(site,ceiling=200):
    with store.connect() as db: row = _row(db,site)
    quota = min(ceiling,row['quota'])
    return dict(quota=quota,used=row['used'],left=max(0,quota-row['used']),blocked=row['blocked'])


def spend(site):
    with store.connect() as db:
        _row(db,site)
        db.execute('UPDATE budget SET used=used+1 WHERE site=?',(site,))


def denied(site):
    with store.connect() as db:
        row = _row(db,site)
        db.execute('UPDATE budget SET blocked=blocked+1,quota=? WHERE site=?',(max(FLOOR,row['quota']//2),site))
