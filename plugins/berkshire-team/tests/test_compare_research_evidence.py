from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import sys
import unittest

from make_delivery_examples import SCRIPTS, save
from compare_research_evidence import compare


def ledger():
    scope = dict(metric='revenue', unit='million', currency='USD', period='FY2025', basis='GAAP')
    observation = dict(scope, value='100', source='https://example.com/filing?utm_source=a',
                       locator='Page 3', accessed_at='2026-01-03', origin_group='issuer')
    return dict(required_claims=['revenue'],
                claims=[dict(scope, id='revenue', reported_value='100', observations=[observation])])


class EvidenceComparison(unittest.TestCase):
    def setUp(self):
        self.run = dict(symbol='ABC', as_of='2026-01-01')
        self.before = ledger()
        self.after = deepcopy(self.before)

    def changed(self):
        return compare(self.run, self.before, self.run, self.after)['changes'][0]

    def test_same_directory_has_no_verified_changes(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            save(root, 'run.json', self.run)
            save(root, 'evidence.json', self.before)
            result = subprocess.run(
                [sys.executable, str(SCRIPTS / 'compare_research_evidence.py'),
                 '--before', str(root), '--after', str(root)],
                capture_output=True, text=True, check=True,
            )
            self.assertEqual(json.loads(result.stdout)['counts'], {'unchanged': 1})

    def test_renaming_and_source_tracking_metadata_do_not_make_a_change(self):
        claim = self.after['claims'][0]
        claim['label'] = 'Revenue for FY 2025'
        claim['reported_value'] = '100.0'
        claim['observations'][0].update(source='https://example.com/filing?utm_source=b',
                                        accessed_at='2026-02-10')
        self.assertEqual(self.changed()['status'], 'unchanged')

    def test_same_number_from_different_filing_is_a_source_change(self):
        self.after['claims'][0]['observations'][0]['source'] = 'https://example.com/revised-filing'
        self.assertEqual(self.changed()['status'], 'source_changed')

    def test_adding_or_removing_a_source_digest_is_a_metadata_change(self):
        self.after['claims'][0]['observations'][0]['source_sha256'] = 'a' * 64
        self.assertEqual(self.changed()['status'], 'source_metadata_changed')
        self.before, self.after = self.after, self.before
        self.assertEqual(self.changed()['status'], 'source_metadata_changed')

    def test_two_different_document_digests_at_the_same_source_are_a_source_change(self):
        self.before['claims'][0]['observations'][0]['source_sha256'] = 'a' * 64
        self.after['claims'][0]['observations'][0]['source_sha256'] = 'b' * 64
        self.assertEqual(self.changed()['status'], 'source_changed')

    def test_verified_change_has_a_numeric_delta(self):
        claim = self.after['claims'][0]
        claim['reported_value'] = claim['observations'][0]['value'] = '96'
        self.assertEqual(self.changed()['status'], 'value_changed')
        self.assertEqual(self.changed()['delta'], '-4')

    def test_changed_observation_is_reported_even_within_numeric_tolerance(self):
        self.after['claims'][0]['observations'][0].update(value='99.1', source_sha256='a' * 64)
        row = self.changed()
        self.assertEqual(row['status'], 'observation_changed')
        self.assertEqual(row['before_observations'][0][1], '100')
        self.assertEqual(row['after_observations'][0][1], '99.1')

    def test_reused_symbol_with_different_issuer_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'issuer names do not match'):
            compare(dict(self.run, company='Company A'), self.before,
                    dict(self.run, company='Company B'), self.after)
        with self.assertRaisesRegex(ValueError, 'issuer CIKs do not match'):
            compare(dict(self.run, cik='000123'), self.before, dict(self.run, cik=456), self.after)
        result = compare(dict(self.run, company='Old Name', cik='000123'), self.before,
                         dict(self.run, company='New Name', cik=123), self.after)
        self.assertEqual(result['counts'], {'unchanged': 1})

    def test_same_value_with_new_assumption_rationale_is_reported(self):
        for state, rationale in ((self.before, 'Historical growth'), (self.after, 'Management target')):
            state['claims'].append(dict(id='growth', kind='assumption', reported_value='0.03',
                                        rationale=rationale))
        row = compare(self.run, self.before, self.run, self.after)['changes'][0]
        self.assertEqual(row['status'], 'assumption_changed')
        self.assertEqual(row['after_rationale'], 'Management target')

    def test_different_period_or_unit_is_not_a_numeric_change(self):
        claim = self.after['claims'][0]
        claim.update(period='FY2026 Q1', unit='billion')
        claim['observations'][0].update(period='FY2026 Q1', unit='billion')
        row = self.changed()
        self.assertEqual(row['status'], 'scope_changed')
        self.assertEqual(set(row['fields']), {'period', 'unit'})
        self.assertNotIn('delta', row)

    def test_missing_locator_keeps_a_value_change_unverified(self):
        claim = self.after['claims'][0]
        claim['reported_value'] = claim['observations'][0]['value'] = '96'
        del claim['observations'][0]['locator']
        self.assertEqual(self.changed()['status'], 'unverified')

    def test_assumption_changes_are_labeled(self):
        for state, value in ((self.before, '0.03'), (self.after, '0.02')):
            state['claims'].append(dict(id='growth', kind='assumption', reported_value=value,
                                        rationale='Model input'))
        rows = compare(self.run, self.before, self.run, self.after)['changes']
        self.assertEqual(rows[0]['status'], 'assumption_changed')

    def test_two_companies_are_refused_at_the_cli(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for symbol in ('ABC', 'XYZ'):
                target = root / symbol
                target.mkdir()
                save(target, 'run.json', dict(self.run, symbol=symbol))
                save(target, 'evidence.json', self.before)
            result = subprocess.run(
                [sys.executable, str(SCRIPTS/'compare_research_evidence.py'),
                 '--before', str(root/'ABC'), '--after', str(root/'XYZ')],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn('symbols do not match', result.stderr)

    def test_precise_cutoffs_are_ordered_across_timezones(self):
        before = dict(self.run, as_of='2026-01-02', evidence_cutoff='2026-01-02T00:00:00+08:00')
        after = dict(self.run, as_of='2026-01-01', evidence_cutoff='2026-01-01T20:00:00Z')
        for state, snapshot in ((before, self.before), (after, self.after)):
            snapshot['as_of'] = state['evidence_cutoff']
            snapshot['claims'][0]['observations'][0].update(
                available_at='2026-01-01T15:00:00Z', availability_basis='public_release',
                availability_locator='Original timestamp',
            )
        self.assertEqual(compare(before, self.before, after, self.after)['changes'][0]['status'], 'unchanged')
        with self.assertRaisesRegex(ValueError, 'before run must precede'):
            compare(after, self.after, before, self.before)

    def test_legacy_ledger_cutoffs_order_same_day_comparisons(self):
        for snapshot, hour in ((self.before, '12'), (self.after, '17')):
            snapshot['as_of'] = f'2026-01-01T{hour}:00:00Z'
            snapshot['claims'][0]['observations'][0].update(
                available_at='2026-01-01T09:00:00Z', availability_basis='public_release',
                availability_locator='Original timestamp',
            )
        result = compare(self.run, self.before, self.run, self.after)
        self.assertEqual(result['order_basis'], 'precise_cutoff')
        self.assertEqual(result['counts'], {'unchanged': 1})
        with self.assertRaisesRegex(ValueError, 'before run must precede'):
            compare(self.run, self.after, self.run, self.before)
        del self.before['as_of']
        with self.assertRaisesRegex(ValueError, 'same-day comparison needs both'):
            compare(self.run, self.before, self.run, self.after)

    def test_source_order_does_not_create_a_change(self):
        for snapshot in (self.before, self.after):
            observations = snapshot['claims'][0]['observations']
            observations.append(dict(observations[0], source='https://example.org/public-source',
                                     origin_group='other'))
        self.after['claims'][0]['observations'].reverse()
        self.assertEqual(self.changed()['status'], 'unchanged')
