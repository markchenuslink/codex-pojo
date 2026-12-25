import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend import main, competitors, lowes
from backend.public_browser import Reader, AccessBlocked


class ScheduledListings(unittest.TestCase):
    def setUp(self):
        tmp=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(lowes,'DB',Path(tmp)/'test.db'))
        lowes.init()
        lowes.plan(lowes.Plan(at='00:00', quantity=1, only_new=True, provider='playwright'))
        with patch.object(lowes.threading,'Thread'):
            lowes.tick()
        self.addCleanup(lambda: lowes.guard.locked() and lowes.guard.release())
        with lowes.database() as db:
            job=db.execute('select * from jobs').fetchone()
            self.assertEqual(json.loads(job['quality'])['provider'],'chrome')
            self.job=job['id']

    def test_daily_write(self):
        item=dict(id='100',rating=4.4,reviews=3)
        result=dict(rows=[item,item],offset=0,root=lowes.CATEGORY)
        with patch.object(lowes.ChromeReader,'lowes',return_value=result),patch.object(lowes,'cli') as cli:
            lowes.collect(self.job,1)
            cli.assert_not_called()
        with lowes.database() as db:
            self.assertEqual(db.execute('select pid from observations').fetchone()[0],'100')
            self.assertEqual(db.execute('select state from jobs').fetchone()[0],'完成')

    def test_block(self):
        with patch.object(lowes.ChromeReader,'lowes',side_effect=ValueError('HTTP 403')):
            lowes.collect(self.job,1)
        with lowes.database() as db:
            self.assertEqual(tuple(db.execute('select state,done from jobs').fetchone()),('已暂停',0))


@unittest.skipUnless(os.getenv('TEST_CHROME'), 'requires installed Chrome')
class ChromeListing(unittest.TestCase):
    def test_cleanup_after_denial(self):
        from playwright.sync_api import Page
        original=Page.goto
        browsers=[]
        def denied(page,url,**kwargs):
            browsers.append(page.context.browser)
            page.route("**/*",lambda route:route.fulfill(status=403,body="Forbidden"))
            return original(page,url,**kwargs)
        with patch.object(Page,"goto",denied),patch.dict(os.environ,MARKET_HEADLESS="1"):
            with self.assertRaisesRegex(AccessBlocked,"HTTP 403"):
                Reader().hd(competitors.VANITY_SEARCH)
            self.assertFalse(browsers[0].is_connected())

    def test_local_pages(self):
        from playwright.sync_api import Page
        original=Page.goto
        html=['''<div data-testid="product-pod" clickid="ProductListing">
        <a href="/p/white/123456789"><h3 data-testid="attribute-product-label">White Vanity</h3></a>
        <div>(4.5 / 20)</div><div id="standard-price">$120.00</div></div>Viewing 1-1 of 1''',
        '''<select><option>Most Popular</option></select><div class="tile_group">
        <a href="/pd/white/123456"><span data-testid="splp-prd-brd-nm">White Vanity</span></a>
        <div>$120.00</div><div>4.5 (20)</div></div><p>1 results</p>''']
        browsers=[]
        def local(page,url,**kwargs):
            browsers.append(page.context.browser)
            doc=html.pop(0)
            page.route('**/*',lambda route:route.fulfill(content_type='text/html',body=doc))
            return original(page,url,**kwargs)
        with patch.object(Page,'goto',local),patch.dict(os.environ,MARKET_HEADLESS='1'):
            hd=Reader().hd(competitors.VANITY_SEARCH)['items'][0]
            self.assertFalse(browsers[-1].is_connected())
            lo=Reader().lowes(lowes.CATEGORY,lowes.SCRIPT.decode(),lambda:False)['rows'][0]
            self.assertFalse(browsers[-1].is_connected())
            for row in (hd,lo):
                self.assertEqual((row['reviews'],row['rating'],row['price']),(20,4.5,120))
