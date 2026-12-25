import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from backend.hd_public_listing import collect, DEFAULT


def page(body="",status=200):
    return SimpleNamespace(content=body.encode(),status_code=status)


class TestPublic(unittest.TestCase):
    @patch("backend.hd_public_listing.time.sleep")
    def test_partial(self,sleep):
        first = """<a href="/p/a/123456789">Vanity</a>
        <script type="application/ld+json">{"@type":"ItemList","itemListElement":[{"item":
        {"@type":"Product","name":"Vanity","url":"/p/a/123456789","offers":{"price":169}}}]}</script>
        <a href="?page=2" rel="next">next</a>"""
        get=Mock(side_effect=[page(first),page('<a href="/p/a/123456789">Vanity</a><a href="/p/234567890">Second</a><a rel="next" href="?page=3">Next</a>'),page(status=403)])
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError,"403"):
                collect(DEFAULT,5,Path(tmp),get)
            data=(Path(tmp)/"latest.csv").read_text(encoding="utf-8-sig")
            self.assertEqual(len(data.splitlines()),3)
            self.assertIn("169",data)
            self.assertEqual(get.call_count,3)

    def test_limits(self):
        for response in (page(status=429),page("Access Denied"),page("<html></html>")):
            with tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(ValueError):
                    collect(DEFAULT,2,Path(tmp),Mock(return_value=response))
                self.assertFalse(list(Path(tmp).iterdir()))
