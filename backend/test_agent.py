import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend import main, agent, agent_llm as llm, agent_store as store, agent_tasks as tasks, funnel, matching, pacing, profit, stock_trend
from backend import lowes_selection as selection, lowes_watch as watch


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(store,'DB',self.root/'agent.db'))
        agent._cache.clear()
        agent.stopping.clear()


class RulesTest(Base):
    def test_cabinet_colour_is_not_the_sink_or_top_colour(self):
        for title,color in [('36-in White Undermount Single Sink Bathroom Vanity with White Engineered Stone Top','white'),
                            ("48'' Freestanding Bathroom Vanity with White Ceramic Sink, Soft-Close Door, Imitative Oak",'oak'),
                            ('36 in. Bath Vanity in Navy Blue with White Marble Top','blue'),
                            ('30 in. Bathroom Vanity with White Ceramic Basin',None)]:
            self.assertEqual(matching.attributes(title).get('color'),color,title)
        self.assertEqual(matching.mirror_of('vanity with top, mirror not included'),'不含')
        self.assertEqual(matching.light_of('52 in. Ceiling Fan without Light'),'不带灯')
        self.assertEqual(matching.light_of('52 in. Ceiling Fan with Dimmable LED Light'),'带灯')

    def test_profit_subtracts_every_cost(self):
        c = profit.Costs(commission=15,returns=5,freight_sku={'X':10})
        m = profit.margin(500,dict(sku='A',cost=200),c,36)
        self.assertEqual((m['freight'],m['commission'],m['returns'],m['profit'],m['viable'],m['estimated']),(130,75,25,70,True,True))
        self.assertEqual(profit.margin(500,dict(sku='X',cost=200),c,36)['freight'],10)
        self.assertEqual(profit.margin(m['break_even'],dict(sku='A',cost=200),c,36)['profit'],0)
        self.assertIsNone(profit.margin(None,dict(sku='A',cost=200),c,36))
        self.assertIsNone(profit.margin(500,dict(sku='A',cost=0),c,36))

    def test_stock_movement_separates_restock_and_transfer(self):
        days = [str(date(2026,12,1)+timedelta(days=i)) for i in range(7)]
        m = stock_trend.measure(dict(zip(days,[100,97,95,130,128,40,38])))
        self.assertEqual((m['sold'],m['restocks'],m['transfers'],m['steady']),(9,1,1,True))
        self.assertEqual(stock_trend.measure({days[0]:5})['label'],'快照不足')

    def test_quota_grows_when_clean_and_halves_when_denied(self):
        def next_day():
            with store.connect() as db: db.execute("UPDATE budget SET day='2000-01-01'")
        for _ in range(pacing.START): pacing.spend('hd')
        self.assertEqual(pacing.status('hd')['left'],0)
        next_day()
        self.assertEqual(pacing.status('hd')['quota'],pacing.START+pacing.STEP)
        next_day()   # 没用满就不加
        self.assertEqual(pacing.status('hd')['quota'],pacing.START+pacing.STEP)
        pacing.denied('hd')
        self.assertEqual(pacing.status('hd')['quota'],30)
        next_day()
        self.assertEqual(pacing.status('hd')['quota'],30)

    def test_detail_schedule_prefers_products_that_still_need_days(self):
        today = date.today()
        def row(i,seen,state='可做',manual=False): return dict(id=i,manual=manual,state=state,days={today-timedelta(days=d+1) for d in range(seen)})
        chosen,left,idle = funnel.schedule([row('full',6),row('new',0),row('near',4),row('none',0,'无货源'),row('mine',0,'无货源',True)],today,3)
        self.assertEqual((chosen,left,idle),(['mine','near','new'],1,1))


def product(i='1',**change):
    return {**dict(id=i,title='36-in White Single Sink Bathroom Vanity with Ceramic Top',url='',image='https://images.thdstatic.com/a.jpg',
                   price=500,rating=4.6,reviews=90,brand='B'+i),**change}


def stock(sku='G1',name='36 inch White Single Sink Bathroom Vanity with Ceramic Top',**change):
    return {**dict(sku=sku,name=name,seller='S',image_url='https://images.gigab2b.cn/a.jpg',cost=150,stock=60,updated=''),**change}


