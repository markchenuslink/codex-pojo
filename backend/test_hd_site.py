import sqlite3
import unittest
from unittest.mock import patch, Mock
from backend import hd_site as site

class SiteTest(unittest.TestCase):
    @patch("backend.hd_site.time.sleep")
    @patch("backend.hd_site.requests.get")
    def test_resume(self,get,sleep):
        db=sqlite3.connect(":memory:")
        db.execute("create table queue(url text primary key,kind text,state text default 'pending')")
        robots=b"User-agent: *\nAllow: /"
        xml=b"<urlset><url><loc>https://www.homedepot.com/p/test/123456789</loc></url></urlset>"
        page=b'<script type="application/ld+json">{"@type":"Product","name":"Test","additionalProperty":[{"name":"Width","value":36}]}</script>'
        get.side_effect=[Mock(status_code=200,content=x) for x in (robots,xml,robots,page)]
        site.crawl(db,1)
        site.crawl(db,3)
        self.assertEqual(db.execute("select count(*) from queue where state='done'").fetchone()[0],2)
        self.assertEqual(db.execute("select json_extract(details,'$.structured_data.additionalProperty[0].value') from snapshots").fetchone()[0],36)
        db.close()
