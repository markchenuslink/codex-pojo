import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import lowes as l


class LowesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(l,'DB',Path(tmp.name)/'lowes.db'))
        l.init()

    def job(self):
        with l.database() as db:
            return db.execute("INSERT INTO jobs(started,pages,state) VALUES('today',1,'采集中')").lastrowid

    def test_separate_storage_and_selection(self):
        other = l.DB.with_name('data.db')
        with sqlite3.connect(other) as db:
            db.execute('CREATE TABLE picks(pid TEXT PRIMARY KEY)')
            db.execute("INSERT INTO picks VALUES('123')")
        db.close()
        before = other.read_bytes()
        a = self.job()
        l.save(a,1,[dict(id='123',reviews=3,price=50)])
        l.pick('123',True)
        b = self.job()
        l.save(b,1,[dict(id='123',reviews=5,price=45)]*2)
        self.assertEqual(l.status()['count'],1)
        self.assertEqual(l.items()[0]['delta'],dict(price=-5,reviews=2))
        self.assertTrue(l.items()[0]['picked'])
        self.assertEqual(l.items(a)[0]['reviews'],3)
        l.pick('123',False)
        self.assertEqual(l.status()['picks'],0)
        self.assertEqual(other.read_bytes(),before)

    def test_store_and_navigation_boundary(self):
        job = self.job()
        with patch.object(l,'cli',side_effect=[dict(cli_session_id='test'),None,
              dict(targetId='buyer'),dict(result=dict(offset=0,rows=[dict(id=str(n)) for n in range(24)],
              next='https://www.homedepot.com/?offset=24')),None]) as call, patch.object(l.time,'sleep'):
            l.guard.acquire()
            l.collect(job,2)
        self.assertIn("LOWE'S1P-TOOLCAT",call.call_args_list[1].args)
        self.assertIn('27509020952222',call.call_args_list[2].args)
        self.assertIn('--new-page',call.call_args_list[2].args)
        self.assertEqual(call.call_count,5)
        self.assertEqual(l.status()['jobs'][0]['state'],'中断')
        self.assertFalse(l.guard.locked())

    def test_second_page_without_visit_payload(self):
        job = self.job()
        first = dict(offset=0,rows=[dict(id=str(i)) for i in range(24)],next=l.CATEGORY+'?offset=24')
        second = dict(offset=24,rows=[dict(id=str(i)) for i in range(24,48)])
        with patch.object(l,'cli',side_effect=[dict(cli_session_id='test'),None,
              dict(targetId='buyer'),dict(result=first),None,dict(result=second),None]) as call, patch.object(l.time,'sleep'):
            l.guard.acquire()
            l.collect(job,2)
        self.assertFalse(call.call_args_list[4].kwargs['json_result'])
        self.assertIn('buyer',call.call_args_list[4].args)
        self.assertEqual(l.status()['count'],48)
        self.assertEqual(l.status()['jobs'][0]['state'],'完成')

    def test_plan_and_lock(self):
        l.plan(l.Plan(at='00:00',pages=2))
        with l.guard:
            l.tick()
            self.assertFalse(l.status()['jobs'])
        with patch.object(l.threading,'Thread'):
            try:
                l.tick()
                self.assertTrue(l.guard.locked())
            finally:
                l.guard.release()
            l.tick()
        self.assertEqual(len(l.status()['jobs']),1)
        self.assertEqual(l.status()['jobs'][0]['pages'],2)

    def test_pause_is_job_specific(self):
        a,b=self.job(),self.job()
        l.pause(a)
        self.assertTrue(l.paused(a))
        self.assertFalse(l.paused(b))
        l.init()
        self.assertTrue(l.paused(b))
