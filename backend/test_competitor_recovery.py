import json
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import backend.main
import backend.competitors as c


class RecoveryTest(unittest.TestCase):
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
        state = {'url': '', 'fail': True}

        def fake_cli(*args, **kwargs):
            if args[:2] == ('session', 'start'): return {'cli_session_id': 'test'}
            if args[:2] == ('page', 'list'): return {'pages': [{'targetId': 't', 'url': base}]}
            if args[:2] == ('page', 'visit'):
                state['url'] = args[args.index('--url') + 1]
                if state['url'] == second and state['fail']: raise ValueError('session_dependency_unavailable')
            if args[:2] == ('page', 'exec'):
                first = state['url'] == base
                return {'result': {'range': [1, 1, 2] if first else [2, 2, 2], 'next': second if first else None,
                                   'items': [{'product_id': 'a' if first else 'b', 'position': 1}]}}
            return {}

        with patch.object(c, 'SessionLocal', sessions), patch.object(c, 'cli', side_effect=fake_cli), \
             patch.object(c, 'ensure_client'), patch.object(c.time, 'sleep'):
            c.lock.acquire(); c.run_category(capture_id, 'with-tops')
            with sessions() as db:
                row = db.get(c.Capture, capture_id)
                self.assertEqual(row.status, '不完整')
                self.assertEqual(json.loads(row.checkpoint)['url'], second)
                self.assertEqual(len(json.loads(row.data)), 1)
            state['fail'] = False
            c.lock.acquire(); c.run_category(capture_id, 'with-tops')
            with sessions() as db:
                row = db.get(c.Capture, capture_id)
                self.assertEqual(row.status, '完成')
                self.assertEqual({x['product_id'] for x in json.loads(row.data)}, {'a', 'b'})
                self.assertIsNone(json.loads(row.checkpoint)['url'])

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


if __name__ == '__main__':
    unittest.main()