class AgentTest(Base):
    def source(self,offers,days=14,listings=()):
        item = product()
        points = {str(date.today()-timedelta(days=i)):dict(price=500,rating=4.6,reviews=90-i) for i in range(days)}
        rules = watch.Rules()
        row = dict(item,samples=[dict(v,day=k) for k,v in points.items()],metrics=watch.assess(points,rules,date.today()))
        s = SimpleNamespace(platform='hd',category='Bathroom Vanities',rules=rules,items=[row],listings=[item,*listings],first={},picks=0)
        s.refresh = lambda: setattr(s,'market',selection.Market(s.listings,{p['sku']:p for p in offers},'hd'))
        def reload():
            s.refresh()
            s.market._trends = {}
            row['market'] = s.market.evaluate(row,rules,item)
            return s
        s.load = reload
        s.workable = lambda: [r for r in s.items if r['market']['state'] in funnel.READY and r['market']['offers']]
        return reload()

    def pictures(self):
        file = self.root/'p.jpg'
        file.write_bytes(b'x')
        self.enterContext(patch.object(llm,'picture',return_value=file))

    def test_rules_cap_the_ai_decision(self):
        peers = [product(str(i),price=520,title='36-in Gray Single Sink Bathroom Vanity with Ceramic Top') for i in range(2,8)]
        def top(days=14,verdict=True,confirmed=True,**change):
            store.store('costs',{'Bathroom Vanities':profit.Costs(confirmed=confirmed).model_dump()})
            if verdict: store.judge('hd','1','G1','同款','一样')
            s = self.source([stock(**change)],days,peers)
            row = s.items[0]
            return tasks.ceiling(row,row['market']['offers'][0],s.market.costs)
        self.assertEqual(top(verdict=False),'小批试销')
        self.assertEqual(top(),'投入')
        self.assertEqual(top(confirmed=False),'小批试销')
        self.assertEqual(top(days=6),'小批试销')
        self.assertEqual(top(days=2),'观望')
        self.assertEqual(top(cost=400),'放弃')

    def test_advice_is_lowered_checked_and_waits_for_a_person(self):
        s = self.source([stock()],2)
        [task] = tasks.advice_tasks(s,5)
        answer = dict(decision='投入',headline='可以做',reasons=['售价 $500，另有 $987 收入'],risks=[],plan='')
        self.assertEqual(tasks.apply(task,answer),'观望')
        [row] = tasks.advice_rows()
        self.assertEqual((row['decision'],row['status']),('观望','待确认'))
        self.assertEqual(json.loads(row['body'])['unverified'],['987'])
        self.assertEqual(tasks.advice_tasks(s,5),[])      # 数据没变就不重复花 AI 次数
        for bad in (dict(answer,decision='全仓买入'),dict(answer,reasons=[])):
            with self.assertRaises(ValueError): tasks.apply(task,bad)
        agent.decide(agent.Decision(platform='hd',category='Bathroom Vanities',pid='1',sku='G1',status='采纳'))
        tasks.apply(task,answer)
        self.assertEqual(agent.read_advice()[0]['status'],'采纳')
        tasks.apply(task,dict(answer,decision='放弃'))      # 结论变了要重新确认
        self.assertEqual(agent.read_advice()[0]['status'],'待确认')

    def test_title_match_is_still_compared_by_picture(self):
        self.pictures()
        s = self.source([stock()])
        self.assertEqual(s.items[0]['market']['state'],'可做')
        [task] = tasks.image_tasks(s,5)
        tasks.apply(task,dict(results=[dict(sku='G1',verdict='同款',reason='一致')]))
        s.load()
        self.assertEqual(tasks.image_tasks(s,5),[])

    def test_picture_check_settles_unknown_colour_and_people_win(self):
        self.pictures()
        s = self.source([stock(name='36 inch Single Sink Bathroom Vanity with Ceramic Top')])
        self.assertEqual(s.items[0]['market']['state'],'待核图')
        [task] = tasks.image_tasks(s,5)
        self.assertEqual([n for n,_ in task['images']],['target','G1'])
        tasks.apply(task,dict(results=[dict(sku='G1',verdict='不同款',reason='灰色'),dict(sku='HACK',verdict='同款')]))
        self.assertEqual(list(store.verdicts('hd')),[('1','G1')])
        self.assertEqual(s.load().items[0]['market']['state'],'无货源')
        store.judge('hd','1','G1','同款','人看过',(),'人工')
        store.judge('hd','1','G1','不同款','AI 又说不是')
        self.assertEqual(store.verdicts('hd')[('1','G1')]['verdict'],'同款')
        self.assertEqual(s.load().items[0]['market']['state'],'可做')

    def test_ai_finds_a_source_the_rules_missed(self):
        self.pictures()
        s = self.source([stock(name='36 inch Off Beige Single Sink Bathroom Vanity with Ceramic Top'),
                         stock('DEAR',cost=490),stock('BIG',name='60 inch White Single Sink Bathroom Vanity with Ceramic Top')])
        s.market.stock = [x for x in s.market.stock if x[0]['sku']!='DEAR']
        result = s.market.evaluate(product(),s.rules,product())
        self.assertEqual(result['state'],'无货源')
        funnel.remember('hd',s.category,product(),result)
        [task] = tasks.rescue_tasks(s,5)
        self.assertEqual(task['skus'],['G1'])
        with patch.object(agent,'call') as call:
            agent.finish(task,dict(results=[dict(sku='G1',verdict='相似款',reason='近似白色')]))
        self.assertIn('/watch/member/1',call.call_args.args[2])
        self.assertEqual(s.load().items[0]['market']['state'],'可做')
        self.assertIn('AI 找到货源 G1',funnel.leads('hd',s.category,('无货源',))[0]['note'])
        self.assertEqual(tasks.rescue_tasks(s,5),[])

    def test_same_source_already_listed(self):
        seller = product('9',title='Vanity',model='W-G1ABCDE999',price=480)
        s = self.source([stock('G1ABCDE999')],14,[seller])
        self.assertEqual(s.items[0]['market']['offers'][0]['on_sale']['exact'],1)

    def test_day_plan_continues_after_failure_and_does_not_loop(self):
        order = []
        def step(key,fail=False):
            def run():
                order.append(key)
                if fail: raise ValueError('接口错误')
                return '完成','ok'
            return run
        with patch.dict(agent.ACTIONS,{k:step(k,k=='sync') for k,_ in agent.STEPS}):
            self.assertTrue(agent.running.acquire(False))
            agent.run_day([k for k,_ in agent.STEPS])
            self.assertEqual(order,[k for k,_ in agent.STEPS])
            self.assertFalse(agent.running.locked())
        steps = store.load('today',{})['steps']
        self.assertEqual((steps['sync']['state'],steps['report']['state']),('失败','完成'))
        self.assertEqual(agent.due(datetime.now()),[])
        agent.mark('image','进行中')     # 断电后只重做没做完的一步
        self.assertEqual(agent.due(datetime.now()),['image'])
        with patch.object(agent,'begin') as begin:
            agent.tick()                 # 默认未启用
            begin.assert_not_called()

    def test_ai_allowance_and_outage(self):
        store.store('agent',agent.Config(ai_limit=4).model_dump())
        s = self.source([stock()])
        with patch.object(agent,'pending_tasks',side_effect=lambda kind,n:tasks.advice_tasks(s,n)),patch.object(llm,'ask',side_effect=llm.Unavailable('未登录')):
            self.assertEqual(agent.think('advise')[0],'失败')
        self.assertEqual(agent.ai_used(),1)
        store.store('ai',dict(day=str(date.today()),count=4))
        self.assertEqual(agent.think('advise')[0],'跳过')
        view = dict(day='x',steps=[],issues=[dict(level='严重',text='坏了')],sources=[],decisions={},sales={},budget={},snapshot='')
        with patch.object(agent,'overview',return_value=view),patch.object(llm,'ask') as ask: agent.report()
        ask.assert_not_called()
        with store.connect() as db: self.assertEqual(json.loads(db.execute('SELECT body FROM reports').fetchone()[0])['source'],'规则')

    def test_supervision_reports_what_needs_a_person(self):
        s = self.source([],2)
        s.items[0]['samples'][0]['day'] = '2000-01-01'
        job = dict(state='完成',message='',count=309,quantity=2000,quality=dict(ids=312,priced=312,fallback=303,conflicts=2))
        with patch.object(agent,'last_job',return_value=(job,'')): info,issues = agent.inspect(s)
        self.assertEqual({x['action'] for x in issues},{'collect','sync','costs','split','parser'})
        self.assertEqual(info['measured'],0)

    def test_sales_feed_back(self):
        agent.import_sales([agent.Sale(day='2026-12-20',sku='G1',units=40,revenue=20000,returns=6)])
        agent.import_sales([agent.Sale(day='2026-12-20',sku='G1',units=40,revenue=20000,returns=6)])
        self.assertEqual((agent.sales_summary()['units'],agent.sales_summary()['return_rate']),(40,15.0))


