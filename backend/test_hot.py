import json,tempfile,time,unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from backend import main, agent_store, chrome_reader as reader, competitors as c, focus, hot, lowes, pacing, lowes_watch as watch


def card(pid,brand,title,reviews=100,rating=4.5,price=500):
    return dict(product_id=pid,brand=brand,title=title,reviews=reviews,rating=rating,price=price,position=1,
                url=f'https://www.homedepot.com/p/x/{pid}',image_url=None,model=None)


class RulesTest(unittest.TestCase):
    def test_brand_falls_back_to_link(self):
        item=dict(brand=None,title='Hamlet 36 in. Vanity',url='https://www.homedepot.com/p/ARIEL-Hamlet-36-in-Vanity/1')
        self.assertEqual(hot.brand_of(item),'ariel')
        item.update(title='31 in. Vanity',url='https://www.homedepot.com/p/Glacier-Bay-31-in-Vanity/2')
        self.assertTrue(hot.is_house(item))
        self.assertTrue(hot.is_house(dict(brand='allen + roth',title='x',url='')))
        self.assertTrue(hot.is_house(dict(brand='',title='Bath Vanity',url='https://www.lowes.com/pd/allen-roth-Bath-Vanity/3')))

    def test_family(self):
        a=card('1','ARIEL','Cambridge 36 in. Vanity in White',128)
        self.assertTrue(hot.same_family(a,card('2','ARIEL','Cambridge 36 in. Vanity in Gray',65)))
        self.assertFalse(hot.same_family(a,card('3','ARIEL','Cambridge 36 in. Vanity without Top',65)))
        self.assertFalse(hot.same_family(a,card('4','ARIEL','Cambridge 54 in. Vanity',172)))
        self.assertFalse(hot.same_family(a,card('5','Other','Cambridge 36 in. Vanity',128)))

    def test_pace_orders_and_ignores_bad_dates(self):
        now=1_800_000_000
        self.assertEqual(hot.monthly_reviews(dict(reviews=20,listed_at=now-10*2629800),now),2)
        self.assertIsNone(hot.monthly_reviews(dict(reviews=20,listed_at=now+5),now))
        self.assertIsNone(hot.monthly_reviews(dict(reviews=20),now))

    def test_bundles_are_not_vanities(self):
        found=[card('1','D','Smart Toilet, 36 in. Vanity, 60 in. Shower Pan'),card('2','D','36 in. Vanity')]
        self.assertEqual([x['product_id'] for x in hot.candidates(found,[],4,10,focus.valid)],['2'])


class CooldownTest(unittest.TestCase):
    def setUp(self):
        root=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(reader,'COOLDOWN_FILE',Path(root)/'c.json'))
        self.enterContext(patch.object(agent_store,'DB',Path(root)/'agent.db'))
        self.enterContext(patch.dict(reader._last,clear=True))

    def test_denial_stops_current_job_without_site_timer(self):
        with patch.object(reader,'exchange',side_effect=reader.AccessBlocked('verification')):
            with self.assertRaises(reader.AccessBlocked):
                reader.request('hd','https://www.homedepot.com/b/x')
            self.assertEqual(reader.cooling('hd'),0)
            with self.assertRaises(reader.AccessBlocked):
                reader.request('lowes','https://www.lowes.com/pl/x')
            self.assertEqual(reader.cooling('lowes'),0)
            self.assertFalse(reader.COOLDOWN_FILE.exists())

    def test_pages_are_spaced_even_after_errors(self):
        with patch.object(reader,'exchange',side_effect=ValueError('x')),patch.object(reader.time,'sleep') as sleep:
            for _ in range(2):
                with self.assertRaises(ValueError): reader.request('lowes','https://www.lowes.com/pl/x')
        self.assertEqual(sleep.call_count,1)
        self.assertGreater(sleep.call_args[0][0],reader.ERROR_GAP-1)

    def test_success_gap_counts_from_completion(self):
        with patch.object(reader.time,'monotonic',side_effect=[100,105,110]), patch.object(
                reader.random,'uniform',return_value=30), patch.object(reader.time,'sleep') as sleep:
            for _ in range(2):
                reader.request('lowes','https://www.lowes.com/pl/x',transport=lambda *_:{})
            sleep.assert_called_once_with(25)


