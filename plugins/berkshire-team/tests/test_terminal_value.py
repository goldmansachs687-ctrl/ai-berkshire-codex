from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from make_delivery_examples import save
from delivery_model import check_model


TERMINAL_EXPRESSION = 'nopat * (1 - g / roic) / (wacc - g) / (1 + wacc) ** years'

CAPPED_EXPRESSION = 'min(nopat * (1 - g / roic), runrate_fcff) / (wacc - g) / (1 + wacc) ** years'


def terminal_check(root, values, output, expression=TERMINAL_EXPRESSION, method='reinvestment_terminal', **contract):
    save(root, 'inputs.json', values)
    save(root, 'outputs.json', {'pv': output})
    references = {key: {'file': 'inputs.json', 'pointer': '/' + key} for key in values}
    ledger = {
        'claims': [dict(id=key, kind='assumption', reported_value=value,
                        rationale='Test case input') for key, value in values.items()],
        'required_claims': [],
    }
    manifest = {
        'models': ['model.py'], 'inputs': ['inputs.json'], 'outputs': ['outputs.json'],
        'reproduce': 'Recompute the supplied terminal value',
        'key_inputs': [dict(ref, claim_id=key, rationale='Test case input')
                       for key, ref in references.items()],
        'checks': [dict(name='pv of terminal value', expression=expression,
                        variables=references, expected={'file': 'outputs.json', 'pointer': '/pv'})],
    }
    if method is not None:
        manifest['checks'][0]['valuation_method'] = method
    return check_model(root, manifest, ledger, set(), **contract)[0]


class TerminalValueCheck(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.values = dict(nopat='125', g='0.05', roic='0.25', wacc='0.25', years=1)

    def test_coherent_terminal_value_passes(self):
        result = terminal_check(self.root, self.values, '400')
        self.assertEqual(float(result['recomputed']), 400)

    def test_matching_arithmetic_can_still_misstate_terminal_cash(self):
        for factor, output in ((0, '500'), (2, '300')):
            expression = TERMINAL_EXPRESSION.replace('g / roic', f'{factor} * g / roic')
            with self.subTest(factor=factor):
                terminal_check(self.root, self.values, output, expression, method=None)
                with self.assertRaisesRegex(ValueError, 'terminal reinvestment'):
                    terminal_check(self.root, self.values, output, expression)

    def test_greater_growth_than_wacc_blocks_even_when_arithmetic_matches(self):
        values = dict(self.values, g='0.30', roic='0.50')
        with self.assertRaisesRegex(ValueError, 'WACC'):
            terminal_check(self.root, values, '-800')

    def test_reinvestment_above_earnings_blocks(self):
        values = dict(self.values, roic='0.025')
        with self.assertRaisesRegex(ValueError, 'ROIC'):
            terminal_check(self.root, values, '-500')

    def test_narrow_positive_spread_remains_valid(self):
        values = dict(self.values, g='0.24', roic='0.48')
        result = terminal_check(self.root, values, '5000')
        self.assertEqual(float(result['recomputed']), 5000)

    def test_unknown_declared_method_blocks(self):
        with self.assertRaisesRegex(ValueError, 'unknown valuation_method'):
            terminal_check(self.root, self.values, '400', method='misspelled')

    def test_contract_requires_method_for_the_exact_output(self):
        requirement = dict(file='outputs.json', pointer='/pv', valuation_method='reinvestment_terminal')
        for method in (None, 'reinvestment_terminal'):
            expected = requirement if method is None else dict(requirement, pointer='/unchecked')
            with self.subTest(method=method):
                with self.assertRaisesRegex(ValueError, 'required terminal check missing'):
                    terminal_check(self.root, self.values, '400', method=method,
                                   required_terminal_checks=[expected])
        result = terminal_check(self.root, self.values, '400', required_terminal_checks=[requirement])
        self.assertEqual(float(result['recomputed']), 400)

    def test_capped_method_chooses_lower_cash_flow_in_either_order(self):
        for cap, expected in (('60', '240'), ('110', '400')):
            with self.subTest(cap=cap):
                result = terminal_check(self.root, dict(self.values, runrate_fcff=cap), expected,
                                        CAPPED_EXPRESSION, method='capped_reinvestment_terminal')
                self.assertEqual(float(result['recomputed']), float(expected))

    def test_capped_method_rejects_wrong_branch_that_matches_reported_output(self):
        chooses_cap = CAPPED_EXPRESSION.replace(
            'min(nopat * (1 - g / roic), runrate_fcff)',
            '(runrate_fcff + 0 * nopat * (1 - g / roic))',
        )
        inputs = dict(self.values, runrate_fcff='110')
        terminal_check(self.root, inputs, '440', chooses_cap, method=None)
        with self.assertRaisesRegex(ValueError, 'terminal reinvestment mismatch'):
            terminal_check(self.root, inputs, '440', chooses_cap, method='capped_reinvestment_terminal')

    def test_capped_method_requires_nonnegative_cap(self):
        with self.assertRaisesRegex(ValueError, 'runrate_fcff must be nonnegative'):
            terminal_check(self.root, dict(self.values, runrate_fcff='-1'), '-4',
                           CAPPED_EXPRESSION, method='capped_reinvestment_terminal')
