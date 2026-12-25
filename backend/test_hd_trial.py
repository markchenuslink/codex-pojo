import sqlite3
import unittest
import datetime
from backend.hd_trial import reserve,rows

class Trial(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.free=dict(plan_monthly_price=0,plan_name="Free Plan",plan_searches_left=250)

    def test_duplicate(self):
        reserve(self.db,self.free,"query")
        with self.assertRaises(SystemExit):
            reserve(self.db,self.free,"query")

    def test_block(self):
        for changes in [dict(plan_monthly_price=25),dict(plan_searches_left=0),dict(plan_name="unknown")]:
            with self.assertRaises(SystemExit):
                reserve(self.db,self.free|changes,"query")

    def test_cap(self):
        reserve(self.db,self.free,"first")
        self.db.executemany("insert into attempts values(?,?)",[(datetime.date.today().isoformat(),str(i)) for i in range(249)])
        self.db.commit()
        with self.assertRaises(SystemExit):
            reserve(self.db,self.free,"last")

    def test_identity(self):
        data={"product_results":{"product_id":"123456789","reviews":0,"specifications":{"Width":36}}}
        with self.assertRaises(ValueError):
            list(rows(data,"cat","day","987654321"))
        x=next(rows(data,"cat","day","123456789"))[2]
        self.assertEqual(x["reviews"],0)
        self.assertEqual(x["source_fields"]["specifications"]["Width"],36)