class HomeDepotTest(unittest.TestCase):
    def setUp(self):
        engine=create_engine('sqlite://',connect_args={'check_same_thread':False})
        c.Base.metadata.create_all(engine)
        self.Session=sessionmaker(engine)
        root=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(agent_store,'DB',Path(root)/'agent.db'))
        self.enterContext(patch.object(watch.selection,'supply',return_value={}))

    def run_job(self,pages,urls=None):
        calls=[]
        def listing(store,session,tab,url):
            calls.append(url)
            r=pages.pop(0)
            if isinstance(r,Exception): raise r
            return dict(range=[1,len(r),99],items=r)
        def detail(store,session,tab,item,**kw):
            calls.append(item['product_id'])
            return dict(item)
        with self.Session() as db:
            cp=dict(focus=True,plan_pending=True,hot=urls or focus.hot_todo(db,str(date.today())),day=str(date.today()),pending=[],failed=[],size=0,url=c.HOME)
            row=c.Capture(store_id='',session_id='',target_id='',created_at=c.datetime.now(c.timezone.utc).isoformat(),
                          status='运行中',giga_category=focus.CATEGORY,checkpoint=json.dumps(cp))
            db.add(row); db.commit()
            with patch.object(c,'read_listing',side_effect=listing),patch.object(c,'read_detail',side_effect=detail):
                focus.collect(db,row,cp,{},None,None,None)
            return row.status,row.error,json.loads(focus.get_plan(db).members),calls

    def test_supplement_keeps_only_pending_valid_members(self):
        url=next(iter(c.REVIEW_ROUTES))
        rows=[card('1','A','Vanity'),card('2','B','Vanity'),card('3','C','Vanity',price=None)]
        cp=dict(hot=[url],supplement_urls=[url],pending=['1','3'])
        with self.Session() as db, patch.object(c,'read_listing',return_value=dict(range=[1,3,3],items=rows)):
            row=c.Capture(store_id='',session_id='',target_id='',created_at=c.datetime.now(c.timezone.utc).isoformat(),
                          status='运行中',giga_category=focus.CATEGORY,checkpoint=json.dumps(cp))
            db.add(row)
            db.commit()
            self.assertTrue(focus.collect_hot(db,row,cp,{},None,None,None))
            latest,history=focus.catalog(db)
            self.assertEqual(set(latest),{'1'})
            self.assertEqual(history['1'][date.today()]['source'],focus.SUPPLEMENT)
            self.assertEqual(cp['last_item'],'1')

    def test_filters_and_records_samples(self):
        first=[card('1','ARIEL','Cambridge 72 in. White',499),card('2','ARIEL','Cambridge 60 in. Gray',489),
               card('3','ARIEL','Cambridge 54 in. Gray',172),card('4','Glacier Bay','31 in. White',3801),
               card('5','Other','30 in. Oak',50,3.9),card('6','Other','30 in. Teak',3),card('7','Other','30 in. Black',40)]
        state,message,members,calls=self.run_job([first,[],[card('8','New','36 in. Green',20)],[card('7','Other','30 in. Black',40)]])
        self.assertEqual(set(members),{'1','3','7','8'})
        self.assertEqual(state,'不完整')  # the empty page is reported, not hidden
        self.assertEqual(len(calls),4)
        with self.Session() as db:
            self.assertEqual(focus.catalog(db)[1]['1'][date.today()]['reviews'],499)
            self.assertEqual(len(focus.hot_todo(db,str(date.today()))),1)

    def test_denial_stops_at_once_and_keeps_pages(self):
        state,message,members,calls=self.run_job([[card('1','A','Vista 30 in.')],reader.AccessBlocked('访问受限 HTTP 403')])
        self.assertEqual((state,len(calls),members),('已暂停',2,{}))
        with self.Session() as db: self.assertIn('1',focus.catalog(db)[0])

    def test_details_are_uncapped_and_manual_members_come_first(self):
        with self.Session() as db:
            old=[dict(card(str(n),f'B{n}',f'Old{n}'),captured_at='2026-01-01T00:00:00+00:00',source_category=focus.HOT) for n in range(100,110)]
            db.add(c.Capture(store_id='',session_id='',target_id='',created_at='2026-01-01T00:00:00+00:00',status='完成',
                             giga_category=focus.CATEGORY,data=json.dumps(old)))
            focus.get_plan(db).members=json.dumps({x['product_id']:'手动' if x['product_id']=='109' else '热款' for x in old}); db.commit()
        state,message,members,calls=self.run_job([[card('100','B100','Old 30 in.')]],['u'])
        self.assertEqual(len(calls)-1,9)
        self.assertEqual(calls[1],'109')
        self.assertNotIn('100',calls)
        self.assertIn('缺测 0 款',message)


