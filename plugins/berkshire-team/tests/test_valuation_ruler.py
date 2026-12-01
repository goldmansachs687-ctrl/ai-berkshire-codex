import math
from html.parser import HTMLParser
from pathlib import Path
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/berkshire-team/scripts'
sys.path.insert(0, str(SCRIPTS))
from valuation_ruler import render_valuation_ruler


class RulerMarkup(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.chart = {}
        self.rows = []
        self.feed(markup)

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if 'data-valuation-ruler' in values:
            self.chart = values
        if 'data-vr-row' in values:
            self.rows.append(values)


class ValuationRulerTests(unittest.TestCase):
    def test_reference_rows_stand_alone_and_personal_value_is_initially_absent(self):
        markup = render_valuation_ruler([('收盘', 87.14), ('保守', 69.34), ('上端', 194.5)], unit='美元 / ADS')
        chart = RulerMarkup(markup)
        self.assertEqual((float(chart.chart['data-min']), float(chart.chart['data-max'])), (0, 200))
        self.assertEqual(chart.chart['data-panel-id'], 'personal-valuation')
        self.assertEqual([row['data-value'] for row in chart.rows], ['87.14', '69.34', '194.5', ''])
        self.assertIn('hidden', chart.rows[-1])
        self.assertIn('data-vr-personal', chart.rows[-1])
        for row in chart.rows[:-1]:
            self.assertNotIn('hidden', row)
            self.assertAlmostEqual(float(row['style'][9:-1]), float(row['data-value']) / 2)

    def test_negative_flat_and_invalid_values(self):
        for points in [[('收盘', 0.35), ('保守', -1.75)], [('收盘', 0)], [('保守', -2)]]:
            chart = RulerMarkup(render_valuation_ruler(points, unit='港元 / 股'))
            low, high = (float(chart.chart[k]) for k in ('data-min', 'data-max'))
            self.assertLess(low, high)
            for (_, value), row in zip(points, chart.rows):
                self.assertAlmostEqual(float(row['style'][9:-1]), 100 * (value - low) / (high - low))
        for invalid in ([], [('x', math.nan)], [('x', math.inf)]):
            with self.assertRaises(ValueError):
                render_valuation_ruler(invalid, unit='美元')
