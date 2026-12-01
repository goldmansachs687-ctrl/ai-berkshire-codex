from decimal import Context, Decimal, localcontext
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import test_assumption_panel as panel_tests
import valuation_archetypes as archetypes
from valuation_archetypes import attribute_spread, evaluate_archetype, reverse_solve


# Illustrative companies with invented inputs and frozen expected values.
FIXTURES = json.loads(
    (Path(__file__).parent / 'fixtures/valuation-archetypes-synthetic.json').read_text(encoding='utf-8')
)
PARITY = Decimal('1e-9')


class ArchetypeGoldenTests(unittest.TestCase):
    run_js_evaluator = panel_tests.AssumptionPanelTests.run_js_evaluator

    def assert_parity(self, kind, model, controls):
        python = evaluate_archetype(kind, model, controls)
        browser = self.run_js_evaluator(kind, model, [controls])[0]
        self.assertTrue(browser['ok'], browser)
        self.assertLess(abs(Decimal(str(browser['res']['value'])) - python['value']), PARITY)
        return python, browser['res']

    def assert_invalid(self, kind, model, controls, message):
        with self.assertRaisesRegex(ValueError, message):
            evaluate_archetype(kind, model, controls)
        browser = self.run_js_evaluator(kind, model, [controls])[0]
        self.assertFalse(browser['ok'], browser)
        self.assertIn(message, browser['err'])

    def assert_cashflow_parity(self, kind, model, controls):
        python, browser = self.assert_parity(kind, model, controls)
        for field in ('theoretical_terminal_fcff', 'base_terminal_fcff', 'terminal_maint',
                      'terminal_fcff', 'terminal_pv', 'fade_pv'):
            with self.subTest(raw_field=field):
                self.assertLess(abs(python[field] - Decimal(str(browser[field]))), PARITY)
        self.assertIs(type(python['terminal_cap_triggered']), bool)
        self.assertIs(type(browser['terminal_cap_triggered']), bool)
        self.assertEqual(python['terminal_cap_triggered'], browser['terminal_cap_triggered'])
        self.assertEqual(python['fade_years'], browser['fade_years'])
        self.assertEqual(python['warnings'], browser['warnings'])
        detail = dict(browser['detail'])
        for label in ('终值封顶状态', '理论稳态首年现金流（扣增量维护前）',
                      '隐含永续 ROIC', '配置过渡年数', '实际过渡年数', '过渡期现值合计'):
            self.assertIn(label, detail)
        self.assertEqual(detail['终值封顶状态'],
                         '已按末年现金流封顶' if python['terminal_cap_triggered'] else '未触发封顶')
        for warning in python['warnings']:
            self.assertIn(warning, detail.values())
        if python['implied_terminal_roic'] is None:
            self.assertIsNone(browser['implied_terminal_roic'])
        else:
            self.assertLess(abs(python['implied_terminal_roic']
                                - Decimal(str(browser['implied_terminal_roic']))), PARITY)
        self.assertEqual(len(python['fade_forecast']), len(browser['fade_forecast']))
        fields = {'year', 'nopat', 'net_reinvestment_rate', 'fcff_ex_maint', 'maint_capex', 'fcff', 'pv'}
        for row, js_row in zip(python['fade_forecast'], browser['fade_forecast']):
            self.assertEqual(set(row), fields)
            self.assertEqual(set(js_row), fields)
            self.assertEqual(row['year'], js_row['year'])
            for field in fields - {'year'}:
                self.assertLess(abs(row[field] - Decimal(str(js_row[field]))), PARITY,
                                (row['year'], field))
        return python, browser

    def assert_fade_cashflows(self, result, model, controls, end_nopat, end_reinvestment):
        # Independent reference: F transition rows interpolate through F+1 gaps,
        # so theoretical reinvestment is reached only at terminal year N+F+1.
        with localcontext(Context(prec=42)):
            nopat, reinvest = Decimal(str(end_nopat)), Decimal(str(end_reinvestment))
            n, configured = len(result['forecast']), model.get('fadeYears') or 0
            g, roic = Decimal(str(controls.get('g', model.get('g', 0)))), Decimal(str(model['roic']))
            rate = Decimal(str(controls['wacc']))
            r_end, r_theory = reinvest / nopat, g / roic
            f = configured if nopat > 0 and r_end > r_theory else 0
            maint = Decimal(str(controls.get('maint_capex', 0)))
            start = model.get('maintStartYear') or n + 1
            self.assertEqual(result['fade_years'], configured)
            self.assertEqual(len(result['fade_forecast']), f)
            fade_pv = Decimal(0)
            for k, row in enumerate(result['fade_forecast'], 1):
                expected_nopat = nopat * (1 + g) ** k
                expected_rate = r_end + (r_theory - r_end) * k / (f + 1)
                expected_maint = maint * (1 + g) ** (k if start <= n else k - 1)
                expected_ex_maint = expected_nopat * (1 - expected_rate)
                expected_fcff = expected_ex_maint - expected_maint
                expected_pv = expected_fcff / (1 + rate) ** (n + k)
                self.assertEqual(row['year'], n + k)
                for field, expected in (
                    ('nopat', expected_nopat), ('net_reinvestment_rate', expected_rate),
                    ('fcff_ex_maint', expected_ex_maint), ('maint_capex', expected_maint),
                    ('fcff', expected_fcff), ('pv', expected_pv),
                ):
                    self.assertLess(abs(row[field] - expected), Decimal('1e-30'), (k, field))
                self.assertGreater(row['net_reinvestment_rate'], r_theory)
                fade_pv += expected_pv
            theory = nopat * (1 + g) ** (f + 1) * (1 - r_theory)
            base = min((nopat - reinvest) * (1 + g), theory) if not configured else theory
            terminal_maint = maint * (1 + g) ** (f + 1 if start <= n else f)
            terminal_fcff = base - terminal_maint
            terminal_pv = terminal_fcff / (rate - g) / (1 + rate) ** (n + f)
            for field, expected in (
                ('theoretical_terminal_fcff', theory), ('base_terminal_fcff', base),
                ('terminal_maint', terminal_maint), ('terminal_fcff', terminal_fcff),
                ('fade_pv', fade_pv), ('terminal_pv', terminal_pv),
            ):
                self.assertLess(abs(result[field] - expected), Decimal('1e-30'), field)
            explicit_pv = sum((row['fcff'] / (1 + rate) ** row['year']
                               for row in result['forecast']), Decimal(0))
            self.assertLess(abs(result['explicit_pv'] - explicit_pv), Decimal('1e-30'))
            equity = explicit_pv + fade_pv + terminal_pv + result['bridge']
            self.assertLess(abs(result['equity_value'] - equity), Decimal('1e-30'))
            units = Decimal(str(model.get('equityUnits', model.get('shares'))))
            fx = Decimal(str(model.get('fx', 1)))
            self.assertLess(abs(result['value'] - equity / units / fx), Decimal('1e-30'))

    def cashflow_case(self, kind, reinvestment=40):
        rows = [dict(ebit=80, netReinvestment=30), dict(ebit=90, netReinvestment=35),
                dict(ebit=100, netReinvestment=reinvestment)]
        if kind == 'fcff':
            rows = [dict(revenue=row['ebit'], margin=1, netReinvestment=row['netReinvestment'])
                    for row in rows]
        model = dict(rows=rows, roic='.20', g='.04', shares=10, fx='.8',
                     cashExposure=3, fixedBridge=7)
        controls = dict(wacc='.10', liquid_credit='.5')
        if kind == 'fcff':
            controls['margin'] = 1
        return model, controls

    def check_golden(self, ticker):
        spec = FIXTURES[ticker]
        kind = spec['archetype']
        for case in spec['scenarios']:
            with self.subTest(ticker=ticker, scenario=case['label']):
                model = {**spec['model'], **case.get('model', {})}
                result, _ = self.assert_parity(kind, model, case['controls'])
                expected = Decimal(case['expected'])
                self.assertEqual(result['value'].quantize(expected), expected)
        for case in spec.get('reverse', []):
            with self.subTest(ticker=ticker, reverse=case):
                model = {**spec['model'], **case.get('model', {})}
                solved = reverse_solve(kind, model, case['controls'], target_key=case['key'],
                                       price=spec['price'], low=case['low'], high=case['high'])
                expected = Decimal(case['expected'])
                self.assertEqual(solved['solved_value'].quantize(expected), expected)
                self.assertLess(abs(solved['roundtrip_error']), Decimal('1e-24'))
                result, browser = self.assert_parity(
                    kind, model, {**case['controls'], case['key']: str(solved['solved_value'])}
                )
                self.assertLess(abs(result['value'] - Decimal(str(spec['price']))), PARITY)
                if model.get('waccBasis') == 'nominal':
                    self.assertEqual(result['warnings'], browser['warnings'])
                    self.assertIn(result['warnings'][0], dict(browser['detail']).values())
        for case in spec.get('errors', []):
            self.assert_invalid(kind, spec['model'], case['controls'], case['message'])

    def test_fcff_golden(self):
        self.check_golden('cash-flow')

    def test_capex_golden(self):
        self.check_golden('investing')

    def test_roe_golden(self):
        self.check_golden('bank')

    def test_epv_golden(self):
        self.check_golden('cyclical')

    def test_foreign_currency_bank_roe(self):
        self.check_golden('bank-fx')

    def test_epv_reproduction_cost(self):
        self.check_golden('replacement')
        spec = FIXTURES['replacement']
        controls = spec['scenarios'][1]['controls']
        result, browser = self.assert_parity('epv', spec['model'], controls)
        self.assertLess(abs(result['epv_to_reproduction'] - result['value'] / Decimal('36')), PARITY)
        self.assertEqual(dict(browser['detail'])['每股重置成本'], '36.00')
        self.assertEqual(dict(browser['detail'])['EPV / 重置成本'], '1.36x')

    def test_thin_margin_reinvestment_scaling(self):
        self.check_golden('thin-margin')

    def test_capex_long_lag(self):
        self.check_golden('expansion')
        spec = FIXTURES['expansion']
        model = {**spec['model'], 'expansionLag': 7, 'expansionRoic': .25}
        result, _ = self.assert_parity('capex', model, spec['scenarios'][1]['controls'])
        self.assertEqual(result['value'].quantize(Decimal('.01')), Decimal('307.61'))

    def test_bank_payout_and_currency(self):
        self.check_golden('payout-fx')

    def test_fractional_cycle_and_cash(self):
        self.check_golden('trough')

    def test_fcff_scaling_respects_explicit_row_selection(self):
        spec = FIXTURES['cash-flow']
        model = {**spec['model'], 'scaleReinvestmentWithRev': True}
        model['rows'] = [
            {**row, 'adjustableRevenue': i == 1} for i, row in enumerate(model['rows'])
        ]
        controls = {**spec['scenarios'][0]['controls'], 'rev_scale': .50}
        result, _ = self.assert_parity('fcff', model, controls)
        self.assertEqual(result['forecast'][0]['revenue'], Decimal('80'))
        self.assertEqual(result['forecast'][1]['revenue'], Decimal('45'))
        self.assertEqual(result['forecast'][1]['net_reinvestment'], Decimal('2'))
        self.assert_invalid('fcff', model, {**controls, 'rev_scale': 0}, '营收倍数 rev_scale')
        self.assert_invalid('fcff', {**model, 'scaleReinvestmentWithRev': 1}, controls, '须为布尔值')

    def test_capex_selection_expansion_and_maintenance_once(self):
        spec = FIXTURES['investing']
        model = {**spec['model'], 'expansionRoic': .2}
        model['rows'] = [{**row, 'adjustableEbit': i % 2 == 0} for i, row in enumerate(model['rows'])]
        controls = dict(wacc=.095, core_ebit=70, maint_capex=10, extra_capex=30)
        result, _ = self.assert_parity('capex', model, controls)
        self.assertEqual([row['ebit'] for row in result['forecast']], [70, 92, 90, 115, 125])
        self.assertEqual([row['net_reinvestment'] for row in result['forecast']], [90, 45, 50, 42, 30])
        self.assertEqual(result['forecast'][0]['nopat'], Decimal('56'))
        self.assertEqual(result['forecast'][1]['nopat'], Decimal('79.6'))
        self.assertEqual(result['base_terminal_fcff'] - result['terminal_fcff'], Decimal('10.25'))
        late, _ = self.assert_parity('capex', {**model, 'maintStartYear': 6}, controls)
        self.assertEqual(late['base_terminal_fcff'] - late['terminal_fcff'], Decimal('10'))
        for field, bad_value in (('maintStartYear', 0), ('maintStartYear', 7),
                                 ('expansionLag', -1), ('expansionLag', 1.5),
                                 ('expansionRoic', -.01), ('ebitMode', 'unknown')):
            with self.subTest(field=field, value=bad_value):
                self.assert_invalid('capex', {**model, field: bad_value}, controls, field)
        self.assert_invalid('capex', model, {**controls, 'maint_capex': 200},
                            '永续期自由现金流须为正')
        with self.assertRaisesRegex(ValueError, 'outside boundary'):
            reverse_solve('capex', model, {**controls, 'core_ebit': 95, 'extra_capex': 0},
                          target_key='maint_capex', low=0, high=20, price=spec['price'])
        solved = reverse_solve('capex', model, {**controls, 'maint_capex': 0, 'extra_capex': 0},
                               target_key='core_ebit', low=95, high=150, price=spec['price'])
        self.assertGreater(solved['solved_value'], Decimal('95'))

    def test_roe_negative_explicit_return_and_parameter_boundaries(self):
        model = dict(bvps=100, roe=-.10, terminal_roe=.12, payout_ratio=.50, dilutionFactor=.90, horizon=2)
        controls = dict(ke=.10, g=.03)
        result, browser = self.assert_parity('roe', model, controls)
        self.assertEqual(result['terminal_bv'], Decimal('90.25'))
        self.assertEqual(dict(browser['detail'])['稀释因子'], '90.00%')
        self.assert_parity('roe', model, {**controls, 'payout_ratio': 1.5})
        for change, message in (
            ({'terminal_roe': .029}, '内生永续增速不能高于'),
            ({'payout_ratio': 1.51}, '综合资本返还比例'),
            ({'payout_ratio': -.01}, '综合资本返还比例'),
            ({'roe': 2, 'payout_ratio': 1.5}, '显式期净资产增长因子'),
            ({'roe': -1, 'payout_ratio': 0}, '显式期净资产增长因子'),
            ({'dilution_factor': 0}, '稀释因子'),
            ({'dilution_factor': 1.01}, '稀释因子'),
        ):
            with self.subTest(change=change):
                if 'terminal_roe' in change:
                    with self.assertRaisesRegex(ValueError, 'cannot exceed sustainable ROE'):
                        evaluate_archetype('roe', model, {**controls, **change})
                    self.assertIn(message, self.run_js_evaluator('roe', model, [{**controls, **change}])[0]['err'])
                else:
                    self.assert_invalid('roe', model, {**controls, **change}, message)

    def test_epv_new_fields_validate_and_default_cycle_nwc(self):
        spec = FIXTURES['trough']
        model = {**spec['model'], 'normalNwc': 4}
        controls = spec['scenarios'][1]['controls']
        with_cycle_nwc, _ = self.assert_parity('epv', model, controls)
        model.pop('cycleNwc')
        default_cycle_nwc, _ = self.assert_parity('epv', model, controls)
        self.assertEqual(default_cycle_nwc['value'], with_cycle_nwc['value'])
        for change, message in (
            ({'cycleMode': 'unknown'}, 'cycleMode'),
            ({'waccBasis': 'unknown'}, 'waccBasis'),
            ({'reproductionValuePerShare': 0}, '每股重置成本须为正'),
            ({'horizon': 2.5}, 'horizon'),
        ):
            with self.subTest(change=change):
                self.assert_invalid('epv', {**model, **change}, controls, message)

    def test_feasible_attribution_skips_invalid_mixed_endpoints(self):
        model = {**FIXTURES['payout-fx']['model'], 'payoutRatio': 1.1}
        low = dict(roe=.175, ke=.10, g=.01, terminal_roe=.02)
        high = {**low, 'terminal_roe': .14, 'g': .035}
        result = attribute_spread('roe', model, low, high)
        self.assertEqual(result['method'], 'feasible_permutations_fallback')
        self.assertEqual(result['skipped_invalid_combinations'], 1)
        self.assertEqual(result['feasible_permutations'], 1)
        self.assertLess(abs(result['reconciled_sum'] - result['spread']), Decimal('1e-24'))
        intermediate = evaluate_archetype('roe', model, {**low, 'terminal_roe': .14})['value']
        self.assertLess(abs(result['factors']['terminal_roe']['per_share_contribution']
                            - (intermediate - result['low_value'])), Decimal('1e-24'))

    def test_attribution_preserves_joint_change_if_no_single_factor_path_exists(self):
        model = dict(bvps=10)
        low = dict(roe=.12, terminal_roe=.01, g=.01, ke=.02)
        high = {**low, 'terminal_roe': .03, 'g': .03, 'ke': .04}
        result = attribute_spread('roe', model, low, high, factor_keys=['terminal_roe', 'g', 'ke'])
        self.assertGreater(result['feasible_permutations'], 0)
        self.assertLess(abs(result['reconciled_sum'] - result['spread']), Decimal('1e-24'))
        # Opposite endpoint constraints exclude both one-factor intermediate states.
        low = dict(roe=-1.1, terminal_roe=.15, ke=.10, g=.03, payout_ratio=1.5)
        high = {**low, 'roe': 2, 'payout_ratio': .0}
        joint = attribute_spread('roe', model, low, high)
        self.assertEqual(joint['feasible_permutations'], 0)
        self.assertEqual(joint['skipped_invalid_combinations'], 2)
        self.assertEqual(joint['joint_contribution']['per_share_contribution'], joint['spread'])

    def test_five_year_forecast_supports_opt_in_parallel_expansion(self):
        model = dict(rows=[dict(ebit=ebit, netReinvestment=reinvest) for ebit, reinvest in
                           [(70, 75), (85, 60), (101, 40), (119, 33), (130, 18)]],
                     tax=.20, g=.025, roic=.18, bridge=23, shares=6,
                     fx=1.25, ebitMode='parallel_shift', expansionRoic=.20)
        result, _ = self.assert_parity('capex', model, dict(wacc=.095, core_ebit=60, extra_capex=15))
        self.assertEqual([row['ebit'] for row in result['forecast']], [60, 75, 91, 109, 120])
        self.assertEqual(result['terminal_fcff'], Decimal('83.0250'))
        self.assertEqual(result['value'].quantize(Decimal('.0000000001')), Decimal('114.5438335068'))

    def test_attribution_uses_legal_paths_across_cash_flow_models(self):
        cases = [
            ('fcff', dict(rows=[dict(revenue=100, adjustableMargin=True, netReinvestment=15)],
                          roic=.2, shares=1),
             dict(wacc=.1, margin=.2, rev_scale=1), dict(wacc=.1, margin=.45, rev_scale=.5)),
            ('capex', dict(rows=[dict(ebit=100, netReinvestment=40)], roic=.2, shares=1),
             dict(wacc=.1, core_ebit=100, maint_capex=50), dict(wacc=.1, core_ebit=65, maint_capex=10)),
            ('epv', dict(midRevenue=100, shares=1),
             dict(wacc=.1, mid_margin=.2, maint_capex=15), dict(wacc=.1, mid_margin=.4, maint_capex=30)),
        ]
        for kind, model, low, high in cases:
            with self.subTest(archetype=kind):
                result = attribute_spread(kind, model, low, high)
                self.assertEqual(result['method'], 'feasible_permutations_fallback')
                self.assertEqual(result['skipped_invalid_combinations'], 1)
                self.assertEqual(result['feasible_permutations'], 1)
                self.assertLess(abs(result['reconciled_sum'] - result['spread']), Decimal('1e-24'))

    def test_reverse_solver_refines_invalid_bounds_before_bisection(self):
        model = dict(rows=[dict(revenue=100, adjustableMargin=True, netReinvestment=15)], roic=.2, shares=1)
        controls = dict(wacc=.1, g=0)
        with self.assertRaisesRegex(ValueError, '永续期自由现金流须为正'):
            evaluate_archetype('fcff', model, {**controls, 'margin': 0})
        solved = reverse_solve('fcff', model, controls, target_key='margin', price=50, low=0, high=.4)
        self.assertLess(abs(solved['solved_value'] - Decimal('.20')), Decimal('1e-25'))
        self.assertLess(abs(solved['roundtrip_error']), Decimal('1e-24'))
        with self.assertRaisesRegex(ValueError, '按模型约束.*不存在可行区间'):
            reverse_solve('fcff', model, controls, target_key='margin', price=50, low=0, high=.1)

        model = dict(bvps=10, terminalRoe=.04)
        controls = dict(roe=.14, ke=.055, g=.03)
        target = evaluate_archetype('roe', model, controls)['value']
        solved = reverse_solve('roe', model, controls, target_key='g', price=target, low=-.01, high=.10)
        self.assertLess(abs(solved['solved_value'] - Decimal('.03')), Decimal('1e-25'))
        self.assertLess(abs(solved['roundtrip_error']), Decimal('1e-24'))

    def test_reverse_solver_clips_a_narrow_growth_interval_before_sampling(self):
        model = dict(bvps=10, terminalRoe=.04)
        controls = dict(roe=.14, ke=.055, g=.03)
        low, high = Decimal('-1000'), Decimal('1000')
        self.assertLess(Decimal('.04'), (high - low) / 32)
        # Both ends and all original 32 grid points miss [0, .04].
        for i in range(32):
            with self.assertRaises(ValueError):
                evaluate_archetype('roe', model, {**controls, 'g': low + (high - low) * i / 31})
        target = evaluate_archetype('roe', model, controls)['value']
        solved = reverse_solve('financial', model, controls, target_key='g', price=target, low=low, high=high)
        self.assertLess(abs(solved['solved_value'] - Decimal('.03')), Decimal('1e-25'))
        self.assertLess(abs(solved['roundtrip_error']), Decimal('1e-24'))
        self.assert_parity('roe', model, {**controls, 'g': str(solved['solved_value'])})

    def test_reverse_solver_densifies_a_narrow_piecewise_cash_flow_interval(self):
        # Expansion only earns NOPAT for extra_capex > 0. The two terminal
        # cash-flow caps are both positive only at 20 < extra_capex < 20.2.
        model = dict(rows=[dict(ebit=-10, netReinvestment='-20.1')],
                     expansionRoic='.5', roic='.2', shares=1)
        controls = dict(wacc='.1', extra_capex='20.1875')
        for i in range(32):
            with self.assertRaises(ValueError):
                evaluate_archetype('capex', model, {**controls, 'extra_capex': i})
        target = evaluate_archetype('capex', model, controls)['value']
        evaluator = archetypes.EVALUATORS['capex']
        seen = []

        def record(model, c):
            seen.append(c['extra_capex'])
            return evaluator(model, c)

        with patch.dict(archetypes.EVALUATORS, capex=record):
            solved = reverse_solve('capex', model, controls, target_key='extra_capex', price=target, low=0, high=31)
        # Initial 32 and intermediate 125 probes all miss; the 497-point grid
        # finds the island. No probe is repeated across these three levels.
        self.assertEqual(len(set(seen[:497])), 497)
        self.assertTrue(all(x <= 20 or x >= Decimal('20.2') for x in seen[:125]))
        self.assertLess(abs(solved['solved_value'] - Decimal('20.1875')), Decimal('1e-25'))
        self.assertLess(abs(solved['roundtrip_error']), Decimal('1e-24'))
        self.assert_parity('capex', model, {**controls, 'extra_capex': str(solved['solved_value'])})

    def test_reverse_solver_reports_analytic_empty_intervals_without_probing(self):
        fcff = dict(rows=[dict(revenue=100, adjustableMargin=True, netReinvestment=15)], roic='.2', shares=1)
        roe = dict(bvps=10, terminalRoe='.04')
        capex = dict(rows=[dict(ebit=100, netReinvestment=40)], roic='.2', shares=1)
        epv = dict(midRevenue=100, shares=1)
        cases = [
            ('fcff', fcff, dict(wacc='.1', margin='.2'), 'g', '.1', '.2'),
            ('fcff', fcff, dict(g='.03', margin='.2'), 'rate', '-1', '.03'),
            ('fcff', fcff, dict(wacc='.1', margin='.2'), 'rev_scale', '-1', '0'),
            ('fcff', fcff, dict(wacc='.1'), 'margin', '0', '.1'),
            ('roe', roe, dict(roe='.14', ke='.055'), 'g', '.05', '10'),
            ('roe', roe, dict(roe='.14', ke='.055', g='.03'), 'terminalRoe', '0', '.02'),
            ('roe', roe, dict(roe='.14', ke='.055'), 'payoutRatio', '1.6', '2'),
            ('roe', roe, dict(roe='.14', ke='.055'), 'dilutionFactor', '-1', '0'),
            ('roe', roe, dict(roe='2', ke='.055'), 'payout_ratio', '1.5', '1.6'),
            ('capex', capex, dict(wacc='.1'), 'maint_capex', '61', '100'),
            ('epv', epv, dict(wacc='.1', mid_margin='.2'), 'maintenance', '21', '30'),
            ('epv', epv, dict(wacc='.1', mid_margin='.2'), 'cycle_years', '6', '10'),
        ]
        for kind, model, controls, key, low, high in cases:
            with self.subTest(kind=kind, key=key):
                with patch.dict(archetypes.EVALUATORS, {kind: Mock()}) as evaluators:
                    with self.assertRaisesRegex(ValueError, '按模型约束.*不存在可行区间.*解析裁剪后'):
                        reverse_solve(kind, model, controls, target_key=key, price=10, low=low, high=high)
                    evaluators[kind].assert_not_called()

    def test_reverse_solver_respects_shadowed_aliases(self):
        cases = [
            ('fcff', dict(rows=[dict(revenue=100, adjustableMargin=True)], roic='.2', shares=1),
             dict(wacc='.1', margin='.2'), 'rate', '1', '2'),
            ('roe', dict(bvps=10), dict(roe='.14', terminal_roe='.12', ke='.1'), 'terminalRoe', '-2', '-1'),
            ('roe', dict(bvps=10), dict(roe='.14', ke='.1', dilution_factor='.9'), 'dilutionFactor', '-2', '-1'),
            ('capex', dict(rows=[dict(ebit=100)], roic='.2', shares=1),
             dict(wacc='.1', maint_capex=0), 'maintenance', '200', '300'),
            ('epv', dict(midRevenue=100, shares=1), dict(wacc='.1', mid_margin='.2'), 'margin', '-2', '-1'),
        ]
        for kind, model, controls, key, low, high in cases:
            with self.subTest(kind=kind, key=key):
                target = evaluate_archetype(kind, model, controls)['value']
                with self.assertRaisesRegex(ValueError, 'cannot be identified'):
                    reverse_solve(kind, model, controls, target_key=key, price=target, low=low, high=high)

    def test_reverse_solver_preserves_core_only_rows_and_piecewise_cash_taxes(self):
        cases = [
            ('capex', dict(rows=[{}], roic='.2', shares=1),
             dict(wacc='.1', core_ebit=10), 'core_ebit', '0', '20', '10'),
            ('epv', dict(midRevenue=100, da=30, tax='.2', shares=1, taxLossRefund=False),
             dict(wacc='.1', mid_margin='-.05', maint_capex=20), 'mid_margin', '-.2', '.2', '-.05'),
        ]
        for kind, model, controls, key, low, high, expected in cases:
            with self.subTest(kind=kind):
                target = evaluate_archetype(kind, model, controls)['value']
                solved = reverse_solve(kind, model, controls, target_key=key, price=target, low=low, high=high)
                self.assertLess(abs(solved['solved_value'] - Decimal(expected)), Decimal('1e-25'))
                self.assertLess(abs(solved['roundtrip_error']), Decimal('1e-24'))

    def test_reverse_solver_cash_flow_clipping_preserves_decimal_rounding_envelope(self):
        # Regrouping (revenue * margin) * (1-tax) into a margin coefficient
        # differs by one ULP here. Final division-only outward rounding is not
        # enough: retain the forward-legal point with a cash-flow error envelope.
        model = dict(rows=[dict(revenue='11.9', adjustableMargin=True,
                                netReinvestment='3.21300000000000000000000000000000000000005')],
                     roic='.2', shares=1, tax='.7')
        x = Decimal('0.900000000000000000000000000000000000000013')
        controls = dict(wacc='.1', margin=x)
        self.assertGreater(evaluate_archetype('fcff', model, controls)['value'], 0)
        with localcontext(Context(prec=42)):
            low, high = archetypes._clip_reverse_interval('fcff', model, controls, 'margin', Decimal(0), x)
        self.assertLess(low, x)
        self.assertEqual(high, x)

    def test_reverse_solver_reports_actual_sample_count_and_clipped_interval(self):
        # Model-only invalidity is deliberately left to the forward validator.
        model = dict(rows=[dict(revenue=100, adjustableMargin=True, netReinvestment=15)], roic='.2', shares=0)
        controls = dict(wacc='.1')
        evaluator = archetypes.EVALUATORS['fcff']
        seen = []

        def record(model, c):
            seen.append(c['margin'])
            return evaluator(model, c)

        with patch.dict(archetypes.EVALUATORS, fcff=record):
            with self.assertRaises(ValueError) as raised:
                reverse_solve('fcff', model, controls, target_key='margin', price=50, low=-1, high=1)
        message = str(raised.exception)
        self.assertIn(f'解析裁剪后的区间 [{min(seen)}, {max(seen)}]', message)
        self.assertGreater(min(seen), Decimal('.149999999999999999999999999999'))
        self.assertLessEqual(min(seen), Decimal('.15'))
        self.assertIn('实际采样 497 个点均无可行估值', message)
        self.assertIn('这仅为采样探测结果', message)
        self.assertIn('可能是搜索区间过宽漏掉了极窄可行区，或该区间内确实无解', message)
        self.assertIn('建议缩小 [low, high] 后重试', message)
        self.assertEqual(len(seen), 497)
        self.assertEqual(len(set(seen)), 497)
        # Invalid fixed ROIC must remain a model-validation error, rather than
        # leaking Decimal division-by-zero out of analytic cash-flow clipping.
        with self.assertRaisesRegex(ValueError, '实际采样 497 个点均无可行估值'):
            reverse_solve('capex', dict(rows=[dict(ebit=100)], roic=0, shares=1),
                          dict(wacc='.1'), target_key='core_ebit', price=50, low=0, high=100)

    def test_reverse_solver_does_not_densify_an_ordinary_valid_interval(self):
        model = dict(bvps=10, terminalRoe='.12')
        controls = dict(roe='.14', ke='.10', g='.03')
        target = evaluate_archetype('roe', model, controls)['value']
        evaluator = archetypes.EVALUATORS['roe']
        with patch.dict(archetypes.EVALUATORS, roe=Mock(wraps=evaluator)) as evaluators:
            solved = reverse_solve('roe', model, controls, target_key='roe', price=target, low='.12', high='.16')
            self.assertEqual(evaluators['roe'].call_count, 32 + 130 + 1)
        self.assertLess(abs(solved['roundtrip_error']), Decimal('1e-24'))

    def test_loss_year_does_not_create_cash_tax_refund_when_disabled(self):
        model = dict(rows=[dict(ebit=-20), dict(ebit=40)], roic=.25, shares=1, tax=.20)
        controls = dict(wacc=.1)
        results = {}
        for refund in (True, False):
            results[refund], _ = self.assert_parity('capex', {**model, 'taxLossRefund': refund}, controls)
        self.assertEqual(results[True]['forecast'][0]['nopat'], -16)
        self.assertEqual(results[False]['forecast'][0]['nopat'], -20)

        model = dict(cycleRevenue=100, cycleMargin=-.2, midRevenue=100, tax=.2,
                     equityUnits=1, taxLossRefund=False, cycleMode='trough_to_mid')
        controls = dict(wacc=.1, mid_margin=.2, cycle_years=1)
        result, _ = self.assert_parity('epv', model, controls)
        self.assertEqual(result['cycle_nopat'], -20)
        self.assertEqual(result['mid_nopat'], 16)

        model = dict(rows=[dict(revenue=100, margin=-.2), dict(revenue=100, margin=.2)],
                     roic=.25, shares=1, tax=.20, taxLossRefund=False)
        result, _ = self.assert_parity('fcff', model, dict(wacc=.1, margin=.2))
        self.assertEqual(result['forecast'][0]['nopat'], -20)
        self.assert_invalid('fcff', {**model, 'taxLossRefund': 'false'}, dict(wacc=.1, margin=.2), 'taxLossRefund')

    def test_negative_equity_value_preserves_arithmetic_but_has_no_discount_or_first_line(self):
        model = dict(forecast=[dict(revenue=3.522, adjustableMargin=True)],
                     roic=.20, fixedBridge=-50, equityUnits=1)
        controls = dict(wacc=.10, margin=1, g=0)
        result, browser = self.assert_parity('fcff', model, controls)
        self.assertAlmostEqual(browser['value'], -14.78, places=9)
        priced = evaluate_archetype('fcff', model, controls, price=20)
        self.assertEqual(priced['value'], result['value'])
        self.assertEqual(priced['price_minus_value'].quantize(Decimal('.01')), Decimal('34.78'))
        self.assertIsNone(priced['discount'])
        self.assertIsNone(priced['personal_line_one'])

    def test_life_insurance_book_label(self):
        label = '期初每股内含价值（EVPS / BV+税后CSM）'
        _, browser = self.assert_parity(
            'roe', dict(bvps=12, roe=.15, bookLabel=label), dict(ke=.10, g=.03)
        )
        self.assertIn(label, dict(browser['detail']))

    def test_nonpositive_boundary_ignores_binary_rounding_residue(self):
        self.assert_invalid(
            'fcff', dict(rows=[dict(revenue=3, netReinvestment=.21, adjustableMargin=True)],
                         roic=.25, shares=1, tax=.30),
            dict(margin=.1, wacc=.1), '永续期自由现金流须为正',
        )
        self.assert_invalid(
            'capex', dict(rows=[dict(revenue=3, margin=.1, netReinvestment=.21)],
                          roic=.25, shares=1, tax=.30),
            dict(wacc=.1), '永续期自由现金流须为正',
        )
        self.assert_invalid(
            'epv', dict(midRevenue=3, shares=1, tax=.30),
            dict(mid_margin=.1, maint_capex=.21, wacc=.1), '跨周期常态所有者收益须为正',
        )

    def test_terminal_cap_diagnostics_without_fade(self):
        warning = ('终值已按末年现金流封顶：末年净再投资率 40.00%，理论稳态再投资率 20.00%，'
                   '隐含永续 ROIC 10.00%。请核实是否为永久维护开支，或配置 fadeYears 过渡期。')
        for kind in ('fcff', 'capex'):
            for fade in ({}, {'fadeYears': 0}):
                with self.subTest(kind=kind, fade=fade):
                    model, controls = self.cashflow_case(kind)
                    model.update(fade)
                    if kind == 'capex':
                        model['maintStartYear'] = 2
                        controls['maint_capex'] = 10
                    result, _ = self.assert_cashflow_parity(kind, model, controls)
                    self.assert_fade_cashflows(result, model, controls, 100, 40)
                    self.assertTrue(result['terminal_cap_triggered'])
                    self.assertEqual(result['theoretical_terminal_fcff'], Decimal('83.2'))
                    self.assertEqual(result['base_terminal_fcff'], Decimal('62.4'))
                    self.assertEqual(result['terminal_maint'], Decimal('10.4') if kind == 'capex' else 0)
                    self.assertEqual(result['implied_terminal_roic'], Decimal('.10'))
                    cap_warnings = [w for w in result['warnings'] if w.startswith('终值已按末年现金流封顶')]
                    self.assertEqual(cap_warnings, [warning])
                    self.assertGreater(result['terminal_pv_share'], Decimal('0.75'))
                    self.assertTrue(any(w.startswith('终值占比过高') for w in result['warnings']))
                    self.assertEqual(result['fade_forecast'], [])
                    self.assertEqual(result['fade_pv'], 0)

    def test_zero_growth_cap_has_no_implied_roic_and_warning_matches_exactly(self):
        warning = ('终值已按末年现金流封顶：末年净再投资率 40.00%，理论稳态再投资率 0.00%，'
                   '隐含永续 ROIC 无法计算。请核实是否为永久维护开支，或配置 fadeYears 过渡期。')
        for kind in ('fcff', 'capex'):
            with self.subTest(kind=kind):
                model, controls = self.cashflow_case(kind)
                controls['g'] = 0
                result, _ = self.assert_cashflow_parity(kind, model, controls)
                self.assertTrue(result['terminal_cap_triggered'])
                self.assertIsNone(result['implied_terminal_roic'])
                cap_warnings = [w for w in result['warnings'] if w.startswith('终值已按末年现金流封顶')]
                self.assertEqual(cap_warnings, [warning])
                self.assertGreater(result['terminal_pv_share'], Decimal('0.75'))
                self.assert_fade_cashflows(result, model, controls, 100, 40)

    def test_three_and_five_year_fade_stays_between_cap_and_uncapped_theory(self):
        for kind in ('fcff', 'capex'):
            model, controls = self.cashflow_case(kind)
            if kind == 'capex':
                model['maintStartYear'] = 2
                controls['maint_capex'] = 10
            capped, _ = self.assert_cashflow_parity(kind, model, controls)
            with localcontext(Context(prec=42)):
                theory_reference = (
                    capped['explicit_pv'] + capped['bridge']
                    + (capped['theoretical_terminal_fcff'] - capped['terminal_maint'])
                    / Decimal('.06') / Decimal('1.10') ** len(model['rows'])
                ) / Decimal('10') / Decimal('.8')
            values = {}
            for years in (3, 5):
                with self.subTest(kind=kind, fade_years=years):
                    fade_model = {**model, 'fadeYears': years}
                    result, _ = self.assert_cashflow_parity(kind, fade_model, controls)
                    self.assert_fade_cashflows(result, fade_model, controls, 100, 40)
                    self.assertFalse(result['terminal_cap_triggered'])
                    self.assertEqual(result['implied_terminal_roic'], Decimal('.20'))
                    self.assertFalse(any(w.startswith('终值已按末年现金流封顶') for w in result['warnings']))
                    self.assertEqual(result['forecast'], capped['forecast'])
                    self.assertGreater(result['value'], capped['value'])
                    self.assertLess(result['value'], theory_reference)
                    values[years] = result['value']
            self.assertGreater(values[3], values[5])

    def test_five_year_terminal_cap_and_fade(self):
        # Both model families receive the same illustrative operating and reinvestment paths.
        ebits, reinvestments = [90, 98, 107, 118, 130], [63, 56, 43, 32, 24]
        for kind in ('fcff', 'capex'):
            rows = [dict(ebit=ebit, netReinvestment=reinvest)
                    for ebit, reinvest in zip(ebits, reinvestments)]
            if kind == 'fcff':
                rows = [dict(revenue=row['ebit'], margin=1, netReinvestment=row['netReinvestment'])
                        for row in rows]
            model = dict(rows=rows, tax='.20', g='.03', roic='.20',
                         bridge='12', shares='4', fx='1.25')
            controls = dict(wacc='.095')
            controls.update(dict(margin=1) if kind == 'fcff'
                            else dict(core_ebit=90, maint_capex=0, extra_capex=0))
            capped, _ = self.assert_cashflow_parity(kind, model, controls)
            self.assertTrue(capped['terminal_cap_triggered'])
            self.assert_fade_cashflows(capped, model, controls, 104, 24)
            with localcontext(Context(prec=42)):
                reference = (capped['explicit_pv'] + capped['bridge']
                             + capped['theoretical_terminal_fcff'] / Decimal('.065')
                             / Decimal('1.095') ** 5) / Decimal('4') / Decimal('1.25')
            for years in (3, 5):
                with self.subTest(kind=kind, fade_years=years):
                    fade_model = {**model, 'fadeYears': years}
                    result, _ = self.assert_cashflow_parity(kind, fade_model, controls)
                    self.assert_fade_cashflows(result, fade_model, controls, 104, 24)
                    self.assertFalse(result['terminal_cap_triggered'])
                    self.assertFalse(any(w.startswith('终值已按末年现金流封顶') for w in result['warnings']))
                    self.assertGreater(result['value'], capped['value'])
                    self.assertLess(result['value'], reference)

    def test_configured_fade_is_inactive_without_excess_reinvestment(self):
        for kind in ('fcff', 'capex'):
            # Below, exactly at, zero, and negative reinvestment all select
            # theoretical terminal FCFF immediately. No gratuitous delay/lift.
            for reinvest, growth in ((10, '.04'), (20, '.04'), (0, '.04'), (-10, '.04'), (0, '0')):
                model, controls = self.cashflow_case(kind, reinvest)
                controls['g'] = growth
                if kind == 'capex':
                    model['maintStartYear'] = 2
                    controls['maint_capex'] = 10
                baseline, _ = self.assert_cashflow_parity(kind, model, controls)
                self.assertFalse(baseline['terminal_cap_triggered'])
                self.assertEqual(baseline['implied_terminal_roic'], Decimal('.20'))
                for years in (3, 5, 20):
                    with self.subTest(kind=kind, reinvest=reinvest, g=growth, fade_years=years):
                        fade_model = {**model, 'fadeYears': years}
                        result, _ = self.assert_cashflow_parity(kind, fade_model, controls)
                        self.assert_fade_cashflows(result, fade_model, controls, 100, reinvest)
                        self.assertEqual(result['fade_years'], years)
                        self.assertEqual(result['fade_forecast'], [])
                        self.assertEqual(result['fade_pv'], 0)
                        self.assertFalse(result['terminal_cap_triggered'])
                        self.assertEqual(result['implied_terminal_roic'], Decimal('.20'))
                        self.assertFalse(any(w.startswith('终值已按末年现金流封顶') for w in result['warnings']))
                        for field in ('value', 'terminal_fcff', 'terminal_pv', 'explicit_pv', 'forecast'):
                            self.assertEqual(result[field], baseline[field], field)

    def test_exact_reinvestment_boundary_is_not_misclassified_by_binary_rounding(self):
        for kind in ('fcff', 'capex'):
            for reinvest, growth, years in ((20, '.02', 0), (30, '.03', 3)):
                with self.subTest(kind=kind, reinvest=reinvest, fade_years=years):
                    model, controls = self.cashflow_case(kind, reinvest)
                    model.update(roic='.1', g=growth, fadeYears=years)
                    result, _ = self.assert_cashflow_parity(kind, model, controls)
                    self.assert_fade_cashflows(result, model, controls, 100, reinvest)
                    self.assertFalse(result['terminal_cap_triggered'])
                    self.assertFalse(any(w.startswith('终值已按末年现金流封顶') for w in result['warnings']))
                    self.assertEqual(result['fade_forecast'], [])
                    self.assertEqual(result['fade_pv'], 0)
                    self.assertEqual(result['implied_terminal_roic'], Decimal('.1'))

    def test_fade_years_validates_integer_range_and_rejects_boolean(self):
        for kind in ('fcff', 'capex'):
            model, controls = self.cashflow_case(kind)
            for invalid in (-1, '.5', 1.5, True, False, 21):
                with self.subTest(kind=kind, fade_years=invalid):
                    self.assert_invalid(kind, {**model, 'fadeYears': invalid}, controls, 'fadeYears')
            for valid in (None, 0, 1, 20):
                with self.subTest(kind=kind, fade_years=valid):
                    fade_model = {**model, 'fadeYears': valid}
                    result, _ = self.assert_cashflow_parity(kind, fade_model, controls)
                    self.assertEqual(result['fade_years'], valid or 0)
                    self.assert_fade_cashflows(result, fade_model, controls, 100, 40)

    def test_capex_fade_deducts_maintenance_once_and_uses_actual_terminal_exponent(self):
        for start in (2, 4):
            for years in (0, 3, 5):
                with self.subTest(maintenance_start=start, fade_years=years):
                    model, controls = self.cashflow_case('capex')
                    model.update(maintStartYear=start, fadeYears=years)
                    controls['maint_capex'] = 10
                    result, _ = self.assert_cashflow_parity('capex', model, controls)
                    self.assert_fade_cashflows(result, model, controls, 100, 40)
                    for year, row in enumerate(result['forecast'], 1):
                        maint = 10 if year >= start else 0
                        self.assertEqual(row['net_reinvestment'], model['rows'][year - 1]['netReinvestment'] + maint)
                        self.assertEqual(row['fcff'], row['nopat'] - row['net_reinvestment'])
                    with localcontext(Context(prec=42)):
                        expected_maint = Decimal(10) * Decimal('1.04') ** (years + (start <= 3))
                        self.assertEqual(result['terminal_maint'], expected_maint)
                        self.assertEqual(result['terminal_fcff'], result['base_terminal_fcff'] - expected_maint)
                        recovered_terminal = result['terminal_pv'] * Decimal('.06') * Decimal('1.10') ** (3 + years)
                        self.assertLess(abs(recovered_terminal - result['terminal_fcff']), Decimal('1e-30'))

    def test_fade_preserves_long_expansion_lag_terminal_runrate_adjustment(self):
        spec = FIXTURES['expansion']
        controls = {**spec['scenarios'][1]['controls'], 'maint_capex': 2}
        for years in (0, 3, 5):
            results = []
            for lag in (5, 7):
                with self.subTest(expansion_lag=lag, fade_years=years):
                    model = {**spec['model'], 'expansionRoic': '.25', 'expansionLag': lag, 'fadeYears': years}
                    result, _ = self.assert_cashflow_parity('capex', model, controls)
                    self.assertEqual(result['forecast'][-1]['nopat'], Decimal('112'))
                    # Expansion of 20 earns 25% only in the sustainable run rate:
                    # do not discard it, double-count it, or add an extra delay.
                    self.assert_fade_cashflows(result, model, controls, '117', 16)
                    results.append(result)
            self.assertEqual(results[0]['forecast'], results[1]['forecast'])
            self.assertEqual(results[0]['value'], results[1]['value'])

    def test_reverse_solver_keeps_negative_last_fcff_that_fade_heals(self):
        for kind in ('fcff', 'capex'):
            model = dict(roic='.2', g='.03', shares=1, fadeYears=3)
            controls = dict(wacc='.1')
            if kind == 'fcff':
                model['rows'] = [dict(revenue=100, adjustableMargin=True, netReinvestment=120)]
                controls['margin'] = 1
                key, low, high, expected = 'margin', Decimal('.8'), Decimal('1.1'), Decimal(1)
            else:
                model['rows'] = [dict(ebit=100, netReinvestment=120)]
                controls.update(core_ebit=100, maint_capex=10)
                key, low, high, expected = 'core_ebit', Decimal(80), Decimal(110), Decimal(100)
            with self.subTest(kind=kind):
                result, _ = self.assert_cashflow_parity(kind, model, controls)
                self.assertLess(result['forecast'][-1]['fcff'], 0)
                self.assertGreater(result['terminal_fcff'], 0)
                # The old affine last-FCFF>0 preclip would delete this entire
                # legal interval. F>0 must leave its nonlinear guards to probes.
                with localcontext(Context(prec=42)):
                    self.assertEqual(archetypes._clip_reverse_interval(kind, model, controls, key, low, high),
                                     (low, high))
                solved = reverse_solve(kind, model, controls, target_key=key,
                                       price=result['value'], low=low, high=high)
                self.assertLess(abs(solved['solved_value'] - expected), Decimal('1e-25'))
                self.assertLess(abs(solved['roundtrip_error']), Decimal('1e-24'))
                self.assert_cashflow_parity(kind, model, {**controls, key: str(solved['solved_value'])})
                self.assert_invalid(kind, {**model, 'fadeYears': 0}, controls, '永续期自由现金流须为正')

    def test_attribution_reconciles_including_fade_cashflows(self):
        for kind in ('fcff', 'capex'):
            model = dict(roic='.2', g='.03', shares=1, fadeYears=5)
            if kind == 'fcff':
                model['rows'] = [dict(revenue=100, adjustableMargin=True, netReinvestment=120)]
                low = dict(wacc='.10', margin='.8', rev_scale=1)
                high = dict(wacc='.09', margin='1.1', rev_scale='1.1')
            else:
                model['rows'] = [dict(ebit=100, netReinvestment=120)]
                low = dict(wacc='.10', core_ebit=80, maint_capex=5)
                high = dict(wacc='.09', core_ebit=110, maint_capex=10)
            with self.subTest(kind=kind), localcontext(Context(prec=42)):
                lower, _ = self.assert_cashflow_parity(kind, model, low)
                upper, _ = self.assert_cashflow_parity(kind, model, high)
                self.assertTrue(lower['fade_forecast'])
                self.assertTrue(upper['fade_forecast'])
                attribution = attribute_spread(kind, model, low, high)
                self.assertEqual(attribution['low_value'], lower['value'])
                self.assertEqual(attribution['high_value'], upper['value'])
                self.assertLess(abs(attribution['spread'] - (upper['value'] - lower['value'])), Decimal('1e-30'))
                contributions = sum((factor['per_share_contribution']
                                     for factor in attribution['factors'].values()), Decimal(0))
                self.assertLess(abs(contributions - attribution['spread']), Decimal('1e-24'))
                self.assertLess(abs(attribution['reconciled_sum'] - attribution['spread']), Decimal('1e-24'))

    def test_nonpositive_nopat_does_not_become_legal_merely_by_configuring_fade(self):
        for kind in ('fcff', 'capex'):
            for nopat in (0, -10):
                for years in (0, 3, 5):
                    model, controls = self.cashflow_case(kind, 0)
                    model['fadeYears'] = years
                    if kind == 'fcff':
                        model['rows'][-1]['revenue'] = nopat
                    else:
                        model['rows'][-1]['ebit'] = nopat
                    with self.subTest(kind=kind, nopat=nopat, fade_years=years):
                        self.assert_invalid(kind, model, controls, '永续期自由现金流须为正')

    def test_null_optional_models_match_browser_defaults(self):
        options = {
            'fcff': dict(rev_scale=None, scaleReinvestmentWithRev=None, taxLossRefund=None, fadeYears=None),
            'capex': dict(ebitMode=None, maintStartYear=None, expansionRoic=None, expansionLag=None,
                          taxLossRefund=None, fadeYears=None),
            'roe': dict(horizon=None, terminalRoe=None, payoutRatio=None, dilutionFactor=None),
            'epv': dict(cycleMode=None, cycleNwc=None, taxLossRefund=None),
        }
        for ticker in ('cash-flow', 'investing', 'bank', 'cyclical'):
            case = FIXTURES[ticker]
            kind = case['archetype']
            with self.subTest(archetype=kind):
                self.assert_parity(kind, {**case['model'], **options[kind]}, case['scenarios'][0]['controls'])

    def test_fcff_margin_mode_parallel_shift_parity_and_reverse_solve(self):
        # Ramp margins 26% -> 29% -> 31% -> 32% -> 32%, shifted by delta = 22% - 32% = -10%
        rows = [
            dict(revenue=100, margin='.26', netReinvestment=5),
            dict(revenue=110, margin='.29', netReinvestment=5),
            dict(revenue=120, margin='.31', netReinvestment=5),
            dict(revenue=130, margin='.32', netReinvestment=5),
            dict(revenue=140, margin='.32', netReinvestment=5, adjustableMargin=False),
        ]
        model = dict(rows=rows, tax='.20', roic='.20', g='.03', shares=10, fx=1,
                     margin='.32', marginMode='parallel_shift')
        controls = dict(margin='.22', wacc='.09', g='.03', liquid_credit=1)
        py_res, js_res = self.assert_parity('fcff', model, controls)
        # Rows 0..3 shift by -0.10 -> 0.16, 0.19, 0.21, 0.22; row 4 has adjustableMargin=False -> stays 0.32
        self.assertEqual(
            [row['margin'] for row in py_res['forecast']],
            [Decimal('0.16'), Decimal('0.19'), Decimal('0.21'), Decimal('0.22'), Decimal('0.32')],
        )
        # Verify flat mode ignores delta and keeps unflagged rows at original margin (with last row or adjustable)
        flat_model = {**model, 'marginMode': 'flat',
                      'rows': [dict(r, adjustableMargin=False) if i < 4 else {**r, 'adjustableMargin': True}
                               for i, r in enumerate(rows)]}
        flat_py, _ = self.assert_parity('fcff', flat_model, controls)
        self.assertEqual([row['margin'] for row in flat_py['forecast'][:4]],
                         [Decimal('.26'), Decimal('.29'), Decimal('.31'), Decimal('.32')])
        self.assertEqual(flat_py['forecast'][4]['margin'], Decimal('.22'))
        # Verify reverse_solve recovers margin and produces implied_anchors within < 1e-9
        solved = reverse_solve('fcff', model, dict(wacc='.09', g='.03', liquid_credit=1, margin='.32'),
                               target_key='margin', price=py_res['value'], low='.15', high='.40')
        self.assertLess(abs(solved['solved_value'] - Decimal('.22')), PARITY)
        self.assertLess(abs(solved['roundtrip_error']), PARITY)
        anchors = solved['implied_anchors']
        self.assertLess(abs(Decimal(anchors['y1_margin']) - Decimal('0.16')), PARITY)
        self.assertLess(abs(Decimal(anchors['y5_margin']) - Decimal('0.32')), PARITY)
        self.assertEqual(Decimal(anchors['y1_revenue']), Decimal('100'))
        self.assertEqual(Decimal(anchors['y5_revenue']), Decimal('140'))

        self.assert_invalid('fcff', {**model, 'marginMode': 'invalid'}, controls, 'marginMode')

    def test_sanity_warnings_thresholds_and_popmart_xiaomi_reproductions(self):
        # 1. Explicit incremental ROIC > 0.50 (Xiaomi-like optimistic EBIT jump vs low capex)
        xiaomi_like_model = dict(
            forecast=[
                dict(ebit=100, netReinvestment=20, adjustableEbit=True),
                dict(ebit=130, netReinvestment=20),
                dict(ebit=160, netReinvestment=20),
                dict(ebit=195, netReinvestment=20),
                dict(ebit=230, netReinvestment=20),
            ],
            tax='.15', roic='.25', shares=10, fx='.85582', fadeYears=0,
        )
        # NOPAT_5 - NOPAT_1 = (230 - 100)*0.85 = 110.5; sum(reinvest) = 100 -> incROIC = 1.105 > 0.50
        py_res, js_res = self.assert_parity('capex', xiaomi_like_model, dict(wacc='.10', g='.03', core_ebit=100))
        self.assertGreater(py_res['explicit_incremental_roic'], Decimal('0.50'))
        self.assertTrue(any('显式期隐含增量 ROIC 偏高' in w for w in py_res['warnings']))
        self.assertEqual(py_res['warnings'], js_res['warnings'])
        self.assertIn('增量 ROIC 体检提示', dict(js_res['detail']))
        # Raising sanityRoicCap above 1.11 silences only the ROIC warning
        quiet_roic, _ = self.assert_parity('capex', {**xiaomi_like_model, 'sanityRoicCap': '1.20'},
                                           dict(wacc='.10', g='.03', core_ebit=100))
        self.assertFalse(any('显式期隐含增量 ROIC 偏高' in w for w in quiet_roic['warnings']))

        # Exact 0.50 incremental ROIC boundary must stay silent
        boundary_model = dict(
            rows=[dict(ebit=100, netReinvestment=40), dict(ebit=150, netReinvestment=40)],
            tax='.20', roic='.25', shares=1,
        )
        # (150-100)*0.8 / 80 = 40 / 80 = 0.50 exactly
        b_res, _ = self.assert_parity('capex', boundary_model, dict(wacc='.10', g='.03', core_ebit=100))
        self.assertEqual(b_res['explicit_incremental_roic'], Decimal('0.50'))
        self.assertFalse(any('显式期隐含增量 ROIC 偏高' in w for w in b_res['warnings']))

        # 2. Terminal PV share > 0.75 vs <= 0.75
        high_tv_model = dict(
            rows=[dict(revenue=100, netReinvestment=10, margin='.20')],
            tax='.20', roic='.20', shares=1, fadeYears=0,
        )
        tv_high, tv_high_js = self.assert_parity('fcff', high_tv_model, dict(margin='.20', wacc='.08', g='.04'))
        self.assertGreater(tv_high['terminal_pv_share'], Decimal('0.75'))
        self.assertTrue(any('终值占比过高' in w for w in tv_high['warnings']))
        self.assertIn('终值占比体检提示', dict(tv_high_js['detail']))

        low_tv_model = dict(
            rows=[dict(revenue=100, netReinvestment=0, margin='.50') for _ in range(15)],
            tax='.20', roic='.20', shares=1,
        )
        tv_low, _ = self.assert_parity('fcff', low_tv_model, dict(margin='.50', wacc='.15', g='.00'))
        self.assertLessEqual(tv_low['terminal_pv_share'], Decimal('0.75'))
        self.assertEqual(tv_low['warnings'], [])

        # 3. Balance sheet >90 day stub period gap (Pop Mart-like dates: 2026-06-30 -> 2026-11-24 = 147 days)
        stub_model = {
            **high_tv_model,
            'balance_date': '2026-06-30',
            'valuation_as_of': '2026-11-24',
        }
        stub_py, stub_js = self.assert_parity('fcff', stub_model, dict(margin='.20', wacc='.08', g='.04'))
        self.assertTrue(any('147 天（超过 90 天）' in w for w in stub_py['warnings']))
        self.assertEqual(stub_py['warnings'], stub_js['warnings'])
        self.assertIn('跨期现金空窗提示', dict(stub_js['detail']))
        # Adding stub_period_fcf or shortening gap to <= 90 days silences warning
        stub_fixed, _ = self.assert_parity('fcff', {**stub_model, 'stub_period_fcf': '12.5'},
                                           dict(margin='.20', wacc='.08', g='.04'))
        self.assertFalse(any('跨期现金空窗' in w for w in stub_fixed['warnings']))
        exact_90, _ = self.assert_parity('fcff', {**high_tv_model, 'balance_date': '2026-06-30',
                                                  'valuation_as_of': '2026-09-28'},
                                         dict(margin='.20', wacc='.08', g='.04'))
        self.assertFalse(any('跨期现金空窗' in w for w in exact_90['warnings']))

    def test_reverse_solve_emits_y1_y5_implied_anchors_for_capex_and_fcff(self):
        capex_model = dict(
            rows=[
                dict(ebit=100, netReinvestment=20, adjustableEbit=True),
                dict(ebit=110, netReinvestment=20),
                dict(ebit=120, netReinvestment=20),
                dict(ebit=130, netReinvestment=20),
                dict(ebit=140, netReinvestment=20, adjustableEbit=True),
            ],
            tax='.20', roic='.20', shares=10, ebitMode='parallel_shift',
        )
        base_ctrl = dict(core_ebit=100, wacc='.10', g='.03', maint_capex=0)
        target_p = evaluate_archetype('capex', capex_model, dict(base_ctrl, core_ebit=120))['value']
        solved = reverse_solve('capex', capex_model, base_ctrl, target_key='core_ebit',
                               price=target_p, low=60, high=180)
        anchors = solved['implied_anchors']
        self.assertAlmostEqual(float(anchors['y1_ebit']), 120.0, places=9)
        self.assertAlmostEqual(float(anchors['y5_ebit']), 160.0, places=9)
        self.assertIn('Y1', anchors['summary'])
        self.assertIn('Y5', anchors['summary'])
