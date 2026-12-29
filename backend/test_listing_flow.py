"""Generate, repair, audit, queue and export with fake models."""
import asyncio
import io
import json
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from openpyxl import load_workbook
from backend import listing_codex, listing_copy_ai as ai, listing_jobs as jobs, listing_review as review, listing_rules as rules
from backend import listing_runtime as runtime, product_sheets as ps
from backend.test_listing_rules import GOOD_SUMMARY, SOURCE

GOOD=dict(title='31.7 in. Corner Bathroom Cabinet with Lift-Up Top, Adjustable Shelf and Double Doors, White',
    h1='Corner MDF cabinet with a clean white finish',h2='Lift-up top opens above an adjustable shelf',h3='33 in. tall with an anti-tip device included',
    summary=GOOD_SUMMARY,bullet1='Lift-Up Top: Raise the lid to reach small items in the upper compartment.',
    bullet2='Support Rod: The rod holds the lid open while both hands stay free.',bullet3='Adjustable Shelf: Change the spacing for tall bottles or folded towels.',
    bullet4='Double Doors: Close both panels to hide daily supplies from view.',bullet5='Corner Fit: The angled body turns an empty corner into storage.',
    bullet6='Anti-Tip: Secure the cabinet to the wall with the included device.',bullet7='Size: The cabinet measures 31.7 in. wide and 33 in. tall.',
    bullet8='Material: The MDF frame gives the cabinet a smooth surface.',bullet9='Capacity: Keep the total load within the stated 40 lbs.')
WRONG=dict(GOOD,title='31.7 in. Corner Bathroom Cabinet with Drop-Front Compartment, White',
    bullet6='Fit: Freestanding design requires no wall mounting or anchoring for flexible placement')
HEADERS=['SKU','上架标题','Highlight 1','Highlight 2','Highlight 3','总卖点',*[f'卖点{i}' for i in range(1,10)],'颜色','防倾倒装置']


def draft(sku='A1',**extra):
    return dict(dict(sku=sku,_category='Cabinets',_seller='',_images=[],_original='Cabinet',_price=1,_sale=1,_notes=[],_time='t',_updated='t',
        _detail=dict(title='Corner Cabinet',details=SOURCE,features='',specs=dict(mainColor='White',assembledLength='31.7',assembledWidth='22.4',
            assembledHeight='33',assembledLengthUnit='in'),origin='GIGA',time='t')),**extra)


class Model:
    """Answers by schema. First draft is wrong, the repair is right."""
    def __init__(self,first=WRONG,repair=GOOD,problems=()):
        self.first,self.repair,self.problems,self.log,self.prompts=first,repair,list(problems),[],[]

    def __call__(self,system,prompt,schema):
        self.prompts.append(system+prompt)
        if 'problems' in schema['properties']:
            self.log.append('audit')
            return dict(problems=self.problems.pop(0) if self.problems else [])
        fixing='Rewrite ONLY' in system
        self.log.append('repair' if fixing else 'write')
        return {k:(self.repair if fixing else self.first).get(k,'') for k in schema['required']}


