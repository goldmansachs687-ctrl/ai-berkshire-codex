import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/berkshire-team/scripts'


class ProviderFallbackTests(unittest.TestCase):
    def test_valid_query_persists_missing_runtime_or_dependencies(self):
        commands = {
            'market_data.py': ['edgar-filings', '--form', '10-K', '--as-of', '2026-01-01'],
            'us_earnings.py': ['recap'],
        }
        with TemporaryDirectory() as temp:
            root = Path(temp)
            stub = root / 'bare-python'
            stub.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -E -S "$@"\n', encoding='utf-8')
            stub.chmod(0o700)
            blocked = root / 'non-executable'
            blocked.touch()
            for script, command in commands.items():
                for python, code in ((root / 'missing', 'RUNTIME_MISSING'),
                                     (stub, 'DEPENDENCY_UNAVAILABLE'),
                                     (blocked, 'RUNTIME_NOT_EXECUTABLE')):
                    with self.subTest(script=script, code=code):
                        result = subprocess.run([sys.executable, '-B', str(SCRIPTS / script),
                                                 '--workspace', str(root), *command,
                                                 '--symbol', 'AAPL', '--output', str(root / 'out')],
                                                env=dict(os.environ, BERKSHIRE_DATA_PYTHON=str(python)),
                                                capture_output=True, text=True, timeout=10)
                        self.assertEqual(result.returncode, 2, result.stderr)
                        summary = json.loads(result.stdout)
                        bundle = json.loads(Path(summary['bundle']).read_text())
                        self.assertEqual((summary['status'], bundle['error_code']), ('INCOMPLETE', code))
                        self.assertEqual(bundle['query']['symbol'], 'AAPL')
                        self.assertFalse(bundle['network_tested'])
                        self.assertEqual(bundle['datasets'], [])
                        self.assertTrue(bundle['next_steps'])
