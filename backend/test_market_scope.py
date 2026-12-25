import json
from contextlib import closing,contextmanager
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch,Mock
from fastapi import HTTPException
import backend.main
from backend import agent_store, lowes as l, market_scope as scope,lowes_selection as selection,store_cleanup


class CategoryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(scope,'ROOT',Path(tmp.name)))
        self.enterContext(patch.object(selection,'GIGA',Path(tmp.name)/'inventory.db'))
        self.enterContext(patch.object(agent_store,'DB',Path(tmp.name)/'agent.db'))
        with closing(sqlite3.connect(selection.GIGA)) as db:
            db.execute('create table products(sku,name,seller,image_url,updated,seller_available,discounted_price,price,category)')
            for cat in ['Fans','Rugs','Bathroom Vanities']:
                db.execute("insert into products values(?,?,'s','','',50,20,30,?)",(cat,'White Ceiling Fans 52 in',cat))
            db.commit()

    @contextmanager
    def use(self,platform,name):
        chosen=scope.Scope(platform,name)
        token=scope.current.set(chosen)
        try:
            scope.prepare(chosen)
            yield chosen
        finally:
            scope.current.reset(token)

    def add(self):
        with l.database() as db:
            db.execute("insert into jobs(id,started,state,quantity) values(1,'2026-12-16','完成',1)")
        l.save(1,1,[dict(id='123',price=200,title='White Ceiling Fans 52 in',rating=5,reviews=22)])
        l.pick('123',True)
        l.watch_member('123',True)
        l.plan(l.Plan(quantity=500,at='09:30'))

    def test_isolation(self):
        with self.use('hd','Fans'):
            self.add()
            worker=scope.worker(l.status)
            self.assertEqual(set(selection.supply()),{'Fans'})
            self.assertEqual(l.selection_report()['items'][0]['market']['offers'][0]['sku'],'Fans')
        for platform,name in [('lowes','Fans'),('hd','Rugs'),('lowes','Rugs')]:
            with self.use(platform,name):
                self.assertEqual(l.status()['count'],0)
                self.assertEqual(l.status()['bookmarks'],0)
                self.assertEqual(l.status()['watching'],[])
                self.assertEqual(l.status()['plan']['at'],'')
                self.assertEqual(l.selection_report()['library'],[])
                self.assertEqual(set(selection.supply()),{name})
                self.assertEqual(worker()['watching'],['123'])
                self.add()
        with self.use('hd','Fans'):
            self.assertTrue(l.items()[0]['picked'])
            self.assertEqual(l.status()['plan']['quantity'],500)

    def test_mapping_and_cleanup(self):
        with self.use('lowes','Fans'):
            with self.assertRaises(HTTPException): l.save_entry(l.Entry(url='https://www.homedepot.com/s/Fans'))
            l.save_entry(l.Entry(url='https://www.lowes.com/pl/fans/1234'))
            self.assertEqual(l.status()['entry'],'https://www.lowes.com/pl/fans/1234')
            with l.database() as db: db.execute("UPDATE watch_config SET running=1")
        with self.use('hd','Fans'):
            self.assertEqual(l.status()['entry'],'https://www.homedepot.com/s/Fans')
            self.assertIsNone(selection.compare(selection.spec(dict(title='White Ceiling Fans 52 in')),selection.spec(dict(title='White Ceiling Fans 42 in'))))
            with l.database() as db: db.execute("INSERT INTO jobs(state) VALUES('采集中')")
        self.assertEqual(store_cleanup.activity(scope.ROOT)[0],{store_cleanup.HD,store_cleanup.LOWES})

    def test_split_entries_become_extra_branches(self):
        brand='https://www.homedepot.com/b/Lighting-Ceiling-Fans/Hunter/N-5yc1vZbvlqZ7c'
        with self.use('hd','Fans'):
            with l.database() as db: l.suggest(db,[brand,'https://www.homedepot.com/p/x/1','https://example.com/b/x/N-1'])
            self.assertEqual(l.status()['split_ideas'],[brand])
            with self.assertRaises(HTTPException): l.save_entry(l.Entry(splits=['https://example.com/b/x/N-1']))
            l.save_entry(l.Entry(splits=[brand]))
            self.assertEqual(l.status()['splits'],[brand])
            with l.database() as db: db.execute("insert into jobs(id,started,state,quantity,only_new,quality,done) values(1,'2026-12-16','采集中',5,1,'{\"provider\":\"chrome\"}',0)")
            from backend import competitors as c
            seen=[]
            def page(store,session,tab,url):
                seen.append(url)
                n=str(len(seen))
                return dict(url=url,items=[dict(product_id=n*6,title='Fan',price=15,rating=4,reviews=3)],range=[1,1,1])
            with patch.object(c,'read_listing',side_effect=page),patch.object(l,'mutex'):
                l.collect(1,5)
            self.assertEqual(seen,[l.status()['entry'],brand])
            self.assertEqual(l.status()['count'],2)

    def test_hd_new_job_keeps_today_cursor(self):
        with self.use('hd','Fans'):
            self.add()
            url=l.status()['entry']+'?Nao=72'
            with l.database() as db:
                db.execute("UPDATE jobs SET started=?,only_new=1,cursor_page=4,cursor_url=?",(l.datetime.now().isoformat(),url))
            with patch.object(l.threading,'Thread'),patch.object(l,'mutex'):
                l.start(100,only_new=True)
            new=l.status()['jobs'][0]
            self.assertEqual((new['cursor_page'],new['cursor_url']),(4,url))

    def test_hd_sample(self):
        with self.use('hd','Fans'):
            self.add()
            with l.database() as db: db.execute("UPDATE jobs SET state='采集中',only_new=1")
            from backend import competitors as c
            page=dict(items=[dict(product_id='123',title='Ceiling fan',price=15)],range=[1,1,1])
            with patch.object(c,'read_listing',return_value=page):
                result=scope.hd_listing(1,l.status()['entry'],1,set(),1,'store','session',Mock())
            self.assertEqual(result['rows'][0]['id'],'123')
            self.assertEqual(result['rows'][0]['price'],15)
            self.assertEqual(l.status()['jobs'][0]['quality']['full'],1)

