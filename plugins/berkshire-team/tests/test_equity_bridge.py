from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from make_delivery_examples import save
from delivery_model import check_model

TERMINAL = 'reinvestment_terminal'
BRIDGE = 'fcff_equity_bridge'
FORECAST = 'fcff_forecast_pv'
TERMINAL_EXPRESSION = 'nopat * (1 - g / roic) / (wacc - g) / (1 + wacc) ** years'
BRIDGE_EXPRESSION = '(pv_explicit + pv_terminal + non_operating_assets - non_equity_claims) / shares'


def ref(file, pointer):
    return {'file': file, 'pointer': '/' + pointer}


def bridge_fixture(root, inputs, terminal_value, per_share, *, use_copied_terminal=False,
                   bridge_expression=BRIDGE_EXPRESSION, bridge_method=BRIDGE,
                   forecast_cash_flows=('150',), forecast_wacc=None):
    inputs = dict(inputs)
    explicit = inputs.pop('pv_explicit') if bridge_method == BRIDGE else None
    if bridge_method == BRIDGE:
        inputs.update({f'fcff_{year}': value for year, value in enumerate(forecast_cash_flows, 1)})
        if forecast_wacc is not None:
            inputs['forecast_wacc'] = forecast_wacc
    save(root, 'model-inputs.json', inputs)
    save(root, 'model-output.json', {'terminal': terminal_value, 'per_share': per_share, 'explicit': explicit})
    references = {key: ref('model-inputs.json', key) for key in inputs}
    terminal_variables = {key: references[key] for key in ('nopat', 'g', 'roic', 'wacc', 'years')}
    if 'runrate_fcff' in inputs:
        terminal_variables['runrate_fcff'] = references['runrate_fcff']
        terminal_method = 'capped_reinvestment_terminal'
        terminal_expression = TERMINAL_EXPRESSION.replace('nopat * (1 - g / roic)',
                                                           'min(nopat * (1 - g / roic), runrate_fcff)')
    else:
        terminal_method, terminal_expression = TERMINAL, TERMINAL_EXPRESSION
    terminal_output = ref('model-output.json', 'terminal')
    share_output = ref('model-output.json', 'per_share')
    bridge_variables = {key: references[key] for key in ('non_operating_assets', 'non_equity_claims', 'shares')}
    bridge_variables['pv_terminal'] = references['copied_terminal'] if use_copied_terminal else terminal_output
    terminal = dict(name='terminal', scenario='base', expression=terminal_expression, valuation_method=terminal_method,
                    variables=terminal_variables, expected=terminal_output)
    checks = [terminal]
    if bridge_method == BRIDGE:
        explicit_output = ref('model-output.json', 'explicit')
        names = [f'fcff_{year}' for year in range(1, len(forecast_cash_flows) + 1)]
        expression = ' + '.join(f'{name} / (1 + wacc) ** {year}' for year, name in enumerate(names, 1))
        variables = {name: references[name] for name in names}
        variables['wacc'] = references['forecast_wacc' if forecast_wacc is not None else 'wacc']
        checks.append(dict(name='explicit', scenario='base', expression=expression, variables=variables,
                           valuation_method=FORECAST, expected=explicit_output))
        bridge_variables['pv_explicit'] = explicit_output
    else:
        bridge_variables['pv_explicit'] = references['pv_explicit']
    bridge = dict(name='equity', scenario='base', expression=bridge_expression,
                  variables=bridge_variables, expected=share_output)
    if bridge_method is not None:
        bridge['valuation_method'] = bridge_method
    checks.append(bridge)
    manifest = dict(
        models=['model.py'], inputs=['model-inputs.json'], outputs=['model-output.json'],
        reproduce='Recompute the two declared checks',
        key_inputs=[dict(pointer, claim_id=key, rationale='Frozen fixture input')
                    for key, pointer in references.items()],
        checks=checks,
    )
    ledger = dict(required_claims=[], claims=[
        dict(id=key, kind='assumption', rationale='Frozen fixture input', reported_value=value)
        for key, value in inputs.items()
    ])
    return manifest, ledger, dict(share_output, valuation_method=BRIDGE)


