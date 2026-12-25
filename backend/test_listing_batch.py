import json
import subprocess
import unittest
from unittest.mock import Mock,patch
import backend.main
import backend.competitors as c


class BatchTests(unittest.TestCase):
    def test_popular_preserves_filters_and_offset(self):
        url=c.popular_url(c.VANITY_SEARCH+'?Nao=48&sortby=newest&color=green&sortorder=desc')
        self.assertEqual(url,c.VANITY_SEARCH+'?Nao=48&color=green&sortorder=asc&sortby=mostpopular')
        self.assertEqual(c.popular_url(url),url)
        with self.assertRaisesRegex(ValueError,'Most Popular'):
            self.read({'result':dict(wrongSort=True)})

    def test_site_sort_is_distinct_and_queued_once(self):
        cp=dict(roots=[c.VANITY_SEARCH],deferred=[])
        for _ in range(2):
            c.add_site_sorts(cp,c.VANITY_SEARCH,dict(sortLinks=[['toprated','desc'],['newest','desc']]))
        self.assertEqual(len(cp['deferred']),1)
        link=cp['deferred'][0]['url']
        self.assertNotEqual(c.listing_key(link),c.listing_key(c.VANITY_SEARCH))
        self.assertEqual(c.listing_url(link),link)

    def test_rotation_preserves_old_tail_and_prioritizes_reviews(self):
        cp=dict(mode='new',roots=[c.VANITY_SEARCH],index=0,page=11,offset=264,url=c.VANITY_SEARCH+'?Nao=264')
        c.prepare_rotation(cp)
        self.assertIn('Best-Rated',cp['url'])
        self.assertEqual(cp['deferred'][-1]['offset'],264)
        initial=cp['url']
        for n in range(1,3):
            cp['page']=n
            self.assertTrue(c.advance_listing(cp,initial+'?Nao='+str(n*24),n*24,10))
        self.assertIn('24-Inch',cp['url'])
        self.assertEqual(cp['deferred'][-1]['offset'],48)
        cp=json.loads(json.dumps(cp))
        c.prepare_rotation(cp)
        self.assertIn('24-Inch',cp['url'])
        cp['page']=1
        self.assertTrue(c.advance_listing(cp,cp['url']+'?Nao=24',24,1))
        self.assertIn('White',cp['url'])
        items=[dict(rating=5,reviews=2),dict(rating=4.8,reviews=30),dict(rating=4.4,reviews=200),dict(rating=None,reviews=None)]
        self.assertEqual(max(items,key=lambda x:c.review_order(x,True)),items[1])
        self.assertEqual(max(items,key=lambda x:c.review_order(x,False)),items[2])

    def test_stale_root_resumes_after_other_roots(self):
        cp=dict(mode='new',roots=['a','b'],index=0,page=0)
        for n in range(1,4):
            cp['page']=n
            self.assertTrue(c.advance_listing(cp,'a'+str(n),24*n,0))
        self.assertEqual((cp['url'],cp['page']),('b',0))
        cp=json.loads(json.dumps(cp))
        self.assertTrue(c.advance_listing(cp,None,24,1))
        self.assertEqual((cp['url'],cp['offset'],cp['page']),('a3',72,3))
        self.assertFalse(c.advance_listing(cp,None,96,0))

    def test_quality_counts_failed_and_partial_attempts(self):
        stats={}
        page=dict(items=[dict(product_id='1',price=11,priceFallback=True)],range=[1,2,9],
                  attributes=['Frame Width'],rescanned=True)
        with patch.object(c,'read_listing',side_effect=[page,ValueError('HTTP 403')]):
            c.measured_listing(stats,1,'s','t',None,'url')
            with self.assertRaisesRegex(ValueError,'403'):
                c.measured_listing(stats,2,'s','t',None,'url')
        self.assertEqual([stats[k] for k in ('attempts','full','ids','priced','fallback','errors','reread')],[2,0,1,1,1,1,1])
        self.assertEqual(stats['attributes'],['Frame Width'])

    def test_revisit_and_split_price(self):
        js=r"""
const location=new URL('https://www.homedepot.com/b/x');
let revisit=false;
const window={innerHeight:900,scrollY:0,scrollBy({top}){
 if(top<0) revisit=true; this.scrollY+=top;}};
const document={title:'',body:{innerText:'Viewing 1-3 of 3'},
 documentElement:{scrollHeight:1500},querySelector:()=>null,
 querySelectorAll:q=>q.includes('product-pod')?
 ['Desk\n$\n1,259\n.\n99\n$1599.99','Save $55.00','Chair\n$99.50']
 .slice(0,revisit?3:1).map((innerText,i)=>({innerText,getAttribute:()=>'',querySelectorAll:()=>[],
 querySelector:s=>s.includes('/p/')?{href:location.origin+'/p/item/'+(123456+i)}:null})):[]};
const setTimeout=f=>f();
"""
        result=subprocess.check_output(['node','-'],input=(js+c.LISTING_BATCH+
            '.then(v=>console.log(JSON.stringify(v.items.map(p=>p.price))))').encode(),timeout=10)
        self.assertEqual(json.loads(result),[1259.99,None,99.5])

    def test_lazy_and_duplicate_cards(self):
        js = r"""
const location = new URL('https://www.homedepot.com/s/bathroom%20vanities');
let step=0;
const window={innerHeight:900,scrollY:0,scrollBy({top}){this.scrollY+=top; step++}};
const document={title:'Home Depot',body:{innerText:'Viewing 25-48 of 245'},
 documentElement:{scrollHeight:11500},
 querySelector:s=>s.includes('iframe')?null:({href:location.href+'?Nao=48'}),
 querySelectorAll:q=>q.includes('product-pod')?
 Array.from({length:12},(_,i)=>{
 const id=123000+(step>=4?12:0)+i;
 return {innerText:'Vanity (4.6 / 33)',getAttribute:()=>'',querySelectorAll:()=>[],querySelector:s=>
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