class LowesTest(unittest.TestCase):
    def setUp(self):
        root=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(lowes,'DB',Path(root)/'hot.db'))
        self.enterContext(patch.object(reader,'COOLDOWN_FILE',Path(root)/'c.json'))
        self.enterContext(patch.object(agent_store,'DB',Path(root)/'agent.db'))
        lowes.init()
        self.enterContext(patch.object(watch.selection,'supply',return_value={}))

    def row(self,pid,brand,title,reviews=30,rating=4.5):
        return dict(id=pid,brand=brand,title=title,reviews=reviews,rating=rating,price=300,url=f'https://www.lowes.com/pd/x/{pid}')

    def execute(self,pages,detail=None):
        opened=[]
        def listing(self_,url,script,stop):
            opened.append(url)
            r=pages.pop(0)
            if isinstance(r,Exception): raise r
            return dict(rows=r,root=url.split('?')[0],offset=0)
        def one(self_,item,hd):
            opened.append(item['id'])
            return detail(item) if detail else {}
        with lowes.database() as db: db.execute('UPDATE watch_config SET running=1')
        lowes.guard.acquire(False)
        with patch.object(watch.ChromeReader,'lowes',listing),patch.object(watch.ChromeReader,'detail',one):
            watch.run(lowes.database,lowes.guard)
        self.assertFalse(lowes.guard.locked())
        with lowes.database() as db: return watch.report(db),opened

    def test_admits_leaders_and_never_readds_removed(self):
        page=[self.row('1','VINGLI','VINGLI 30-in Vanity'),self.row('2','allen + roth','allen + roth 30-in Vanity',900),self.row('3','X','X 24-in Vanity',2)]
        info,opened=self.execute([page,page,[],page])
        self.assertEqual([x['id'] for x in info['items']],['1'])
        self.assertEqual(info['items'][0]['metrics']['days'],1)
        self.assertEqual(len(opened),4)
        lowes.watch_member('1',False)
        with lowes.database() as db: db.execute('DELETE FROM hot_reads')
        info,_=self.execute([page]*4)
        self.assertEqual(info['items'],[])

    def test_site_rewritten_address_is_the_same_page(self):
        base='https://www.lowes.com/pl/v/'
        self.assertEqual(watch.filters(base+'4294684461-56-122?sortMethod=x'),watch.filters(base+'24-in/4294684461-122-56'))
        self.assertNotEqual(watch.filters(base+'4294684461-56-122'),watch.filters(base+'4294684461-122'))

    def test_denial_keeps_read_pages_and_opens_nothing_else(self):
        info,opened=self.execute([[self.row('1','V','V 30-in Vanity')],reader.AccessBlocked('访问受限 403')])
        self.assertEqual(len(opened),2)
        self.assertEqual(len(info['items']),1)
        self.assertIn('访问受限',info['message'])


if __name__=='__main__': unittest.main()