class EquityBridge(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.values = dict(nopat='125', g='0.05', roic='0.25', wacc='0.25', years=1,
                           pv_explicit='120', non_operating_assets='50', non_equity_claims='70', shares='5')

    def test_named_check_uses_exact_recomputed_terminal_output(self):
        manifest, ledger, required = bridge_fixture(self.root, self.values, '400', '100')
        checks = check_model(self.root, manifest, ledger, set(), required_valuation_checks=[required])
        self.assertEqual(float(checks[-1]['recomputed']), 100)

    def test_bridge_does_not_amplify_rounding_of_verified_present_values(self):
        inputs = dict(self.values, nopat='0.125', shares='0.0001', pv_explicit='0.1200009',
                      non_operating_assets='0', non_equity_claims='0')
        manifest, ledger, required = bridge_fixture(
            self.root, inputs, '0.4000009', '5200.018', forecast_cash_flows=('0.15',),
        )
        with self.assertRaisesRegex(ValueError, 'recomputation mismatch: equity'):
            check_model(self.root, manifest, ledger, set(), required_valuation_checks=[required])
        save(self.root, 'model-output.json', {'terminal': '0.4000009', 'explicit': '0.1200009',
                                             'per_share': '5200'})
        checks = check_model(self.root, manifest, ledger, set(), required_valuation_checks=[required])
        self.assertEqual(float(checks[-1]['recomputed']), 5200)

    def test_stale_copied_terminal_can_pass_generic_check_but_fails_bridge(self):
        inputs = dict(self.values, copied_terminal='380')
        manifest, ledger, _ = bridge_fixture(
            self.root, inputs, '400', '96', use_copied_terminal=True, bridge_method=None
        )
        self.assertEqual(float(check_model(self.root, manifest, ledger, set())[-1]['recomputed']), 96)
        manifest, ledger, _ = bridge_fixture(
            self.root, inputs, '400', '96', use_copied_terminal=True
        )
        with self.assertRaisesRegex(ValueError, 'previously recomputed terminal output'):
            check_model(self.root, manifest, ledger, set())

    def test_debt_sign_cannot_be_reversed_even_when_arithmetic_agrees(self):
        expression = BRIDGE_EXPRESSION.replace('- non_equity_claims', '+ non_equity_claims')
        manifest, ledger, _ = bridge_fixture(self.root, self.values, '400', '128', bridge_expression=expression)
        with self.assertRaisesRegex(ValueError, 'equity bridge mismatch'):
            check_model(self.root, manifest, ledger, set())

    def test_generic_method_cannot_satisfy_an_explicit_bridge_requirement(self):
        inputs = dict(self.values, copied_terminal='400')
        manifest, ledger, required = bridge_fixture(
            self.root, inputs, '400', '100', use_copied_terminal=True, bridge_method=None
        )
        with self.assertRaisesRegex(ValueError, 'required valuation check missing'):
            check_model(self.root, manifest, ledger, set(), required_valuation_checks=[required])

    def test_uncertified_terminal_cannot_feed_the_bridge(self):
        manifest, ledger, _ = bridge_fixture(self.root, self.values, '400', '100')
        del manifest['checks'][0]['valuation_method']
        with self.assertRaisesRegex(ValueError, 'previously recomputed terminal output'):
            check_model(self.root, manifest, ledger, set())

    def test_bridge_rejects_zero_share_count(self):
        manifest, ledger, _ = bridge_fixture(self.root, dict(self.values, shares='0'), '400', '0')
        with self.assertRaisesRegex(ValueError, 'positive share count'):
            check_model(self.root, manifest, ledger, set())

    def test_bridge_cannot_take_terminal_from_another_scenario(self):
        manifest, ledger, _ = bridge_fixture(self.root, self.values, '400', '100')
        manifest['checks'][0]['scenario'] = 'bear'
        with self.assertRaisesRegex(ValueError, 'scenario does not match'):
            check_model(self.root, manifest, ledger, set())

    def test_bridge_requires_the_same_discount_rate(self):
        manifest, ledger, _ = bridge_fixture(
            self.root, self.values, '400', '100', forecast_cash_flows=('144',), forecast_wacc='0.20'
        )
        with self.assertRaisesRegex(ValueError, 'WACC and horizon must match'):
            check_model(self.root, manifest, ledger, set())

    def test_bridge_requires_the_same_horizon(self):
        manifest, ledger, _ = bridge_fixture(
            self.root, self.values, '400', '100', forecast_cash_flows=('0', '187.5')
        )
        with self.assertRaisesRegex(ValueError, 'WACC and horizon must match'):
            check_model(self.root, manifest, ledger, set())

    def test_forecast_detects_a_skipped_discount_period_with_matching_reported_value(self):
        manifest, ledger, _ = bridge_fixture(self.root, dict(self.values, pv_explicit='150'), '400', '106')
        manifest['checks'][1]['expression'] = 'fcff_1 + 0 * wacc'
        with self.assertRaisesRegex(ValueError, 'forecast cash flow mismatch'):
            check_model(self.root, manifest, ledger, set())

    def test_forecast_can_include_negative_cash_flow(self):
        values = dict(self.values, years=2, pv_explicit='120')
        manifest, ledger, _ = bridge_fixture(
            self.root, values, '320', '84', forecast_cash_flows=('-125', '343.75')
        )
        checks = check_model(self.root, manifest, ledger, set())
        self.assertEqual(float(checks[-1]['recomputed']), 84)
