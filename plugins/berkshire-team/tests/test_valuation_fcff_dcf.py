from copy import deepcopy
from datetime import date
from decimal import Decimal, localcontext
import unittest

from valuation_fcff_dcf import calculate, numeric_paths


def sample():
    return {
        'status': 'ready', 'wacc': '0.10',
        'forecast': [{'nopat': '20', 'net_reinvestment': '40'},
                     {'nopat': '35', 'net_reinvestment': '5'}],
        'terminal': {'next_year_nopat': '50', 'growth': '0.02', 'incremental_roic': '0.10'},
        'non_operating_assets': '40', 'non_equity_claims': '30', 'shares': '10',
    }


class FCFFDCFTests(unittest.TestCase):
    def test_fcff_forecast_terminal_and_equity_calculation(self):
        results, detail_ids = calculate(sample(), 'fcff_dcf', date(2026, 11, 15))
        self.assertEqual(detail_ids, [])
        self.assertEqual([row['year'] for row in results['forecast']], [1, 2])
        self.assertEqual([Decimal(row['fcff']) for row in results['forecast']], [-20, 30])
        self.assertEqual(Decimal(results['terminal']['next_year_fcff']), 40)
        self.assertEqual(Decimal(results['terminal']['value']), 500)
        with localcontext() as context:
            context.prec = 40
            expected_operating_pv = Decimal(-20) / Decimal('1.1') + Decimal(30) / Decimal('1.21')
            expected_enterprise = expected_operating_pv + Decimal(500) / Decimal('1.21')
            self.assertEqual(Decimal(results['forecast_present_value']), expected_operating_pv)
            self.assertEqual(Decimal(results['enterprise_value']), expected_enterprise)
            self.assertEqual(Decimal(results['per_share']), (expected_enterprise + 10) / 10)

    def test_explicit_terminal_cash_cap_is_applied_and_bound(self):
        entry = sample()
        entry['terminal']['fcff_cap'] = '20'
        results, _ = calculate(entry, 'fcff_dcf', date(2026, 11, 15))
        self.assertEqual(results['terminal']['method'], 'capped_reinvestment_terminal')
        self.assertEqual(Decimal(results['terminal']['next_year_fcff']), 20)
        self.assertEqual(Decimal(results['terminal']['value']), 250)
        self.assertEqual(numeric_paths(entry) - numeric_paths(sample()), {'/terminal/fcff_cap'})

    def test_every_used_economic_input_has_a_numeric_path(self):
        self.assertEqual(numeric_paths(sample()), {
            '/forecast/0/nopat', '/forecast/0/net_reinvestment',
            '/forecast/1/nopat', '/forecast/1/net_reinvestment',
            '/terminal/next_year_nopat', '/terminal/growth', '/terminal/incremental_roic',
            '/wacc', '/non_operating_assets', '/non_equity_claims', '/shares',
        })
        self.assertEqual(numeric_paths({'status': 'not_applicable'}), set())

    def test_reject_invalid_terminal_forecast_or_capital_bridge(self):
        def terminal_change(field, value):
            entry = sample()
            entry['terminal'][field] = value
            return entry

        for invalid in (
            terminal_change('growth', '0.1'), terminal_change('incremental_roic', '0.01'),
            terminal_change('next_year_nopat', '0'), terminal_change('fcff_cap', '-1'),
            dict(sample(), wacc='0'), dict(sample(), forecast=[]),
            dict(sample(), shares='0'), dict(sample(), non_equity_claims='-1'),
            dict(sample(), forecast=[{'nopat': '10', 'fcff': '10', 'net_reinvestment': '0'}]),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                calculate(invalid, 'fcff_dcf', date(2026, 11, 15))

    def test_reinvestment_release_and_decimal_precision(self):
        entry = sample()
        entry['forecast'][0]['net_reinvestment'] = '-5'
        result, _ = calculate(entry, 'fcff_dcf', date(2026, 11, 15))
        self.assertEqual(Decimal(result['forecast'][0]['fcff']), 25)
        with localcontext() as context:
            context.prec = 6
            second_result, _ = calculate(deepcopy(entry), 'fcff_dcf', date(2026, 11, 15))
        self.assertEqual(result, second_result)
