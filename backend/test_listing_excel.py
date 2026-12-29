"""Excel -> editable drafts -> per-column listing review."""
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from contextlib import closing

from fastapi import FastAPI, UploadFile, HTTPException
from openpyxl import Workbook
from sqlalchemy import column

from backend import product_sheets as ps, listing_review, listing_copy_ai as ai, listing_rules as rules
from backend.listing_excel import read
from backend.team import allowed


class ExcelReviewTest(unittest.TestCase):
    def setUp(self):
        tmp=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(ps,'DB',Path(tmp)/'test.db'))
        app=FastAPI()
        product=type('Product',(),{'sku':column('sku')})
        ps.register(app,lambda:None,product,None)
        self.routes={r.path.split('/')[-1]:r.endpoint for r in app.routes}

    def upload(self,headers,rows):
        wb=Workbook()
        ws=wb.active
        ws.append(['Catalog'])
        ws.append(headers)
        for row in rows:
            ws.append(row)
        buf=io.BytesIO()
        wb.save(buf)
        return UploadFile(file=buf)

    @patch.object(ai,'product_table_guide',lambda:'guide')
    def test_review(self):
        f=self.upload(['Item #','产品名','抽屉数量','利润率','Hightlight 1','卖点9','颜色'],
                      [['Ab01','Linen Cabinet',0,'=1+1','Small footprint','An adjustable shelf.','White'],
                       ['AB01'],[None,'no sku']])
        data=self.routes['excel'](f,exclude='[]',s=MagicMock())
        self.assertEqual((data['header'],data['skus'],data['skipped']),(2,['AB01'],[4,5]))
        with self.assertRaises(HTTPException):
            self.routes['excel'](f,commit=True,exclude='["ab01"]',s=MagicMock())
        data=self.routes['excel'](f,commit=True,exclude='[]',s=MagicMock())
        layout=data['layout']
        item=data['items'][0]
        r=listing_review.Reviewed(**item,template_id=layout['id'])
        with closing(sqlite3.connect(ps.DB)) as db:
            d=json.loads(db.execute('select source from drafts').fetchone()[0])
        report=listing_review.analyze(r,d,layout)
        fs=report['fields']
        self.assertEqual(fs[0]['value'],'Ab01')
        self.assertEqual(fs[2]['value'],0)
        self.assertIsNone(fs[3]['value'])
        self.assertEqual(fs[4]['role'],'h1')
        self.assertEqual(fs[5]['role'],'bullet9')
        self.assertEqual(fs[5]['original'],'An adjustable shelf.')
        self.assertEqual(sum(bool(f['role']) for f in fs),14)
        r.bullets[8]='Edited'
        self.assertEqual(listing_review.analyze(r,d,layout)['fields'][5]['source'],'原有人工填写')
        with self.assertRaises(HTTPException):
            ai.generate(ai.Options(),report,d,{})
        d['_detail']=dict(title='Cabinet',details='White cabinet with shelf',features='',specs={},origin='test',time='now')
        with patch.object(ai,'local',return_value={k:'Text' for k in ai.ROLES+['bullet9']}) as model:
            options=ai.Options(previous={k:'Old' for k in ai.ROLES+['bullet9']})
            ai.generate(options,report,d,{})
            self.assertIn('bullet9',model.call_args_list[0].args[2]['required'])
            self.assertNotIn('利润率',model.call_args_list[0].args[1])

    def test_freestanding_does_not_imply_no_anchoring(self):
        issues=rules.check({'bullet9':'Installation: Freestanding design with no wall mounting required'},'Cabinet','Freestanding cabinet')
        self.assertIn('免固定',rules.text_of(issues['bullet9']))

    def test_bad_files_and_permissions(self):
        for source in [io.BytesIO(b'abc'),self.upload(['Title'],[['Only']]).file,
                       self.upload(['SKU'],[[str(n)] for n in range(201)]).file]:
            with self.assertRaises(HTTPException):
                read(source)
        self.assertTrue(allowed('operator','POST','/api/sheets/excel',['listing']))
        self.assertFalse(allowed('operator','POST','/api/sheets/excel',[]))

    def test_comparison_sheet_keeps_ninth_bullet_separate(self):
        import asyncio
        from openpyxl import load_workbook
        f=self.upload(['SKU','上架标题','材质'],[['ABC','Linen Cabinet','MDF']])
        data=self.routes['excel'](f,commit=True,exclude='[]',s=MagicMock())
        r=listing_review.Reviewed(**data['items'][0],template_id=data['layout']['id'])
        with closing(sqlite3.connect(ps.DB)) as db:
            d=json.loads(db.execute('select source from drafts').fetchone()[0])
        layout=data['layout']
        layout['headers']=layout['headers'][:-1]
        d['_versions']=[dict(values={'bullet9':'Door: Reversible door.'},issues={'title':'待核'},variant='B',model='Codex CLI')]
        response=ps.build([(r,d)],'xlsx',layout)
        async def read_bytes():
            return b''.join([chunk async for chunk in response.body_iterator])
        wb=load_workbook(io.BytesIO(asyncio.run(read_bytes())))
        self.assertEqual(wb.worksheets[0].max_column,len(layout['headers']))
        self.assertEqual(wb['文案对照']['U2'].value,'Door: Reversible door.')
        self.assertIn('待核',wb['文案对照']['G2'].value)

    def test_selected_columns_and_independent_version_counts(self):
        from backend import listing_jobs as jobs, listing_codex
        f=self.upload(['SKU','上架标题','Highlight 1','Highlight 2','卖点1','材质','总卖点'],
                      [['X123','Old title','Keep this','Second','Old bullet','MDF','Original summary']])
        data=self.routes['excel'](f,commit=True,exclude='[]',s=MagicMock())
        layout=data['layout']
        r=listing_review.Reviewed(**data['items'][0],template_id=layout['id'],
            scope=jobs.Scope(columns=[1,3,4],title=3,highlight=2,bullet=1))
        with closing(sqlite3.connect(ps.DB)) as db:
            d=json.loads(db.execute('select source from drafts').fetchone()[0])
        d['_detail']=dict(title='24 in. Cabinet, White',details='Adjustable shelves',features='2 doors',
                          specs={},origin='GIGA',time='test')
        d['_images']=['https://test.invalid']
        calls=[]
        def writer(system,prompt,schema):
            if 'problems' in schema['properties']:
                return dict(problems=[])
            if 'Rewrite ONLY' not in system:
                calls.append(set(schema['required']))
            return {key:{'title':'24 in. Cabinet with Shelves, White','h2':'Adjustable shelves','bullet1':'Storage: Two doors.'}[key] for key in schema['required']}
        with patch.object(ai,'local',side_effect=writer),patch.object(listing_codex,'write',side_effect=writer),patch.object(ai,'product_table_guide',return_value='guide'):
            result=jobs.run_item(r,ai.Options(provider='hybrid'),lambda _: (d,layout),
                                 listing_review.analyze,None,lambda _:None)
        self.assertEqual(calls,[{'title','h2','bullet1'},{'title','h2'},{'title'}])
        with closing(jobs.connect()) as db,db:
            db.execute("INSERT INTO listing_jobs(draft,layout,status,result) VALUES(?,?,'完成',?)",
                       (r.key,r.template_id,json.dumps(result)))
        report=jobs.enrich(r,listing_review.analyze(r,d,layout))
        self.assertTrue(report['fields'][2]['skipped'])
        self.assertEqual(report['fields'][2]['value'],'Keep this')
        self.assertEqual(report['fields'][5]['value'],'MDF')
        self.assertEqual(report['fields'][6]['value'],'Original summary')
        self.assertFalse(report['fields'][1].get('skipped'))
        with self.assertRaises(HTTPException):
            jobs.version_plan(report['fields'],jobs.Scope(columns=[1000]))
        self.assertEqual(jobs.version_plan(report['fields'],jobs.Scope(columns=[5])),{})

    def test_vanity_light_product_code_and_title(self):
        headers=['商家型号','产品编码','优化后标题',*[f'Hightlight{i}' for i in range(1,4)],'总卖点',*[f'卖点{i}' for i in range(1,10)]]
        file=self.upload(headers,[['JTS-1-JQ','W2312P676587','15.7 in. Vanity Light, Matte Black']])
        preview=self.routes['excel'](file,s=MagicMock())
        self.assertEqual(preview['skus'],['W2312P676587'])
        self.assertEqual(preview['generation'],headers)
        result=self.routes['excel'](file,s=MagicMock(),commit=True,exclude='[]')
        self.assertEqual(result['layout']['headers'],headers)
        self.assertEqual(result['items'][0]['title'],'15.7 in. Vanity Light, Matte Black')

class CellImagesTest(unittest.TestCase):
    def test_wps_picture_by_id(self):
        import zipfile
        from PIL import Image
        from backend.listing_excel import pictures
        f=io.BytesIO()
        w=Workbook()
        w.active['C3']='=_xlfn.DISPIMG("ID_TEST",1)'
        w.active['C4']='=DISPIMG("missing",1)'
        w.save(f)
        png=io.BytesIO()
        Image.new('RGB',(20,20),'red').save(png,'PNG')
        with zipfile.ZipFile(f,'a') as z:
            z.writestr('xl/cellimages.xml','<images xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><pic><cNvPr name="ID_TEST"/><blip r:embed="rId2"/></pic></images>')
            z.writestr('xl/_rels/cellimages.xml.rels','<Relationships><Relationship Id="rId2" Target="media/image2.png"/></Relationships>')
            z.writestr('xl/media/image2.png',png.getvalue())
        self.assertEqual(list(pictures(f,'Sheet',{3,4})),[3])
