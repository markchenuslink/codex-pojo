import asyncio
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from openpyxl import Workbook, load_workbook
from backend import listing_assets as a, product_sheets as ps
from backend.listing_excel import asset_links


class AssetChecks(unittest.TestCase):
    def setUp(self):
        self.temp=self.enterContext(tempfile.TemporaryDirectory())
        self.f=Path(self.temp)/'live.json'
        self.enterContext(patch.dict('os.environ',LISTING_ASSET_SNAPSHOT=str(self.f)))
        self.enterContext(patch.object(a.listing_detail,'CACHE',Path(self.temp)/'none.json'))

    def test_unverified_and_mismatched(self):
        self.f.write_text(json.dumps({'1':dict(sku='001-A',login=False,rr=None),
                                      '2':dict(sku='001-B',login=True,rr=None)}))
        self.assertEqual(a.audit(dict(sku='001-A',_headers=['RP'],_excel=[59]))[0]['status'],'未核实')
        self.assertEqual(a.audit(dict(sku='001-B'))[0]['status'],'无')
        self.assertEqual(a.audit(dict(sku='1-B'))[0]['status'],'未核实')

    def test_links(self):
        f=io.BytesIO()
        book=Workbook()
        ws=book.active
        ws.append(['SKU','说明链接','证书链接'])
        ws.append(['001','点击下载','=HYPERLINK("https://example.org/c.pdf","pdf")'])
        ws['B2'].hyperlink='https://example.org/m.pdf'
        book.save(f)
        links=asset_links(f,'Sheet',['SKU','说明链接','证书链接'],{'001':(2,'001',[])})
        entries=a.audit(dict(sku='001',_asset_links=links[2]))
        self.assertEqual([e['status'] for e in entries],['未核实','有链接待核','有链接待核'])
        self.assertFalse(a.url('javascript:alert(1)'))

    def test_export(self):
        r=ps.Edit(key='x',title='Cabinet',summary='',highlights=['']*3,bullets=['']*9)
        d=dict(sku='0001',_category='Storage',_original='X',_images=[],_notes=[],_time='',_updated='',
               _review_values=['0001'],retail_ready_info={'product_name':'Cabinet'},
               documents=dict(material_document=[dict(url='https://example.org/a?x=1&y=2'),dict(thumb='bad')],
                              certification_documents=[]))
        layout=dict(sheet='Item',headers=['SKU'],header_row=1)
        async def read():
            return b''.join([chunk async for chunk in ps.build([(r,d)],'xlsx',layout).body_iterator])
        wb=load_workbook(io.BytesIO(asyncio.run(read())))
        self.assertEqual([c.value for c in wb['素材核验'][2][:4]],['0001','有','链接不全（1 链接）','无'])
        self.assertEqual(wb['素材链接']['D2'].hyperlink.target,'https://example.org/a?x=1&y=2')
        self.assertEqual(wb['Item'].max_column,1)
        wb.close()
