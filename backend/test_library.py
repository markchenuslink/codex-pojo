from contextlib import closing
from datetime import date
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from backend import main, agent, agent_store as store, category_plan as plan, hot, library, lowes, lowes_selection as selection, lowes_watch as watch
from backend import market_scope as scope, matching, profit, traits


def read(title,category): return dict(attrs=traits.read(matching.clean(title),category),words=traits.words(matching.clean(title)))


class TraitTest(unittest.TestCase):
    def test_sizes(self):
        for text,want in [('52 in. ceiling fan',((52,52),)),("10' x 12' gazebo",((120,120),(144,144))),
                          ('56-in to 60-in w x 76.13-in h frameless',((56,60),(76.13,76.13))),('56"-60"w*72" h frameless – 5/16" (8mm)',((56,60),(72,72))),
                          ('58-1/2-in to 60-in w x 78.75-in h',((58.5,60),(78.75,78.75))),('34 5/16 in. x 58 in. tub door',((34.31,34.31),(58,58))),
                          ('toulon 58 58 1/2 in. w x 72 in. h',((58,58.5),(72,72))),('56-60.in w x 72.in h, 1/4 inch',((56,60),(72,72))),
                         ('44-48 in. w x 76 in. h door',((44,48),(76,76))),
                          ('10 ft. x 12 ft. gazebo',((120,120),(144,144))),('3/8 in. glass, 60 in. w',((60,60),)),('36x28 inch mirror',((36,36),(28,28)))]:
            self.assertEqual(traits.sizes(text),want,text)
        self.assertEqual(traits.sizes('area rug 5 x 7',True),((60,60),(84,84)))
        self.assertEqual(traits.read('70 in tv stand for tvs up to 80 in','TV & Entertainment Furniture')['size'],((70,70),))

    def test_type_size_and_colour_decide(self):
        cat = 'Shower Doors'
        want = read('Delta 60 in. W x 76 in. H Sliding Shower Door in Matte Black',cat)
        good = traits.compare(want,read('56"-60" W x 76" H Black Frameless Sliding Shower Door',cat),category=cat)
        self.assertGreaterEqual(good['score'],65)
        for title in ('60 in. x 76 in. Black Pivot Shower Door','48 in. x 76 in. Black Sliding Shower Door','60 in. x 76 in. Chrome Sliding Shower Door'):
            self.assertIsNone(traits.compare(want,read(title,cat),category=cat),title)
        self.assertIsNotNone(traits.compare(want,read('60 in. x 76 in. Chrome Sliding Shower Door',cat),False,cat))   # 竞品不看颜色
        cat = 'Fans'
        self.assertIsNone(traits.compare(read('20 in. White Ceiling Fan',cat),read('20-Inch Socket Fan Light White',cat),category=cat))
        cat = 'Christmas Trees'
        self.assertNotIn('color',traits.read('7.5 ft tree with 550 warm white lights',cat))

    def test_door_height_and_hardware_colour(self):
        cat = 'Shower Doors'
        tall = read('Acme Brushed Nickel 56-in to 60-in W x 76-in H Semi-frameless Sliding Shower Door',cat)
        self.assertIsNone(traits.compare(tall,read('56"-60"W*60" H Double Sliding Shower Door, Brushed Nickel',cat),category=cat))
        self.assertIsNone(traits.compare(tall,read('56-60" x 76" H Sliding Shower Door, Stainless Steel Handle, Matte Black',cat),category=cat))
        self.assertIsNotNone(traits.compare(tall,read('56-60" x 76" H Sliding Shower Door, Stainless Steel Handle, Brushed Nickel',cat),category=cat))
        self.assertEqual(traits.read('56"-60"w*60" h sliding shower door',cat)['kind'],'浴缸门')

    def test_search_terms_follow_stock(self):
        rows = [(dict(sku=str(i),seller='S'),read('52" Black Ceiling Fan','Fans')) for i in range(4)]+[(dict(sku='x',seller='S'),read('36" Ceiling Fan','Fans'))]
        self.assertEqual([t['term'] for t in traits.demand(rows,'Fans')],['52 in ceiling fan'])


class ReasonTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(store,'DB',self.root/'agent.db'))

    def why(self,title,*stock,price=900):
        goods = {str(i):dict(sku=str(i),name=n,seller='S',image_url='',cost=100,stock=50,updated='') for i,n in enumerate(stock)}
        item = dict(id='9',title=title,url='',price=price,rating=4.5,reviews=40)
        market = selection.Market([item],goods,'hd')
        market._trends = {}
        return market.evaluate(item,watch.Rules(),item)

    def test_reasons_name_what_is_missing(self):
        want = '70 in. White Double Sink Bathroom Vanity with Quartz Top'
        self.assertEqual(self.why(want,'36 inch White Single Sink Vanity')['why']['code'],'缺尺寸')
        found = self.why(want,'70 inch Black Double Sink Vanity with Quartz Top')
        self.assertEqual((found['state'],found['why']['code']),('无货源','差柜色'))
        self.assertEqual(found['why']['near'][0]['blockers'],[dict(name='柜色',want='白色',have='黑色')])
        self.assertEqual(self.why(want,'70 inch White Double Sink Vanity with Quartz Top',price=150)['why']['code'],'不赚钱')

    def test_short_titles_go_to_the_picture_check(self):
        found = self.why('72 in. White Double Sink Bathroom Vanity with Quartz Top','72 inch Bathroom Vanity with Top')
        self.assertEqual(found['state'],'待核图')
        self.assertTrue(found['offers'][0]['needs_check'])
        self.assertEqual(selection.admissible(found),[])

    def test_refused_pictures_are_the_reason(self):
        store.judge('hd','9','0','不同款','外形不同')
        self.assertEqual(self.why('70 in. White Double Sink Vanity with Quartz Top','70 inch White Double Sink Vanity with Quartz Top')['why']['code'],'看图不符')


