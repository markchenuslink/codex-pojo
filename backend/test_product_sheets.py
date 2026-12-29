import asyncio
from contextlib import closing
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI, HTTPException, UploadFile
from openpyxl import Workbook, load_workbook
from backend import product_sheets as sheets


class TemplateTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        db = patch.object(sheets, 'DB', Path(folder.name)/'drafts.db')
        db.start()
        self.addCleanup(db.stop)
        app = FastAPI()
        sheets.register(app, lambda: None, None, None)
        self.routes = {r.path.split('/')[-1]:r.endpoint for r in app.routes}
        with closing(sqlite3.connect(sheets.DB)) as c, c:
            c.execute('CREATE TABLE drafts (id TEXT PRIMARY KEY, source TEXT)')
            for key,cat in [('1',sheets.VANITY),('2',sheets.DOOR)]:
                d=dict(sku='ABC'+key,_category=cat,_images=[],_notes=[],_time='',_updated='',
                       _seller='',_original='Original',_price=17,_sale=15)
                c.execute('INSERT INTO drafts VALUES (?,?)',(key,json.dumps(d)))
        self.edit=sheets.Edit(key='1',title='New title',highlights=['']*3,summary='',bullets=['']*8)

    def test_roundtrip(self):
        wb=Workbook()
        ws=wb.create_sheet('选用表')
        ws.append(['说明'])
        ws.append(['SKU','标题',None,'颜色','颜色','手填'])
        ws.append(['旧商品'])
        f=io.BytesIO()
        wb.save(f)
        info=sheets.parse_headers(UploadFile(f),'选用表',2)
        self.assertEqual(info['headers'],['SKU','标题','','颜色','颜色','手填'])
        layout=sheets.Layout(**info,name='测试',category=sheets.VANITY,header_row=2)
        saved=self.routes['save'](layout)
        self.assertEqual(self.routes['list'](),[saved])
        with self.assertRaises(HTTPException):
            self.routes['save'](layout)
        self.edit.template_id=saved['id']
        self.edit.title='30 in. Cabinet, Black'
        self.edit.overrides={3:'黑色',4:'白色',5:'=1+2'}
        export=self.routes['{kind}']
        expected=['ABC1','30 in. Cabinet, Black',None,'黑色','白色','=1+2']
        self.assertEqual(export('fields',[self.edit]),expected)
        async def read(response):
            return b''.join([block async for block in response.body_iterator])
        from backend.listing_review import Reviewed
        with self.assertRaises(HTTPException):
            export('xlsx',[self.edit])
        review=Reviewed(**self.edit.model_dump())
        report=self.routes['identify'](review)
        review.preview=[f['value'] for f in report['fields']]
        with self.assertRaises(HTTPException):
            self.routes['export']([review])
        review.checked=True
        with self.assertRaises(HTTPException) as held:      # no GIGA detail, needs a written reason
            self.routes['export']([review])
        self.assertIn('没有同 SKU 的云仓详情',held.exception.detail)
        review=Reviewed(**dict(review.model_dump(),waivers={'title':dict(text='30 in. Cabinet, Black',reason='已对照说明书')}))
        out=asyncio.run(read(self.routes['export']([review])))
        result=load_workbook(io.BytesIO(out))['选用表']
        self.assertEqual([c.value for c in result[3]],expected)
        self.assertEqual(result['F3'].data_type,'s')
        self.assertEqual(result['A2'].value,'SKU')
        self.edit.key='2'
        with self.assertRaises(HTTPException):
            export('xlsx',[self.edit])

    def test_mixed_export(self):
        with self.assertRaises(HTTPException) as e:
            self.routes['{kind}']('xlsx',[self.edit,self.edit.model_copy(update={'key':'2'})])
        self.assertEqual(e.exception.status_code,422)



    def test_automatic_queue(self):
        from backend import listing_jobs as jobs
        from backend.listing_review import Reviewed
        row=Reviewed(**self.edit.model_dump())
        generated=dict(updates={'1':['Wall Mounted','AI · quote']},versions=[
            dict(values={},issues={}),dict(values={},issues={})],read=0,lines=[],matches=[])
        with patch.object(jobs,'run_item',return_value=generated) as run:
            self.routes['queue']([row])
            jobs.join(5)
            self.routes['queue']([row])
            jobs.join(5)
            self.assertEqual(run.call_count,1)
        self.assertEqual(self.routes['progress'](jobs.Jobs(keys=['1']))['1']['status'],'完成')
        self.assertEqual(self.routes['identify'](row)['fields'][1]['value'],'Wall Mounted')
        row.specs={2:'人工安装方式'}
        self.assertEqual(self.routes['identify'](row)['fields'][1]['value'],'人工安装方式')
        with self.assertRaises(HTTPException):
            self.routes['queue']([row,row.model_copy(update={'key':'2'})])

    def test_settings_and_evidence(self):
        from backend import listing_jobs as jobs
        from backend.listing_copy_ai import Options
        with patch.object(jobs.ai,'key',return_value=None):
            with self.assertRaises(HTTPException):
                self.routes['configure'](Options(provider='openai'))
            self.assertEqual(self.routes['settings']()['provider'],'local')
        report=dict(desc='Door Style: Shaker',chars='',lines=[],warnings=[],fields=[
            dict(i=i,label=label,role='',source='',value=None)
            for i,label in enumerate(['Door Style','Color','价格','型号'])])
        with patch.object(jobs.ai,'local',return_value={'c0':'Shaker|Door Style: Shaker','c1':'Green|Color: Green'}):
            found=jobs.extract(report,{'_original':'Cabinet','_category':'Bath'},Options())
            self.assertEqual(list(found),[0])

    def test_pause_and_resume_while_old_result_is_in_flight(self):
        from threading import Event
        from backend import listing_jobs as jobs
        from backend.listing_review import Reviewed
        started,release=Event(),Event()
        calls=[]
        def run(row,*args):
            calls.append(row.key)
            if len(calls)==1:
                started.set()
                release.wait(4)
            return dict(sequence=len(calls))
        row=Reviewed(**self.edit.model_dump())
        control=self.routes['control']
        with patch.object(jobs,'WORKERS',1),patch.object(jobs,'run_item',side_effect=run):
            self.routes['queue']([row])
            self.assertTrue(started.wait(3))
            self.routes['queue']([row.model_copy(update={'key':'2'})])
            control(jobs.Control(keys=['1'],action='pause'))
            status=self.routes['progress'](jobs.Jobs(keys=['1','2']))
            self.assertEqual(status['1']['status'],'已暂停')
            self.assertEqual(status['2']['status'],'排队中')
            control(jobs.Control(keys=['1'],action='resume'))
            release.set()
            jobs.join(5)
            self.assertEqual(calls.count('1'),2)
            self.assertEqual(calls.count('2'),1)
            with closing(jobs.connect()) as db:
                result=db.execute("SELECT result FROM listing_jobs WHERE draft='1'").fetchone()[0]
                self.assertNotEqual(json.loads(result)['sequence'],1)

    def test_delete_running_draft_and_history(self):
        from threading import Event
        from backend import listing_jobs as jobs
        from backend.listing_review import Reviewed
        started,release=Event(),Event()
        def run(*args):
            started.set()
            release.wait(4)
            return {'old':True}
        with closing(jobs.connect()) as db,db:
            db.execute("INSERT INTO listing_copy_history VALUES('1','','{}')")
        with patch.object(jobs,'run_item',side_effect=run):
            self.routes['queue']([Reviewed(**self.edit.model_dump())])
            self.assertTrue(started.wait(3))
            self.routes['control'](jobs.Control(keys=['1'],action='delete'))
            release.set()
            jobs.join(5)
        with closing(jobs.connect()) as db:
            self.assertEqual(db.execute('SELECT id FROM drafts').fetchall(),[('2',)])
            self.assertFalse(db.execute('SELECT * FROM listing_copy_history').fetchall())
            self.assertFalse(db.execute('SELECT * FROM listing_jobs').fetchall())

    def test_interrupt_local_model_process(self):
        import sys
        from backend import listing_runtime as runtime
        calls=[]
        def check():
            calls.append(True)
            if len(calls)>1:
                raise runtime.Interrupted()
        token=runtime.checkpoint.set(check)
        try:
            with self.assertRaises(runtime.Interrupted):
                runtime.run([sys.executable,'-c','import time;time.sleep(8)'],input=b'{}',timeout=4)
        finally:
            runtime.checkpoint.reset(token)
