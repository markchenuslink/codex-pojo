import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi import HTTPException
from backend import hd_connector as api

class Provider(unittest.TestCase):
    @patch.dict("os.environ",{"SERPAPI_API_KEY":"mock"})
    @patch.object(api.trial,"request")
    def test_provider(self,call):
        free=dict(plan_name="Free",plan_monthly_price=0,plan_searches_left=12)
        sample=dict(product_id="206667220",title="Coffee maker",model_number="CM2035B",
                    brand={"name":"BLACK+DECKER"},price=62.99,reviews=589)
        call.side_effect=[free,dict(product_results=sample),free,free,dict(product_results=sample)]
        with tempfile.TemporaryDirectory() as folder, patch.object(api.trial,"ROOT",Path(folder)):
            x=api.lookup("206667220")
            self.assertEqual((x["brand"],x["price"]),("BLACK+DECKER",62.99))
            for pid,status in [("206667220",429),("123456789",502)]:
                with self.assertRaises(HTTPException) as e:
                    api.lookup(pid)
                self.assertEqual(e.exception.status_code,status)
