import unittest
from types import SimpleNamespace
from backend.selection_rules import build_candidates
from backend.main import Product
from backend.competitors import Capture, validate_partition_url

class FakeSession:
    def __init__(self, runs, products): self.runs, self.products = runs, products
    def scalars(self, query):
        return SimpleNamespace(all=lambda: self.runs if query.column_descriptions[0]['entity'] is Capture else self.products)

class SelectionTests(unittest.TestCase):
    def test_evidence_and_missing_trend(self):
        import json
        item = {'product_id':'1','title':'30 in. White Bathroom Vanity','reviews':10,'url':'https://www.homedepot.com/p/1'}
        runs = [SimpleNamespace(url='same',data=json.dumps([item]),status='不完整',id=1,created_at='2026-01-01')]
        products = [SimpleNamespace(sku='s',name='30 in. White Bathroom Vanity',seller='x',price=100,stock=2)]
        result = build_candidates(FakeSession(runs, products), 'Bathroom Vanities', Capture, Product)
        self.assertEqual(result['items'][0]['matches'][0]['sku'], 's')
        self.assertIsNone(result['items'][0]['competitor']['review_delta'])
        self.assertEqual(result['items'][0]['competitor']['capture_status'], '不完整')
    def test_partition_domain_and_offset(self):
        good='https://www.homedepot.com/b/Bath-Bathroom-Vanities-Bathroom-Vanities-with-Tops/18-Inch-Vanities/N-5yc1vZcfw5Z1z18nql'
        self.assertEqual(validate_partition_url('with-tops',good),good)
        for url in [good+'?Nao=24', good.replace('www.homedepot.com','evil.example'), good.replace('with-Tops','without-Tops')]:
            with self.assertRaises(ValueError): validate_partition_url('with-tops',url)

if __name__ == '__main__': unittest.main()
