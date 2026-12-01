from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal, localcontext
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/berkshire-team/scripts'))
from valuation_methods import INPUT_FILE, OUTPUT_FILE, calculate, check_context, main, numeric_input_paths


def unavailable():
    return {'status': 'insufficient_evidence', 'reason': 'No matched forward estimates',
            'attempted_sources': ['Issuer filings and available consensus data']}


def comparable():
    dates = {'market_as_of': '2026-11-13', 'forecast_start': '2026-12-01',
             'forecast_end': '2027-11-30', 'basis': 'operating-lease-expensed'}
    peers = [
        {'id': symbol, 'currency': currency, **dates, 'enterprise_value': ev,
         'forward_metric': earnings, 'evidence_ids': [symbol]}
        for symbol, currency, ev, earnings in (
            ('P1', 'USD', '400', '40'), ('P2', 'EUR', '600', '40'))
    ]
    return {'status': 'ready', **dates, 'evidence_ids': ['target_estimate'], 'target_metric': '100', 'peers': peers}


def valuation_input():
    return {
        'schema_version': 1, 'run_id': 'case', 'as_of': '2026-11-15',
        'currency': 'USD', 'amount_unit': 'millions',
        'methods': {
            'owner_earnings_epv': {
                'status': 'ready', 'evidence_ids': ['normalization'],
                'normalized_nopat': '90', 'depreciation_amortization': '30',
                'maintenance_capex': '35', 'maintenance_lease_cost': '4',
                'maintenance_nwc_investment': '3', 'sbc_adjustment': '8', 'wacc': '0.10',
                'capital_bridge': '-100', 'shares': '20',
            },
            'sotp': {
                'status': 'ready', 'evidence_ids': ['bridge'],
                'expected_segment_ids': ['core', 'growth', 'venture'],
                'segments': [
                    {'id': identifier, 'valuation_basis': basis, 'enterprise_value': value, 'evidence_ids': [identifier]}
                    for identifier, basis, value in (
                        ('core', 'dcf', '500'), ('growth', 'comps', '300'), ('venture', 'scenario', '-20'))
                ],
                'unallocated_cost_pv': '80', 'capital_bridge': '-100', 'shares': '20',
            },
            'forward_comps': {
                'status': 'ready', 'evidence_ids': ['bridge'], 'target_id': 'ISSUER',
                'capital_bridge': '-100', 'shares': '20',
                'metrics': {'ev_ebit': comparable(), 'ev_fcff': unavailable()},
            },
        },
    }


