import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from backend import lowes as app, lowes_watch as watch


class WatchRecoveryTest(unittest.TestCase):
    def setUp(self):
        root=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(app,'DB',Path(root)/'watch.db'))
        app.init()
        self.enterContext(patch.object(watch.time,'sleep'))
        self.enterContext(patch.object(watch.store_cleanup,'remember'))
        self.enterContext(patch.object(watch.store_cleanup,'barrier'))
        with app.database() as db:
            job=db.execute("INSERT INTO jobs(state,started) VALUES('完成','today')").lastrowid
        app.save(job,1,[dict(id=str(i),url=f'https://www.lowes.com/pd/test/{i}') for i in range(1,4)])
        with app.database() as db:
            for n in ('1','2','3'): watch.add(db,n)
            watch.record(db,'1',self.sample('1'),date.today())

    def sample(self,pid):
        return dict(id=pid,rating=4.5,reviews=30,price=50)

    def execute(self,results):
        visits=[]
        def cli(*args,**kwargs):
            if args[:2]==('session','start'): return {'cli_session_id':'s'}
            if args[:2]==('page','visit'):
                visits.append(args[args.index('--url')+1].split('/')[-1])
                return {'targetId':'test'}
            if args[:2]==('page','exec'):
                return {'result':results[visits[-1]]}
        with app.database() as db:
            db.execute('UPDATE watch_config SET running=1,last=?',(str(date.today()),))
        self.assertTrue(app.guard.acquire(False))
        with patch.object(watch,'cli',side_effect=cli):
            watch.run(app.database,app.guard)
        self.assertFalse(app.guard.locked())
        return visits

    def test_finish_others_then_recover_missing_only(self):
        self.assertCountEqual(self.execute({'2':{},'3':self.sample('3')}),['2','2','3'])
        with app.database() as db:
            info=watch.report(db)
            self.assertEqual(info['remaining'],1)
            self.assertTrue(info['retry_at'])
            watch.init(db)
        self.assertFalse(watch.tick(app.database,app.guard))
        with app.database() as db:
            db.execute("UPDATE watch_config SET retry_at='2000-01-01'")
        with patch.object(watch.threading,'Thread') as thread:
            self.assertTrue(watch.tick(app.database,app.guard))
            thread.assert_called_once()
            app.guard.release()
        self.assertEqual(self.execute({'2':self.sample('2')}),['2'])
        with app.database() as db:
            info=watch.report(db)
            self.assertEqual(info['remaining'],0)
            self.assertFalse(info['queued'])
            self.assertEqual(db.execute('SELECT COUNT(*) FROM samples').fetchone()[0],3)

    def test_home_depot_category_partial_and_cooldown(self):
        import backend.main
        from backend import competitors as c
        def detail(store,session,target,item):
            return self.sample('3') if item['id']=='3' else None
        with patch.object(watch.scope,'hd',return_value=True),patch.object(c,'read_detail',side_effect=detail):
            self.execute({})
        with app.database() as db:
            info=watch.report(db)
            self.assertEqual(info['remaining'],1)
            self.assertTrue(info['retry_at'])
        with patch.object(watch.scope,'hd',return_value=True),patch.object(c,'read_detail',side_effect=ValueError('Home Depot 返回 HTTP 429')):
            self.execute({})
        with app.database() as db:
            info=watch.report(db)
            self.assertTrue(info['retry_at'])
            self.assertFalse(info['needs_access'])
            self.assertIn('网站暂时限制访问',info['message'])

    def test_verification_and_cooldown(self):
        self.execute({'2':{'blocked':True},'3':{'blocked':True}})
        with app.database() as db:
            info=watch.report(db)
            self.assertTrue(info['needs_access'])
            self.assertEqual(info['remaining'],2)
            self.assertFalse(info['retry_at'])
        self.assertFalse(watch.tick(app.database,app.guard))
        self.execute({'2':{'cooldown':True},'3':{'cooldown':True}})
        with app.database() as db:
            info=watch.report(db)
            self.assertTrue(info['retry_at'])
            self.assertFalse(info['needs_access'])
        app.stop_watch()
        self.assertFalse(watch.tick(app.database,app.guard))

    def test_stop_during_read_wins(self):
        with app.database() as db:
            db.execute('UPDATE watch_config SET running=2')
            watch.finish(db,date.today(),'')
            info=watch.report(db)
            self.assertFalse(info['queued'])
            self.assertFalse(info['running'])
            self.assertIn('手动停止',info['message'])
