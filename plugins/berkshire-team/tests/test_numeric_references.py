from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from make_delivery_examples import SCRIPTS
from delivery_model import calculate, pointer


class NumericReferences(unittest.TestCase):
    def test_long_decimal_literal_is_not_rounded_through_a_float(self):
        literal = '0.1234567890123456789012345678901234567'
        value, _ = calculate(literal, {})
        self.assertEqual(value, Decimal(literal))

    def test_sign_does_not_round_a_decimal_literal_or_input(self):
        literal = '0.123456789012345678901234567890123456789012345'
        for sign in ('+', '-'):
            with self.subTest(sign=sign):
                expected = Decimal(sign + literal)
                self.assertEqual(calculate(sign + literal, {})[0], expected)
                self.assertEqual(calculate(sign + 'amount', {'amount': Decimal(literal)})[0], expected)

    def test_model_json_numbers_preserve_all_decimal_digits(self):
        literal = '1.234567890123456789012345678901234567'
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root/'input.json').write_text('{"rate": '+literal+'}')
            self.assertEqual(pointer(root, {'file': 'input.json', 'pointer': '/rate'}), Decimal(literal))

    def test_array_indices_cannot_silently_choose_a_different_year(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root/'input.json').write_text('{"a/b": [40, 50], "x~2": 10, "-1": 20}')
            ref = {'file': 'input.json'}
            self.assertEqual(pointer(root, dict(ref, pointer='/a~1b/1')), 50)
            self.assertEqual(pointer(root, dict(ref, pointer='/-1')), 20)
            self.assertEqual(pointer(root, dict(ref, pointer='/x~02')), 10)
            for path in ('/a~1b/-1', '/a~1b/+1', '/a~1b/01', '/a~1b/ 1', '/a~1b/１', '/x~2'):
                with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'invalid numeric input/output'):
                    pointer(root, dict(ref, pointer=path))