class FlowTest(unittest.TestCase):
    def setUp(self):
        folder=self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))
        self.enterContext(patch.object(ps,'DB',Path(folder)/'l.db'))
        self.enterContext(patch.object(ai,'product_table_guide',return_value='guide'))
        app=FastAPI()
        ps.register(app,lambda:None,None,None)
        self.routes={r.path.split('/')[-1]:r.endpoint for r in app.routes}
        self.layout=dict(name='t',category='Cabinets',sheet='主表',header_row=1,headers=HEADERS)
        with closing(sqlite3.connect(ps.DB)) as db,db:
            db.execute('CREATE TABLE drafts(id TEXT PRIMARY KEY,source TEXT)')
            db.execute("INSERT INTO layouts VALUES('L','Cabinets','t',?)",(json.dumps(self.layout),))
            for i in '123':
                db.execute('INSERT INTO drafts VALUES(?,?)',(i,json.dumps(draft('A'+i))))
        self.addCleanup(jobs.join,5)

    def row(self,key='1',**kw):
        return review.Reviewed(**dict(dict(key=key,title='Cabinet',highlights=['']*3,summary='',bullets=['']*8,template_id='L',
                                           overrides={16:'有'}),**kw))

    def report(self):
        return dict(fields=[dict(i=15,role='',label='颜色',value='White',source=''),dict(i=16,role='',label='防倾倒装置',value='有',source=''),
                            dict(i=17,role='',label='成本价',value='SECRET9',source='')],warnings=[],lines=[dict(image=0,text='Top rod 7 in.')])

    def test_wrong_facts_are_rewritten_before_delivery(self):
        for writer in ('codex','openai'):
            model=Model()
            with patch.object(listing_codex,'write',side_effect=model),patch.object(ai,'cloud',side_effect=lambda m,*a:model(*a)):
                v=ai.generate(ai.Options(writer=writer),self.report(),draft(),{16:'有，需固定'})
            self.assertEqual((model.log,v['issues'],v['values']),(['write','repair','audit'],{},GOOD))
            self.assertIn('有，需固定',model.prompts[0])
            self.assertIn('Top rod 7 in.',model.prompts[0])
            self.assertNotIn('SECRET9',''.join(model.prompts))

    def test_audit_findings_are_repaired_and_read_again(self):
        found=[dict(key='bullet5',kind='duplicate',quote='empty corner',reason='重复'),dict(key='bullet4',kind='conflict',quote='not in the text',reason='x')]
        with patch.object(listing_codex,'write',side_effect=(model:=Model(GOOD,dict(GOOD,bullet5='Corner Fit: Place the angled body where straight cabinets leave a gap.'),[found]))):
            v=ai.generate(ai.Options(writer='codex'),self.report(),draft(),{})
        self.assertEqual((model.log,v['issues']),(['write','audit','repair','audit'],{}))
        with patch.object(listing_codex,'write',side_effect=Model(GOOD,GOOD,[found])):      # the repair changed nothing
            self.assertEqual(list(ai.generate(ai.Options(writer='codex'),self.report(),draft(),{})['issues']),['bullet5'])

    def test_failed_repair_keeps_the_problem_visible(self):
        with patch.object(ai,'local',side_effect=Model(WRONG,WRONG)):
            v=ai.generate(ai.Options(writer='local'),self.report(),draft(),{})
        self.assertEqual(set(v['issues']),{'title','bullet6'})
        self.assertIn('未做语义复核',v['notes'][0])

    def test_main_table_uses_one_version_and_finished_versions_survive(self):
        model=Model(GOOD)
        def codex(system,prompt,schema):
            if 'Use different' in system or 'fresh phrasing' in system:
                raise HTTPException(504,'Codex 响应超时')
            return model(system,prompt,schema)
        scope=jobs.Scope(columns=list(range(1,15)),title=2,highlight=2,summary=2,bullet=2)
        saved=jobs.Saved()
        def run():
            return jobs.run_item(self.row(scope=scope),ai.Options(writer='codex'),lambda r:(draft(),self.layout),review.analyze,None,lambda _:None,saved)
        with patch.object(listing_codex,'write',side_effect=codex):
            result=run()
        self.assertEqual([v['variant'] for v in result['versions']],['A'])
        self.assertIn('B 版未生成',''.join(result['notices']))
        self.assertEqual({v[0] for v in result['updates'].values()},set(GOOD.values()))
        with patch.object(listing_codex,'write',side_effect=(again:=Model(dict(GOOD,h1='White corner cabinet made of MDF')))):
            run()
        self.assertEqual(again.log.count('write'),1)        # only B, A came from the saved step

    def export(self,**kw):
        r=self.row(**kw)
        r.preview=[f['value'] for f in self.routes['identify'](r)['fields']]
        r.checked=True
        out=self.routes['export']([r])
        async def read():return b''.join([x async for x in out.body_iterator])
        return load_workbook(io.BytesIO(asyncio.run(read())))

    def finish(self,values=GOOD):
        with patch.object(listing_codex,'write',side_effect=Model(values,values)):
            self.routes['queue']([self.row(agents=dict(reader='codex',writer='codex'))])
            jobs.join(10)
        with closing(sqlite3.connect(ps.DB)) as db:
            self.assertEqual(db.execute('SELECT status,step FROM listing_jobs').fetchone()[0],'完成',db.execute('SELECT step FROM listing_jobs').fetchone())

    def test_export_matches_comparison_and_holds_bad_copy(self):
        self.finish()
        book=self.export()
        final=[c.value for c in book['文案对照'][2]]
        self.assertIn('终稿',final[1])
        self.assertEqual((final[2],final[7:21]),('A 版',[c.value for c in book['主表'][2]][1:15]))
        self.assertIsNotNone(book['主表']['A2'].border.left.style)
        with self.assertRaisesRegex(HTTPException,'开合方向'):
            self.export(corrections={1:WRONG['title']},waivers={'title':dict(text=WRONG['title'],reason='想放行')})
        load='Capacity: Keep the total load within the stated 90 lbs.'
        with self.assertRaisesRegex(HTTPException,'填写理由'):
            self.export(corrections={14:load})
        with self.assertRaisesRegex(HTTPException,'填写理由'):      # the reason belongs to the text it was written for
            self.export(corrections={14:load},waivers={'bullet9':dict(text='other',reason='说明书第 3 页')})
        book=self.export(corrections={14:load},waivers={'bullet9':dict(text=load,reason='说明书第 3 页')})
        self.assertEqual(book['文案对照']['C2'].value,'A 版 · 人工修改 1 项')
        self.assertIn('说明书第 3 页',next(w for w in book if '复核清单' in w.title)['D2'].value)

    def test_mixed_versions_are_reported(self):
        self.finish()
        other=dict(variant='B',model='x',values=dict(GOOD,h1='White corner cabinet in smooth MDF',h2='Two doors below a lift-up lid',bullet1='Top: Raise the lid for small items.'),issues={})
        with closing(sqlite3.connect(ps.DB)) as db,db:
            db.execute("INSERT INTO listing_copy_history VALUES('1','L',?)",(json.dumps(other),))
        result=self.routes['check'](self.row(corrections={2:other['values']['h1']}))
        self.assertIn('另一版本',result['issues']['h1'][0]['message'])

    def test_redo_only_when_asked(self):
        self.finish(WRONG)
        self.assertEqual(self.routes['queue']([self.row()])['count'],0)
        with patch.object(jobs,'run_item',return_value=dict(updates={},versions=[],read=0,lines=[],matches=[])) as run:
            self.assertEqual(self.routes['queue']([self.row()],redo=True)['count'],1)
            jobs.join(5)
            self.assertEqual(run.call_count,1)

    def test_two_products_run_together(self):
        together=threading.Barrier(2,timeout=5)
        def run(row,*args):
            if row.key!='3':together.wait()
            return dict(updates={})
        with patch.object(jobs,'run_item',side_effect=run):
            self.routes['queue']([self.row(k) for k in '123'])
            jobs.join(8)
        self.assertEqual({x['status'] for x in self.routes['progress'](jobs.Jobs(keys=list('123'),template_id='L')).values()},{'完成'})


