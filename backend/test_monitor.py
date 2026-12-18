import json
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import backend.main
import backend.competitors as c


class MonitorTest(unittest.TestCase):
    def test_background_store_open_only(self):
        from backend import ziniao_client as client
        with patch.object(client.subprocess,'run') as run:
            run.return_value.returncode=0
            run.return_value.stdout='{"ok":true}'
            run.return_value.stderr=''
            for args in [('store','open'),('store','open','--headless'),('page','list'),('store','close')]:
                client.cli(*args,command_factory=lambda:['ziniao-cli'])
                self.assertEqual(run.call_args.args[0].count('--headless'),int(args[:2]==('store','open')))
                if client.os.name=='nt':
                    self.assertEqual(run.call_args.kwargs['creationflags'],client.subprocess.CREATE_NO_WINDOW)

    def test_schedule_now_waits_then_runs_once(self):
        c.create_schedule(c.ScheduleRequest(category='bathroom-vanities',
            giga_category='Bathroom Vanities', start_at='now', days=2, daily_target=10))
        with patch.object(c, 'create_category_run', side_effect=[
                c.HTTPException(409, 'busy'), {'id': 31}]) as launch:
            c.schedule_tick()
            waiting = c.list_schedules()[0]
            self.assertEqual(waiting['remaining_days'], 2)
            self.assertIn('等待', waiting['last_message'])
            c.schedule_tick()
            c.schedule_tick()
            self.assertEqual(launch.call_count, 2)
            self.assertEqual(launch.call_args.args[0].daily_target, 10)
            self.assertEqual(c.list_schedules()[0]['remaining_days'], 1)

    def setUp(self):
        engine = create_engine('sqlite://')
        c.Base.metadata.create_all(engine)
        sessions = sessionmaker(engine, expire_on_commit=False)
        self.db = sessions()
        self.addCleanup(self.db.close)
        for mock in (patch.object(c,'SessionLocal',sessions), patch.object(c,'validate_giga_category'), patch.object(c.time,'sleep')):
            mock.start()
            self.addCleanup(mock.stop)
        self.root = c.CATEGORIES['with-tops'][1]

    def capture(self, records):
        row = c.Capture(store_id='s',session_id='',target_id='',created_at=datetime.now().isoformat(),
                        status='运行中',url=self.root,data=json.dumps(records),giga_category='Bathroom Vanities')
        self.db.add(row)
        self.db.commit()
        return row

    def product(self, pid, ago=0):
        return dict(product_id=str(pid), price=12, rating=4, reviews=5, position=1,
                    captured_at=(datetime.now()-timedelta(days=ago)).isoformat(),
                    url='https://www.homedepot.com/p/test/'+str(pid))

    def test_scan_cap_follow_filter_and_revisit(self):
        self.capture([self.product(99,1)])
        row = self.capture([])
        child = self.root.replace('/N-', '/24-Inch/N-')+'Zabc'
        def listing(*args):
            url = args[-1]
            if url.startswith(self.root):
                n = int(url.split('=')[-1]) if '=' in url else 1
                return dict(items=[self.product(n)], range=[n,n,50], filters=[child,child,'https://example.org'],
                            next=self.root+'?Nao='+str(n+1))
            return dict(items=[self.product(21 if url == child else 1)], range=[1,1,1])
        cp = dict(monitor=True)
        with patch.object(c,'read_listing',side_effect=listing), patch.object(c,'read_detail',return_value=self.product(99)) as detail:
            c.run_monitor(self.db,row,cp,{},'s','t','x')
        self.assertEqual(cp['pages'],31)
        self.assertEqual(cp['capped'],[self.root])
        self.assertEqual(row.status,'不完整')
        self.assertEqual(detail.call_count,1)
        self.assertEqual(c.monitor()['measured'],30)
        self.assertEqual(c.monitor()['capped'],[self.root])

    def test_calendar(self):
        self.capture([self.product(1,3),self.product(2,1)])
        self.capture([self.product(1),self.product(2)])
        self.capture([dict(self.product(2),price=10,reviews=7,rating=4.1)])
        points = c.product_history('1','Bathroom Vanities')['points']
        self.assertEqual(len(points),4)
        self.assertEqual(points[1]['status'],'缺测')
        report = c.monitor(mode='changed')
        self.assertEqual(report['total'],1)
        self.assertEqual(report['items'][0]['delta'],dict(price=-2,reviews=2,rating=0.1))

    def test_repair_skips_complete_and_keeps_missing(self):
        self.capture([self.product(1),self.product(2,1)])
        row = self.capture([])
        with patch.object(c,'read_detail',return_value=None) as detail, patch.object(c,'read_listing') as listing:
            c.run_monitor(self.db,row,dict(details_only=True),{},'s','t','x')
        listing.assert_not_called()
        self.assertEqual(detail.call_count,1)
        self.assertEqual(c.monitor(mode='missing')['items'][0]['product_id'],'2')
        self.assertEqual(row.status,'不完整')

    def run_target(self, goal, results):
        row = self.capture([])
        cp = dict(daily_target=goal,category='bathroom-vanities')
        seen = c.quota_state(self.db,row,cp)
        from unittest.mock import Mock
        tab = Mock(target=None)
        with patch.object(c,'read_listing',side_effect=results) as read, patch.object(c,'ensure_client'), patch.object(c,'cli'):
            if seen is not None:
                c.run_quota(self.db,row,cp,{},'s','session',tab,seen)
        return row, cp, tab.visit.call_count, read.call_count

    def test_target_includes_today_not_yesterday_and_caps_last_page(self):
        self.capture([self.product(1),self.product(2,1)])
        page = dict(items=[self.product(n) for n in (1,2,2,3,4)],range=[1,5,5])
        row,cp,homes,reads = self.run_target(3,[page])
        self.assertEqual(row.status,'完成')
        self.assertEqual([i['product_id'] for i in json.loads(row.data)],['2','3'])
        self.assertEqual((cp['daily_count'],homes,reads),(3,1,1))
        row,_,homes,reads = self.run_target(3,[])
        self.assertEqual((row.status,homes,reads),('完成',0,0))

    def test_target_recovers_timeout_but_stops_on_denial(self):
        page = dict(items=[self.product(1)],range=[1,1,1])
        row,_,homes,reads = self.run_target(1,[ValueError('TIMEOUT'),page])
        self.assertEqual((row.status,homes,reads),('完成',2,2))
        row,_,homes,reads = self.run_target(2,[ValueError('HTTP 403')]*2)
        self.assertEqual((row.status,homes,reads),('已暂停',1,1))
        row,_,homes,reads = self.run_target(2,[TimeoutError('TIMEOUT')]*4)
        self.assertEqual((row.status,homes,reads),('已暂停',4,4))

    def test_restart_only_on_empty(self):
        for n,issue in enumerate([{},dict(items=[],range=[1,1,1])],1):
            page=dict(items=[self.product(n)],range=[1,1,1])
            with patch.object(c,'reconnect_store') as restart:
                row,cp,_,reads=self.run_target(n,[issue,page])
                self.assertEqual((row.status,reads,cp['restarts']),('完成',2,1))
                self.assertTrue(restart.call_args.args[-1])
        with patch.object(c,'reconnect_store') as restart:
            row,_,_,_=self.run_target(4,[ValueError('HTTP 403 真人验证')])
            self.assertEqual(row.status,'已暂停')
            restart.assert_not_called()

    def test_target_stops_empty_batches(self):
        self.capture([self.product(1)])
        page = dict(items=[self.product(1)],range=[1,1,1])
        row,cp,homes,reads = self.run_target(3,[page]*6)
        self.assertEqual((row.status,homes,reads),('已暂停',2,6))
        self.assertEqual(cp['daily_count'],1)
        self.assertEqual(json.loads(row.data),[])

    def test_target_cross_day(self):
        row = self.capture([])
        cp = dict(daily_target=5,day='2000-01-01')
        self.assertIsNone(c.quota_state(self.db,row,cp))
        self.assertEqual(row.status,'不完整')
        self.assertIsNone(cp['url'])

    def test_target_search_without_range_uses_category(self):
        page = dict(items=[self.product(5)],range=[1,1,1])
        row,cp,_,reads = self.run_target(1,[dict(items=[self.product(5)]),page])
        self.assertEqual((row.status,reads,cp['index']),('完成',2,1))

    def test_sparse_page_retries_then_saves_observations(self):
        sparse = dict(items=[self.product(1),self.product(2)],range=[1,3,3])
        row,cp,homes,reads = self.run_target(2,[sparse,sparse])
        self.assertEqual((row.status,homes,reads),('完成',2,2))
        self.assertEqual(cp['partial_pages'],[[1,0,1,3,2]])

    def test_wrong_range_returns_home_and_restarts_once(self):
        wrong = dict(items=[self.product(20)],range=[25,25,50])
        good = dict(items=[self.product(5)],range=[1,1,1])
        with patch.object(c,'reconnect_store') as reconnect:
            row,cp,homes,reads = self.run_target(1,[wrong]*3+[good])
        self.assertEqual((row.status,homes,reads),('完成',4,4))
        self.assertEqual([a.args[-1] for a in reconnect.call_args_list],[False,True])
        self.assertEqual(cp['restarts'],1)
        self.assertEqual([x['product_id'] for x in json.loads(row.data)],['5'])

    def test_quota_29_then_next_category(self):
        pages = [dict(items=[self.product(n)],range=[n,n,50],next=c.VANITY_SEARCH+'?Nao='+str(n))
                 for n in range(1,30)]
        pages.append(dict(items=[self.product(30)],range=[1,1,1]))
        row,cp,_,reads = self.run_target(30,pages)
        self.assertEqual((row.status,cp['index'],reads),('完成',1,30))

    def test_restart_store_is_scoped(self):
        tab = c.CaptureTab(c.Capture())
        tab.target = 'old'
        with patch.object(c,'ensure_client'), patch.object(c,'cli') as command:
            c.reconnect_store('s','session',tab,True)
        self.assertEqual([x.args[:4] for x in command.call_args_list],
                         [('store','close','--id','s'),('store','open','--id','s')])
        self.assertFalse(command.call_args_list[0].kwargs["json_result"])
        self.assertIsNone(tab.target)

    def test_cli_error_after_long_metadata(self):
        from unittest.mock import Mock
        payload = dict(meta=dict(cli_session_id='zas_'+'x'*200,request_id='abc-403-def'),
                       ok=False,error=dict(type='BRIDGE_FAILURE',message='连接中断'))
        with patch.object(c,'cli_command',return_value=['cli']), patch.object(c.subprocess,'run',
                return_value=Mock(returncode=1,stdout=json.dumps(payload),stderr='')):
            with self.assertRaises(c.ZiniaoFailure) as caught:
                c.cli('page','scroll',json_result=False)
        failure = caught.exception
        self.assertNotIn('cli_session',str(failure))
        self.assertIn('连接中断',str(failure))
        self.assertTrue(c.temporary_failure(failure))
        self.assertEqual(failure.request_id,'abc-403-def')
        good = dict(items=[self.product(1)],range=[1,1,1])
        row,cp,homes,_ = self.run_target(1,[failure]*3+[good])
        self.assertEqual((row.status,homes,cp['restarts']),('完成',4,1))
        self.assertIn('店铺已重启',[event['action'] for event in cp['events']])

    def test_reconnect_errors_follow_retry_budget(self):
        good = dict(items=[self.product(2)],range=[1,1,1])
        failed = c.ZiniaoFailure(('store','open'),{'error':{'type':'BRIDGE_ERROR'}},'')
        with patch.object(c,'reconnect_store',side_effect=[failed,failed,None]) as calls:
            row,cp,_,_ = self.run_target(1,[TimeoutError('timeout'),good])
        self.assertEqual(row.status,'完成')
        self.assertEqual([call.args[-1] for call in calls.call_args_list],[False,False,True])

    def test_cli_restriction_in_stderr_is_not_retried(self):
        from unittest.mock import Mock
        payload = dict(ok=False,error=dict(type='ACCESS_DENIED',message='HTTP 403'))
        with patch.object(c,'cli_command',return_value=['cli']), patch.object(c.subprocess,'run',
                return_value=Mock(returncode=1,stdout='unexpected',stderr=json.dumps(payload))):
            with self.assertRaises(c.ZiniaoFailure) as caught:
                c.cli('page','visit',json_result=False)
        self.assertFalse(c.temporary_failure(caught.exception))

    def test_sparse_page_does_not_require_doctor(self):
        first = dict(items=[self.product(i) for i in range(12)],range=[1,24,24])
        full = dict(items=[self.product(i) for i in range(24)],range=[1,24,24])
        with patch.object(c,'reconnect_store') as reconnect:
            row,cp,homes,_ = self.run_target(24,[first,full])
        reconnect.assert_not_called()
        self.assertEqual((row.status,homes,cp['added']),('完成',2,24))

    def test_doctor_recovers_missing_bridge_and_fullwidth_colon(self):
        from unittest.mock import Mock
        ok = '客户端登录用户：test  API Key 有效，终端已绑定'
        with patch.object(c,'cli_command',return_value=['cli']), patch.object(c.subprocess,'run',side_effect=[
                Mock(stdout=ok,stderr=''),Mock(stdout=ok+' ZClaw Bridge 连通正常',stderr='')]) as run:
            c.ensure_client()
            self.assertEqual(run.call_count,2)

    def test_doctor_unknown_is_not_an_access_block(self):
        from unittest.mock import Mock
        with patch.object(c,'cli_command',return_value=['cli']), patch.object(c.subprocess,'run',return_value=Mock(stdout='网络抖动',stderr='')) as run:
            with self.assertRaises(c.ClientUnavailable) as caught: c.ensure_client()
            self.assertEqual(run.call_count,3)
            self.assertTrue(c.temporary_failure(caught.exception))
        for error in ('API Key 无效','终端未绑定','CLIENT_LOGGED_OUT'):
            with patch.object(c,'cli_command',return_value=['cli']), patch.object(c.subprocess,'run',return_value=Mock(stdout=error,stderr='')) as run:
                with self.assertRaises(c.ClientAccessRequired) as caught: c.ensure_client()
                self.assertEqual(run.call_count,1)
                self.assertFalse(c.temporary_failure(caught.exception))

    def test_probe_current_store_only_when_doctor_inconclusive(self):
        with patch.object(c,'ensure_client',side_effect=c.ClientUnavailable('no result')), patch.object(c,'cli',return_value={'pages':[{'targetId':'ok'}]}) as command:
            c.confirm_store_connection('s','session')
            command.assert_called_once_with('page','list','--store-id','s','--session','session')
        with patch.object(c,'ensure_client',side_effect=c.ClientAccessRequired('login')), patch.object(c,'cli') as command:
            with self.assertRaises(c.ClientAccessRequired): c.confirm_store_connection('s','session')
            command.assert_not_called()
