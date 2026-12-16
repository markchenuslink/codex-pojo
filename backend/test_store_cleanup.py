import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from backend import store_cleanup as c


class CleanupTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.enterContext(patch.object(c,'enabled',True))
        self.hd=self.enterContext(closing(sqlite3.connect(self.root/'data.db')))
        self.low=self.enterContext(closing(sqlite3.connect(self.root/'lowes.db')))
        self.hd.executescript("""
            CREATE TABLE competitor_captures(status TEXT);
            CREATE TABLE competitor_focus_plans(queued INT);
            INSERT INTO competitor_focus_plans VALUES(0);
        """)
        self.low.executescript("""
            CREATE TABLE jobs(state TEXT);
            CREATE TABLE watch_config(id INT,running INT,queued INT);
            INSERT INTO watch_config VALUES(1,0,0);
        """)
        self.close=self.enterContext(patch.object(c,'close_store'))

    def test_joint_idle_and_new_work(self):
        self.hd.executescript("INSERT INTO competitor_captures VALUES('运行中')")
        self.low.executescript("INSERT INTO jobs VALUES('采集中')")
        c.check(self.root,0,True)
        self.hd.executescript("UPDATE competitor_captures SET status='完成'")
        c.check(self.root,30,True)
        self.low.executescript("UPDATE jobs SET state='完成'")
        c.check(self.root,60,True)
        self.low.executescript("UPDATE watch_config SET running=1")
        c.check(self.root,81,True)
        self.low.executescript("UPDATE watch_config SET running=0")
        c.check(self.root,100,True)
        c.check(self.root,119,True)
        self.close.assert_not_called()
        for t in (120,125,130): c.check(self.root,t,True)
        self.assertCountEqual([call.args[0] for call in self.close.call_args_list],[c.HD,c.LOWES])

    def test_no_unrelated_store_or_queued_work(self):
        c.remember(c.HD,self.root)
        self.low.executescript("UPDATE watch_config SET queued=1")
        c.check(self.root,0)
        c.check(self.root,60)
        self.close.assert_not_called()
        self.low.executescript("UPDATE watch_config SET queued=0")
        c.check(self.root,61)
        c.check(self.root,82)
        c.check(self.root,120)
        self.close.assert_called_once_with(c.HD)

    def test_failed_close_is_retried(self):
        c.remember(c.LOWES,self.root)
        self.close.side_effect=[TimeoutError(),None]
        c.check(self.root,1)
        with self.assertLogs(level='WARNING'): c.check(self.root,22)
        c.check(self.root,30)
        c.check(self.root,80)
        self.assertEqual(self.close.call_count,2)

    def test_check_failure_never_closes(self):
        c.remember(c.HD,self.root)
        c.check(self.root,1)
        self.low.executescript("DROP TABLE jobs")
        with self.assertRaises(sqlite3.Error): c.check(self.root,50)
        self.close.assert_not_called()

    def test_session_ended_on_close_failure(self):
        with patch.object(c,'cli',side_effect=[dict(cli_session_id='test'),TimeoutError(),None]) as cmd:
            with self.assertRaises(TimeoutError): original_close(c.HD)
            self.assertEqual(cmd.call_args_list[1].args[:4],('store','close','--id',c.HD))
            self.assertEqual(cmd.call_args_list[-1].args,('session','end','test'))


original_close=c.close_store
