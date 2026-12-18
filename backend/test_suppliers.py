import unittest
from sqlalchemy import create_engine,text
from sqlalchemy.orm import Session
from backend.suppliers import setup,compare,report,score_suppliers,fetch_batches
from fastapi import HTTPException


class SupplierTests(unittest.TestCase):
    def test_opposing_flows_price_and_missing(self):
        r=compare({1:(10,100),2:(10,100),3:None,4:(1,100)},
                  {1:(5,200),2:(15,100),3:(2,500),4:None})
        self.assertEqual((r['incoming'],r['outgoing'],r['price'],r['coverage']),(500,500,500,900))
        self.assertEqual(r['value']-r['previous'],r['delta']+r['coverage'])

    def test_scores_and_limits(self):
        rows=[dict(days=1,count=1,score=80,label='',daily=x,ratio=x) for x in [0,1,2]]
        rows.extend([dict(rows[-1],label='<60',score=None),dict(rows[-1],score=None,label='N/A'),
                     dict(rows[-1],days=0)])
        score_suppliers(rows)
        self.assertEqual(rows[0]['composite'],48)
        self.assertLess(rows[1]['composite'],rows[2]['composite'])
        self.assertEqual(rows[2]['composite'],88)
        self.assertTrue(rows[3]['upper'])
        self.assertEqual(rows[3]['composite'],76)
        self.assertIsNone(rows[4]['composite'])
        self.assertIsNone(rows[5]['composite'])

    def test_one_close_per_day_and_gap(self):
        with Session(create_engine('sqlite://')) as s:
            setup(s)
            s.execute(text("CREATE TABLE products(id INTEGER, seller TEXT)"))
            s.execute(text("INSERT INTO products VALUES(1,'test')"))
            s.execute(text("CREATE TABLE inventory_snapshots(product_id, captured_at, seller_available,price)"))
            for day,qty in [('01T15',90),('02T10',1),('02T20',100),('04T12',50)]:
                s.execute(text("INSERT INTO inventory_snapshots VALUES(1,:t,:q,1)"),dict(t='2026-12-'+day,q=qty))
            row=report(s)['items'][0]
            self.assertEqual(row['days'],1)
            self.assertEqual(row['daily'],1000)
            self.assertEqual(row['outgoing'],5000)

    def test_empty_batch_rejected(self):
        with self.assertRaises(HTTPException):
            fetch_batches(lambda path,payload:[],['sku'],set())
