from unittest import TestCase
from unittest.mock import patch
from backend import chrome_reader as cr, ziniao_client as z

class StoreMonitorTest(TestCase):
    def test_denial_closes_only_owned_tab(self):
        reader=cr.ZiniaoReader('lowes')
        with patch.object(z,'cli',side_effect=[{'cli_session_id':'local'}, {}, {'targetId':'new'},
                 {'result':{'status':403}}, {}, {}]) as cli, patch.object(cr.time,'sleep'):
            with self.assertRaisesRegex(cr.AccessBlocked,'403'),reader:
                reader.listing_transport('lowes','https://www.lowes.com/pl/test',None)
            self.assertEqual([c.args[:2] for c in cli.call_args_list],
                [('session','start'),('store','open'),('page','visit'),('page','exec'),('page','close'),('session','end')])
            self.assertIn('new',cli.call_args_list[-2].args)

    def test_no_cross_store_or_chrome_fallback(self):
        reader=cr.ZiniaoReader('hd')
        with patch.object(cr,'exchange') as chrome,patch.object(cr,'pace'),patch.object(cr.pacing,'denied'):
            with self.assertRaises(cr.AccessBlocked):
                reader.lowes('https://www.lowes.com/pl/test','',lambda:False)
            chrome.assert_not_called()

    def test_recover_read_without_opening_another_page(self):
        from urllib.parse import urlsplit
        reader=cr.ZiniaoReader('lowes')
        url='https://www.lowes.com/pd/test/42'
        err=z.ZiniaoFailure(('page','exec'),{'error':{'type':'session_error','message':'第三方服务错误'}},'')
        state={'result':dict(status=200,host='www.lowes.com',path='/pd/test/42')}
        with patch.object(z,'cli',side_effect=[{'cli_session_id':'local'},{},{'targetId':'new'},err,state,
                  {'result':{'id':'42','price':30,'rating':4,'reviews':0}},{},{}]) as cli, patch.object(cr.time,'sleep'):
            with reader:
                result=reader.listing_transport('lowes_detail',url,urlsplit(url))
            self.assertEqual(result,{'id':'42','price':30,'rating':4,'reviews':0})
            self.assertEqual(sum(c.args[:2]==('page','visit') for c in cli.call_args_list),1)

    def test_recover_navigation_receipt_only_for_exact_tab_and_url(self):
        from urllib.parse import urlsplit
        reader=cr.ZiniaoReader('lowes')
        url='https://www.lowes.com/pd/test/42'
        err=z.ZiniaoFailure(('page','visit'),{'error':{'type':'session_error','message':'第三方服务错误'}},'')
        with patch.object(z,'cli',side_effect=[{'cli_session_id':'local'},{},err,
                  {'pages':[dict(targetId='another',url=url)]},{},{}]) as cli, patch.object(cr.time,'sleep'):
            with self.assertRaises(cr.MonitorConnectionError),reader:
                reader.target='current'
                reader.listing_transport('lowes_detail',url,urlsplit(url))
            self.assertFalse(any(c.args[:2]==('page','exec') for c in cli.call_args_list))

    def test_wait_for_lazy_tiles_without_new_visit(self):
        from urllib.parse import urlsplit
        reader=cr.ZiniaoReader('lowes')
        url='https://www.lowes.com/pl/test'
        state={'result':dict(status=200,host='www.lowes.com',path='/pl/test')}
        def tiles(n): return {'result':dict(popular=True,rows=[{'id':str(i),'price':30,'rating':4,'reviews':0} for i in range(n)])}
        replies=[{'cli_session_id':'local'},{},{'targetId':'new'},state,tiles(8),state,tiles(16),state,tiles(24),{},{}]
        with patch.object(z,'cli',side_effect=replies) as cli,patch.object(cr.time,'sleep'),reader:
            data=reader.listing_transport('lowes',url,urlsplit(url))
            self.assertEqual(len(data['rows']),24)
            self.assertEqual(sum(c.args[:2]==('page','visit') for c in cli.call_args_list),1)

    def test_missing_detail_rechecks_same_document_only(self):
        from urllib.parse import urlsplit
        url='https://www.lowes.com/pd/test/42'
        state={'result':dict(status=200,host='www.lowes.com',path='/pd/test/42')}
        good=dict(id='42',price=20,rating=4,reviews=3)
        for body,expected in [([state,{'result':good}],good),
                              ([state,{'result':{}}]*2,{}),
                              ([{'result':dict(status=403)}],None)]:
            reader=cr.ZiniaoReader('lowes')
            replies=[{'cli_session_id':'local'},{},{'targetId':'new'},state,{'result':{}},*body,{},{}]
            with patch.object(z,'cli',side_effect=replies) as cli,patch.object(cr.time,'sleep'),reader:
                if expected is None:
                    with self.assertRaises(cr.AccessBlocked):
                        reader.listing_transport('lowes_detail',url,urlsplit(url))
                else:
                    self.assertEqual(reader.listing_transport('lowes_detail',url,urlsplit(url)),expected)
                self.assertEqual(sum(c.args[:2]==('page','visit') for c in cli.call_args_list),1)

    def test_full_listing_waits_for_missing_fields(self):
        from urllib.parse import urlsplit
        url='https://www.lowes.com/pl/test'
        state={'result':dict(status=200,host='www.lowes.com',path='/pl/test')}
        def tiles(price):
            return {'result':dict(popular=True,total=1,rows=[dict(id='42',rating=4,reviews=0,price=price)])}
        replies=[{'cli_session_id':'local'},{},{'targetId':'new'},state,tiles(None),state,tiles(32),{},{}]
        with patch.object(z,'cli',side_effect=replies),patch.object(cr.time,'sleep'),cr.ZiniaoReader('lowes') as reader:
            self.assertEqual(reader.listing_transport('lowes',url,urlsplit(url))['rows'][0]['price'],32)

    def test_hd_store_waits_after_completion(self):
        reader=cr.ZiniaoReader('hd')
        with patch.dict(cr._last,clear=True),patch.object(cr,'cooling',return_value=0),patch.object(
                cr.time,'monotonic',side_effect=[100,112,180]),patch.object(cr.time,'sleep') as sleep,patch.object(
                cr.ZiniaoReader,'listing_transport',autospec=True,return_value={}) as visit:
            from types import MethodType
            for _ in range(2):
                cr.request('hd','https://www.homedepot.com/b/test',transport=MethodType(visit,reader))
            sleep.assert_called_once_with(48)

    def test_hd_plain_forbidden_rechecks_up_to_five_times_in_same_tab(self):
        url='https://www.homedepot.com/p/test/42'
        def probe(status,**kw):
            return {'result':dict(host='www.homedepot.com',path='/p/test/42',status=status,
                                  **dict(dict(inspected=True,blocked=False,href=url),**kw))}
        good=dict(id='42',price=12,rating=4,reviews=1)
        for replies,n,success in [
                ([probe(403),{},probe(200),{'result':good}],2,True),
                ([probe(403),{}]*5+[probe(403)],6,False),
                ([probe(403),{}]*5+[probe(200),{'result':good}],6,True),
                ([probe(403),{},probe(403,blocked=True)],2,False),
                ([probe(403),{},probe(429)],2,False),
                ([probe(403,blocked=True)],1,False),
                ([probe(403,inspected=False)],1,False),
                ([probe(403,href=url+'?redirect')],1,False),
                ([probe(429)],1,False)]:
            with self.subTest(replies=replies),patch.dict(cr._last,clear=True),patch.object(
                    cr,'cooling',return_value=0),patch.object(cr.pacing,'spend'),patch.object(
                    cr.pacing,'denied'),patch.object(cr.time,'monotonic',return_value=0),patch.object(
                    cr.time,'sleep') as wait,patch.object(z,'cli',side_effect=[
                    {'cli_session_id':'local'},{},{'targetId':'original'},*replies,{},{}]) as cli,cr.ZiniaoReader('hd') as reader:
                if success:
                    self.assertEqual(reader.detail(dict(id='42',url=url),True),good)
                else:
                    with self.assertRaises(cr.AccessBlocked):
                        reader.detail(dict(id='42',url=url),True)
                visits=[c.args for c in cli.call_args_list if c.args[:2]==('page','visit')]
                self.assertEqual(len(visits),n)
                self.assertEqual(sum(c.args==(60,) for c in wait.call_args_list),n-1)
                for visit in visits[1:]:
                    self.assertIn('original',visit)
                    self.assertIn(url,visit)
