import json
import unittest
from datetime import datetime, timezone
from backend.product_catalog import catalog, WINDOW

NOW = 1800000000

def observation(age, source='Windows', price=10):
    seen = datetime.fromtimestamp(NOW-age, timezone.utc).isoformat()
    return ('123', json.dumps(dict(price=price,started=seen)), datetime.fromtimestamp(NOW,timezone.utc).isoformat(),source)

class CatalogTest(unittest.TestCase):
    def test_expiry_and_return(self):
        old = observation(WINDOW)
        self.assertEqual(catalog([old],NOW)['active'],1)
        self.assertEqual(catalog([old],NOW+1)['active'],0)
        self.assertEqual(catalog([old,observation(0)],NOW+1)['active'],1)

    def test_delayed_upload(self):
        rows = [observation(10),observation(100,'Mac',20)]
        self.assertEqual(catalog(rows,NOW)['items'][0]['price'],10)
        self.assertEqual(catalog(rows,NOW,source='Mac')['total'],0)
        rows.append(observation(1,'Mac',30))
        self.assertEqual(catalog(rows,NOW,'123')['items'][0]['price'],30)
        self.assertEqual(catalog(rows,NOW)['active'],1)

    def test_filters_and_counts(self):
        rows = [(str(i),json.dumps(dict(title=f'{width}-in White Single Sink Freestanding Vanity',
                     brand='A',price=price,rating=rating)),'2027-01-15T07:59:59+00:00','Mac')
                for i,(width,price,rating) in enumerate([(24,500,4),(36,700,5),(48,None,4),(30,600,3)])]
        result = catalog(rows,NOW,selected={'width':['24″','36″'],'sink':['单盆']},stars=4,order='expensive')
        self.assertEqual([x['price'] for x in result['items']],[700,500])
        self.assertEqual(dict(result['facets']['width'])['48″'],1)
        self.assertEqual(catalog(rows,NOW,low=500,high=600,stars=4)['total'],1)
        self.assertEqual(list(catalog(rows,NOW,vanity=False)['facets']),['brand'])

    def test_ambiguous(self):
        from backend.product_catalog import specs
        attrs=specs('Double and Single Sink Vanity in Blue with White Ceramic Top')
        self.assertEqual(attrs['sink'],'未识别')
        self.assertEqual(attrs['color'],'蓝色')
        self.assertEqual(attrs['width'],'未识别')
