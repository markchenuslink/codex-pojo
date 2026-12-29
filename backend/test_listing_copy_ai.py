import unittest
from unittest.mock import patch,Mock
from fastapi import HTTPException
from backend import listing_copy_ai as ai, listing_rules as rules
import json


class ModelTest(unittest.TestCase):
    def test_no_key(self):
        with patch.object(ai,'key',return_value=None),patch.object(ai.requests,'post') as post:
            with self.assertRaises(HTTPException):
                ai.cloud('gpt-5-mini','rule','test')
            post.assert_not_called()

    def test_structured_response(self):
        values={k:'text '+k for k in ai.ROLES}
        res=Mock(status_code=200)
        res.json.return_value=dict(status='completed',output=[dict(type='reasoning'),
            dict(content=[dict(type='output_text',text=json.dumps(values))])])
        with patch.object(ai,'key',return_value='fake'),patch.object(ai.requests,'post',return_value=res) as post:
            result=ai.cloud('gpt-5-mini','rule','test',ai.schema_for(100,False))
            body=post.call_args.kwargs['json']
            self.assertEqual(result,values)
            self.assertFalse(body['store'])
            self.assertEqual(len(body['text']['format']['schema']['required']),13)

    def test_skill_rules(self):
        self.assertIn('Bath Vanity Cabinet with',ai.rules(ai.VANITY,'A'))
        self.assertIn('Bathroom Vanity Featuring',ai.rules(ai.VANITY,'B'))
        self.assertIn('in.W',ai.rules(ai.DOOR,'A'))
        errors=rules.check({'title':'x'*121,'h1':'z'*63,'bullet1':'a:'+'b'*99,
                            'bullet2':'Storage: 3 left-side drawers'},rules.DOOR,redacted=[ai.DRAWERS])
        self.assertEqual(len(errors),4)
        self.assertIn('抽屉数量资料冲突',rules.text_of(errors['bullet2']))

    def test_hybrid_writers_share_evidence_without_sheet_copy(self):
        from backend import listing_codex,listing_jobs
        from types import SimpleNamespace
        detail=dict(title='24 in. Cabinet, White',details='Adjustable shelves',features='2 doors',
                    specs={'mainColor':'White'},origin='GIGA',time='test')
        d=dict(_category='Cabinets',_detail=detail,_original='UNTRUSTED')
        report=dict(fields=[dict(i=0,role='title',value='UNTRUSTED',source='',label='上架标题',limit=120),
                            dict(i=1,role='',value='123',source='',label='费用')],
                    warnings=[],images=[],desc='',chars='')
        def write(system,prompt,schema):
            if 'problems' in schema['properties']:
                return dict(problems=[])
            self.assertNotIn('UNTRUSTED',prompt)
            self.assertIn('Adjustable shelves',prompt)
            self.assertIn('guide-test',system)
            return {k:'24 in. Cabinet with Adjustable Shelves, White' if k=='title' else '' for k in schema['required']}
        with patch.object(ai,'local',side_effect=write),patch.object(listing_codex,'write',side_effect=write) as codex,patch.object(ai,'product_table_guide',return_value='guide-test'):
            result=listing_jobs.run_item(SimpleNamespace(corrections={}),ai.Options(provider='hybrid'),
                lambda r:(d,None),lambda *args:report,None,lambda _:None)
            self.assertEqual([v['model'] for v in result['versions']],[ai.LOCAL+' + Codex 复核'])     # one version by default
            self.assertGreaterEqual(codex.call_count,2)
            self.assertEqual(set(result['updates']),{0})
            self.assertNotIn('title',result['versions'][0]['issues'])
            self.assertEqual(len(result['versions'][0]['values']),14)

    def test_snapshot_identity_and_precedence(self):
        from backend import listing_detail
        def fetch(path,body):
            return [dict(sku='A',productName='Cabinet',description='Valid description'),
                    dict(sku='AB',productName='Wrong',description='Unrelated')]
        with patch.object(listing_detail,'cached',return_value={'A':{},'B':{'origin':'cache'}}):
            data,_=listing_detail.fetch(fetch,['A','B'])
        self.assertEqual(data['A']['_detail']['details'],'Valid description')
        self.assertNotIn('AB',data)
        self.assertEqual(data['B']['_detail']['origin'],'cache')
        self.assertEqual(len(rules.sentences('Fits 2.5 sq. ft. of space. A 24 in. cabinet fits.')),2)

    def test_independent_read_write_agents(self):
        from backend import listing_jobs as jobs, listing_codex
        detail=dict(title='24 in. Cabinet, White',details='Two doors',features='White cabinet',
                    specs={},origin='GIGA',time='test')
        report=dict(fields=[dict(i=0,role='',value=None,source='',label='Color')],
                    lines=[],desc='Color: White',chars='',warnings=[],requested_roles=['title'])
        d=dict(_original='Cabinet',_detail=detail,_category='Cabinets')
        with patch.object(jobs,'settings',return_value=dict(provider='hybrid',model='test')):
            choice=jobs.Agents(reader='codex',writer='local')
            opts=ai.Options(**jobs.resolve_agents(choice),variant='B')
            with patch.object(ai,'key',return_value=None),self.assertRaises(HTTPException):
                jobs.resolve_agents(jobs.Agents(writer='openai'))
        with patch.object(listing_codex,'write',return_value={'c0':'White|Color: White'}) as codex,patch.object(ai,'local',return_value={'title':'24 in. Cabinet with Two Doors, White'}) as local,patch.object(ai,'product_table_guide',return_value='guide'):
            self.assertIn('Codex',jobs.extract(report,d,opts)[0][1])
            self.assertEqual(ai.generate(opts,report,d,{})['model'],ai.LOCAL)
            codex.assert_called_once()
            local.assert_called_once()
            opts=opts.model_copy(update=dict(reader='local',writer='codex',variant='A'))
            local.return_value={'c0':'White|Color: White'}
            codex.side_effect=lambda system,prompt,schema:{'problems':[]} if 'problems' in schema['properties'] else {'title':'24 in. Cabinet with Two Doors, White'}
            self.assertIn('Qwen',jobs.extract(report,d,opts)[0][1])
            self.assertEqual(ai.generate(opts,report,d,{})['model'],'Codex CLI')
