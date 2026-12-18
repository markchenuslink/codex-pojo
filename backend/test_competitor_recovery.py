import json
import unittest
import tempfile
import threading
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import backend.main
import backend.competitors as c


class RecoveryTest(unittest.TestCase):
    def test_lock_excludes_another_process_and_releases(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(c, 'ROOT', Path(directory)):
            first = c.ProcessLock()
            self.assertTrue(first.acquire())
            code = ("from pathlib import Path; import backend.main; import backend.competitors as c; "
                    "c.ROOT=Path(%r); lock=c.ProcessLock(); "
                    "print('acquired' if lock.acquire() else 'busy')") % directory
            result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), 'busy')
            first.release()
            second = c.ProcessLock()
            self.assertTrue(second.acquire())
            second.release()

    def test_page_checkpoint_resume_keeps_products(self):
        engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        c.Base.metadata.create_all(engine)
        sessions = sessionmaker(engine, expire_on_commit=False)
        base = c.CATEGORIES['with-tops'][1]
        second = base + '?Nao=1'
        checkpoint = {'category': 'with-tops', 'branch_index': 0, 'branch_ids': [], 'count_mismatch': False,
                      'url': base, 'visited': [], 'page_number': 0, 'expected_start': 1, 'initial_total': None}
        with sessions() as db:
            row = c.Capture(store_id='s', session_id='', target_id='', created_at='2026-01-01', status='运行中',
                            url=base, data='[]', giga_category='Bathroom Vanities', checkpoint=json.dumps(checkpoint))
            db.add(row); db.commit(); capture_id = row.id
        state = {'url': '', 'fail': True, 'changed': False}

        def fake_cli(*args, **kwargs):
            if args[:2] == ('session', 'start'): return {'cli_session_id': 'test'}
            if args[:2] == ('page', 'list'): return {'pages': [{'targetId': 't', 'url': base}] if state.get('opened') else []}
            if args[:2] == ('page', 'visit'):
                state['opened'] = True
                state['url'] = args[args.index('--url') + 1]
                if state['url'] == c.popular_url(second) and state['fail']: raise ValueError('session_dependency_unavailable')
            if args[:2] == ('page', 'exec'):
                if args[-1] == c.base64.b64encode(c.NAVIGATION.encode()).decode():
                    return {'result':{'url':state['url'],'status':200}}
                first = state['url'] == c.popular_url(base)
                return {'result': {'range': [1, 1, 2] if first else [2, 2, 2], 'next': second if first else None,
                                   'items': [{'product_id': ('changed' if state['changed'] else 'a') if first else 'b', 'position': 1}]}}
            return {}

        with patch.object(c, 'lock', threading.Lock()), patch.object(c, 'SessionLocal', sessions), patch.object(c, 'cli', side_effect=fake_cli), \
             patch.object(c, 'ensure_client'), patch.object(c.time, 'sleep'):
            c.lock.acquire(); c.run_category(capture_id, 'with-tops')
            with sessions() as db:
                row = db.get(c.Capture, capture_id)
                self.assertEqual(row.status, '不完整')
                self.assertEqual(json.loads(row.checkpoint)['url'], second)
                self.assertEqual(len(json.loads(row.data)), 1)
                self.assertEqual(len(db.query(c.CapturePage).all()), 1)
                self.assertEqual(len(db.query(c.CaptureProduct).all()), 1)
            state['opened'] = False
            state['fail'] = False
            state['changed'] = True
            c.lock.acquire(); c.run_category(capture_id, 'with-tops')
            with sessions() as db:
                row = db.get(c.Capture, capture_id)
                self.assertEqual(row.status, '完成')
                self.assertIn('完成 3 轮', row.error)
                self.assertEqual({x['product_id'] for x in json.loads(row.data)}, {'a', 'changed', 'b'})
                self.assertIsNone(json.loads(row.checkpoint)['url'])
                self.assertEqual(len(db.query(c.CaptureProduct).all()), 3)

    def test_three_changing_rounds_remain_incomplete(self):
        engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        c.Base.metadata.create_all(engine)
        sessions = sessionmaker(engine, expire_on_commit=False)
        base = c.CATEGORIES['with-tops'][1]
        checkpoint = {'category': 'with-tops', 'branch_index': 0, 'branch_ids': [], 'count_mismatch': False,
                      'url': base, 'visited': [], 'page_number': 0, 'expected_start': 1, 'initial_total': None}
        with sessions() as db:
            row = c.Capture(store_id='s', session_id='', target_id='', created_at='2026-01-01', status='运行中',
                            url=base, data='[]', giga_category='Bathroom Vanities', checkpoint=json.dumps(checkpoint))
            db.add(row); db.commit(); capture_id = row.id
        calls = []
        def cli(*args, **kwargs):
            if args[:2] == ('session', 'start'): return {'cli_session_id': 'test'}
            if args[:2] == ('page', 'list'): return {'pages': [{'targetId': 't', 'url': base}]}
            return {}
        def listing(*args):
            calls.append(1)
            return {'range': [1, 1, 1], 'next': None,
                    'items': [{'product_id': str(len(calls)), 'position': 1}]}
        with patch.object(c, 'lock', threading.Lock()), patch.object(c, 'SessionLocal', sessions), patch.object(c, 'cli', side_effect=cli), \
             patch.object(c, 'read_listing', side_effect=listing), patch.object(c, 'ensure_client'), patch.object(c.time, 'sleep'):
            c.lock.acquire(); c.run_category(capture_id, 'with-tops')
        with sessions() as db:
            row = db.get(c.Capture, capture_id)
            self.assertEqual(row.status, '不完整')
            self.assertEqual(len(calls), 3)
            self.assertEqual(len(json.loads(row.data)), 3)
            self.assertIn('未确认稳定', row.error)

    def test_page_writes_are_idempotent_and_rollback_together(self):
        engine = create_engine('sqlite://')
        c.Base.metadata.create_all(engine)
        sessions = sessionmaker(engine)
        record = {'product_id': 'a', 'position': 1}
        with sessions() as db:
            c.save_page(db, 1, 'with-tops', 'url', 1, 1, 1, [record])
            db.rollback()
            self.assertEqual(db.query(c.CapturePage).count(), 0)
            self.assertEqual(db.query(c.CaptureProduct).count(), 0)
            c.save_page(db, 1, 'with-tops', 'url', 1, 1, 1, [record])
            c.save_page(db, 1, 'with-tops', 'url', 1, 1, 1, [record])
            db.commit()
            self.assertEqual(db.query(c.CapturePage).count(), 1)
            self.assertEqual(db.query(c.CaptureProduct).count(), 1)

    def test_only_explicit_session_failure_is_retried(self):
        failed = unittest.mock.Mock(returncode=1, stdout='session_dependency_unavailable', stderr='')
        ok = unittest.mock.Mock(returncode=0, stdout='{"ok":true}', stderr='')
        with patch.object(c, 'cli_command', return_value=['cli']), patch.object(c.subprocess, 'run', side_effect=[failed, ok]) as call, patch.object(c.time, 'sleep'):
            self.assertTrue(c.cli('page', 'list')['ok'])
            self.assertEqual(call.call_count, 2)
        failed_zero = unittest.mock.Mock(returncode=0, stdout='{"ok":false,"error":{"type":"session_dependency_unavailable"}}', stderr='')
        with patch.object(c, 'cli_command', return_value=['cli']), patch.object(c.subprocess, 'run', side_effect=[failed_zero, ok]) as call, patch.object(c.time, 'sleep'):
            self.assertTrue(c.cli('page', 'list')['ok'])
            self.assertEqual(call.call_count, 2)
        with patch.object(c, 'cli_command', return_value=['cli']), patch.object(c.subprocess, 'run', return_value=failed) as call, patch.object(c.time, 'sleep'):
            with self.assertRaises(ValueError): c.cli('store', 'open')
            self.assertEqual(call.call_count, 1)

    def test_access_error_never_reloads(self):
        url = c.CATEGORIES['with-tops'][1]
        for code in (403,429,503):
            with patch.object(c,'cli',return_value={'result':dict(status=code,url=url)}) as command:
                with self.assertRaisesRegex(ValueError, str(code)):
                    c.check_navigation('s','session','target',url)
                self.assertEqual(command.call_count,1)

    def test_timeout_detects_redirect_without_click(self):
        with patch.object(c,'cli',side_effect=[ValueError('TIMEOUT'),
                {'result':dict(status=200,url='https://www.homedepot.com/')}]) as command:
            with self.assertRaisesRegex(ValueError,'跳转'):
                c.wait_listing('s','session','target',c.CATEGORIES['with-tops'][1])
            self.assertEqual(command.call_count,2)

    def test_browser_tabs_are_left_alone(self):
        url = c.CATEGORIES['with-tops'][1]
        old = [{'targetId':'personal','url':url}]
        new = old + [{'targetId':'job','url':url}]
        with patch.object(c,'cli',side_effect=[{'pages':old},None,{'pages':new},
                {'result':dict(status=200,url=url)}]) as command:
            self.assertEqual(c.CaptureTab(c.Capture()).visit('s','session',url),'job')
            self.assertIn('--new-page',command.call_args_list[1].args)


if __name__ == '__main__':
    unittest.main()
