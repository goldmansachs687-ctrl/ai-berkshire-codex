from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from make_delivery_examples import load
import research_run


class RunConcurrencyTests(unittest.TestCase):
    def test_simultaneous_checkpoints_keep_both_role_artifacts_and_events(self):
        first, second = 'business_analyst', 'financial_analyst'
        with TemporaryDirectory() as directory:
            root = research_run.initialize(directory, 'Parallel fixture', 'SYNTHETIC', '2026-11-19')
            research_run.update_progress(root, 'start', question='Parallel checkpoints', next_action='Research')
            research_run.update_progress(root, 'stage', stage='research', note='Research', next_action='Check roles')
            for role in (first, second):
                research_run.checkpoint(root, role, 'running', [], 'Role starts', role)
                (root / f'{role}.md').write_text(f'Independent {role} findings.', encoding='utf-8')
            self.assertEqual(len(load(root, 'run.json')['progress']['events']), 4)

            first_hashing, second_hashing, release_first = Event(), Event(), Event()
            original_digest = research_run.digest

            def digest(path):
                if Path(path).name == f'{first}.md':
                    first_hashing.set()
                    if not release_first.wait(5):
                        raise RuntimeError('test did not release the first role')
                if Path(path).name == f'{second}.md':
                    second_hashing.set()
                return original_digest(path)

            def complete(role):
                return research_run.checkpoint(root, role, 'complete', [f'{role}.md'], 'Role finished', role)

            with patch.object(research_run, 'digest', side_effect=digest), ThreadPoolExecutor(max_workers=2) as pool:
                a = pool.submit(complete, first)
                try:
                    self.assertTrue(first_hashing.wait(5))
                    b = pool.submit(complete, second)
                    self.assertFalse(second_hashing.wait(0.25), 'the second writer reached its update concurrently')
                finally:
                    release_first.set()
                a.result(timeout=5)
                b.result(timeout=5)

            resumed = research_run.inspect(root)
            self.assertTrue(resumed['roles'][first]['resumable_complete'])
            self.assertTrue(resumed['roles'][second]['resumable_complete'])
            self.assertEqual([entry['role'] for entry in resumed['progress']['events']
                              if entry['note'] == 'Role finished'], [first, second])
