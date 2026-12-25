import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from datetime import date
from backend import hd_service as s


class CollectorTest(unittest.TestCase):
    def test_roundtrip(self):
        url = "https://www.homedepot.com/p/123456789"
        html = '<script type="application/ld+json">{"@type":"Product","productID":"123456789","name":"Test","offers":{"price":"123","priceCurrency":"USD"}}</script>'
        with TemporaryDirectory() as tmp, patch.object(s.catalog, "DB", Path(tmp)/"test.db"):
            item = s.Saved(url=url, html=html, observed_on=date.today())
            s.saved(item)
            self.assertEqual(s.catalog.prices("123456789")[0]["price_usd"],123)
            self.assertEqual(s.snapshots("123456789")[0]["details"]["source"],"saved_html")
            item.url = url[:-1]+"0"
            with self.assertRaises(s.HTTPException):
                s.saved(item)
        with patch.object(s.hd_live,"product",side_effect=s.HTTPException(502,{"reason":"access_denied"})):
            self.assertEqual(s.batch(s.Batch(urls=[url,url,item.url]))["skipped"],["123456780"])