class LlmTest(Base):
    def test_reply_parsing(self):
        self.assertEqual(llm.parse('好的：```json\n{"a":{"b":1}}\n```'),{'a':{'b':1}})
        self.assertEqual(llm.parse('{坏的} {"a":1}'),{'a':1})
        with self.assertRaises(ValueError): llm.parse('没有')

    def test_pictures_only_from_known_https_hosts(self):
        with patch.object(llm.requests,'get') as get:
            for url in (None,'http://images.thdstatic.com/a.jpg','https://127.0.0.1/a.jpg','https://evilgigab2b.cn/a.jpg','file:///etc/passwd'):
                self.assertIsNone(llm.picture(url))
            get.assert_not_called()

    def test_cli_gets_prompt_on_stdin_without_shell_or_network_tools(self):
        done = SimpleNamespace(returncode=0,stdout=json.dumps(dict(result='{"ok":1}')).encode(),stderr=b'')
        with patch.object(llm.shutil,'which',return_value='/bin/claude'),patch.object(llm.subprocess,'run',return_value=done) as run:
            self.assertEqual(llm.ask('标题 "x" & del'),{'ok':1})
        command = run.call_args.args[0]
        self.assertEqual(command[command.index('--tools')+1],'')
        self.assertNotIn('标题',' '.join(command))
        with patch.object(llm.shutil,'which',return_value=None),self.assertRaises(llm.Unavailable): llm.ask('x')


if __name__=='__main__': unittest.main()
