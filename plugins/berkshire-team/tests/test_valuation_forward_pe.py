from datetime import date
from decimal import Decimal
import unittest

from valuation_forward_pe import calculate, numeric_paths


def pe_input():
    alignment = {
        'market_as_of': '2026-11-13', 'forecast_start': '2026-12-01',
        'forecast_end': '2027-11-30', 'basis': 'normalized diluted EPS',
    }
    return {
        'target_id': 'ISSUER', **alignment,
        'normalized_net_income_to_common': '210', 'diluted_shares': '30',
        'peers': [
            {'id': 'P1', **alignment, 'currency': 'USD', 'price': '42',
             'forward_eps': '3', 'evidence_ids': ['p1-price', 'p1-eps']},
            {'id': 'P2', **alignment, 'currency': 'JPY', 'price': '600',
             'forward_eps': '30', 'evidence_ids': ['p2-price', 'p2-eps']},
        ],
    }


class ForwardPETests(unittest.TestCase):
    as_of = date(2026, 11, 15)

    def test_uses_normalized_attributable_earnings_and_dilution(self):
        values, ids = calculate(pe_input(), 'forward_pe', self.as_of)
        self.assertEqual(Decimal(values['target_eps']), 7)
        self.assertEqual(Decimal(values['median_multiple']), 17)
        self.assertEqual(Decimal(values['per_share']), 119)
        self.assertEqual(Decimal(values['per_share_low']), 98)
        self.assertEqual(Decimal(values['per_share_high']), 140)
        self.assertEqual(ids, ['p1-price', 'p1-eps', 'p2-price', 'p2-eps'])
        self.assertEqual(values['peer_count'], 2)
        self.assertFalse(values['single_peer'])

    def test_single_peer_is_identified(self):
        entry = pe_input()
        entry['peers'].pop()
        values, _ = calculate(entry, 'forward_pe', self.as_of)
        self.assertTrue(values['single_peer'])
        self.assertEqual(Decimal(values['per_share_low']), Decimal(values['per_share_high']))

    def test_rejects_market_date_period_basis_and_duplicate_mismatches(self):
        for key, value in (
            ('market_as_of', '2026-11-12'),
            ('forecast_start', '2027-01-01'),
            ('forecast_end', '2027-12-31'),
            ('basis', 'reported basic EPS'),
            ('id', 'issuer'),
            ('id', 'p2'),
        ):
            with self.subTest(key=key, value=value):
                entry = pe_input()
                entry['peers'][0][key] = value
                with self.assertRaisesRegex(ValueError, 'must match|duplicates'):
                    calculate(entry, 'forward_pe', self.as_of)

    def test_rejects_nonpositive_share_price_earnings_and_share_count(self):
        for location, key in (
            ('target', 'normalized_net_income_to_common'),
            ('target', 'diluted_shares'),
            ('peer', 'price'),
            ('peer', 'forward_eps'),
        ):
            with self.subTest(location=location, key=key):
                entry = pe_input()
                item = entry if location == 'target' else entry['peers'][0]
                item[key] = '-1'
                with self.assertRaisesRegex(ValueError, 'must be positive'):
                    calculate(entry, 'forward_pe', self.as_of)

    def test_all_calculation_inputs_have_evidence_paths(self):
        self.assertEqual(numeric_paths(pe_input()), {
            '/normalized_net_income_to_common', '/diluted_shares',
            '/peers/0/price', '/peers/0/forward_eps',
            '/peers/1/price', '/peers/1/forward_eps',
        })
