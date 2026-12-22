import json
import os
import unittest
from datetime import datetime
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import backend.main
from backend import competitors as c, hd_topapi as api

ITEM = dict(itemId="203486567", title="Vanity", reviewsCount=15, rating=4.3, price=169,
            modelNumber="GB24", storeQuantity=0, thumbnail="image")
START = {"data":{"id":"run1"}}
DONE = {"data":{"status":"SUCCEEDED","defaultDatasetId":"data1"}}


class TestTopAPI(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ,APIFY_TOKEN="test", HD_TOPAPI_MAX_USD="0.10",
                                     HD_CAPTURE_PROVIDER="topapi"))
        self.http=self.enterContext(patch.object(api,"request"))
        engine=create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        c.Base.metadata.create_all(engine)
        self.db=self.enterContext(sessionmaker(engine,expire_on_commit=False)())
        self.cp=dict(category="bathroom-vanities",mode="run",daily_target=1000,url=c.VANITY_SEARCH)
        self.row=c.Capture(store_id="",session_id="",target_id="",status="运行中",
                           created_at=datetime.now().isoformat(),giga_category="Bathroom Vanities",
                           url=c.VANITY_SEARCH,checkpoint=json.dumps(self.cp))
        self.db.add(self.row)
        self.db.commit()

    def run_once(self):
        api.collect(self.db,self.row,self.cp,{},set())

    def test_dedupe_and_cap(self):
        self.http.side_effect=[START,DONE,[ITEM,ITEM,dict(ITEM,itemId="123456789",rating=None)],[]]
        self.run_once()
        opts=self.http.call_args_list[0].kwargs
        self.assertEqual(opts["json"]["maxItems"],250)
        self.assertEqual(opts["params"]["maxTotalChargeUsd"],"0.10")
        self.assertEqual(self.row.status,"不完整")
        self.assertEqual(json.loads(self.row.data)[0]["store_quantity"],0)
        self.assertEqual(self.db.query(c.CaptureProduct).count(),1)

    def test_resume(self):
        self.cp.update(api_run="run1",api_limit=1,api_wanted=1,daily_target=1)
        self.http.side_effect=[DONE,[ITEM]]
        self.run_once()
        self.assertTrue(all(call.args[0]=="GET" for call in self.http.call_args_list))
        self.assertEqual(self.row.status,"完成")

    def test_focus(self):
        self.cp=dict(category="bathroom-vanities",focus=True,pending=[ITEM["itemId"]])
        self.http.side_effect=[START,DONE,[ITEM]]
        self.run_once()
        self.assertEqual(self.http.call_args_list[0].kwargs["json"]["productIds"],[ITEM["itemId"]])
        self.assertEqual(self.cp["failed"],[])

    def test_no_token(self):
        with patch.object(api,"token",return_value=""):
            with self.assertRaisesRegex(ValueError,"APIFY_TOKEN"):
                self.run_once()
        self.http.assert_not_called()

    def test_other_category(self):
        self.http.side_effect=[START,DONE,[ITEM]]
        rows=list(api.fetch_scope({},lambda _:None,lambda:False,["https://www.homedepot.com/s/fans"],[],1))
        self.assertEqual(rows[0]["id"],ITEM["itemId"])
