from pathlib import Path
from subprocess import run
import sys
from tempfile import TemporaryDirectory
import unittest

from make_delivery_examples import SCRIPTS, example, load, review, save
from delivery_gate import accept


class HistoricalRun(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = example(temporary.name)
        self.cutoff = '2026-01-01T00:30:00+08:00'

    def evaluate(self, *, cutoff, release, run_cutoff=None):
        state = load(self.root, 'run.json')
        state['evidence_cutoff'] = self.cutoff if run_cutoff is None else run_cutoff
        save(self.root, 'run.json', state)
        ledger = load(self.root, 'evidence.json')
        if cutoff is not None:
            ledger['as_of'] = cutoff
        ledger['claims'][0]['observations'][0].update(
            available_at=release, availability_basis='public_release',
            availability_locator='Synthetic release timestamp',
        )
        save(self.root, 'evidence.json', ledger)
        review(self.root)
        return accept(self.root)

    def test_cutoff_matches_instant_even_when_utc_is_previous_day(self):
        result = self.evaluate(cutoff='2025-12-31T16:30:00Z', release='2025-12-31T16:29:59Z')
        self.assertEqual(result['status'], 'COMPLETE', result['issues'])

    def test_shifted_or_missing_ledger_cutoff_cannot_pass_after_review(self):
        for cutoff in ('2026-01-01T01:30:00+08:00', None):
            with self.subTest(cutoff=cutoff):
                result = self.evaluate(cutoff=cutoff, release='2025-12-31T17:00:00Z')
                self.assertEqual(result['status'], 'BLOCKED', result['issues'])
                self.assertTrue(any('cutoff' in issue['reason'] for issue in result['issues']))

    def test_cutoff_must_match_run_date_in_declared_offset(self):
        cutoff = '2026-01-02T00:30:00+08:00'
        result = self.evaluate(cutoff=cutoff, release='2025-12-31T16:29:59Z', run_cutoff=cutoff)
        self.assertEqual(result['status'], 'BLOCKED', result['issues'])

    def test_init_persists_cutoff_in_both_files(self):
        result = run([sys.executable, str(SCRIPTS / 'research_run.py'), 'init',
                      '--root', str(self.root), '--company', 'Example', '--symbol', 'SYNTHETIC',
                      '--date', '2026-01-01', '--evidence-cutoff', self.cutoff],
                     capture_output=True, text=True, check=True)
        path = Path(result.stdout.strip())
        self.assertEqual(load(path, 'run.json')['evidence_cutoff'], self.cutoff)
        self.assertEqual(load(path, 'evidence.json')['as_of'], self.cutoff)

    def test_cutoff_added_after_review_invalidates_review(self):
        ledger = load(self.root, 'evidence.json')
        ledger['as_of'] = self.cutoff
        ledger['claims'][0]['observations'][0].update(
            available_at=self.cutoff, availability_basis='public_release',
            availability_locator='Synthetic release timestamp',
        )
        save(self.root, 'evidence.json', ledger)
        review(self.root)
        state = load(self.root, 'run.json')
        state['evidence_cutoff'] = self.cutoff
        save(self.root, 'run.json', state)
        result = accept(self.root)
        self.assertTrue(any(issue['check'] == 'review.binding' for issue in result['issues']))
