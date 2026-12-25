import json
import tempfile
import unittest
from pathlib import Path
from datetime import date,timedelta
from unittest.mock import patch,Mock
from sqlalchemy import create_engine,select
from sqlalchemy.orm import sessionmaker
import backend.main
from backend import agent_store, competitors as c, focus as f, hd_selection as hd


class HomeDepotTest(unittest.TestCase):
    def setUp(self):
        engine=create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        c.Base.metadata.create_all(engine)
        factory=sessionmaker(engine,expire_on_commit=False)
        self.enterContext(patch.object(c,'SessionLocal',factory))
        self.db=self.enterContext(factory())
        folder=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(agent_store,'DB',Path(folder)/'agent.db'))
        self.stock={'S':dict(sku='S',name='36 inch White Single Sink Bathroom Vanity with Quartz Top',stock=50,cost=90)}
        self.enterContext(patch.object(hd.selection,'supply',return_value=self.stock))

    def item(self,pid,**values):
        p=dict(product_id=pid,title='36-in White Single Sink Bathroom Vanity with Quartz Top',
               url='https://www.homedepot.com/p/test/'+pid,rating=4.4,reviews=50,price=400,position=1)
        return {**p,**values}

    def record(self,items,day=None):
        row=c.Capture(store_id='test',session_id='',target_id='',giga_category=f.CATEGORY,
                      created_at=str(day or date.today())+'T12:00:00',status='完成',data=json.dumps(items))
        self.db.add(row)
        self.db.commit()
        return row

    def test_new_and_run(self):
        self.record([self.item('1')])
        for mode,expected in [('new','2'),('run','1')]:
            row=self.record([])
            row.status='运行中'
            self.db.commit()
            cp=dict(mode=mode,daily_target=1,day=str(date.today()))
            seen=c.quota_state(self.db,row,cp)
            page=dict(range=[1,2,2],items=[self.item('1'),self.item('2')])
            with patch.object(c,'read_listing',return_value=page):
                c.run_quota(self.db,row,cp,{},'s','t',Mock(),seen)
            self.assertEqual(json.loads(row.data)[0]['product_id'],expected)
            self.assertEqual(row.status,'完成')
        self.assertEqual(hd.status()['today'],2)

    def test_members_and_favorites(self):
        self.record([self.item('1'),self.item('2')])
        hd.favorite('1',True)
        self.assertTrue(hd.items()[0]['picked'])
        self.assertEqual(hd.fill(2)['added'],1)
        hd.member('2',False)
        self.assertFalse(hd.monitoring()['items'])
        hd.member('1',True)
        self.assertEqual(hd.status()['watching'],['1'])

    def test_admit_once_after_two_steady_weeks(self):
        self.record([self.item(str(i)) for i in range(9)],date.today()-timedelta(days=20))
        plan=f.get_plan(self.db)
        plan.members='{"0":"manual"}'
        self.db.commit()
        for ago in range(13,-1,-1):
            if ago in (9,4): continue   # 两天缺测不会清零
            self.record([self.item('0',reviews=60-ago,rating=4.3,source_category=f.SOURCE)],date.today()-timedelta(days=ago))
            hd.report(self.db,True,True)
            self.db.commit()
            self.assertEqual(len(hd.matching()['library']),int(ago==0))
        row=hd.monitoring()['items'][0]['metrics']
        self.assertEqual((row['stage'],row['span'],row['total'],row['daily']),('已确认',14,12,1.0))
        self.assertEqual(hd.matching()['library'][0]['sku'],'S')
        self.assertEqual(json.loads(plan.members),{})
        self.assertEqual(hd.status()['picks'],1)

    def test_members_added_after_todays_run_are_still_collected(self):
        self.record([self.item('1',source_category=f.SOURCE),self.item('2')])
        plan=f.get_plan(self.db)
        plan.members='{"1":"热款","2":"热款"}'
        self.db.commit()
        cp=dict(day=str(date.today()))
        f.plan_details(self.db,cp)
        self.assertEqual((cp['pending'],cp['measured']),(['2'],1))

    def test_products_without_a_source_use_no_page_quota(self):
        self.record([self.item('1'),self.item('2',title='60-in Black Double Sink Bathroom Vanity with Quartz Top')])
        plan=f.get_plan(self.db)
        plan.members='{"1":"热款","2":"热款"}'
        self.db.commit()
        cp=dict(day=str(date.today()))
        f.plan_details(self.db,cp)
        self.assertEqual((cp['pending'],cp['idle']),(['1'],1))

    def test_daily_chrome_provider(self):
        from backend import hd_daily
        hd.schedule(hd.Plan(at='00:00',only_new=True,quantity=50,provider='playwright'))
        with patch.object(c,'lock'), patch.object(hd_daily.threading,'Thread'):
            hd_daily.tick()
        row=self.db.scalar(select(c.Capture))
        self.assertEqual(json.loads(row.checkpoint)['provider'],'chrome')
        self.assertEqual(hd.status()['plan']['provider'],'chrome')

    def test_daily_first_seen_and_stop(self):
        from backend import hd_daily as daily
        from datetime import datetime
        self.record([self.item('1')],date.today()-timedelta(days=1))
        self.record([self.item('1'),self.item('2'),self.item('3',source_category=f.SOURCE)])
        self.record([self.item('2')])
        hd.schedule(hd.Plan(at='00:00',only_new=True,quantity=3000))
        self.assertEqual(hd.status()['daily_new']['left'],2999)
        self.assertEqual(daily.progress(self.db,self.db.get(daily.Daily,1),datetime.now()+timedelta(days=1))['count'],0)
        hd.schedule(hd.Plan(at='00:00',only_new=True,quantity=1))
        with patch.object(c,'lock') as lock:
            daily.tick()
            lock.acquire.assert_not_called()
        self.assertEqual(hd.status()['daily_new']['state'],'今日已达标')
        hd.schedule(hd.Plan(at='',only_new=True))
        self.assertIsNone(hd.status()['daily_new'])

    def test_daily_cooldown_and_challenge(self):
        from backend import hd_daily as daily
        row=self.record([])
        row.status='已暂停'
        row.error='Home Depot 返回 HTTP 403 错误或验证页'
        cp=dict(day=str(date.today()),mode='new',url=c.VANITY_SEARCH,last_issue=row.error,events=[dict(time='10:00:00')])
        row.checkpoint=json.dumps(cp)
        self.db.commit()
        hd.schedule(hd.Plan(at='00:00',only_new=True,quantity=3000))
        plan=self.db.get(daily.Daily,1)
        def at(hour):
            return daily.progress(self.db,plan,daily.datetime.combine(date.today(),daily.datetime.min.time()).replace(hour=hour))
        self.assertEqual(at(10)['state'],'冷却中')
        self.assertEqual(at(10)['next'],str(date.today())+' 10:04')
        for attempt in (0,1):
            row.checkpoint=json.dumps(dict(cp,backoffs=attempt))
            self.assertEqual(daily.retry_time(row).strftime('%H:%M'),'10:04')
        self.assertEqual(at(11)['state'],'待执行')
        self.assertEqual(at(11)['automatic'],row.id)
        for attempt,delay in enumerate((10,30,60,120),start=2):
            row.checkpoint=json.dumps(dict(cp,backoffs=attempt))
            self.assertEqual(at(10)['access_retry_minutes'],delay)
            self.assertEqual(at(10)['state'],'冷却中')
            self.assertEqual(at(15)['automatic'],row.id)
        row.checkpoint=json.dumps(dict(cp,backoffs=6))
        self.assertEqual(at(15)['state'],'访问受限')
        for reason in ('手动暂停','需要登录','真人验证','captcha','Access Denied','验证码'):
            row.error='Home Depot 返回 HTTP 403 '+reason
            row.checkpoint=json.dumps(dict(cp,last_issue=row.error,backoffs=2))
            self.assertIsNone(daily.retry_time(row))
        row.error='Home Depot 真人验证'
        row.checkpoint=json.dumps(dict(cp,last_issue=row.error))
        self.assertEqual(at(15)['hold'],row.id)

    def test_busy_store_retries_separately(self):
        from backend import hd_daily as daily
        row=self.record([])
        row.created_at=str(date.today())+'T00:00:00'
        row.status='失败'
        row.error='store open [PAGE_RUNTIME_CHANGED]'
        cp=dict(mode='new',daily_new=True,backoffs=3,day=str(date.today()),url=c.VANITY_SEARCH,
                roots=[c.VANITY_SEARCH],index=0,page=2,offset=48)
        row.checkpoint=json.dumps(dict(cp,runtime_retries=3))
        self.assertIsNone(daily.retry_time(row))
        row.checkpoint=json.dumps(cp)
        self.db.commit()
        hd.schedule(hd.Plan(at='00:00',only_new=True,quantity=3000))
        plan=self.db.get(daily.Daily,1)
        plan.current=row.id
        self.db.commit()
        with patch.object(c,'lock'),patch.object(daily.threading,'Thread') as worker,patch.object(daily,'retry_schedule',return_value=(daily.datetime.min,1)):
            daily.tick()
            worker.assert_called_once()
        current=json.loads(self.db.scalar(select(c.Capture).order_by(c.Capture.id.desc())).checkpoint)
        self.assertEqual((current['runtime_retries'],current['backoffs'],current['page'],current['offset']),(1,3,2,48))

    def test_cross_task_skip_and_partial_page(self):
        row=self.record([])
        nxt=c.VANITY_SEARCH+'?Nao=24'
        cp=dict(day=str(date.today()),mode='new',url=nxt,roots=[c.VANITY_SEARCH],index=0,offset=24,page=1)
        row.checkpoint=json.dumps(cp)
        c.save_page(self.db,row.id,'search-1-0',c.VANITY_SEARCH,1,24,99,[])
        current=self.record([])
        known=c.scanned_today(self.db,current,cp)
        state=dict(cp,url=c.popular_url(c.VANITY_SEARCH),page=0,offset=0)
        self.assertTrue(c.skip_scanned(state,known))
        self.assertEqual((state['url'],state['skipped']),(nxt,1))
        row.checkpoint=json.dumps(dict(cp,partial_pages=[[1,0,1,24,12]]))
        self.assertFalse(c.scanned_today(self.db,current,cp))

    def test_daily_auto_recovery_claims_once(self):
        from backend import hd_daily as daily
        row=self.record([])
        row.status='已暂停'
        row.error='Home Depot 返回 HTTP 403'
        row.checkpoint=json.dumps(dict(mode='new',url=c.VANITY_SEARCH,day=str(date.today()-timedelta(days=1)),
            last_issue=row.error,events=[dict(time='10:00:00')]))
        self.db.commit()
        hd.schedule(hd.Plan(at='00:00',only_new=True,quantity=3000))
        with patch.object(c,'lock'),patch.object(daily.threading,'Thread') as worker:
            daily.tick()
            daily.tick()
            worker.assert_called_once()
        current=self.db.scalar(select(c.Capture).order_by(c.Capture.id.desc()))
        self.assertEqual(json.loads(current.checkpoint)['backoffs'],1)

    def test_exhausted_daily_reopens_with_remaining_only(self):
        from backend import hd_daily as daily
        row=self.record([self.item('1')])
        row.checkpoint=json.dumps(dict(day=str(date.today()),exhausted=True,cycle=1,
            next_batch=str(date.today())+'T00:00:00',roots=[c.VANITY_SEARCH]))
        self.db.commit()
        hd.schedule(hd.Plan(at='00:00',only_new=True,quantity=3))
        plan=self.db.get(daily.Daily,1)
        plan.current=row.id
        self.db.commit()
        with patch.object(c,'lock'),patch.object(daily.threading,'Thread') as worker:
            daily.tick()
            daily.tick()
            worker.assert_called_once()
        current=self.db.scalar(select(c.Capture).order_by(c.Capture.id.desc()))
        cp=json.loads(current.checkpoint)
        self.assertEqual((cp['cycle'],cp['daily_target'],cp['after_id']),(2,2,row.id))
        with patch.object(c,'read_listing',return_value=dict(items=[self.item('1'),self.item('2'),self.item('3'),self.item('4')],range=[1,4,4])):
            c.run_quota(self.db,current,cp,{},'s','t',Mock(),set())
        self.assertEqual(hd.status()['daily_new']['state'],'今日已达标')
        self.assertEqual(cp['added'],2)

    def test_daily_denial_requires_confirmation(self):
        from backend import hd_daily as daily
        row=self.record([self.item('1')])
        row.status='已暂停'
        row.error='Home Depot HTTP 403'
        row.checkpoint=json.dumps(dict(day=str(date.today()),mode='new',url=c.VANITY_SEARCH,roots=[c.VANITY_SEARCH],index=0,offset=192,page=8))
        self.db.commit()
        hd.schedule(hd.Plan(at='00:00',only_new=True,quantity=3000))
        with patch.object(c,'lock') as lock,patch.object(daily.threading,'Thread') as worker:
            daily.tick()
            self.assertEqual(hd.status()['daily_new']['hold'],row.id)
            lock.acquire.assert_not_called()
            hd.confirm_access(row.id)
            daily.tick()
            daily.tick()
            worker.assert_called_once()
            cp=json.loads(self.db.scalar(select(c.Capture).order_by(c.Capture.id.desc())).checkpoint)
            self.assertEqual(cp['offset'],192)
            self.assertEqual(cp['daily_target'],2999)

    def test_daily_batch_checkpoint_and_duplicate_ids(self):
        from backend import hd_daily as daily
        self.record([self.item('1')])
        hd.schedule(hd.Plan(at='00:00',only_new=True,quantity=3000))
        with patch.object(c,'lock'),patch.object(daily.threading,'Thread'):
            daily.tick()
        row=self.db.scalar(select(c.Capture).order_by(c.Capture.id.desc()))
        cp=json.loads(row.checkpoint)
        page=dict(range=[1,3,12],items=[self.item('1'),self.item('2'),self.item('2')],next=c.VANITY_SEARCH+'?Nao=3')
        with patch.object(daily,'PAGE_BATCH',1),patch.object(c,'read_listing',return_value=page):
            c.run_quota(self.db,row,cp,{},'s','t',Mock(),set())
        self.assertEqual(cp['offset'],3)
        self.assertEqual(cp['added'],1)
        state=hd.status()['daily_new']
        self.assertEqual(state['count'],2)
        self.assertEqual(state['state'],'等待下一批')
        with patch.object(c,'lock') as lock:
            daily.tick()
            lock.acquire.assert_not_called()

    def test_daily_recovery_reads_exact_cursor_and_deduplicates(self):
        from backend import hd_daily as daily
        self.record([self.item('known')])
        row=self.record([])
        row.status='已暂停'
        row.error='Home Depot 返回 HTTP 403 错误或验证页'
        cursor=c.VANITY_SEARCH+'?Nao=48'
        row.checkpoint=json.dumps(dict(day=str(date.today()),daily_new=True,mode='new',url=cursor,
            roots=[c.VANITY_SEARCH],index=0,page=2,offset=48,rotation=True,deferred=[],draining=True,
            last_issue=row.error,events=[dict(time='00:00:00')],backoffs=3))
        self.db.commit()
        hd.schedule(hd.Plan(at='00:00',only_new=True,quantity=2))
        plan=self.db.get(daily.Daily,1)
        plan.current=row.id
        self.db.commit()
        now=daily.datetime.combine(date.today(),daily.datetime.min.time())
        with patch.object(daily,'datetime',wraps=daily.datetime) as clock,patch.object(c,'lock'),patch.object(daily.threading,'Thread') as worker:
            clock.now.return_value=now+timedelta(minutes=29)
            daily.tick()
            worker.assert_not_called()
            clock.now.return_value=now+timedelta(minutes=30)
            daily.tick()
            daily.tick()
            worker.assert_called_once()
            job,category=worker.call_args.kwargs['args']
            page=dict(range=[49,50,50],items=[self.item('known'),self.item('fresh')])
            with patch.object(c,'ensure_client'),patch.object(c,'cli',return_value={'cli_session_id':'test'}),patch.object(c,'CaptureTab'),patch.object(c,'read_listing',return_value=page) as read:
                c.run_category(job,category)
                read.assert_called_once()
                self.assertEqual(read.call_args.args[-1],cursor)
            self.db.expire_all()
            completed=self.db.get(c.Capture,job)
            self.assertEqual(completed.status,'完成')
            self.assertEqual(json.loads(completed.checkpoint)['resumed_from'],row.id)
            self.assertEqual([r['product_id'] for r in json.loads(completed.data)],['fresh'])
            self.assertEqual(hd.status()['daily_new']['state'],'今日已达标')

    def test_daily_runtime_failure_does_not_consume_page_budget(self):
        from backend import hd_daily as daily
        row=self.record([])
        row.status='运行中'
        row.checkpoint=json.dumps(dict(day=str(date.today()),daily_new=True,mode='new',category='bathroom-vanities',
            url=c.VANITY_SEARCH,daily_target=100,backoffs=4,page_retries=1))
        self.db.commit()
        with patch.object(c,'lock'),patch.object(c,'ensure_client',side_effect=c.ClientUnavailable('本机连接超时')):
            c.run_category(row.id,'bathroom-vanities')
        self.db.refresh(row)
        self.assertEqual(row.status,'失败')
        self.assertEqual(daily.retry_schedule(row)[1],1)
        self.assertEqual(json.loads(row.checkpoint)['backoffs'],4)
        row.error='请登录'
        self.assertIsNone(daily.retry_time(row))
        row.error='手动暂停'
        self.assertIsNone(daily.retry_time(row))

    def test_daily_page_errors_have_separate_budget(self):
        from backend import hd_daily as daily
        row=self.record([])
        row.status='已暂停'
        row.error='商品列表为空'
        cp=dict(day=str(date.today()),mode='new',url=c.VANITY_SEARCH,last_issue=row.error,
                events=[dict(time='12:00:00')],backoffs=4)
        for retry,minutes in enumerate((2,5,15)):
            row.checkpoint=json.dumps(dict(cp,page_retries=retry))
            self.assertEqual(daily.retry_schedule(row)[1],minutes)
        row.checkpoint=json.dumps(dict(cp,page_retries=3))
        self.assertIsNone(daily.retry_time(row))

    def test_prioritize_only_unvisited_yesterday_cursors_by_root(self):
        first,second=list(c.REVIEW_ROUTES)[:2]
        old=self.record([])
        old.checkpoint=json.dumps(dict(day=str(date.today()-timedelta(days=1)),daily_new=True,
            roots=[first,second],deferred=[
                dict(index=0,page=5,offset=120,url=first+'?Nao=120'),
                dict(index=1,page=3,offset=72,url=second+'?Nao=72')]))
        c.save_page(self.db,old.id,'search-1-1',second+'?Nao=72',73,96,1000,[])
        self.db.commit()
        row=self.record([])
        cp=dict(day=str(date.today()),daily_new=True,rotation=True,roots=[second,first],
                url=second+'?Nao=48',index=0,offset=48,page=2,
                deferred=[dict(index=1,page=0,offset=0,url=first)])
        c.prioritize_unfinished(self.db,row,cp,c.visited_pages(self.db,row))
        c.prioritize_unfinished(self.db,row,cp,c.visited_pages(self.db,row))
        self.assertEqual(cp['url'],second+'?Nao=48')
        self.assertEqual([(x['index'],x['offset']) for x in cp['deferred']],[(1,120),(1,0)])

    def test_exhausted_daily_plan_waits_until_next_schedule(self):
        from backend import hd_daily as daily
        row=self.record([])
        row.status='已暂停'
        row.error='Home Depot 返回 HTTP 403'
        cp=dict(mode='new',daily_new=True,day=str(date.today()),url=c.VANITY_SEARCH,
                last_issue=row.error,events=[dict(time='10:00:00')],backoffs=6)
        row.checkpoint=json.dumps(cp)
        self.db.commit()
        hd.schedule(hd.Plan(at='08:00',only_new=True,quantity=3000))
        plan=self.db.get(daily.Daily,1)
        noon=daily.datetime.combine(date.today(),daily.datetime.min.time()).replace(hour=12)
        state=daily.progress(self.db,plan,noon)
        self.assertEqual(state['next'],str(date.today()+timedelta(days=1))+' 08:00')
        self.assertEqual(state['hold'],0)
        self.assertEqual(daily.progress(self.db,plan,noon+timedelta(days=1))['state'],'待执行')
        row.error='Home Depot 返回 HTTP 403 真人验证'
        row.checkpoint=json.dumps(dict(cp,last_issue=row.error))
        self.assertIsNone(daily.retry_time(row))

    def test_unread_followup_precedes_previous_pages(self):
        first,second=list(c.REVIEW_ROUTES)[:2]
        cp=dict(rotation=True,draining=True,offset=24,index=0,page=2,
                deferred=[dict(index=1,url=second,page=0,offset=0)])
        nxt=first+'?Nao=48'
        self.assertTrue(c.advance_listing(cp,nxt,48,12,{c.listing_key(second)}))
        self.assertEqual(cp['url'],nxt)
        self.assertEqual(cp['deferred'][0]['url'],second)

    def test_plan_limits_and_review_filter(self):
        from backend import hd_daily as daily
        req=hd.Plan(at="00:00",quantity=5,only_new=True,max_minutes=8,max_runs=1,interval_minutes=12)
        hd.schedule(req)
        with patch.object(c,'lock'),patch.object(daily.threading,'Thread'):
            daily.tick()
        row=self.db.scalar(select(c.Capture).order_by(c.Capture.id.desc()))
        cp=json.loads(row.checkpoint)
        self.assertEqual(cp['max_minutes'],8)
        self.assertEqual(hd.status()['plan'],req.model_dump())
        page=dict(range=[1,5,10],items=[self.item('1',rating=0),self.item('2',reviews=None),
                  self.item('3',rating=None),self.item('4',reviews=0),self.item('5',rating=2,reviews=1)],
                  next=c.VANITY_SEARCH+'?Nao=5')
        with patch.object(daily,'PAGE_BATCH',1),patch.object(c,'read_listing',return_value=page):
            c.run_quota(self.db,row,cp,{},'s','t',Mock(),set())
        self.assertEqual([x['product_id'] for x in json.loads(row.data)],['5'])
        state=hd.status()['daily_new']
        self.assertEqual((state['count'],state['starts_today'],state['state']),(1,1,'今日次数已满'))
        hd.schedule(req.model_copy(update={'max_runs':2}))
        self.assertEqual(hd.status()['daily_new']['state'],'等待下一批')
        self.assertEqual(hd.status()['daily_new']['next'],(daily.datetime.now()+timedelta(minutes=12)).strftime('%Y-%m-%d %H:%M'))

    def test_time_limit_keeps_cursor(self):
        row=self.record([])
        row.status='运行中'
        cp=dict(category='bathroom-vanities',day=str(date.today()),daily_target=2,mode='new',
                deadline='2000-01-01T00:00:00',daily_new=True,url=c.VANITY_SEARCH+'?Nao=48',
                roots=[c.VANITY_SEARCH],rotation=True,index=0,offset=48,page=2,pages=0,added=0,cycle=1)
        self.db.commit()
        with patch.object(c,'read_listing') as read:
            c.run_quota(self.db,row,cp,{},'s','t',Mock(),set())
            read.assert_not_called()
        self.assertEqual(json.loads(row.checkpoint)['offset'],48)
        self.assertEqual(row.status,'完成')