class ValuationMethodsTests(unittest.TestCase):
    def test_supplemental_values_and_dispositions(self):
        methods = calculate(valuation_input())['methods']
        epv = methods['owner_earnings_epv']['values']
        self.assertEqual(epv['normalized_fcff'], '70')
        self.assertEqual(Decimal(epv['enterprise_value']), 700)
        self.assertEqual(Decimal(epv['per_share']), 30)
        sotp = methods['sotp']
        self.assertEqual(sotp['evidence_ids'], ['bridge', 'core', 'growth', 'venture'])
        self.assertEqual(Decimal(sotp['values']['segment_enterprise_value']), 780)
        self.assertEqual(Decimal(sotp['values']['per_share']), 30)
        metrics = methods['forward_comps']['values']['metrics']
        ebit = metrics['ev_ebit']['values']
        self.assertEqual(Decimal(ebit['median_multiple']), Decimal('12.5'))
        self.assertEqual(Decimal(ebit['per_share']), Decimal('57.5'))
        self.assertFalse(ebit['single_peer'])
        self.assertEqual(ebit['peer_count'], 2)
        self.assertEqual(metrics['ev_fcff']['status'], 'insufficient_evidence')
        self.assertEqual(metrics['ev_fcff']['attempted_sources'], unavailable()['attempted_sources'])

    def test_one_peer_and_two_valid_metrics_stay_distinguished(self):
        payload = valuation_input()
        metrics = payload['methods']['forward_comps']['metrics']
        metrics['ev_fcff'] = comparable()
        metrics['ev_fcff']['peers'] = metrics['ev_fcff']['peers'][:1]
        output = calculate(payload)['methods']['forward_comps']['values']['metrics']
        self.assertTrue(output['ev_fcff']['values']['single_peer'])
        self.assertEqual(output['ev_fcff']['values']['peer_count'], 1)
        self.assertFalse(output['ev_ebit']['values']['single_peer'])

    def test_reject_mismatched_peer_quote_date_period_basis_and_target(self):
        for key, value in (
            ('market_as_of', '2026-11-12'), ('forecast_start', '2026-12-02'),
            ('forecast_end', '2027-12-01'), ('basis', 'operating-lease-capitalized'),
            ('id', 'issuer'),
        ):
            with self.subTest(key=key):
                payload = valuation_input()
                payload['methods']['forward_comps']['metrics']['ev_ebit']['peers'][0][key] = value
                with self.assertRaisesRegex(ValueError, 'must match|duplicates'):
                    calculate(payload)

    def test_reject_missing_segment_or_bad_finance_input(self):
        payload = valuation_input()
        segments = payload['methods']['sotp']['segments']
        segments.pop()
        with self.assertRaisesRegex(ValueError, 'expected segment'):
            calculate(payload)
        payload = valuation_input()
        epv = payload['methods']['owner_earnings_epv']
        for key, value in (('wacc', '0'), ('shares', True), ('maintenance_capex', 'Infinity'),
                           ('normalized_nopat', '-10')):
            with self.subTest(key=key):
                original, epv[key] = epv[key], value
                with self.assertRaises(ValueError):
                    calculate(payload)
                epv[key] = original

    def test_every_method_needs_a_disposition_and_an_actual_attempt_record(self):
        payload = valuation_input()
        payload['methods']['owner_earnings_epv'] = unavailable()
        payload['methods']['sotp'] = {'status': 'not_applicable', 'evidence_ids': ['one_segment'],
                                     'reason': 'One economic operation with consolidated funding'}
        payload['methods']['forward_comps'] = unavailable()
        dispositions = calculate(payload)['methods']
        self.assertEqual(dispositions['sotp']['status'], 'not_applicable')
        self.assertNotIn('values', dispositions['sotp'])
        payload['methods']['forward_comps']['attempted_sources'] = []
        with self.assertRaisesRegex(ValueError, 'attempted_sources'):
            calculate(payload)
        del payload['methods']['sotp']
        with self.assertRaisesRegex(ValueError, 'missing sotp'):
            calculate(payload)

    def test_numeric_paths_cover_numerators_denominators_and_capital_bridge(self):
        methods = valuation_input()['methods']
        self.assertEqual(numeric_input_paths('sotp', methods['sotp']),
                         {'/unallocated_cost_pv', '/capital_bridge', '/shares',
                          '/segments/0/enterprise_value', '/segments/1/enterprise_value',
                          '/segments/2/enterprise_value'})
        self.assertEqual(numeric_input_paths('forward_comps', methods['forward_comps']),
                         {'/capital_bridge', '/shares', '/metrics/ev_ebit/target_metric',
                          '/metrics/ev_ebit/peers/0/enterprise_value', '/metrics/ev_ebit/peers/0/forward_metric',
                          '/metrics/ev_ebit/peers/1/enterprise_value', '/metrics/ev_ebit/peers/1/forward_metric'})
        self.assertIn('/sbc_adjustment', numeric_input_paths('owner_earnings_epv', methods['owner_earnings_epv']))
        self.assertEqual(numeric_input_paths('owner_earnings_epv', unavailable()), set())

    def test_uses_fixed_decimal_precision_and_exact_historical_clock(self):
        payload = valuation_input()
        payload['methods']['owner_earnings_epv']['wacc'] = Decimal('0.13')
        payload['evidence_cutoff'] = '2026-11-15T15:00:00+08:00'
        normal = calculate(payload)
        with localcontext() as context:
            context.prec = 5
            self.assertEqual(calculate(payload), normal)
        with self.assertRaisesRegex(ValueError, 'evidence_cutoff must match'):
            check_context(payload, {'run_id': 'case', 'as_of': '2026-11-15'})

    def test_cli_recomputes_and_will_not_overwrite_on_invalid_or_stale_inputs(self):
        with TemporaryDirectory() as directory, redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            root = Path(directory)
            state = {'run_id': 'case', 'as_of': '2026-11-15'}
            payload = valuation_input()
            (root / 'run.json').write_text(json.dumps(state), encoding='utf-8')
            input_path = root / INPUT_FILE
            input_path.write_text(json.dumps(payload), encoding='utf-8')
            self.assertEqual(main(['--run', directory]), 0)
            output_path = root / OUTPUT_FILE
            original = output_path.read_bytes()
            payload['methods']['owner_earnings_epv']['maintenance_capex'] = 45.5
            input_path.write_text(json.dumps(payload), encoding='utf-8')
            self.assertEqual(main(['--run', directory]), 0)
            updated = output_path.read_bytes()
            self.assertNotEqual(original, updated)
            payload['as_of'] = '2026-11-14'
            input_path.write_text(json.dumps(payload), encoding='utf-8')
            self.assertEqual(main(['--run', directory]), 1)
            self.assertEqual(output_path.read_bytes(), updated)

    def test_optional_archetype_methods_in_schema_v2(self):
        payload = valuation_input()
        payload['schema_version'] = 2
        payload['methods']['fcff_dcf'] = {'status': 'not_applicable', 'reason': 'Bank liability is operating funding', 'evidence_ids': ['bank']}
        payload['methods']['forward_pe'] = unavailable()
        payload['methods']['residual_income_roe'] = {
            'status': 'ready',
            'evidence_ids': ['bvps_fact'],
            'book_value_per_share': '40',
            'bv_haircut': '0.20',
            'roe': '0.12',
            'cost_of_equity': '0.10',
            'terminal_growth': '0.04',
            'horizon': 5,
        }
        payload['methods']['cycle_transition_epv'] = {
            'status': 'ready',
            'evidence_ids': ['cycle_fact'],
            'cycle_revenue': '300',
            'cycle_margin': '0.35',
            'cycle_years': '2',
            'mid_cycle_revenue': '240',
            'mid_cycle_margin': '0.15',
            'tax_rate': '0.25',
            'depreciation_amortization': '20',
            'maintenance_capex': '18',
            'normal_nwc': '2',
            'cycle_extra_capex': '5',
            'wacc': '0.10',
            'horizon': 5,
            'capital_bridge': '40',
            'shares': '10',
        }
        payload['methods']['capex_dual_engine'] = {
            'status': 'ready',
            'evidence_ids': ['capex_fact'],
            'forecast': [
                {'ebit': '70', 'net_reinvestment': '75'},
                {'ebit': '85', 'net_reinvestment': '60'},
                {'ebit': '101', 'net_reinvestment': '40'},
                {'ebit': '119', 'net_reinvestment': '33'},
                {'ebit': '130', 'net_reinvestment': '18'},
            ],
            'tax_rate': '0.20',
            'wacc': '0.095',
            'terminal_growth': '0.025',
            'incremental_roic': '0.18',
            'extra_terminal_maintenance_capex': '20',
            'capital_bridge': '23',
            'shares': '6',
        }
        out = calculate(payload)['methods']
        roe_vals = out['residual_income_roe']['values']
        self.assertAlmostEqual(float(roe_vals['per_share']), 32.0 * (0.12 - 0.04) / (0.10 - 0.04), places=9)
        self.assertIn('/book_value_per_share', numeric_input_paths('residual_income_roe', payload['methods']['residual_income_roe']))

        epv_vals = out['cycle_transition_epv']['values']
        windfall_pv = 46.75 / 1.10 + 46.75 / (1.10 ** 2)
        self.assertAlmostEqual(float(epv_vals['per_share']), 31.0 + windfall_pv / 10.0, places=9)
        self.assertIn('/cycle_extra_capex', numeric_input_paths('cycle_transition_epv', payload['methods']['cycle_transition_epv']))

        roe_entry = payload['methods']['residual_income_roe']
        roe_entry.update(roe='0.079', bv_haircut='0', terminal_growth='0.03', shares='10')
        for bridge, expected in (({}, 28), ({'capital_bridge': '20'}, 30),
                                 ({'capital_bridge_per_share': '2'}, 30)):
            roe_entry.pop('capital_bridge', None)
            roe_entry.update(bridge)
            result = calculate(payload)['methods']['residual_income_roe']['values']
            self.assertAlmostEqual(float(result['per_share']), expected)
            self.assertAlmostEqual(float(result['implied_pb_reported']), expected / 40)
        roe_entry['capital_bridge'] = '20'
        with self.assertRaisesRegex(ValueError, 'cannot accompany'):
            calculate(payload)
        roe_entry.pop('capital_bridge_per_share')
        roe_entry.pop('shares')
        with self.assertRaisesRegex(ValueError, 'requires shares'):
            calculate(payload)
        roe_entry.pop('capital_bridge')
        payload['methods']['cycle_transition_epv']['terminal_growth'] = '0.03'
        with self.assertRaisesRegex(ValueError, 'zero terminal_growth'):
            calculate(payload)

        capex_vals = out['capex_dual_engine']['values']
        self.assertAlmostEqual(float(capex_vals['per_share']) / 1.25, 101.29730300341202, places=9)
        self.assertIn('/extra_terminal_maintenance_capex', numeric_input_paths('capex_dual_engine', payload['methods']['capex_dual_engine']))

    def test_archetype_methods_share_capital_bridge_and_currency_contract(self):
        from valuation_archetypes import evaluate_archetype

        payload = valuation_input()
        payload.update(schema_version=2, archetype='roe')
        ready = {'status': 'ready', 'evidence_ids': ['assumptions']}
        bridge = dict(cash_exposure='100', liquid_credit='.6', capital_bridge='-10', shares='10', fx='.5')
        entries = {
            'residual_income_roe': dict(book_value_per_share='20', bv_haircut='.05', roe='-.02',
                                        terminal_roe='.12', cost_of_equity='.1', terminal_growth='.03',
                                        horizon=5, payout_ratio='1.1', dilution_factor='.9'),
            'cycle_transition_epv': dict(cycle_revenue='80', cycle_margin='-.1', cycle_years='1.5',
                                         mid_cycle_revenue='100', mid_cycle_margin='.2', tax_rate='.2',
                                         depreciation_amortization='10', maintenance_capex='10', normal_nwc='1',
                                         wacc='.1', horizon=5, cycle_extra_capex='-4', cycle_nwc='-1',
                                         wacc_basis='nominal', cycle_mode='trough_to_mid',
                                         reproduction_value_per_share='30'),
            'capex_dual_engine': dict(forecast=[dict(ebit='40', net_reinvestment='10'),
                                               dict(ebit='50', net_reinvestment='5')],
                                      tax_rate='.2', wacc='.1', terminal_growth='.03', incremental_roic='.25',
                                      extra_terminal_maintenance_capex='5', core_ebit='35',
                                      ebit_mode='parallel_shift', maint_start_year=2, extra_capex='5',
                                      expansion_roic='.2', expansion_lag=3),
        }
        payload['methods'].update(fcff_dcf=unavailable(), forward_pe=unavailable(),
                                  **{name: {**ready, **entry, **bridge} for name, entry in entries.items()})
        result = calculate(payload)
        self.assertEqual(result['archetype'], 'roe')
        methods = result['methods']
        panel_bridge = dict(cashExposure=100, liquid_credit=.6, fixedBridge=-10, equityUnits=10, fx=.5)
        expected = {
            'residual_income_roe': evaluate_archetype(
                'roe', dict(panel_bridge, bvps=20, horizon=5, payoutRatio=1.1, dilutionFactor=.9),
                dict(roe=-.02, terminal_roe=.12, bv_haircut=.05, ke=.1, g=.03)),
            'cycle_transition_epv': evaluate_archetype(
                'epv', dict(panel_bridge, cycleRevenue=80, cycleMargin=-.1, midRevenue=100, tax=.2,
                            da=10, normalNwc=1, horizon=5, cycleExtraCapex=-4, cycleNwc=-1,
                            waccBasis='nominal', cycleMode='trough_to_mid', reproductionValuePerShare=30),
                dict(mid_margin=.2, cycle_years=1.5, maint_capex=10, wacc=.1)),
            'capex_dual_engine': evaluate_archetype(
                'capex', dict(panel_bridge, forecast=entries['capex_dual_engine']['forecast'], tax=.2,
                              roic=.25, ebitMode='parallel_shift', maintStartYear=2,
                              expansionRoic=.2, expansionLag=3),
                dict(wacc=.1, g=.03, core_ebit=35, extra_capex=5, maint_capex=5)),
        }
        for name, calculation in expected.items():
            with self.subTest(name=name):
                self.assertEqual(Decimal(methods[name]['values']['per_share']), calculation['value'])
                entry = payload['methods'][name]
                self.assertTrue({'/cash_exposure', '/liquid_credit', '/fx'} <= numeric_input_paths(name, entry))
                for field, value in (('liquid_credit', '-.01'), ('liquid_credit', '1.01'), ('fx', '0')):
                    original = entry[field]
                    entry[field] = value
                    with self.assertRaises(ValueError):
                        calculate(payload)
                    entry[field] = original
        epv = methods['cycle_transition_epv']['values']
        self.assertIn('名义折现率配零增长', epv['warnings'][0])
        self.assertEqual(epv['epv_to_reproduction'], str(expected['cycle_transition_epv']['epv_to_reproduction']))
        for name in ('capex_dual_engine', 'cycle_transition_epv'):
            payload['methods'][name].pop('capital_bridge')
        self.assertEqual(calculate(payload)['methods']['cycle_transition_epv']['status'], 'computed')

    def test_bank_pb_uses_peer_prices_and_book_values_in_each_peer_currency(self):
        from delivery_gate import method_input_dimensions

        payload = valuation_input()
        entry = payload['methods']['forward_comps']
        pb = comparable()
        del pb['target_metric']
        pb['book_value_per_share'] = '30'
        for peer, price, book in zip(pb['peers'], ('100', '80'), ('50', '20')):
            del peer['enterprise_value'], peer['forward_metric']
            peer.update(price=price, book_value_per_share=book)
        pb['peers'][0]['roe'] = '-.05'
        entry['metrics'] = {'pb': pb}
        result = calculate(payload)['methods']['forward_comps']['values']['metrics']['pb']['values']
        self.assertEqual(Decimal(result['median_multiple']), 3)
        self.assertEqual(Decimal(result['per_share']), 90)
        self.assertEqual(Decimal(result['peer_multiples'][0]['roe']), Decimal('-.05'))
        self.assertIn('/metrics/pb/peers/0/roe', numeric_input_paths('forward_comps', entry))
        self.assertEqual(method_input_dimensions(payload, entry, '/metrics/pb/peers/1/price')[0], {'EUR'})
        self.assertIn('per share', method_input_dimensions(payload, entry, '/metrics/pb/book_value_per_share')[1])
        pb['peers'][1]['book_value_per_share'] = '0'
        with self.assertRaisesRegex(ValueError, 'book_value_per_share must be positive'):
            calculate(payload)

    def test_archetype_requires_its_computed_main_method_in_delivery_gate(self):
        from delivery_gate import check_valuation_methods

        with TemporaryDirectory() as directory:
            root = Path(directory)
            payload = valuation_input()
            payload.update(schema_version=2, run_id=root.name)
            payload['methods'].update(fcff_dcf=unavailable(), forward_pe=unavailable(),
                                      residual_income_roe=unavailable())
            for kind, primary in (('fcff', 'fcff_dcf'), ('capex', 'capex_dual_engine'),
                                  ('roe', 'residual_income_roe'), ('epv', 'cycle_transition_epv')):
                payload['archetype'] = kind
                (root / INPUT_FILE).write_text(json.dumps(payload))
                (root / OUTPUT_FILE).write_text(json.dumps(calculate(payload)))
                with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, f'requires computed {primary}'):
                    check_valuation_methods(root, {'as_of': payload['as_of']}, {}, set())
            del payload['archetype']
            self.assertNotIn('archetype', calculate(payload))
            with self.assertRaisesRegex(ValueError, 'archetype requires'):
                calculate({**payload, 'archetype': 'invalid'})
            with self.assertRaisesRegex(ValueError, 'archetype requires'):
                calculate({**payload, 'schema_version': 1, 'archetype': 'roe'})

    def test_named_delivery_checks_honor_extended_bridge(self):
        from delivery_model import archetype_valuation_value
        from valuation_archetypes import evaluate_archetype

        epv = dict(normalized_owner_earnings='20', wacc='.1', cash_exposure='100', liquid_credit='.5',
                   capital_bridge='-10', shares='10', fx='.5')
        self.assertEqual(archetype_valuation_value({k: Decimal(v) for k, v in epv.items()},
                                                  'zero_growth_epv'), Decimal(48))
        roe = dict(bvps='20', bv_haircut='.05', roe='-.02', ke='.10', g='.03', terminal_roe='.12',
                   horizon='5', payout_ratio='1.1', dilution_factor='.9', cash_exposure='100',
                   liquid_credit='.5', capital_bridge='-10', shares='10', fx='.5')
        controls = {k: roe[k] for k in ('roe', 'bv_haircut', 'ke', 'g', 'terminal_roe', 'payout_ratio',
                                         'dilution_factor', 'liquid_credit')}
        model = dict(bvps='20', horizon=5, shares='10', cashExposure='100', fixedBridge='-10', fx='.5')
        expected = evaluate_archetype('roe', model, controls)['value']
        self.assertEqual(archetype_valuation_value({k: Decimal(v) for k, v in roe.items()},
                                                  'residual_income_equity'), expected)

    def test_epv_reproduction_evidence_uses_the_quote_currency(self):
        from delivery_gate import method_input_dimensions

        payload = valuation_input()
        payload.update(schema_version=2, quote_currency='HKD', currency='CNY')
        payload['methods'].update(fcff_dcf=unavailable(), forward_pe=unavailable(), cycle_transition_epv={
            'status': 'ready', 'evidence_ids': ['normalized'],
            'cycle_revenue': '100', 'cycle_margin': '-.2', 'cycle_years': '1.5',
            'mid_cycle_revenue': '100', 'mid_cycle_margin': '.2', 'tax_rate': '.2',
            'depreciation_amortization': '10', 'maintenance_capex': '10', 'normal_nwc': '0',
            'wacc': '.1', 'horizon': 5, 'shares': '10', 'fx': '.85',
            'reproduction_value_per_share': '20', 'tax_loss_refund': False,
        })
        cycle = payload['methods']['cycle_transition_epv']
        result = calculate(payload)['methods']['cycle_transition_epv']['values']
        self.assertEqual(result['per_share_currency'], 'HKD')
        self.assertEqual(Decimal(result['cycle_fcff']), -20)
        self.assertEqual(method_input_dimensions(payload, cycle, '/reproduction_value_per_share')[0], {'HKD'})
        self.assertEqual(method_input_dimensions(payload, cycle, '/maintenance_capex')[0], {'CNY'})
        self.assertNotIn('/tax_loss_refund', numeric_input_paths('cycle_transition_epv', cycle))
        cycle.pop('fx')
        with self.assertRaisesRegex(ValueError, 'fx is required'):
            calculate(payload)

    def test_unified_currency_schema_sotp_warnings_and_stub_gap_warnings(self):
        payload = valuation_input()
        payload.update(
            schema_version=2,
            archetype='capex',
            currency='CNY',
            quote_currency='HKD',
            fx='0.8',
            balance_date='2026-06-30',
            valuation_as_of='2026-11-24',
        )
        payload['methods']['fcff_dcf'] = {
            'status': 'ready', 'evidence_ids': ['normalization'],
            'forecast': [{'nopat': '100', 'net_reinvestment': '20'}],
            'wacc': '0.10',
            'terminal': {'next_year_nopat': '104', 'growth': '0.03', 'incremental_roic': '0.20'},
            'non_operating_assets': '0', 'non_equity_claims': '0', 'shares': '20',
        }
        payload['methods']['forward_pe'] = {
            'status': 'ready', 'evidence_ids': ['target_estimate'], 'target_id': 'ISSUER',
            'market_as_of': '2026-11-15', 'forecast_start': '2027-01-01',
            'forecast_end': '2027-12-31', 'basis': 'non-gaap',
            'normalized_net_income_to_common': '80', 'diluted_shares': '20',
            'peers': [{
                'id': 'P1', 'market_as_of': '2026-11-15', 'forecast_start': '2027-01-01',
                'forecast_end': '2027-12-31', 'basis': 'non-gaap', 'currency': 'HKD',
                'price': '40', 'forward_eps': '4', 'evidence_ids': ['target_estimate'],
            }],
        }
        payload['methods']['capex_dual_engine'] = {
            'status': 'ready', 'evidence_ids': ['normalization'],
            'forecast': [
                {'ebit': '100', 'net_reinvestment': '20'},
                {'ebit': '200', 'net_reinvestment': '20'},
            ],
            'tax_rate': '0.20', 'wacc': '0.10', 'terminal_growth': '0.03',
            'incremental_roic': '0.20', 'extra_terminal_maintenance_capex': '0',
            'shares': '20', 'fx': '0.8',
        }

        out = calculate(payload)
        methods = out['methods']
        with localcontext() as ctx:
            ctx.prec = 42
            for name in ('fcff_dcf', 'owner_earnings_epv', 'sotp', 'forward_pe'):
                vals = methods[name]['values']
                self.assertEqual(vals['per_share_currency'], 'CNY')
                self.assertEqual(Decimal(vals['per_share_report_ccy']), Decimal(vals['per_share']))
                self.assertEqual(Decimal(vals['per_share_quote_ccy']), Decimal(vals['per_share']) / Decimal('0.8'))
            ev_ebit = methods['forward_comps']['values']['metrics']['ev_ebit']['values']
            self.assertEqual(ev_ebit['per_share_currency'], 'CNY')
            self.assertEqual(Decimal(ev_ebit['per_share_quote_ccy']), Decimal(ev_ebit['per_share']) / Decimal('0.8'))

        capex_vals = methods['capex_dual_engine']['values']
        self.assertEqual(capex_vals['per_share_currency'], 'HKD')
        self.assertEqual(Decimal(capex_vals['per_share_quote_ccy']), Decimal(capex_vals['per_share']))
        self.assertAlmostEqual(
            float(Decimal(capex_vals['per_share_report_ccy']) / Decimal('0.8')),
            float(capex_vals['per_share']),
            places=9,
        )

        # SOTP negative segment warning triggered for venture (-20)
        self.assertTrue(methods['sotp'].get('warnings'))
        self.assertIn('venture', methods['sotp']['warnings'][0])
        self.assertIn('-20', methods['sotp']['warnings'][0])
        # Top-level warnings consolidate stub period (>90d), SOTP negative EV, and incremental ROIC > 50%
        self.assertTrue(any('147 天（超过 90 天）' in w for w in out['warnings']))
        self.assertTrue(any('venture' in w for w in out['warnings']))
        self.assertTrue(any('显式期隐含增量 ROIC 偏高' in w for w in out['warnings']))

        # Providing stub_period_fcf clears the stub warning while keeping negative SOTP silent when fixed
        payload['stub_period_fcf'] = '5'
        for seg in payload['methods']['sotp']['segments']:
            if Decimal(seg['enterprise_value']) < 0:
                seg['enterprise_value'] = '10'
        out2 = calculate(payload)
        self.assertNotIn('warnings', out2['methods']['sotp'])
        self.assertFalse(any('跨期现金空窗' in w for w in out2.get('warnings', [])))

        # Legacy schema v1 payload keeps byte-compatible shape without new fields
        legacy = calculate(valuation_input())
        self.assertNotIn('warnings', legacy['methods']['sotp'])
        self.assertNotIn('per_share_report_ccy', legacy['methods']['sotp']['values'])