class PlaceTest(unittest.TestCase):
    def test_every_state_has_one_stage_and_a_next_step(self):
        rules,offer = watch.Rules(),dict(needs_check=False,verdict=None,unknown=[])
        early = dict(approved=False,screened=False,days=1,span=1,reason='')
        ready = dict(early,approved=True,screened=True,days=5,span=14)
        def at(state='可做',offer=offer,metrics=early,pressure='竞争较低',advice=None,monitored=True): return library.place(state,offer,metrics,pressure,advice,None,rules,monitored)[0]
        self.assertEqual(at(),'观察中')
        self.assertEqual(at(metrics=ready),'待确认')
        self.assertEqual(at(state='待核图',offer=dict(offer,needs_check=True)),'待核图')
        self.assertEqual(at(state='无货源',offer=None),'缺货源')
        self.assertEqual(at(state='无利润'),'不合适')
        self.assertEqual(at(pressure='竞争偏高',metrics=ready),'不合适')
        self.assertEqual(at(advice=dict(decision='小批试销',status='待确认')),'待确认')
        self.assertEqual(at(advice=dict(decision='投入',status='待确认'),offer=dict(offer,needs_check=True)),'待核图')   # 建议不能越过核图
        self.assertEqual(at(advice=dict(decision='投入',status='采纳')),'已采纳')
        self.assertEqual(at(metrics=None,monitored=False),'观察中')


class CategoryPlanTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for target,name,value in ((scope,'ROOT',self.root),(selection,'GIGA',self.root/'data.db'),(store,'DB',self.root/'agent.db')): self.enterContext(patch.object(target,name,value))
        plan._cache.clear()
        agent._cache.clear()
        with closing(sqlite3.connect(selection.GIGA)) as db:
            db.execute('create table products(id,sku,name,seller,image_url,updated,seller_available,discounted_price,price,category)')
            db.executemany("insert into products values(?,?,?,'S','','2026-12-25',50,null,40,'Fans')",[(i,f'F{i}','52 inch Black Ceiling Fan with Light') for i in range(20)])
            db.commit()

    def test_switch_on_read_pages_and_switch_off(self):
        [row] = plan.read_categories()
        self.assertEqual((row['skus'],[t['term'] for t in row['terms']],row['active']['hd']),(20,['52 in ceiling fan'],[]))
        self.assertEqual(plan.switch(plan.Switch(category='Fans',platforms=['hd','lowes'],terms=['52 in ceiling fan','a b','c','d']))['terms'][1],'a b')
        self.assertEqual(plan.read_categories()[0]['active']['lowes'],['52 in ceiling fan','a b','c','d'])
        self.assertEqual({(s.platform,s.category) for s in agent.sources() if s.category=='Fans'},{('hd','Fans'),('lowes','Fans')})
        for bad in (dict(category='Bathroom Vanities',platforms=['hd']),dict(category='Nope',platforms=['hd'])):
            with self.assertRaises(HTTPException): plan.switch(plan.Switch(**bad))
        target = scope.Scope('lowes','Fans')
        token = scope.current.set(target)
        self.addCleanup(scope.current.reset,token)
        seen = []
        class Reader:
            def lowes(self,url,script,stop):
                seen.append(url)
                term = lowes.split_label(url)
                row = dict(id=str(len(seen)),url='https://www.lowes.com/pd/a-b/'+str(len(seen)),title='Acme 52-in Black Ceiling Fan with Light',brand='Acme'+str(len(seen)),price=200,rating=4.6,reviews=30+len(seen))
                return dict(term=term,root='https://www.lowes.com/search',offset=0,rows=[row])
        with lowes.database() as db: db.execute('UPDATE watch_config SET running=1')
        today = date.today()
        added,failed = watch.read_hot(lowes.database,Reader(),today)
        self.assertEqual((len(seen),added,failed),(watch.PAGES_A_DAY,3,[]))
        watch.read_hot(lowes.database,Reader(),today)            # 今天读过的不再读
        self.assertEqual(len(seen),watch.PAGES_A_DAY)
        tomorrow = date.fromordinal(today.toordinal()+1)
        self.assertEqual(lowes.split_label(watch.category_pages(lowes.database,tomorrow)[0]),'d')      # 没读过的词排前面
        with patch.object(agent,'PORTS',dict(hd='',lowes='')): rows,bad = library.build()
        fans = [r for r in rows if r['category']=='Fans']
        self.assertEqual(({r['stage'] for r in fans},len(fans)),({'观察中'},3))
        json.dumps(rows)
        plan.switch(plan.Switch(category='Fans',platforms=['lowes'],enabled=False))
        self.assertEqual(watch.category_pages(lowes.database,tomorrow),[])

    def test_bundles_are_only_dropped_for_vanities(self):
        item = dict(id='1',title='Acme 60-in Sliding Shower Door',brand='Acme',price=300,rating=4.5,reviews=50)
        self.assertEqual(hot.candidates([item],[],4,10,watch.valid),[])
        token = scope.current.set(scope.Scope('hd','Shower Doors'))
        try: self.assertEqual(len(hot.candidates([item],[],4,10,watch.valid)),1)
        finally: scope.current.reset(token)

    def test_only_search_pages_are_accepted(self):
        target = scope.Scope('lowes','Fans')
        target.validate('https://www.lowes.com/search?searchTerm=52%20in%20ceiling%20fan')
        for url in ('https://www.lowes.com/search?searchTerm=a&offset=24','https://evil.com/search?searchTerm=a','https://www.lowes.com/search'):
            with self.assertRaises(HTTPException): target.validate(url)


if __name__=='__main__': unittest.main()
