import unittest
from unittest.mock import patch
from backend import chrome_reader as cr


class RetryTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(cr,'_last',{}))
        self.enterContext(patch.object(cr,'cooling',return_value=0))
        self.pace=self.enterContext(patch.object(cr,'pace'))
        self.block=self.enterContext(patch.object(cr,'block'))
        self.enterContext(patch.object(cr.pacing,'denied'))
        self.bridge=self.enterContext(patch.object(cr,'Bridge'))
        self.server=self.bridge.return_value
        self.url='https://www.homedepot.com/b/test'

    def read(self, *responses):
        queue=iter(responses)
        def receive():
            self.server.result=next(queue)
        self.server.handle_request.side_effect=receive
        return cr.request('hd',self.url)

    def test_recovers(self):
        self.assertEqual(self.read(dict(blocked=True,error='HTTP 403',challenge=False),dict(result={'items':[1]})),{'items':[1]})
        first=dict(error='列表加载不完整，保留断点')
        self.assertEqual(self.read(first,dict(result={'items':[1]})),{'items':[1]})
        self.assertEqual(self.pace.call_count,4)
        self.block.assert_not_called()

    def test_stop(self):
        denied=dict(blocked=True,error='HTTP 403',challenge=False)
        with self.assertRaisesRegex(cr.AccessBlocked,'HTTP 403'):
            self.read(denied,denied)
        self.assertEqual(self.bridge.call_count,2)
        self.block.assert_not_called()

    def test_challenge(self):
        for error in ('HTTP 429','HTTP 403',''):
            with self.assertRaises(cr.AccessBlocked):
                self.read(dict(blocked=True,error=error,challenge=True))
        with self.assertRaises(cr.AccessBlocked):
            self.read(dict(blocked=True,error='HTTP 403'))
        self.block.assert_not_called()
        self.assertEqual(self.bridge.call_count,4)

    def test_active_hold(self):
        cr.cooling.return_value=120
        with self.assertRaises(cr.AccessBlocked):
            self.read()
        self.bridge.assert_not_called()

