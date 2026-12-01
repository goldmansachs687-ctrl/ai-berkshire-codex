import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from make_delivery_examples import SCRIPTS  # Adds the bundled scripts to the import path.
from evidence_gate import audit


def ledger_for(available_at, as_of='2026-07-31T18:01:02+08:00', *, basis='public_release'):
    definition = dict(metric='revenue', unit='millions', currency='USD',
                      period='FY2026 Q3', basis='reported')
    observation = dict(definition, value='100', source='https://example.com/filing',
                       locator='statement of operations', accessed_at='2026-11-11T12:00:00+08:00',
                       origin_group='issuer')
    if available_at is not None:
        observation.update(available_at=available_at, availability_basis=basis,
                           availability_locator='Original publication timestamp')
    claim = dict(definition, id='revenue', reported_value='100', observations=[observation])
    return dict(as_of=as_of, claims=[claim], required_claims=['revenue'])


class PointInTimeEvidence(unittest.TestCase):
    def test_same_instant_in_different_zones_allows_later_retrieval(self):
        for available in ('2026-07-31T06:01:02-04:00', '2026-07-31T10:01:02Z'):
            with self.subTest(available=available):
                self.assertEqual(audit(ledger_for(available))['verdict'], 'PASS')

    def test_later_filing_cannot_pass_with_correct_number(self):
        result = audit(ledger_for('2026-07-31T06:01:03-04:00'))
        self.assertEqual(result['verdict'], 'FAIL')
        self.assertEqual(result['pass_items'], [])

    def test_future_second_source_cannot_be_hidden_by_eligible_first_source(self):
        ledger = ledger_for('2026-07-31T10:00:00Z')
        observations = ledger['claims'][0]['observations']
        observations.append(dict(observations[0], available_at='2026-07-31T10:01:03Z',
                                 source='https://example.org/filing', origin_group='vendor'))
        result = audit(ledger)
        self.assertEqual(result['verdict'], 'FAIL')
        self.assertEqual(result['pass_items'], [])

    def test_unknown_or_ambiguous_release_cannot_pass(self):
        for available in (None, '2026-07-31', '2026-07-31T06:00:00', 'not a timestamp', '2026-07-31T06:00:00+00:99'):
            with self.subTest(available=available):
                result = audit(ledger_for(available))
                self.assertEqual(result['verdict'], 'INCOMPLETE')
                self.assertEqual(result['pass_items'], [])

    def test_malformed_cutoff_cannot_disable_the_check(self):
        for cutoff in (None, '2026-07-31', '2026-07-31T06:00:00'):
            with self.subTest(cutoff=cutoff), self.assertRaisesRegex(ValueError, 'as_of'):
                audit(ledger_for('2026-07-31T10:01:02Z', cutoff))

    def test_legacy_ledger_retains_original_scope(self):
        ledger = ledger_for(None)
        del ledger['as_of']
        self.assertEqual(audit(ledger)['verdict'], 'PASS')

    def test_cli_uses_sibling_run_cutoff_without_changing_standalone_ledgers(self):
        ledger = ledger_for('2026-07-31T10:01:03Z', '2026-07-31T18:01:04+08:00')
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'evidence.json'
            path.write_text(json.dumps(ledger), encoding='utf-8')
            command = [sys.executable, '-B', str(SCRIPTS/'evidence_gate.py'), '--ledger', str(path)]
            standalone = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(standalone.returncode, 0, standalone.stderr)
            state = dict(as_of='2026-07-31', evidence_cutoff='2026-07-31T18:01:02+08:00')
            (root / 'run.json').write_text(json.dumps(state), encoding='utf-8')
            with_run = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(with_run.returncode, 2, with_run.stderr)
            outcome = json.loads(with_run.stdout)
            self.assertEqual(outcome['verdict'], 'INCOMPLETE')
            self.assertIn('ledger cutoff must match run', outcome['error'])

    def test_legacy_cutoff_date_must_agree_with_run_date(self):
        run = dict(as_of='2026-07-31')
        ledger = ledger_for('2026-08-01T06:01:02Z', '2026-08-02T12:00:00+08:00')
        with self.assertRaisesRegex(ValueError, 'legacy evidence ledger cutoff date'):
            audit(ledger, run=run)
        ledger['as_of'] = '2026-07-31T18:01:02+08:00'
        self.assertEqual(audit(ledger, run=run)['verdict'], 'FAIL')

    def test_acceptance_at_cutoff_proves_no_publication_time(self):
        result = audit(ledger_for('2026-07-31T06:01:02-04:00', basis='sec_acceptance'))
        self.assertEqual(result['verdict'], 'INCOMPLETE')
        self.assertFalse(result['pass_items'])

    def test_later_acceptance_rules_out_the_cited_version(self):
        result = audit(ledger_for('2026-07-31T06:01:03-04:00', basis='sec_acceptance'))
        self.assertEqual(result['verdict'], 'FAIL')

    def test_publication_upper_bound_proves_availability_only_at_or_before_cutoff(self):
        for basis in ('public_capture', 'public_release_by'):
            with self.subTest(basis=basis):
                early = audit(ledger_for('2026-07-31T06:01:00-04:00', basis=basis))
                late = audit(ledger_for('2026-07-31T06:01:03-04:00', basis=basis))
                self.assertEqual(early['verdict'], 'PASS')
                self.assertEqual(late['verdict'], 'INCOMPLETE')

    def test_timing_requires_provenance_even_if_timestamp_matches(self):
        ledger = ledger_for('2026-07-31T10:01:02Z')
        observation = ledger['claims'][0]['observations'][0]
        del observation['availability_locator']
        result = audit(ledger)
        self.assertEqual(result['verdict'], 'INCOMPLETE')
        self.assertFalse(result['pass_items'])

    def test_unknown_offset_is_not_utc(self):
        result = audit(ledger_for('2026-07-31T10:01:02-00:00'))
        self.assertEqual(result['verdict'], 'INCOMPLETE')

    def test_structurally_incomplete_claim_is_never_listed_as_passed(self):
        ledger = ledger_for('2026-07-31T10:01:02Z')
        del ledger['as_of']
        del ledger['claims'][0]['observations'][0]['locator']
        result = audit(ledger)
        self.assertEqual(result['verdict'], 'INCOMPLETE')
        self.assertEqual(result['pass_count'], 0)
        self.assertFalse(result['pass_items'])
