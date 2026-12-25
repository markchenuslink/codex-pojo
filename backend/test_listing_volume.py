"""Offline quota integration tests. Simulated page responses, real job databases."""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend import main, competitors as hd, lowes, focus
from backend.public_browser import AccessBlocked
from backend.chrome_reader import ChromeReader as Reader


class Pages:
    def __init__(self):
        self.calls = []

    def read(self, url, script=None, stop=None):
        self.calls.append(url)
        if len(self.calls) == 6:
            raise AccessBlocked("HTTP 403")
        index = len(self.calls) - 1 - int(len(self.calls)>6)
        parts = urlsplit(url)
        query = parse_qs(parts.query)
        name = 'offset' if script else 'Nao'
        offset = int(query.get(name,['0'])[0])
        query[name]=[str(offset+24)]
        from urllib.parse import urlencode
        nxt=parts._replace(query=urlencode(query,doseq=True)).geturl()
        rows=[]
        for pos in range(24):
            # Overlap two products across pages and reject one zero-review card.
            pid=str(300000000+index*22+pos)
            rows.append(dict(rating=4.5,reviews=0 if pos==10 else 25,price=120,
                title='White Vanity',position=pos+1,url=f'https://{parts.netloc}/p/vanity/{pid}',
                **{'id' if script else 'product_id':pid}))
        if script:
            return dict(root=url.split('?')[0],rows=rows,next=nxt,offset=offset,total=5000,popular=True)
        return dict(items=rows,next=nxt,range=[offset+1,offset+24,5000],url=url)

    def verify(self, case, ids):
        case.assertEqual(self.calls[5],self.calls[6])
        case.assertEqual(len(ids),1000)
        case.assertEqual(len(set(ids)),1000)
        case.assertTrue(all((int(pid)-300000000)%22!=10 for pid in ids))


class Volume(unittest.TestCase):
    def test_lowes(self):
        pages=Pages()
        tmp=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(lowes,'DB',Path(tmp)/'test.db'))
        lowes.init()
        with patch.object(Reader,'lowes',side_effect=pages.read), patch.object(lowes.threading,'Thread'):
            job=lowes.start(1000,only_new=True,provider='chrome')['id']
            lowes.collect(job,1000)
            with lowes.database() as db:
                self.assertEqual(db.execute('select state from jobs').fetchone()[0],'已暂停')
            lowes.resume(job)
            lowes.collect(job,1000)
            with lowes.database() as db:
                self.assertEqual(db.execute('select state from jobs').fetchone()[0],'完成')
                pages.verify(self,[r[0] for r in db.execute('select pid from observations')])

    def test_hd(self):
        pages=Pages()
        engine=create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        hd.Base.metadata.create_all(engine)
        factory=sessionmaker(engine,expire_on_commit=False)
        with factory() as db, patch.object(hd,'SessionLocal',factory), patch.object(hd.time,'sleep'), patch.object(Reader,'hd',side_effect=pages.read):
            cp=dict(mode='new',daily_target=1000,provider='chrome',day=str(date.today()))
            row=hd.Capture(store_id='test',session_id='',target_id='',giga_category=focus.CATEGORY,
                created_at=cp['day']+'T12:00:00',status='运行中',data='[]')
            db.add(row)
            db.commit()
            hd.run_quota(db,row,cp,{},None,None,Reader(),set())
            self.assertEqual(row.status,'已暂停',row.error)
            row.status='运行中'
            db.commit()
            items={x['product_id']:x for x in json.loads(row.data)}
            hd.run_quota(db,row,json.loads(row.checkpoint),items,None,None,Reader(),set(items))
            self.assertEqual(row.status,'完成',row.error)
            pages.verify(self,[x['product_id'] for x in json.loads(row.data)])
