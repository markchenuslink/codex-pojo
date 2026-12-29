import json
import unittest
from datetime import date, timedelta
from unittest.mock import patch, Mock
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import backend.main
import backend.competitors as c
import backend.focus as f


class FocusTest(unittest.TestCase):
    def test_detail_retries_once_without_pausing_queue(self):
        for first in (None,TimeoutError()):
            for second in (None,self.product(1)):
                cp=dict(size=1,pending=['1'])
                row=Mock(status='运行中')
                with patch.object(c,'read_detail',side_effect=[first,second]) as read, patch.object(c,'confirm_store_connection'), patch.object(c,'reconnect_store') as restart:
                    self.assertEqual(f.focus_detail(Mock(),row,cp,'s','session',Mock(),self.product(1)),second)
                    self.assertEqual(read.call_count,2)
                    self.assertEqual(restart.call_count,1)
                    self.assertEqual(cp['pending'],['1'])
                    self.assertEqual(row.status,'运行中')

    def test_denial_keeps_pending_without_restart(self):
        row=Mock(status='运行中')
        cp=dict(size=1,pending=['1'])
        with patch.object(c,'read_detail',side_effect=c.RefreshablePage('HTTP 403')),patch.object(c,'reconnect_store') as restart:
            self.assertIsNone(f.focus_detail(Mock(),row,cp,'s','session',Mock(),self.product(1)))
            self.assertEqual(row.status,'已暂停')
            self.assertEqual(cp['pending'],['1'])
            restart.assert_not_called()

    def setUp(self):
        engine = create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        c.Base.metadata.create_all(engine)
        self.sessions = sessionmaker(engine,expire_on_commit=False)
        mock = patch.object(c,'SessionLocal',self.sessions)
        mock.start()
        self.addCleanup(mock.stop)

    def product(self,n,ago=0,reviews=20,source='列表'):
        day = date.today()-timedelta(days=ago)
        return dict(product_id=str(n),price=600,rating=4.5,reviews=reviews,title='48 in. Single Sink White Freestanding Vanity with Quartz Top',
                    source_category=source,captured_at=str(day)+'T12:00:00',url='https://www.homedepot.com/p/test/'+str(n))

    def capture(self,*items):
        with self.sessions() as db:
            row = c.Capture(store_id='s',session_id='',target_id='',created_at=str(date.today()),status='完成',
                            url=c.HOME,data=json.dumps(items),giga_category=f.CATEGORY)
            db.add(row)
            db.commit()
            return row.id

    def test_ranking_fill_and_exclusion(self):
        self.capture(self.product(1),self.product(2,reviews=200),self.product(3,reviews=5))
        f.save_rules(f.Rules(capacity=1))
        f.update('fill')
        self.assertEqual(f.report()['watched'][0]['product_id'],'2')
        f.update('remove','2')
        f.update('fill')
        self.assertEqual(f.report()['watched'][0]['product_id'],'1')
        self.assertEqual(f.report()['excluded'][0]['product_id'],'2')
        self.assertRaises(f.HTTPException,f.update,'add','123456')

    def test_only_valid_detail_dates_qualify(self):
        self.capture(self.product(1))
        f.update('add','1')
        for i in range(4):
            self.capture(self.product(1,i,25-i,f.SOURCE))
        self.capture(self.product(1,4,20,'列表'),dict(self.product(1,4,20,f.SOURCE),price=None))
        self.capture(self.product(1,0,25,f.SOURCE))
        row=f.report()['watched'][0]
        self.assertEqual(row['days'],4)
        self.assertFalse(row['approved'])
        self.capture(dict(self.product(1,5,20,f.SOURCE),rating=4.4))
        row=f.report()['watched'][0]
        self.assertTrue(row['trend_ok'])
        self.assertFalse(row['approved'])
        self.assertEqual(row['pressure'],'样本不足')
        self.capture(*(dict(self.product(n),brand='brand'+str(n%4),title='48 in. Single Sink Rustic Black Vanity with Resin Top') for n in range(2,15)))
        self.assertTrue(f.report()['watched'][0]['approved'])
        self.assertEqual(f.focus_history('1')[1]['status'],'缺测')
        f.save_rules(f.Rules(gaps=0))
        self.assertFalse(f.report()['watched'][0]['approved'])
        f.save_rules(f.Rules(growth=10))
        self.assertFalse(f.report()['watched'][0]['approved'])

    def test_price_and_review_quality(self):
        today=date.today()
        history={today-timedelta(days=i):self.product(1,i,25-i) for i in range(5)}
        history[today]['price']=800
        self.assertFalse(f.assess(history,f.Rules(),today)['approved'])
        history[today]['price']=600
        history[today-timedelta(days=1)]['reviews']=30
        self.assertFalse(f.assess(history,f.Rules(),today)['approved'])

    def test_collect_reads_link_and_skips_same_day(self):
        self.capture(self.product(1),self.product(2))
        f.update('queue')
        self.assertTrue(f.report()['queued'])
        self.capture(self.product(1,source=f.SOURCE))
        cid=self.capture()
        with self.sessions() as db,patch.object(c,'read_detail',return_value=self.product(2)) as read,patch.object(f.time,'sleep'):
            row=db.get(c.Capture,cid)
            f.collect(db,row,dict(pending=['1','2'],size=2,failed=[]),{},'s','session','tab')
            self.assertEqual(read.call_count,1)
            self.assertEqual(read.call_args.args[-1]['product_id'],'2')
            self.assertEqual(row.status,'完成')
        self.assertEqual([r['days'] for r in f.report()['watched']],[1,1])

    def test_failed_item_does_not_block_next_or_repeat_today(self):
        self.capture(self.product(1),self.product(2))
        f.update('queue')
        cid=self.capture()
        cp=dict(day=str(date.today()),focus=True,pending=['1','2'],size=2,failed=[])
        with self.sessions() as db, patch('backend.pacing.status',return_value={'left':8}), patch.object(
                c,'read_detail',side_effect=[None,None,self.product(2)]) as read:
            row=db.get(c.Capture,cid)
            f.collect(db,row,cp,{},None,None,c.ChromeReader())
            self.assertEqual([call.args[-1]['product_id'] for call in read.call_args_list],['1','1','2'])
            self.assertEqual(cp['failed'],['1'])
            self.assertEqual(row.status,'不完整')
            notes,tried,last=f.detail_log(db,cp['day'])
            self.assertEqual(tried,{'1'})
            self.assertIn('重试后仍失败',notes['1'])
            self.assertEqual(notes['2'],'今日已更新')
            self.assertEqual(last['1'],cp['day'])
            self.assertFalse(f.detail_log(db,str(date.today()+timedelta(days=1)))[1])
            f.collect(db,row,dict(cp,pending=['1']),{},None,None,c.ChromeReader())
            self.assertEqual(read.call_count,3)

    def test_legacy_failure_does_not_requeue_today(self):
        cid=self.capture()
        with self.sessions() as db:
            row=db.get(c.Capture,cid)
            row.status='已暂停'
            row.error='重点监测 · 重启后仍未恢复 · 详情缺少有效价格、评分或评论'
            row.checkpoint=json.dumps(dict(focus=True,day=str(date.today()),pending=['1','2']))
            db.commit()
            self.assertEqual(f.detail_log(db,str(date.today()))[1],{'1'})

    def test_focus_retries_within_daily_cap(self):
        self.capture(self.product(1),self.product(2))
        f.update('queue')
        cid=self.capture()
        cp=dict(day=str(date.today()),focus=True,failed=[])
        with self.sessions() as db, patch('backend.pacing.status',return_value={'left':2}), patch(
                'backend.funnel.market_for',return_value=Mock(stock={})), patch.object(
                c,'read_detail',side_effect=[None,self.product(1),self.product(2)]) as read:
            f.plan_details(db,cp)
            self.assertEqual(cp['pending'],['1','2'])
            self.assertEqual(cp['skipped'],0)
            f.collect(db,db.get(c.Capture,cid),cp,{},None,None,c.ChromeReader())
            self.assertEqual(read.call_count,3)
            self.assertEqual(cp['failed'],[])
            self.assertEqual(cp['detail_notes'],{'1':'今日已更新','2':'今日已更新'})

    def test_focus_defers_items_over_daily_cap(self):
        self.capture(self.product(1),self.product(2))
        f.update('queue')
        for left,pending in ((1,['1']),(0,[])):
            cp=dict(day=str(date.today()),focus=True,failed=[])
            with self.sessions() as db, patch('backend.pacing.status',return_value={'left':left}), patch(
                    'backend.funnel.market_for',return_value=Mock(stock={})):
                f.plan_details(db,cp)
            self.assertEqual((cp['pending'],cp['size'],cp['skipped']),(pending,left,2-left))
            self.assertEqual(cp['detail_notes']['2'],'超出今日额度，改日优先')

    def test_rotation_orders_by_source_then_last_attempt(self):
        today=date.today()
        def entry(pid,age,state='可做'):
            return dict(id=pid,days={today-timedelta(days=age)} if age else set(),manual=True,state=state)
        rows=[entry('1',0),entry('2',7),entry('3',0),entry('4',0,'无货源')]
        ranked=f.rotate_details(rows,{'1':str(today-timedelta(days=1))})
        self.assertEqual([e['id'] for e in ranked],['3','2','1','4'])

    def test_empty_day_and_untrusted_link(self):
        self.capture(dict(self.product(1),url='https://example.org/p/test/1'))
        self.assertEqual(f.report()['total'],0)
        self.assertRaises(f.HTTPException,f.update,'queue')

    def test_growth_and_price_are_independent(self):
        today=date.today()
        days={today-timedelta(days=i): self.product(1,i,25-i) for i in range(5)}
        self.assertTrue(f.assess(days,f.Rules(),today)['approved'])
        self.assertFalse(f.assess(days,f.Rules(rating_gain=0.1),today)['approved'])
        days[today]['rating']=4.6
        result=f.assess(days,f.Rules(),today)
        self.assertTrue(result['approved'])
        self.assertEqual(result['rating_gain'],0.1)
        days[today-timedelta(days=1)]['price']=420
        result=f.assess(days,f.Rules(),today)
        self.assertEqual((result['price_change'],result['swing']),(0,30))
        self.assertFalse(result['approved'])
        self.assertIsNone(f.assess({today:days[today]},f.Rules(),today)['swing'])

    def test_similarity_excludes_other_width_and_different_configuration(self):
        items={str(n):dict(self.product(n),brand='brand'+str(n%4)) for n in range(1,16)}
        for n,title in enumerate(['60 in. Single Sink White Vanity with Quartz Top',
                                 '48 in. Double Sink White Vanity with Quartz Top',
                                 '48 in. Single Sink White Wall Mounted Vanity with Quartz Top'],16):
            items[str(n)]=dict(self.product(n),title=title)
        items['19']=dict(self.product(19),price=1100)
        item=f.competition(items,f.Rules())('1')
        self.assertEqual((item['pressure'],item['similar'],item['peers']),('相似款多',14,14))
        self.assertFalse(any(i['product_id']=='1' for i in item['examples']))
        self.assertEqual(f.competition(items,f.Rules(max_similar=14))('1')['pressure'],'相似款少')
        items['19']['price']=None
        self.assertEqual(f.competition(items,f.Rules(max_similar=14))('1')['pressure'],'样本不足')
