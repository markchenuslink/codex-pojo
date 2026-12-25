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

    def test_reviewed_only_and_run_limit(self):
        l.plan(l.Plan(at='00:00',quantity=3,only_new=True,max_minutes=5,max_runs=1,interval_minutes=15))
        with patch.object(l.threading,'Thread'):
            l.tick()
        job=l.status()['jobs'][0]['id']
        rows=[dict(id='1',rating=1,reviews=1),dict(id='2',rating=4,reviews=0),dict(id='3',reviews=8)]
        with patch.object(l,'ROOTS',l.ROOTS[:1]),patch.object(l.ChromeReader,'lowes',return_value=dict(rows=rows,offset=0,root=l.CATEGORY)),patch.object(l,'cli',return_value=dict(cli_session_id='s')),patch.object(l.store_cleanup,'remember'):
            l.collect(job,3)
        row=l.status()['jobs'][0]
        self.assertEqual((row['count'],row['state'],row['max_minutes'],row['interval_minutes']),(1,'今日次数已满',5,15))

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
              dict(targetId='buyer'),dict(result=dict(popular=True,offset=0,rows=[dict(id=str(n),rating=4,reviews=1) for n in range(24)],
              next='https://www.homedepot.com/?offset=24')),None]) as call, patch.object(l.time,'sleep'):
            l.guard.acquire()
            l.collect(job,48)
        self.assertIn("LOWE'S1P-TOOLCAT",call.call_args_list[1].args)
        self.assertIn('27509020952222',call.call_args_list[2].args)
        self.assertIn('--new-page',call.call_args_list[2].args)
        self.assertEqual(call.call_count,5)
        self.assertEqual(l.status()['jobs'][0]['state'],'中断')
        self.assertFalse(l.guard.locked())

    def test_popular_uses_real_option_before_accepting_rows(self):
        wrong=dict(term='Fans',popular=False,rows=[{'id':'wrong'}])
        right=dict(term='Fans',popular=True,offset=24,rows=[{'id':'right'}])
        root='https://www.lowes.com/search?searchTerm=Fans'
        with patch.object(l,'paused',return_value=False),patch.object(l.time,'sleep'),patch.object(
                l,'cli',side_effect=[dict(targetId='tab'),dict(result=wrong),dict(result=right)]) as call:
            result,_=l.listing(1,(),None,l.page_url(root,2),2,set(),1)
        self.assertEqual(result,right)
        self.assertIn(root+'&offset=24',call.call_args_list[0].args)
        self.assertEqual(call.call_args_list[2].args[:2],('page','exec'))

    def test_second_page_without_visit_payload(self):
        job = self.job()
        first = dict(popular=True,offset=0,rows=[dict(id=str(i),rating=4,reviews=1) for i in range(24)],next=l.CATEGORY+'?offset=24')
        second = dict(popular=True,offset=24,rows=[dict(id=str(i),rating=4,reviews=1) for i in range(23,47)])
        with patch.object(l,'cli',side_effect=[dict(cli_session_id='test'),None,
              dict(targetId='buyer'),dict(result=first),dict(result=second),None]) as call, patch.object(l.time,'sleep'):
            l.guard.acquire()
            l.collect(job,25)
        self.assertEqual(call.call_args_list[4].args[:2],('page','exec'))
        self.assertIn('buyer',call.call_args_list[4].args)
        self.assertEqual(l.status()['count'],25)
        self.assertEqual({r['id'] for r in l.items()},set(map(str,range(25))))
        self.assertEqual(l.status()['jobs'][0]['state'],'完成')

    def test_plan_and_lock(self):
        l.plan(l.Plan(at='00:00',quantity=35,daily=True))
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
        self.assertEqual(l.status()['jobs'][0]['quantity'],35)
        self.assertTrue(l.status()['jobs'][0]['daily'])

    def test_daily_topup_and_skip(self):
        first = self.job()
        l.save(first,1,[dict(id='1')])
        with l.database() as db:
            db.execute('UPDATE jobs SET started=?',(str(l.datetime.now().date()),))
        with patch.object(l,'cli',side_effect=[dict(cli_session_id='test'),None,
              dict(targetId='buyer'),dict(result=dict(popular=True,offset=0,rows=[dict(id=str(n),rating=4,reviews=1) for n in (1,2,2,3)])),None]) as call, patch.object(l.time,'sleep'), patch.object(l.threading,'Thread') as thread:
            for _ in range(2):
                l.start(2,True,provider='ziniao')
                l.collect(*thread.call_args.kwargs['args'])
            self.assertEqual(call.call_count,5)
            self.assertEqual(l.status()['today'],2)
            self.assertEqual([j['count'] for j in l.status()['jobs']],[0,1,1])

    def test_two_rounds_finish_on_unique_target(self):
        job=self.job()
        with l.database() as db:
            db.execute('UPDATE jobs SET quantity=2,only_new=1 WHERE id=?',(job,))
        first=dict(rows=[dict(id='1',rating=4,reviews=1)])
        second=dict(rows=[dict(id='1',rating=4,reviews=1),dict(id='2',rating=4,reviews=1),dict(id='3',rating=4,reviews=1)])
        with patch.object(l,'ROOTS',l.ROOTS[:1]),patch.object(l,'listing',side_effect=[(first,None),(second,None)]),patch.object(l,'cli',return_value=dict(cli_session_id='s')),patch.object(l.store_cleanup,'remember'):
            l.guard.acquire()
            l.collect(job,2)
            self.assertEqual(l.status()['jobs'][0]['state'],'等待补采')
            with l.database() as db:
                db.execute("UPDATE jobs SET next_round='2000-01-01'")
            with patch.object(l.threading,'Thread') as worker:
                l.tick()
                l.collect(*worker.call_args.kwargs['args'])
        row=l.status()['jobs'][0]
        self.assertEqual((row['state'],row['count']),('完成',2))

    def test_waiting_job_can_pause(self):
        job=self.job()
        l.state(job,'等待补采','')
        l.pause(job)
        l.tick()
        self.assertEqual(l.status()['jobs'][0]['state'],'已暂停')

    def test_pause_is_job_specific(self):
        a,b=self.job(),self.job()
        l.pause(a)
        self.assertTrue(l.paused(a))
        self.assertFalse(l.paused(b))
        l.init()
        self.assertTrue(l.paused(b))

    def test_new_quota_refresh_resume(self):
        old=self.job()
        l.save(old,1,[dict(id='1')])
        job=self.job()
        l.save(job,2,[dict(id='2')])
        with l.database() as db:
            db.execute("UPDATE jobs SET only_new=1,quantity=3 WHERE id=?",(job,))
        result=dict(popular=True,offset=24,rows=[dict(id=i,rating=4,reviews=1) for i in ('1','2','3','3','4','5')])
        with patch.object(l,'cli',side_effect=[dict(cli_session_id='abc'),None,
               dict(targetId='tab'),TimeoutError(),None,dict(result=result),None]) as calls, patch.object(l.time,'sleep'):
            l.guard.acquire()
            l.collect(job,3)
        self.assertIn(l.CATEGORY+'?offset=24',calls.call_args_list[4].args)
        self.assertEqual({r['id'] for r in l.items(job)},{'2','3','4'})
        self.assertEqual(l.status()['jobs'][0]['state'],'完成')

    def test_popular_keeps_sort_and_switches_width(self):
        job=self.job()
        with l.database() as db:
            db.execute('UPDATE jobs SET only_new=1,done=3 WHERE id=?',(job,))
        first=dict(rows=[dict(id=str(i),rating=4,reviews=1) for i in range(24)],cards=24,offset=0,last=576,popular=True)
        second=dict(first,offset=24,next=l.CATEGORY+'?offset=48')
        third=dict(rows=[dict(id='100',rating=4,reviews=1)],offset=0,popular=True,root=l.ROOTS[1][1])
        with patch.object(l,'cli',side_effect=[dict(cli_session_id='test'),None,
              dict(targetId='buyer'),dict(result=first),dict(result=second),None,dict(result=third),None]) as call,patch.object(l.time,'sleep'):
            l.guard.acquire()
            l.collect(job,25)
        self.assertIn(l.page_url(l.CATEGORY,1),call.call_args_list[2].args)
        self.assertEqual(call.call_args_list[4].args[:2],('page','exec'))
        self.assertIn(l.page_url(l.ROOTS[1][1],1),call.call_args_list[5].args)
        self.assertEqual(l.status()['jobs'][0]['state'],'完成')
        self.assertEqual(len(l.items(job)),25)

    def test_five_days_distinct_and_idempotent(self):
        from datetime import date,timedelta
        job=self.job()
        item=dict(id='123',title='36-in White Single Sink Bathroom Vanity with Quartz Top',price=104)
        peers=[dict(id=str(i),title='36-in Gray Single Sink Bathroom Vanity with Ceramic Top',rating=4,reviews=50,price=110) for i in range(8)]
        l.save(job,1,[item,*peers])
        supply={'G1':dict(sku='G1',name='36 inch White Single Sink Bathroom Vanity with Quartz Top',stock=20,cost=60)}
        self.enterContext(patch.object(l.watch.selection,'supply',return_value=supply))
        with l.database() as db:
            l.watch.add(db,'123')
            for i in range(5):
                day=date.today()+timedelta(days=i)
                data=dict(id='123',rating=4.2+i/10,reviews=20+i,price=100+i)
                l.watch.record(db,'123',data,day)
                l.watch.record(db,'123',data,day)
                self.assertEqual(db.execute('SELECT count(*) FROM giga_picks').fetchone()[0],int(i==4))
                self.assertEqual(db.execute('SELECT count(*) FROM picks').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM samples').fetchone()[0],5)
        ref=l.selection_report()['library'][0]
        self.assertEqual(ref['sku'],'G1')
        self.assertEqual(ref['references'][0]['item']['id'],'123')
        self.assertEqual(ref['references'][0]['metrics']['growth_pct'],20)
        self.assertEqual(ref['references'][0]['metrics']['daily_max'],1)
        self.assertEqual(len(l.items(job)),9)

    def test_peer_and_inventory_gates(self):
        s=l.watch.selection
        product=dict(id='p',title='White Single Sink Bathroom Vanity with Ceramic Top',
                     url='https://www.lowes.com/pd/White-30-in-vanity/123',rating=4.5,reviews=100,price=150)
        stock={'G1':dict(sku='G1',name="30'' White Double Sink Bathroom Vanity",stock=10)}
        peers=[dict(product,id=str(i)) for i in range(8)]
        r=l.watch.Rules()
        self.assertEqual(s.Market(peers[:2],stock).evaluate(product,r,product)['pressure'],'样本不足')
        result=s.Market(peers,stock).evaluate(product,r,product)
        self.assertEqual(result['pressure'],'竞争偏高')
        self.assertFalse(result['offers'])
        self.assertEqual(result['spec']['width'],30)

    def test_peer_metrics_must_all_be_close(self):
        product=dict(id='p',title='36-in White Single Sink Bathroom Vanity with Ceramic Top',
                     price=100,rating=4.5,reviews=100)
        peers=[dict(product,id=str(i),**change) for i,change in enumerate([
            dict(price=110,rating=4.2,reviews=120),dict(price=70,high=150),
            dict(price=111),dict(rating=4.19),dict(reviews=79),dict(reviews=None),dict(rating=None)])]
        market=l.watch.selection.Market(peers,{})
        result=market.evaluate(product,l.watch.Rules(),product)
        self.assertEqual(result['peers'],5)
        self.assertEqual(result['similar'],1)
        self.assertEqual(result['examples'][0]['id'],'0')
        self.assertEqual(market.evaluate(product,l.watch.Rules(),dict(product,reviews=200))['similar'],0)

    def test_supply_only_in_stock(self):
        path=l.DB.with_name('giga.db')
        db=sqlite3.connect(path)
        db.execute('CREATE TABLE products(sku,name,seller,image_url,updated,seller_available,discounted_price,price,category)')
        for i,n in enumerate([None,0,12]):
            db.execute("INSERT INTO products VALUES(?, '24 inch Bathroom Vanity', '', '', '', ?, 50, 70, 'Bathroom Vanities')",(str(i),n))
        db.commit()
        db.close()
        with patch.object(l.watch.selection,'GIGA',path):
            rows=l.watch.selection.supply()
            self.assertEqual(list(rows),['2'])
            self.assertEqual(rows['2']['cost'],50)

    def test_watch_rejects_gaps_drops_and_price_spikes(self):
        from datetime import date,timedelta
        today=date.today()
        days=[str(today-timedelta(days=i)) for i in range(5)]
        samples={d:dict(price=200,reviews=40-i,rating=4.8-i/10) for i,d in enumerate(days)}
        def approved():
            return l.watch.assess(samples,l.watch.Rules(),today)['approved']
        self.assertTrue(approved())
        self.assertFalse(l.watch.assess(samples,l.watch.Rules(growth_pct=15),today)['approved'])
        samples[days[2]]['price']=225
        self.assertFalse(approved())
        samples[days[2]]['price']=255
        self.assertFalse(approved())
        samples[days[2]].update(price=200,reviews=50)
        self.assertFalse(approved())
        del samples[days[2]]
        self.assertFalse(approved())
