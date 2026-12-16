import json
import subprocess
import unittest
from pathlib import Path


class ListingTest(unittest.TestCase):
    def test_background_listing_keeps_url_ids_and_excludes_unlisted_products(self):
        fixture = """
const location=new URL('https://www.lowes.com/pl/bathroom-vanities-vanity-tops/bathroom-vanities/4294684461?offset=24&sortMethod=sortBy_newestArrivals')
const products=Array.from({length:25},(_,i)=>({
  '@type':'Product',sku:String(i+1000),name:'Vanity '+i,
  offers:{url:'https://www.lowes.com/pd/Vanity/'+(i+100),price:245.5}
}))
const list={'@type':'ItemList',itemListElement:products.slice(0,24).map(p=>({url:p.offers.url}))}
const document={body:{innerText:'39,043 results'},querySelector:()=>({selected:true}),
  querySelectorAll:s=>s.startsWith('script')?[{textContent:JSON.stringify([list,...products])}]:[]}
"""
        parser = Path(__file__).with_name('lowes_listing.js').read_text(encoding='utf8')
        result = subprocess.run(['node','-'],input=fixture+'console.log(JSON.stringify('+parser+'))',
                                capture_output=True,text=True,encoding='utf8',check=True)
        data=json.loads(result.stdout)
        self.assertEqual(data['total'],39043)
        self.assertEqual(data['offset'],24)
        self.assertEqual([row['id'] for row in data['rows']],[str(i) for i in range(100,124)])
        self.assertEqual(data['rows'][0]['price'],245.5)
        self.assertIsNone(data['rows'][0]['reviews'])
