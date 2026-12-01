"""Offline gold-answer regression on frozen public filings (not an LLM QA score).

Raw XBRL/iXBRL is parsed by the same EdgarTools SDK used by market_data.py.
Only untagged MD&A text needs a scoped retrieval adapter here. Answers never
supply parser values. No network or project-specific absolute paths are used.
"""
from copy import deepcopy
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP, localcontext
from hashlib import sha256
from importlib.util import find_spec
import json
import os
from pathlib import Path
import re
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/berkshire-team/scripts'))
from capital_bridge_draft import scan
from evidence_gate import audit

FIXTURES = Path(__file__).resolve().parent / 'fixtures/financial_benchmark'
DATA = json.loads((FIXTURES / 'cases.json').read_text(encoding='utf-8'))
CASES = {row['id']: row for row in DATA['cases']}
MISSING_BENCHMARK_DEPENDENCIES = tuple(name for name in ('edgar', 'lxml') if find_spec(name) is None)


def text(node):
    return ' '.join(node.text_content().split())


def period(start, end):
    return f'{start}/{end}' if start else f'instant:{end}'


class FinancialBenchmarkFixtureChecks(unittest.TestCase):
    def test_fixture_hashes_and_closed_inventory(self):
        paths = {p.name for p in FIXTURES.iterdir() if p.is_file()} - {'cases.json', 'README.md'}
        self.assertEqual(paths, set(DATA['fixture_hashes']))
        for name, expected in DATA['fixture_hashes'].items():
            with self.subTest(file=name):
                self.assertEqual(sha256((FIXTURES/name).read_bytes()).hexdigest(), expected)
        self.assertEqual(len(CASES), 15)

    def test_accessions_and_note_locators(self):
        headers = json.loads((FIXTURES/'source-headers.json').read_text(encoding='utf-8'))
        expected = {'apple_annual': '0000320193-26-000026', 'apple_nine_months': '0000320193-26-000020',
                    'apple_debt': '0001140361-26-042798', 'alphabet_q3': '0001652044-26-000084',
                    'alphabet_q2': '0001652044-26-000071', 'mastercard_note3': '0001141391-26-000124',
                    'mastercard_mdna': '0001141391-26-000124'}
        self.assertEqual(set(expected), set(DATA['documents']))
        for key, accession in expected.items():
            with self.subTest(document=key):
                doc = DATA['documents'][key]
                self.assertEqual(doc['accession'], accession)
                self.assertIn('/'+accession.replace('-', '')+'/', doc['source'])
                self.assertEqual(sha256((FIXTURES/doc['path']).read_bytes()).hexdigest(), doc['sha256'])
                self.assertRegex(doc['original_sha256'], r'^[0-9a-f]{64}$')
                if key in headers:
                    self.assertEqual(re.search(r'ACCESSION NUMBER:\s*(\S+)', headers[key])[1], accession)
        self.assertIn('Note 15. Information about Segments and Geographic Areas', DATA['documents']['alphabet_q3']['section'])
        self.assertEqual(DATA['documents']['mastercard_note3']['section'], 'Note 3. Revenue')
        self.assertEqual(DATA['documents']['apple_debt']['form'], '8-K')

    def test_incomplete_debt_list_does_not_emit_partial_face_total(self):
        disclosure = (FIXTURES / DATA['documents']['apple_debt']['path']).read_text(encoding='utf-8')
        # Remove one tranche's currency marker without removing its prose.
        damaged = disclosure.replace('$1,000,000,000', 'EUR1,000,000,000', 1)
        self.assertNotEqual(disclosure, damaged)
        self.assertEqual([event for _, event in scan(damaged) if event], [])



@unittest.skipIf(MISSING_BENCHMARK_DEPENDENCIES,
                 'Requires optional benchmark dependencies: ' + ', '.join(MISSING_BENCHMARK_DEPENDENCIES))
class FinancialBenchmarkCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Includes imports: even taxonomy auto-fetches must fail this suite.
        cls.network = patch.object(socket.socket, 'connect', side_effect=AssertionError('offline benchmark: network forbidden'))
        cls.dns = patch.object(socket, 'getaddrinfo', side_effect=AssertionError('offline benchmark: DNS forbidden'))
        cls.network.start()
        cls.dns.start()
        cls.addClassCleanup(cls.network.stop)
        cls.addClassCleanup(cls.dns.stop)
        if not os.environ.get('EDGAR_LOCAL_DATA_DIR'):
            edgar_cache = tempfile.TemporaryDirectory()
            cls.addClassCleanup(edgar_cache.cleanup)
            env_patch = patch.dict(os.environ, {'EDGAR_LOCAL_DATA_DIR': edgar_cache.name})
            env_patch.start()
            cls.addClassCleanup(env_patch.stop)
        from edgar.xbrl.parsers import XBRLParser
        from edgar.documents.strategies.xbrl_extraction import XBRLExtractor
        from lxml import html
        anchors = json.loads((FIXTURES / 'source-anchors.json').read_text(encoding='utf-8'))
        cls.anchors = {key: {fact: text(html.fromstring(value)) if value.startswith('<html>') else ' '.join(value.split())
                             for fact,value in facts.items()} for key,facts in anchors.items()}
        cls.documents = {}
        for key, doc in DATA['documents'].items():
            content = (FIXTURES / doc['path']).read_bytes()
            if doc['path'].endswith('.xml'):
                parser = XBRLParser()
                parser.parse_instance_content(content.decode('utf-8'))
                table = html.fromstring((FIXTURES / doc['table']).read_bytes())
                cls.documents[key] = (parser, table)
            elif doc['path'].endswith('.htm'):
                tree = html.fromstring(content)
                cls.documents[key] = (XBRLExtractor(), tree)
            else:
                cls.documents[key] = content.decode('utf-8')

    def assert_locator(self, op):
        self.assertIn(op.get('fact_id','text'), self.anchors[op['document']], 'missing reviewed fact-to-heading binding')
        for part in op['table_locator'].split(';'):
            self.assertIn(part.strip().casefold(), self.anchors[op['document']][op.get('fact_id','text')].casefold(),
                          'cited note/table title absent from original source anchors')

    def operand(self, op):
        """Resolve an original fact and assert its label, context and dimensions."""
        doc = DATA['documents'][op['document']]
        self.assert_locator(op)
        if op['document'] == 'mastercard_mdna':
            _, tree = self.documents[op['document']]
            headings = [node for node in tree.iter('div') if text(node) == op['table_locator']]
            self.assertEqual(len(headings), 1, 'missing or ambiguous period heading')
            # Restrict to the following original paragraph; never choose the
            # first dollar number globally or use the nine-month distractor.
            paragraph = text(headings[0].getnext())
            self.assertIn('Net revenue from our payment network included', paragraph)
            match = re.search(r'\$([\d,]+) million of rebates and incentives', paragraph)
            self.assertIsNotNone(match)
            self.assertIn(op['original_label'], paragraph)
            window = re.fullmatch(r'For the (three|nine) months ended (.+):', text(headings[0]))
            self.assertIsNotNone(window)
            end = datetime.strptime(window[2], '%B %d, %Y').date()
            start = date(end.year, end.month - (2 if window[1] == 'three' else 8), 1)
            self.assertEqual((start.isoformat(), end.isoformat()), (op['period_start'], op['period_end']))
            return dict(value=Decimal(match[1].replace(',', '')) * Decimal(10)**6,
                        start=start.isoformat(), end=end.isoformat(), currency='USD', unit='USD')
        parser, tree = self.documents[op['document']]
        node, = tree.xpath('//*[@id=$identifier]', identifier=op['fact_id'])
        row = next(parent for parent in node.iterancestors() if parent.tag == 'tr')
        self.assertIn(op['original_label'], text(row))
        self.assertEqual(node.get('name'), op['concept'])
        self.assertEqual(node.get('contextref'), op['context_ref'])
        self.assertEqual(node.get('scale'), '6')
        self.assertEqual(node.get('unitref'), 'usd')
        if doc['path'].endswith('.xml'):
            matches = [fact for fact in parser.facts.values()
                       if fact.element_id == op['concept']
                       and fact.context_ref == op['context_ref']]
            fact, = matches
            self.assertEqual(fact.fact_id, op['fact_id'])
            ctx = parser.contexts[fact.context_ref]
            start, end = ctx.period.get('startDate'), ctx.period.get('endDate', ctx.period.get('instant'))
            self.assertEqual(ctx.dimensions, op['dimensions'])
            self.assertEqual(parser.units[fact.unit_ref]['measure'], 'iso4217:USD')
            self.assertEqual(ctx.entity['identifier'].lstrip('0'), doc['cik'])
            value = Decimal(fact.value)
        else:
            fact = parser.extract_fact(node)
            self.assertIsNotNone(fact)
            self.assertEqual(fact.concept, op['concept'])
            self.assertEqual(fact.context_ref, op['context_ref'])
            self.assertEqual(fact.unit, 'USD')
            ctx = fact.context
            start, end = ctx.get('start_date'), ctx.get('end_date', ctx.get('instant'))
            self.assertEqual(ctx.get('dimensions', {}), op['dimensions'])
            value = Decimal(fact.value)
        self.assertEqual((start, end), (op['period_start'], op['period_end']))
        # Independent check against the original displayed millions, including
        # payments presented as cash outflows but tagged as positive magnitude.
        display = Decimal(text(node).replace(',', '')) * Decimal(10)**int(node.get('scale'))
        self.assertEqual(value, display)
        return dict(value=value, start=start, end=end, currency='USD', unit='USD')

    def extract(self, case):
        if case['kind'] == 'debt':
            self.assert_locator(case['operands'][0])
            events = [event for _, event in scan(self.documents['apple_debt']) if event]
            event, = events
            self.assertEqual(event['event_type'], 'debt_issuance')
            self.assertEqual(len(event['tranches']), 7)
            self.assertEqual(event['unit'], 'dollar')
            self.assertEqual(event['amount_basis'], 'issued_principal_at_face')
            value = Decimal(event['amount'])
            start, end = event['from_date'], event['through_date']
        else:
            values = [self.operand(op) for op in case['operands']]
            first = values[0]
            start, end = first['start'], first['end']
            value = first['value']
            if case['kind'] == 'difference':
                second = values[1]
                self.assertEqual(first['start'], second['start'])
                self.assertLess(second['end'], first['end'])
                value -= second['value']
                start = (date.fromisoformat(second['end']) + timedelta(days=1)).isoformat()
            elif case['kind'] == 'rebate_rate':
                second = values[1]
                self.assertEqual((first['start'], first['end']), (second['start'], second['end']))
                with localcontext() as ctx:
                    ctx.prec = 40
                    value = (Decimal(100) * value / (value + second['value'])).quantize(Decimal('.000001'), rounding=ROUND_HALF_UP)
        return dict(value=str(value), period=period(start, end),
                    unit='percent' if case['kind'] == 'rebate_rate' else 'USD',
                    currency='N/A' if case['kind'] == 'rebate_rate' else 'USD')

    def ledger(self, identifier):
        case = CASES[identifier]
        actual = self.extract(case)
        expected = case['expected']
        doc = DATA['documents'][case['operands'][0]['document']]
        obs = dict(actual, metric=identifier, basis=expected['basis'], source=doc['source'],
                   locator='; '.join(op['table_locator'] + ' / ' + op['original_label'] for op in case['operands']),
                   accessed_at='2026-11-18T19:00:00+08:00', origin_group='issuer-sec', source_sha256=doc['sha256'])
        if case['kind'] in ('difference', 'rebate_rate'):
            obs['calculation'] = case['formula']
        claim = dict(id=identifier, label=case['question'], metric=identifier, unit=expected['unit'],
                     currency=expected['currency'], period=period(expected['period_start'], expected['period_end']),
                     basis=expected['basis'], reported_value=expected['value'], tolerance_pct='0',
                     kind='derived' if 'formula' in case else 'fact', observations=[obs])
        return dict(required_claims=[identifier], claims=[claim])

    def check_case(self, identifier):
        ledger = self.ledger(identifier)
        claim = ledger['claims'][0]
        self.assertEqual(Decimal(claim['observations'][0]['value']), Decimal(claim['reported_value']))
        result = audit(ledger)
        self.assertEqual(result['verdict'], 'PASS', result)
        self.assertEqual(result['pass_count'], 1)

    def test_unit_mismatch_is_incomplete(self):
        ledger = self.ledger('apple_operating_lease_liability')
        ledger['claims'][0]['observations'][0]['unit'] = 'thousand USD'
        result = audit(ledger)
        self.assertEqual(result['verdict'], 'INCOMPLETE', result)
        self.assertEqual(result['pass_count'], 0)
        self.assertTrue(any('unit not normalized' in r['reason'] for r in result['incomplete_items']))

    def test_thousand_vs_million_scale_error_is_fail(self):
        ledger = self.ledger('mastercard_q3_value_added_services')
        obs = ledger['claims'][0]['observations'][0]
        obs['value'] = str(Decimal(obs['value']) / 1000)
        result = audit(ledger)
        self.assertEqual(result['verdict'], 'FAIL', result)
        self.assertEqual(result['pass_count'], 0)

    def test_ytd_instead_of_quarter_is_incomplete_even_with_same_number(self):
        ledger = self.ledger('alphabet_q3_research_development')
        ledger['claims'][0]['observations'][0]['period'] = '2026-01-01/2026-09-30'
        result = audit(ledger)
        self.assertEqual(result['verdict'], 'INCOMPLETE', result)
        self.assertEqual(result['pass_count'], 0)
        self.assertTrue(any('period not normalized' in r['reason'] for r in result['incomplete_items']))

    def test_actual_ytd_fact_cannot_replace_quarter_answer(self):
        ledger = self.ledger('alphabet_q3_research_development')
        wrong = deepcopy(CASES['alphabet_q3_research_development']['operands'][0])
        wrong.update(fact_id='f-224', context_ref='c-1', period_start='2026-01-01')
        parsed = self.operand(wrong)
        ledger['claims'][0]['observations'][0].update(value=str(parsed['value']), period=period(parsed['start'], parsed['end']))
        result = audit(ledger)
        self.assertEqual(result['verdict'], 'FAIL', result)
        self.assertTrue(any('period not normalized' in r['reason'] for r in result['incomplete_items']))

    def test_currency_mismatch_is_incomplete(self):
        ledger = self.ledger('alphabet_9m_cash_capex')
        ledger['claims'][0]['observations'][0]['currency'] = 'HKD'
        self.assertEqual(audit(ledger)['verdict'], 'INCOMPLETE')

    def test_wrong_rebate_denominator_is_fail(self):
        ledger = self.ledger('mastercard_q3_rebate_rate')
        case = CASES['mastercard_q3_rebate_rate']
        rebates, network = [self.operand(op)['value'] for op in case['operands']]
        ledger['claims'][0]['observations'][0]['value'] = str(100 * rebates / network)
        self.assertEqual(audit(ledger)['verdict'], 'FAIL')

    def test_wrong_note_locator_is_rejected_before_gate(self):
        # Both a nonexistent note and a real table elsewhere in this same
        # filing must fail the reviewed fact -> heading binding.
        for wrong_label in ('Note 999. Wrong attachment', 'Consolidated Statements of Cash Flows'):
            with self.subTest(locator=wrong_label):
                wrong = deepcopy(CASES['alphabet_q3_cloud_operating_income']['operands'][0])
                wrong['table_locator'] = wrong_label
                with self.assertRaisesRegex(AssertionError, 'cited note/table title absent'):
                    self.operand(wrong)



# Fifteen separately discoverable cases, rather than counting subtests as tests.
def _case_test(identifier):
    def test(self):
        self.check_case(identifier)
    test.__doc__ = CASES[identifier]['question']
    return test


for _identifier in CASES:
    setattr(FinancialBenchmarkCases, 'test_gold_'+_identifier, _case_test(_identifier))


if __name__ == '__main__':
    unittest.main()
