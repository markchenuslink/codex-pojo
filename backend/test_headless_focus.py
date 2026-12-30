import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from backend import chrome_reader as cr
import backend.main


class HeadlessFocusTest(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(cr, "COOLDOWN_FILE", Path(root)/"test.json"))
        self.enterContext(patch.object(cr, "_last", {}))
        self.enterContext(patch.object(cr.pacing, "spend"))
        self.enterContext(patch.object(cr, "MIN_VIEW", 0))
        self.enterContext(patch.object(cr, "GAP", (0,0)))
        self.denied = self.enterContext(patch.object(cr.pacing, "denied"))
        self.item = dict(product_id="123", url="https://www.homedepot.com/p/test/123")

    def test_cooling_before_launch(self):
        cr.block("hd", seconds=120)
        with cr.HeadlessFocusReader() as reader:
            with self.assertRaises(cr.AccessBlocked):
                reader.detail(self.item, True)
            self.assertIsNone(reader.context)

    def test_local_documents(self):
        with cr.HeadlessFocusReader() as reader:
            ctx = reader._context()
            html = """<html><body><script type="application/ld+json">{"@type":"Product","sku":"123","offers":{"priceCurrency":"USD","price":99},"aggregateRating":{"reviewCount":17,"ratingValue":4.4}}</script></body></html>"""
            status = 200
            ctx.route("**/*", lambda route: route.fulfill(status=status, content_type="text/html", body=html))
            self.assertEqual(reader.detail(self.item, True), dict(id="123",price=99,reviews=17,rating=4.4))
            self.assertEqual(ctx.pages, [])
            status = 403
            with self.assertRaisesRegex(cr.AccessBlocked, "403"):
                reader.detail(self.item, True)
            self.denied.assert_called_once_with("hd")
            self.assertEqual(cr.cooling("hd"), 0)
            self.assertEqual(ctx.pages, [])
