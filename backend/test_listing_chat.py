"""对话制表：文件、模板、列对应、AI 建议校验，以及按模板生成草稿。"""
import io
import json
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import FastAPI, HTTPException, UploadFile
from openpyxl import Workbook
from sqlalchemy import column

from backend import listing_chat as chat, listing_review, product_sheets as ps
from backend.team import allowed


def book(*rows, sheet='Sheet', before=()):
    wb = Workbook()
    for name in before:
        wb.create_sheet(name, 0).append(['说明'])
    ws = wb['Sheet']
    ws.title = sheet
    for row in rows:
        ws.append(row)
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return out


class ChatTest(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(ps, 'DB', Path(tmp)/'test.db'))
        self.enterContext(patch.object(chat, 'engines_found', dict(codex=True, claude=False)))
        app = FastAPI()
        ps.register(app, lambda: None, type('Product', (), {'sku': column('sku')}), None)
        self.api = {r.path.removeprefix('/api/sheets/'): r.endpoint for r in app.routes}
        self.db = MagicMock()
        self.db.query.return_value.filter.return_value.count.return_value = 1
        self.id = self.api['chat/open']()['id']

    def upload(self, kind, file, name='产品.xlsx'):
        return self.api['chat/file'](UploadFile(file=file, filename=name), self.id, kind, self.db)

    def ready(self):
        self.upload('source', book(['SKU', 'Cost', '颜色', '备注'], ['ab-1', 12.5, 'White', 'x'], ['ab-2', 0, None, 'y']))
        return self.upload('template', book(['某平台 2026'], ['商品编码', '上架标题', '成本价', '颜色', '品牌', '卖点1', '材质'], sheet='上新', before=['须知']), '新模板.xlsx')

    def talk(self, text, **reply):
        data = dict(dict(reply='好的', changes=[], add_columns=[], versions={}, requirement='', sku_mode='keep', skus=[], template=0), **reply)
        with patch.object(chat.listing_codex, 'write', return_value=data) as model:
            self.api['chat/send'](chat.Send(id=self.id, text=text))
            for _ in range(200):
                state = self.api['chat/state'](chat.Session(id=self.id))
                if state['status'] == 'idle':
                    return state, model
                time.sleep(.01)
        self.fail('no reply')

    def test_mapping_and_drafts(self):
        state = self.ready()
        t = state['template']
        self.assertEqual((t['sheet'], t['header_row'], t['headers'][0]), ('上新', 2, '商品编码'))
        kinds = [(c['kind'], c['source']) for c in state['plan']['columns']]
        self.assertEqual(kinds, [('source', 0), ('ai', -1), ('ai', -1), ('source', 2), ('ai', -1), ('ai', -1), ('ai', -1)])
        state, model = self.talk('成本价用 Cost，品牌填 ACME，材质先空着，文案写给租房的人，标题两版',
            changes=[dict(i=2, kind='source', source=1, value=''), dict(i=4, kind='fixed', source=-1, value='ACME'),
                     dict(i=6, kind='blank', source=-1, value=''), dict(i=0, kind='blank', source=-1, value=''), dict(i=3, kind='source', source=77, value='')],
            versions=dict(title=2, highlight=9), requirement='For renters')
        sent = json.loads(model.call_args.args[1])
        self.assertEqual(sent['product_table']['columns'][1]['sample'], ['12.5', '0'])
        self.assertEqual([m['role'] for m in state['messages']], ['user', 'agent'])
        self.assertIn('未采纳', state['messages'][-1]['text'])                    # 编码列不能清空，不存在的来源列不采纳
        self.assertEqual(state['plan']['columns'][0]['kind'], 'source')
        self.assertEqual(state['plan']['versions'], dict(title=2, highlight=1, summary=1, bullet=1))
        out = self.api['chat/apply'](chat.Session(id=self.id), self.db)
        self.assertEqual(out['scope'], dict(columns=[0, 1, 2, 3, 5], title=2, highlight=1, summary=1, bullet=1))
        self.assertEqual((out['layout']['sheet'], out['layout']['header_row'], len(out['layout']['headers'])), ('上新', 2, 7))
        with closing(sqlite3.connect(ps.DB)) as db:
            d = json.loads(db.execute('SELECT source FROM drafts WHERE id=?', (out['items'][1]['key'],)).fetchone()[0])
        self.assertEqual(d['_excel'], ['ab-2', None, 0, None, 'ACME', None, None])
        self.assertEqual(d['_requirement'], 'For renters')
        row = listing_review.Reviewed(**out['items'][0], template_id=out['layout']['id'], scope=out['scope'])
        fields = {f['label']: f['value'] for f in listing_review.analyze(row, d, out['layout'])['fields']}
        self.assertEqual((fields['品牌'], fields['成本价'], fields['颜色']), ('ACME', 0, None))

    def test_skus_columns_and_saved_template(self):
        self.ready()
        state, _ = self.talk('只做 AB-2，加一列产地', sku_mode='only', skus=['ab-2', 'zz'], add_columns=['产地', '颜色'],
                             changes=[dict(i=7, kind='fixed', source=-1, value='US')])
        self.assertEqual(state['plan']['skus'], ['AB-2'])
        self.assertIn('ZZ', state['messages'][-1]['text'])
        self.assertEqual(state['template']['headers'][7:], ['产地'])
        self.assertEqual(state['plan']['columns'][7]['value'], 'US')
        self.assertEqual(len(self.api['chat/apply'](chat.Session(id=self.id), self.db)['items']), 1)
        self.api['templates/save'](ps.Layout(name='旧版', category='模板库', sheet='A', headers=['SKU', '标题'], header_row=1))
        names = [t['name'] for t in self.api['chat/templates']()]
        self.assertEqual(names[0], '旧版')                                       # 生成草稿时的单次模板不出现在列表
        self.assertEqual(len(names), 4)
        state, _ = self.talk('改用旧版模板', template=1)
        self.assertEqual((state['template']['name'], state['template']['headers']), ('旧版', ['SKU', '标题']))
        state = self.api['chat/template'](chat.Pick(id=self.id, template='own'))
        self.assertEqual([c['kind'] for c in state['plan']['columns']], ['source']*4)

    def test_files_and_failures(self):
        self.assertIn('产品表', self.api['chat/state'](chat.Session(id=self.id))['pending'])
        with self.assertRaises(HTTPException):
            self.api['chat/apply'](chat.Session(id=self.id), self.db)
        with self.assertRaises(HTTPException):
            self.upload('source', io.BytesIO(b'nope'))
        with self.assertRaises(HTTPException):
            self.upload('reference', io.BytesIO(b'MZ'), 'a.exe')
        self.assertEqual(len(list(chat.folder(self.id).iterdir())), 0)            # 读不了的文件不留下
        self.upload('reference', io.BytesIO('要求：简短'.encode('gb18030')), '../../要求.txt')
        state = self.upload('reference', book(['SKU', '颜色'], ['a1', 'Red']), '清单.xlsx')
        self.assertEqual([r['name'] for r in state['refs']], ['要求.txt', '清单.xlsx'])
        self.assertNotIn('text', state['refs'][0])
        state = self.api['chat/use'](chat.Use(id=self.id, kind='source', ref=state['refs'][1]['id']), self.db)
        self.assertEqual(state['source']['skus'], ['A1'])
        self.assertIn('要求：简短', chat.prompt(chat.read(self.id)))
        with patch.object(chat.listing_codex, 'write', side_effect=HTTPException(503, 'Codex 额度或频率受限')):
            self.api['chat/send'](chat.Send(id=self.id, text='你好'))
            for _ in range(200):
                state = self.api['chat/state'](chat.Session(id=self.id))
                if state['status'] == 'idle':
                    break
                time.sleep(.01)
        self.assertEqual((state['error'], len(state['messages'])), ('Codex 额度或频率受限', 1))
        data = chat.read(self.id)
        data.update(status='thinking', since=time.time())
        chat.write(data)
        with self.assertRaises(HTTPException) as busy:
            self.api['chat/send'](chat.Send(id=self.id, text='再来'))
        self.assertEqual(busy.exception.status_code, 409)
        data.update(since=time.time()-chat.STALE-1)
        chat.write(data)
        self.assertEqual(self.api['chat/state'](chat.Session(id=self.id))['status'], 'idle')

    def test_auto_falls_back(self):
        with patch.object(chat, 'engines_found', dict(codex=True, claude=True)), \
                patch.object(chat.listing_codex, 'write', side_effect=HTTPException(503, '未登录')), \
                patch.object(chat.agent_llm, 'ask', return_value={'reply': 'ok'}):
            self.assertEqual(chat.ask('auto', '{}', []), ('claude', {'reply': 'ok'}))
            with self.assertRaises(HTTPException):
                chat.ask('codex', '{}', [])

    def test_permissions(self):
        for name in ('open', 'state', 'templates', 'file', 'use', 'template', 'plan', 'send', 'apply'):
            self.assertTrue(allowed('operator', 'POST', '/api/sheets/chat/'+name, ['listing']))
            self.assertFalse(allowed('viewer', 'POST', '/api/sheets/chat/'+name, []))


if __name__ == '__main__':
    unittest.main()
