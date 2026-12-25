import unittest
from unittest.mock import patch
from backend import hd_live as live

class Live(unittest.TestCase):
    @patch("backend.hd_live.fetch")
    def test_product(self, fetch):
        fetch.return_value=("https://www.homedepot.com/p/123456789",'<script type="application/ld+json">{"@type":"Product","name":"demo","productID":"123456789","offers":{"price":10,"priceCurrency":"USD"},"additionalProperty":[{"name":"Width","value":30}]}</script>')
        data=live.product("123456789")
        self.assertEqual((data["price"], data["specifications"][0]["value"]),(10,30))
        with self.assertRaises(live.HTTPException) as error:
            live.product("987654321")
        self.assertEqual(error.exception.detail["reason"],"product_mismatch")

    @patch("backend.hd_live.fetch",side_effect=live.requests.Timeout)
    def test_timeout(self, fetch):
        with self.assertRaises(live.HTTPException) as error:
            live.product("123456789")
        self.assertEqual(error.exception.status_code,504)
