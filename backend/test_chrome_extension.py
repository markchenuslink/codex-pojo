"""Integration check with an isolated Chrome for Testing profile and local HTML."""
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from backend import chrome_reader
from backend.chrome_reader import request, ORIGIN, AccessBlocked


class PlatformDefaults(unittest.TestCase):
    def test_migrate_without_enabling(self):
        from backend import main, hd_selection, lowes, competitors
        from pydantic import ValidationError
        plan=hd_selection.Plan.stored('{"at":"","quantity":300,"provider":"topapi"}')
        self.assertEqual((plan.at,plan.quantity,plan.provider),("",300,"chrome"))
        for cls in (lowes.Run,hd_selection.Run,competitors.CategoryRequest):
            with self.assertRaises(ValidationError):
                cls(provider="topapi",quantity=1,category="bathroom-vanities")

    def test_static_parsers_match_backend(self):
        from backend.build_chrome_parsers import build
        source=Path(__file__).resolve().parents[1]/'chrome_collector'/'parsers.js'
        self.assertEqual(source.read_text(encoding='utf8'),build())

    def test_invalid_destinations(self):
        for kind,url in [('hd','https://www.homedepot.com/account'),
                         ('lowes_detail','https://www.lowes.com.evil.example/pd/1')]:
            with self.assertRaises(ValueError):
                request(kind,url)


@unittest.skipUnless(os.getenv('TEST_EXTENSION'), 'requires Chromium with extension support')
class ExtensionTest(unittest.TestCase):
    """Close the collecting browser first: it would take these jobs and open real pages."""

    def setUp(self):
        root=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(chrome_reader,'COOLDOWN_FILE',Path(root)/'cooldown.json'))
        self.enterContext(patch.object(chrome_reader,'GAP',(0,0)))

    def test_task_lifecycle(self):
        from playwright.sync_api import sync_playwright
        root=Path(__file__).resolve().parents[1]/'chrome_collector'
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
            ctx=pw.chromium.launch_persistent_context(tmp,channel='chromium',headless=True,
                args=[f'--disable-extensions-except={root}',f'--load-extension={root}'])
            try:
                worker=ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event('serviceworker',timeout=10000)
                self.assertTrue(worker.url.startswith(ORIGIN+'/'),worker.url)
                baseline=list(ctx.pages)
                def fixture(route):
                    url=route.request.url
                    if '/denied' in url:
                        return route.fulfill(status=403,body='Forbidden')
                    if '/pd/' in url or '/p/' in url:
                        doc="""<script type="application/ld+json">{"@type":"Product","sku":"123456789","offers":{"price":120,"priceCurrency":"USD"},"aggregateRating":{"ratingValue":4.5,"reviewCount":20}}</script>"""
                    elif 'lowes.com' in url:
                        doc="""<select><option>Most Popular</option></select><div class="tile_group"><a href="/pd/white/123456789"><span data-testid="splp-prd-brd-nm">White Vanity</span></a><div>$120.00</div><div>4.5 (20)</div></div><p>1 results</p>"""
                    else:
                        doc="""<div data-testid="product-pod" clickid="ProductListing"><a href="/p/white/123456789"><h3 data-testid="attribute-product-label">White Vanity</h3></a><div>(4.5 / 20)</div><div id="standard-price">$120.00</div></div>Viewing 1-1 of 1"""
                    route.fulfill(content_type='text/html',body='<html><body>'+doc+'</body></html>')
                ctx.route('https://**/*',fixture)
                with ThreadPoolExecutor(max_workers=1) as pool:
                    def read(kind,url):
                        future=pool.submit(request,kind,url)
                        while not future.done():
                            baseline[0].wait_for_timeout(200)
                            if not future.done():
                                worker.evaluate("() => { poll().catch(console.warn) }")
                        self.assertEqual(ctx.pages,baseline)
                        return future.result()
                    home='https://www.homedepot.com'
                    lowes='https://www.lowes.com'
                    self.assertEqual(read('hd',home+'/s/vanity')['items'][0]['price'],120)
                    self.assertEqual(read('lowes',lowes+'/pl/vanity')['rows'][0]['reviews'],20)
                    for kind,url in [('hd_detail',home+'/p/x/'),('lowes_detail',lowes+'/pd/x/')]:
                        self.assertEqual(read(kind,url+'123456789')['rating'],4.5)
                    with self.assertRaisesRegex(AccessBlocked,'403'):
                        read('hd',home+'/s/denied')
            finally:
                ctx.close()
