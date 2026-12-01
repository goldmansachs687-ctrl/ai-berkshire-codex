"""Exercise the Codex subprocess adapter with a deterministic CLI stand-in."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/berkshire-team/scripts'))
from debate_codex import WorkerFailure, codex_executable, codex_turn


FAKE_CLI = '''
import json
import os
from pathlib import Path
import sys
import time

mode = os.environ['BERKSHIRE_TEST_MODE']
if mode == 'exit':
    print('authentication failed, secret-token-abc', file=sys.stderr)
    sys.exit(7)
if mode == 'args':
    print("WARNING: proceeding, even though we could not create PATH aliases: Operation not permitted", file=sys.stderr)
    print("unexpected argument 'fixture-secret'", file=sys.stderr)
    sys.exit(2)
if mode == 'missing_thread':
    sys.exit(0)
thread = 'different-turn' if mode == 'mismatch' else 'fixture-worker'
print(json.dumps({'type': 'thread.started', 'thread_id': thread}), flush=True)
if mode == 'timeout':
    time.sleep(60)
elif mode == 'failed':
    print(json.dumps({'type': 'turn.failed', 'error': {'message': 'rate limit SECRET-test'}}))
    sys.exit(9)
elif mode == 'missing_turn_completion':
    sys.exit(0)
elif mode == 'invalid_event':
    print('invalid JSON with private marker', flush=True)
elif mode == 'invalid_output':
    print(json.dumps({'type': 'turn.completed', 'usage': {}}))
else:
    path = Path(sys.argv[sys.argv.index('--output-last-message') + 1])
    path.write_text(json.dumps({'rows': [{'dispute_id': 'fixture'}]}))
    print(json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 3}}), end='')
'''


class CodexWorkerDiagnostics(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        path = Path(temporary.name)
        self.fake = path / 'worker.py'
        self.fake.write_text(FAKE_CLI, encoding='utf-8')
        binary = path / 'codex'
        binary.write_text('#!/bin/sh\nexec "$BERKSHIRE_TEST_PYTHON" -B "$BERKSHIRE_TEST_WORKER" "$@"\n',
                          encoding='utf-8')
        binary.chmod(0o700)
        environment = patch.dict(os.environ, {
            'PATH': f'{path}{os.pathsep}{os.environ.get("PATH", "")}',
            'BERKSHIRE_TEST_PYTHON': sys.executable, 'BERKSHIRE_TEST_WORKER': str(self.fake),
        })
        environment.start()
        self.addCleanup(environment.stop)

    def run_worker(self, mode, started, session=None):
        with patch.dict(os.environ, {'BERKSHIRE_TEST_MODE': mode}):
            return codex_turn('Fictional', {}, ['dispute_id'], session, started.append)

    def test_nonzero_exit_and_turn_failed_produce_only_safe_categories(self):
        for mode, started, reason, diagnostic, code in (
            ('exit', [], 'nonzero_exit', 'authentication', 7),
            ('args', [], 'nonzero_exit', 'cli_arguments', 2),
            ('failed', ['fixture-worker'], 'turn_failed', 'rate_limit', 9),
        ):
            with self.subTest(mode=mode):
                recorded = []
                with self.assertRaises(WorkerFailure) as error:
                    self.run_worker(mode, recorded)
                self.assertEqual(error.exception.details, {'reason': reason, 'exit_code': code, 'diagnostic': diagnostic})
                self.assertNotIn('secret', str(error.exception).lower())
                self.assertEqual(recorded, started)

    def test_timeout_retains_registered_session(self):
        recorded = []
        budget = 10
        with patch('debate_codex.WORKER_TIMEOUT', budget), patch(
            'debate_codex.monotonic', side_effect=lambda: budget + 1 if recorded else 0
        ), self.assertRaises(WorkerFailure) as error:
            self.run_worker('timeout', recorded, session='fixture-worker')
        self.assertEqual(error.exception.details, {'reason': 'timeout'})
        self.assertEqual(recorded, ['fixture-worker'])

    def test_incomplete_turns_and_invalid_output_are_distinct(self):
        for mode, reason, registered in (
            ('missing_thread', 'missing_thread', False),
            ('missing_turn_completion', 'missing_turn_completion', True),
            ('invalid_event', 'invalid_event_stream', True),
            ('invalid_output', 'invalid_output', True),
            ('mismatch', 'session_mismatch', False),
        ):
            with self.subTest(mode=mode):
                recorded = []
                with self.assertRaises(WorkerFailure) as error:
                    self.run_worker(mode, recorded, session='fixture-worker')
                self.assertEqual(error.exception.details['reason'], reason)
                self.assertEqual(bool(recorded), registered)
                self.assertNotIn('private marker', str(error.exception))

    def test_completed_turn_may_end_without_newline(self):
        recorded = []
        result = self.run_worker('ok', recorded, session='fixture-worker')
        self.assertEqual(recorded, ['fixture-worker'])
        self.assertEqual(result, {'agent_id': 'fixture-worker', 'rows': [{'dispute_id': 'fixture'}],
                                  'usage': {'input_tokens': 3}})

    def test_rejects_invalid_reasoning_effort_and_timeout(self):
        with self.assertRaisesRegex(ValueError, 'reasoning effort'):
            codex_turn('Fictional', {}, ['dispute_id'], None, lambda _: None, effort='ultra')
        with self.assertRaisesRegex(ValueError, 'worker timeout'):
            codex_turn('Fictional', {}, ['dispute_id'], None, lambda _: None, timeout=0)

    def test_codex_executable_supports_override_and_macos_app_fallback(self):
        with patch.dict(os.environ, {'BERKSHIRE_CODEX_BIN': '/custom/bin/codex'}):
            self.assertEqual(codex_executable(), '/custom/bin/codex')
        with TemporaryDirectory() as empty_dir:
            app_cli = Path(empty_dir) / 'app-codex'
            app_cli.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
            app_cli.chmod(0o700)
            with patch.dict(os.environ, {'PATH': empty_dir, 'BERKSHIRE_CODEX_BIN': ''}), patch(
                'debate_codex.MACOS_APP_CODEX', app_cli
            ):
                self.assertEqual(codex_executable(), str(app_cli))
            with patch.dict(os.environ, {'PATH': empty_dir, 'BERKSHIRE_CODEX_BIN': ''}), patch(
                'debate_codex.MACOS_APP_CODEX', Path(empty_dir) / 'missing'
            ):
                self.assertEqual(codex_executable(), 'codex')

