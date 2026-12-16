import json
import subprocess
import unittest
from unittest.mock import Mock,patch
import backend.main
import backend.competitors as c


class BatchTests(unittest.TestCase):
    def test_lazy_and_duplicate_cards(self):
        js = r"""
const location = new URL('https://www.homedepot.com/s/bathroom%20vanities');
let step=0;
const window={innerHeight:900,scrollY:0,scrollBy({top}){this.scrollY+=top; step++}};
const document={title:'Home Depot',body:{innerText:'Viewing 25-48 of 245'},
 documentElement:{scrollHeight:11500},
 querySelector:()=>({href:location.href+'?Nao=48'}),
 querySelectorAll:q=>q.includes('product-pod')?
 Array.from({length:12},(_,i)=>{
 const id=123000+(step>=4?12:0)+i;
 return {innerText:'Vanity (4.6 / 33)',getAttribute:()=>'',querySelector:s=>
 s.includes('/p/')?{href:location.origin+'/p/item/'+id}:null}}):[]};
const setTimeout=f=>f();
"""
        out=subprocess.run(['node','-'],input=js+c.LISTING_BATCH+'.then(v=>console.log(JSON.stringify(v)))',
                           capture_output=True,text=True,encoding='utf8',timeout=10)
        self.assertEqual(out.returncode,0,out.stderr)
        result=json.loads(out.stdout)
        self.assertEqual(len(result['items']),24)
        self.assertEqual(result['range'],[25,48,245])
        self.assertEqual(result['items'][0]['reviews'],33)

    def read(self,*results):
        tab=Mock()
        tab.visit.return_value='target'
        with patch.object(c,'wait_listing'),patch.object(c.time,'sleep'),patch.object(c,'cli',side_effect=results) as cmd:
            result=c.read_listing('s','session',tab,c.VANITY_SEARCH)
        return result,cmd.call_count

    def test_full_page_one_command(self):
        result,calls=self.read({'result':dict(range=[1,1,1],items=[dict(product_id='1',position=1)])})
        self.assertEqual(calls,1)
        self.assertEqual(len(result['items']),1)

    def test_sparse_page_merges_only_new_ids(self):
        a,b = [dict(product_id=str(i),position=i) for i in [1,2]]
        def page(items):
            return {'result':dict(url=c.VANITY_SEARCH,range=[1,2,2],items=items)}
        result,calls=self.read(page([a]),None,page([a,b]))
        self.assertEqual(calls,3)
        self.assertEqual(result['items'],[a,b])

    def test_block_during_read(self):
        with self.assertRaisesRegex(ValueError,'403'):
            self.read({'result':dict(interrupted=True,nav=dict(status=403))})
