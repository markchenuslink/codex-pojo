"""Detail monitoring keeps finished samples, reads only what is missing and stops on denial."""
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from backend import agent_store, lowes as app, lowes_watch as watch
from backend.chrome_reader import AccessBlocked


class WatchRecoveryTest(unittest.TestCase):
    def setUp(self):
        root=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(app,'DB',Path(root)/'watch.db'))
        self.enterContext(patch.object(watch,'hot_pages',return_value=[]))
        self.enterContext(patch.object(agent_store,'DB',Path(root)/'agent.db'))
        self.enterContext(patch.object(watch.selection,'supply',return_value={}))
        app.init()
        with app.database() as db:
            job=db.execute("INSERT INTO jobs(state,started) VALUES('完成','today')").lastrowid
        app.save(job,1,[dict(id=str(i),url=f'https://www.lowes.com/pd/test/{i}') for i in range(1,4)])
        with app.database() as db:
            for n in ('1','2','3'): watch.add(db,n)
            watch.record(db,'1',self.sample('1'),date.today())

    def sample(self,pid): return dict(id=pid,rating=4.5,reviews=30,price=50)

    def execute(self,results,state=1):
        visits=[]
        def detail(reader,item,hd):
            visits.append(item['id'])
            r=results.get(item['id'],{})
            if isinstance(r,Exception): raise r
            return r
        with app.database() as db: db.execute('UPDATE watch_config SET running=?',(state,))
        self.assertTrue(app.guard.acquire(False))
        with patch.object(watch.ChromeReader,'detail',detail): watch.run(app.database,app.guard)
        self.assertFalse(app.guard.locked())
        with app.database() as db: return visits,watch.report(db)

    def samples(self):
        with app.database() as db: return {r[0] for r in db.execute('SELECT pid FROM samples')}

    def test_finish_others_then_read_missing_only(self):
        visits,_=self.execute({'3':self.sample('3')})
        self.assertCountEqual(visits,['2','3'])
        self.assertEqual(self.samples(),{'1','3'})
        visits,_=self.execute({'2':self.sample('2')})
        self.assertEqual(visits,['2'])
        self.assertEqual(self.samples(),{'1','2','3'})

    def test_denial_stops_without_retry(self):
        visits,info=self.execute({'2':AccessBlocked('访问受限 HTTP 403'),'3':AccessBlocked('访问受限 HTTP 403')})
        self.assertEqual(len(visits),1)
        self.assertEqual((info['running'],info['queued']),(0,0))
        self.assertIn('403',info['message'])

    def test_stop_request_wins(self):
        visits,info=self.execute({},state=2)
        self.assertEqual(visits,[])
        self.assertEqual(info['running'],0)