FAKE='''import sys,json,os,time
for line in sys.stdin:
    q=json.loads(line)
    if q["input"]=="hang": time.sleep(30)
    print("noise",flush=True)
    print("ERROR bad" if q["input"]=="bad" else "OUTPUT "+json.dumps({"pid":os.getpid(),"echo":q["input"]}),flush=True)
'''


class LocalModelTest(unittest.TestCase):
    def setUp(self):
        self.model=ai.LocalModel([sys.executable,'-c',FAKE])
        self.addCleanup(self.model.stop)
        self.addCleanup(lambda:self.model.timer and self.model.timer.cancel())

    def ask(self,text,**kw):return self.model.ask(json.dumps(dict(input=text)),**kw)

    def test_process_is_reused_and_replaced_after_a_hang(self):
        first=self.ask('a')
        self.assertEqual(self.ask('b'),dict(pid=first['pid'],echo='b'))
        with self.assertRaises(ValueError):self.ask('bad')
        self.assertEqual(self.ask('c')['pid'],first['pid'])
        with self.assertRaises(ai.subprocess.TimeoutExpired):self.ask('hang',timeout=1)
        self.assertNotEqual(self.ask('d')['pid'],first['pid'])

    def test_pause_interrupts_and_idle_unloads(self):
        calls=[]
        def check():
            calls.append(1)
            if len(calls)>1:raise runtime.Interrupted()
        token=runtime.checkpoint.set(check)
        try:
            with self.assertRaises(runtime.Interrupted):self.ask('hang')
        finally:runtime.checkpoint.reset(token)
        self.assertIsNone(self.model.proc)
        self.model.IDLE=.1
        self.ask('a')
        time.sleep(.6)
        self.assertIsNone(self.model.proc)


if __name__=='__main__':unittest.main()
