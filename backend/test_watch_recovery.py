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
        self.assertIn('最后入库商品 1',info['message'])

    def test_early_denial_counts_all_missing(self):
        with patch.object(watch,'read_hot',side_effect=AccessBlocked('HTTP 403')):
            visits,info=self.execute({})
        self.assertEqual(visits,[])
        self.assertIn('有效 1 · 缺测 2',info['message'])

    def test_stop_request_wins(self):
        visits,info=self.execute({},state=2)
        self.assertEqual(visits,[])
        self.assertEqual(info['running'],0)


    def test_supplement_only_valid_missing_members_once(self):
        with app.database() as db:
            db.execute('UPDATE watch_config SET running=1')
        rows=[dict(self.sample(i),url='https://www.lowes.com/pd/test/'+i) for i in ['1','2','3','4']]
        rows[2]['price']=None
        with patch.object(watch,'read_page',return_value=(rows,False)) as read:
            self.assertEqual(watch.supplement(app.database,None,date.today()),1)
            self.assertEqual(watch.supplement(app.database,None,date.today()),0)
            self.assertEqual(read.call_count,1)
        self.assertEqual(self.samples(),{'1','2'})

    def test_missing_width_priority_and_limit(self):
        routes={24:'a',36:'b',48:'c'}
        titles=['48 in. Vanity','36-in White','48-inch vanity','24 in Vanity','124 in Vanity']
        self.assertEqual(watch.coverage.by_width(titles,routes,1),['c'])
        self.assertEqual(watch.coverage.by_width(titles,routes,2,{'c'}),['a','b'])
        self.assertEqual(watch.coverage.by_width(titles,routes,0),[])

    def test_all_missing_including_low_priority(self):
        rows=[dict(id=str(i),manual=False,state='无货源' if i==0 else '可做',days=set()) for i in range(401)]
        ids,waiting,idle=watch.funnel.schedule(rows,date.today())
        self.assertEqual((len(set(ids)),ids[-1],waiting,idle),(401,'0',0,0))

    def test_follow_productive_pages_and_stop_at_duplicate(self):
        from unittest.mock import Mock
        with app.database() as db:
            job=db.execute("SELECT max(id) FROM jobs").fetchone()[0]
        app.save(job,2,[dict(id=i,url='https://www.lowes.com/pd/test/'+i) for i in ('4','5')])
        with app.database() as db:
            for i in ('4','5'): watch.add(db,i)
            db.execute('UPDATE watch_config SET running=1')
        def batch(page,ids):
            return dict(offset=(page-1)*24,root=app.CATEGORY,next=app.page_url(app.CATEGORY,page+1),
                        rows=[dict(self.sample(i),url='https://www.lowes.com/pd/test/'+i) for i in ids])
        reader=Mock()
        reader.lowes.side_effect=[batch(1,'23'),batch(2,'34')]
        self.assertEqual(watch.supplement(app.database,reader,date.today()),3)
        self.assertEqual(self.samples(),set('1234'))
        self.assertEqual([c.args[0] for c in reader.lowes.call_args_list],[app.CATEGORY,app.page_url(app.CATEGORY,2)])

    def test_wrong_page_and_untrusted_next(self):
        from unittest.mock import Mock
        reader=Mock()
        reader.lowes.return_value=dict(offset=0,root=app.CATEGORY,next='https://example.org/pl/x?offset=24',rows=[])
        self.assertEqual(watch.read_page(reader,app.CATEGORY,with_next=True),([],False))
        with self.assertRaises(ValueError):
            watch.read_page(reader,app.page_url(app.CATEGORY,2),with_next=True)
