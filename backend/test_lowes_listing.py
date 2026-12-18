import json
import subprocess
import unittest
from pathlib import Path


class ListingTest(unittest.TestCase):
    def test_background_listing_keeps_url_ids_and_excludes_unlisted_products(self):
        fixture = """
const location=new URL('https://www.lowes.com/pl/bathroom-vanities-vanity-tops/bathroom-vanities/4294684461?offset=24')
const products=Array.from({length:25},(_,i)=>({
  '@type':'Product',sku:String(i+1000),name:'Vanity '+i,
  offers:{url:'https://www.lowes.com/pd/Vanity/'+(i+100),price:245.5}
}))
const list={'@type':'ItemList',itemListElement:products.slice(0,24).map(p=>({url:p.offers.url}))}
const document={body:{innerText:'39,043 results'},querySelector:()=>({selected:true}),
  querySelectorAll:s=>s==='select'?[{getClientRects:()=>[1],options:[{text:'Most Popular'}],selectedOptions:[{text:'Most Popular'}]}]:s.startsWith('script')?[{textContent:JSON.stringify([list,...products])}]:[]}
"""
        parser = Path(__file__).with_name('lowes_listing.js').read_text(encoding='utf8')
        result = subprocess.run(['node','-'],input=fixture+'console.log(JSON.stringify('+parser+'))',
                                capture_output=True,text=True,encoding='utf8',check=True)
        data=json.loads(result.stdout)
        self.assertTrue(data['popular'])
        self.assertEqual(data['total'],39043)
        self.assertEqual(data['offset'],24)
        self.assertEqual([row['id'] for row in data['rows']],[str(i) for i in range(100,124)])
        self.assertEqual(data['rows'][0]['price'],245.5)
        self.assertIsNone(data['rows'][0]['reviews'])

    def test_click_menu_wait_for_tiles_and_recheck(self):
        parser=Path(__file__).with_name('lowes_listing.js').read_text(encoding='utf8')
        fixture="""
const location=new URL('https://www.lowes.com/search?searchTerm=Fans')
const window={}, MouseEvent=class {}
let opened=false, head='old'
const clicks=[]
const popular={text:'Most Popular'},top={text:'Top Sellers'}
const sort={options:[top,popular],selectedOptions:[top],getClientRects:()=>[1],
  focus(){},dispatchEvent(){},click(){opened=true;clicks.push('Sort By')}}
const button={innerText:'Most Popular',getClientRects:()=>[1],click(){
  clicks.push('Most Popular');sort.selectedOptions=[popular];opened=false}}
const tile={closest:q=>q==='a'?{pathname:head}:null,scrollIntoView(){}}
const document={body:{innerText:'42 results'},querySelector:()=>null,
  querySelectorAll:s=>s==='select'?[sort]:s==='ul li button'&&opened?[button]:
  s.includes('splp-prd-brd-nm')?[tile]:[]}
"""
        code=fixture+'const read=()=>'+parser+"""
const states=[read(),read(),read()]
head='new'
states.push(read(),read())
sort.selectedOptions=[top]
states.push(read())
console.log(JSON.stringify({clicks,states}))
"""
        data=json.loads(subprocess.run(['node','-'],input=code,capture_output=True,
                            text=True,encoding='utf8',check=True).stdout)
        self.assertEqual(data['clicks'],['Sort By','Most Popular'])
        self.assertEqual([s['popular'] for s in data['states']],[False,False,False,False,True,False])
        self.assertTrue(all('rows' not in s for s in data['states'] if not s['popular']))

    def test_native_sort_once_then_wait_for_real_page_turn(self):
        parser=Path(__file__).with_name('lowes_listing.js').read_text(encoding='utf8')
        fixture="""
const location=new URL('https://www.lowes.com/search?searchTerm=Fans')
let changes=0,clicks=0,head='first'
const option={text:'Most Popular',hidden:false,value:'dynamic'}
const sort={options:[option],selectedOptions:[{text:'Top Sellers'}],getClientRects:()=>[1],
  dispatchEvent(e){if(e.type==='change'){changes++;this.selectedOptions=[option]}}}
const tile={closest:q=>q==='a'?{pathname:head}:null,scrollIntoView(){}}
const link=new URL(location.href+'&offset=24')
link.click=()=>{location.href=link.href;clicks++}
const document={body:{innerText:'42 results'},querySelector:()=>null,
  querySelectorAll:s=>s==='select'?[sort]:s.includes('offset=')?[link]:
  s.includes('splp-prd-brd-nm')?[tile]:[]}
"""
        code=fixture+'const read=(expected)=>'+parser.replace('/*requested*/0','expected')+"""
const states=[read(0),read(0),read(0),read(24),read(24)]
head='second'
states.push(read(24),read(24),read(24))
console.log(JSON.stringify({changes,clicks,states}))
"""
        data=json.loads(subprocess.run(['node','-'],input=code,capture_output=True,
                            text=True,encoding='utf8',check=True).stdout)
        self.assertEqual((data['changes'],data['clicks']),(1,1))
        self.assertEqual([s['offset'] for s in data['states'] if s['popular']],[0,24])
