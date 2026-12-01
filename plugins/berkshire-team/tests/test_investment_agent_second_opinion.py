"""Exercise valuation comparisons through the CLI with reviewed test archives."""
from decimal import Decimal
from hashlib import sha256
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from make_delivery_examples import SCRIPTS, example, load, review, save
from valuation_methods import calculate, numeric_input_paths


class BerkshireArchiveComparisonTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.parent = temp.name
        self.reference = self.valuation_archive()

    def valuation_archive(self, assets='100', price='50', close='2025-12-31T16:00:00-05:00',
                          computed=True):
        root = example(self.parent)
        state = load(root, 'run.json')
        state.update(run_id=root.name, valuation_methods_protocol=2)
        save(root, 'run.json', state)
        (root / 'report.md').write_text('[DCF model](valuation-methods.json)\n', encoding='utf-8')
        unavailable = dict(status='insufficient_evidence', reason='Synthetic fixture omits peers or segments.',
                           attempted_sources=['Synthetic example evidence'])
        methods = {name: unavailable for name in ('owner_earnings_epv', 'sotp', 'forward_comps', 'forward_pe')}
        ledger = load(root, 'evidence.json')
        dcf = dict(status='ready', wacc='0.10', shares='10', non_operating_assets=assets,
                   non_equity_claims='50', forecast=[{'nopat': '100', 'net_reinvestment': '20'}],
                   terminal={'next_year_nopat': '102', 'growth': '0.02', 'incremental_roic': '0.20'})
        links = {}
        for pointer in sorted(numeric_input_paths('fcff_dcf', dcf)):
            value = dcf
            for field in pointer[1:].split('/'):
                value = value[int(field)] if isinstance(value, list) else value[field]
            identifier = 'dcf.' + pointer[1:].replace('/', '.')
            ledger['claims'].append(dict(id=identifier, kind='assumption', reported_value=value,
                                         rationale='Synthetic DCF model input for this regression.'))
            links[pointer] = identifier
        dcf.update(input_claims=links, evidence_ids=list(links.values()))
        methods['fcff_dcf'] = dcf if computed else unavailable
        payload = dict(schema_version=2, run_id=root.name, as_of=state['as_of'], currency='USD',
                       amount_unit='millions', methods=methods)
        save(root, 'valuation-methods-input.json', payload)
        save(root, 'valuation-methods.json', calculate(payload))
        save(root, 'evidence.json', ledger)
        save(root, 'market-snapshot.json', dict(as_of='2026-01-01T12:00:00+08:00', quotes=[
            dict(symbol=state['symbol'], price=price, currency='USD', quoted_at=close, session='regular_close',
                 source='source.md', locator='Synthetic close observation')]))
        contract = load(root, 'delivery.json')
        contract.update(research_type='qualitative_brief', scope_reason='Quantitative valuation specialist.',
                        applicable_roles=['financial_analyst'], dependencies=['market-snapshot.json'])
        save(root, 'delivery.json', contract)
        self.bind_review(root)
        return root

    @staticmethod
    def hashes(root):
        return {file.name: sha256(file.read_bytes()).hexdigest() for file in root.iterdir() if file.is_file()}

    def bind_review(self, root):
        confirmation = load(root, 'review.json')
        files = self.hashes(root)
        names = ('report.md', 'evidence.json', 'valuation-methods-input.json',
                 'valuation-methods.json', 'market-snapshot.json')
        confirmation['reviewed_files'] = {name: files[name] for name in names}
        save(root, 'review.json', confirmation)
        review(root)

    def compare(self, first, second, exit_code):
        before = [self.hashes(root) for root in (first, second)]
        result = subprocess.run([sys.executable, '-B', str(SCRIPTS / 'investment_agent_second_opinion.py'),
                                 '--berkshire-run', str(first), '--berkshire-against', str(second)],
                                capture_output=True, text=True, check=False)
        data = json.loads(result.stdout)
        self.assertEqual(result.returncode, exit_code, data)
        self.assertEqual([self.hashes(root) for root in (first, second)], before)
        return data

    def test_reviewed_specialists_compare_base_only_on_same_close_and_normalize_units(self):
        after = self.valuation_archive(assets='120', close='2025-12-31T21:00:00+00:00')
        result = self.compare(self.reference, after, 0)
        self.assertTrue(result['same_close'])
        self.assertEqual(Decimal(result['base_dcf_difference_usd_per_share']), 2)
        first = result['berkshire']
        self.assertEqual(first['scope'], 'qualitative_brief')
        self.assertEqual(first['review_basis'], 'delivery_gate')
        self.assertEqual(set(first['dcf']), {'base'})
        self.assertEqual(Decimal(first['base_capital_bridge_usd_bn']), Decimal('0.05'))
        self.assertEqual(Decimal(first['base_shares_bn']), Decimal('0.01'))

    def test_different_close_date_or_price_does_not_emit_spread(self):
        for quote in ({'close': '2025-12-30T16:00:00-05:00'}, {'price': '49'}):
            with self.subTest(quote=quote):
                result = self.compare(self.reference, self.valuation_archive(**quote), 0)
                self.assertFalse(result['same_close'])
                self.assertNotIn('base_dcf_difference_usd_per_share', result)

    def test_financial_brief_without_valuation_and_specialist_without_dcf_are_rejected(self):
        brief = example(self.parent, 'qualitative')
        self.assertIn('no declared valuation', self.compare(self.reference, brief, 1)['reason'])
        specialist = self.valuation_archive(computed=False)
        self.assertIn('requires a computed FCFF DCF', self.compare(self.reference, specialist, 1)['reason'])

    def test_tampered_dcf_is_blocked_even_with_legacy_scope_marker(self):
        after = self.valuation_archive()
        state = load(after, 'run.json')
        state['review_scope'] = 'valuation'
        save(after, 'run.json', state)
        self.bind_review(after)
        output = load(after, 'valuation-methods.json')
        output['methods']['fcff_dcf']['values']['per_share'] = '999'
        save(after, 'valuation-methods.json', output)
        self.assertIn('delivery gate blocked', self.compare(self.reference, after, 1)['reason'])

    def test_deleted_delivery_contract_cannot_use_standalone_checkpoint_lane(self):
        after = self.valuation_archive()
        state = load(after, 'run.json')
        state.update(review_scope='valuation', independent_review_protocol=1)
        save(after, 'run.json', state)
        (after / 'delivery.json').unlink()
        self.assertIn('missing its delivery contract', self.compare(self.reference, after, 1)['reason'])

    def test_rejects_different_security_and_quote_later_than_snapshot(self):
        after = self.valuation_archive(close='2026-01-01T16:00:00-05:00')
        self.assertIn('later than the reviewed market snapshot', self.compare(self.reference, after, 1)['reason'])
        state = load(after, 'run.json')
        state['symbol'] = 'OTHER'
        save(after, 'run.json', state)
        self.assertIn('Security mismatch', self.compare(self.reference, after, 1)['reason'])

    def test_rejects_quote_without_provenance_or_with_mismatched_snapshot_issuer(self):
        after = self.valuation_archive()
        snapshot = load(after, 'market-snapshot.json')
        locator = snapshot['quotes'][0].pop('locator')
        save(after, 'market-snapshot.json', snapshot)
        self.bind_review(after)
        self.assertIn('source and locator', self.compare(self.reference, after, 1)['reason'])
        snapshot['quotes'][0]['locator'] = locator
        snapshot['issuer'] = {'cik': 11}
        save(after, 'market-snapshot.json', snapshot)
        state = load(after, 'run.json')
        state['cik'] = '0000000010'
        save(after, 'run.json', state)
        self.bind_review(after)
        self.assertIn('issuer mismatch', self.compare(self.reference, after, 1)['reason'])
        snapshot['issuer']['cik'] = 10.5
        save(after, 'market-snapshot.json', snapshot)
        self.bind_review(after)
        self.assertIn('positive SEC issuer identifier', self.compare(self.reference, after, 1)['reason'])

    def test_limited_specialist_carries_limitations_and_withholds_the_difference(self):
        after = self.valuation_archive(assets='120')
        ledger = load(after, 'evidence.json')
        ledger['required_claims'].append('history')
        ledger['claims'].append(dict(ledger['claims'][0], id='history', reported_value=None, observations=[]))
        save(after, 'evidence.json', ledger)
        gap = dict(claim_id='history', reason='objective_unavailable',
                   attempted_sources=['Synthetic archived filing search'],
                   impact='Long history comparison unavailable.',
                   prohibited_conclusions='No unrestricted comparison of DCF conclusions.',
                   disclosure='Historical data objectively unavailable in this fixture.')
        contract = load(after, 'delivery.json')
        contract['limitations'] = [gap]
        save(after, 'delivery.json', contract)
        confirmation = load(after, 'review.json')
        confirmation.update(decision='LIMITED', acknowledged_limitations=['history'])
        save(after, 'review.json', confirmation)
        with (after / 'report.md').open('a', encoding='utf-8') as file:
            file.write('\n'.join(gap[key] for key in ('impact', 'prohibited_conclusions', 'disclosure')) + '\n')
        self.bind_review(after)
        result = self.compare(self.reference, after, 0)
        self.assertTrue(result['same_close'])
        self.assertNotIn('base_dcf_difference_usd_per_share', result)
        self.assertIn('difference_withheld_reason', result)
        self.assertEqual(result['comparison_berkshire']['limitations'], [gap])
