from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/berkshire-team/scripts'))
from capital_bridge_draft import draft


class CapitalBridgeDraftTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = dict(file='issuer.txt', source='https://example.org/filing', currency='USD',
                           public_by='2026-10-30T00:00:00-04:00', availability_locator='Issuer release date')
        self.spec = dict(balance_sheet_date='2026-09-30', share_count_date='2026-10-10',
                         quote_at='2026-11-09T16:00:00-05:00',
                         evidence_cutoff='2026-11-10T23:59:59+08:00', filings=[self.source])
        self.filing = self.root / self.source['file']
        self.filing.write_text('(in millions, except per share data)\n'
                               'Dollar-value of shares repurchased October 1, 2026 through October 26, 2026 | $ | 648 |\n'
                               'As of October 26, 2026, the remaining authorization under share repurchase programs was $4.9 billion.\n'
                               'Issuer will pay a quarterly cash dividend of $0.25 per share on November 2, 2026.\n'
                               'Issuer completed the acquisition in October 2026.\n')

    def test_decisions_remain_unreviewed_and_duplicate_exports_are_skipped(self):
        self.spec['filings'].append(dict(self.source))
        result = draft(self.root, self.spec)
        self.assertEqual(result['status'], 'DRAFT')
        buyback, authorization, dividend = result['events']
        self.assertEqual((buyback['amount'], buyback['unit']), ('648', 'million'))
        self.assertEqual(buyback['treatment'], 'window_requires_reconciliation')
        self.assertEqual(buyback['evidence']['line'], 2)
        self.assertEqual(buyback['unit_line'], 1)
        self.assertEqual(authorization['treatment'], 'authorization_only')
        self.assertEqual(dividend['amount_basis'], 'announced_payment_rate')
        self.assertTrue(all(row['entry_status'] == 'unreviewed' for row in result['events']))
        self.assertEqual([row['line'] for row in result['unparsed_mentions']], [5])

    def test_requires_public_disclosure_by_cutoff_and_an_explicit_table_unit(self):
        self.source['public_by'] = '2026-11-11T00:00:00+08:00'
        with self.assertRaisesRegex(ValueError, 'public by'):
            draft(self.root, self.spec)
        self.source['public_by'] = '2026-10-30T00:00:00-04:00'
        lines = self.filing.read_text().splitlines()
        self.filing.write_text('\n'.join(lines[1:]))
        result = draft(self.root, self.spec)
        self.assertNotIn('repurchase', [row['event_type'] for row in result['events']])
        self.assertEqual(result['unparsed_mentions'][0]['line'], 1)

    def test_unrelated_table_header_cannot_supply_the_unit(self):
        lines = self.filing.read_text().splitlines()
        for separator in ('', '(in billions)', '| (in billions) |', '| ($ in thousands) |', '| USD in thousands |'):
            with self.subTest(separator=separator):
                self.filing.write_text('\n'.join([lines[0], separator, *lines[1:]]))
                result = draft(self.root, self.spec)
                self.assertNotIn('repurchase', [row['event_type'] for row in result['events']])

    def test_declared_dividend_uses_payable_date_and_wrapped_line_locator(self):
        self.filing.write_text("Issuer has declared a cash dividend of $0.27 per share of the Company’s common stock.\n"
                               "The dividend is payable on November 5, 2026, to holders of record November 2, 2026.\n")
        result = draft(self.root, self.spec)
        dividend, = result['events']
        self.assertEqual((dividend['amount'], dividend['through_date']), ('0.27', '2026-11-05'))
        self.assertEqual((dividend['evidence']['line'], dividend['evidence']['end_line']), (1, 2))
        self.assertFalse(result['unparsed_mentions'])

    def test_dividend_does_not_pair_across_paragraphs(self):
        self.filing.write_text("Issuer declared a cash dividend of $0.27 per share.\n\n"
                               "The dividend is payable on November 5, 2026.\n")
        result = draft(self.root, self.spec)
        self.assertFalse(result['events'])
        self.assertEqual([row['line'] for row in result['unparsed_mentions']], [1, 3])

    def test_completed_debt_sums_each_face_value_and_uses_issue_date(self):
        self.filing.write_text("On November 5, 2026, Issuer Inc.\n"
                               "consummated the issuance and sale of $500,000,000 aggregate principal amount of its "
                               "Floating Rate Notes due 2028 (the “Floating Notes”) and $750,000,000 aggregate "
                               "principal amount of its 4.650% Notes due 2029 (the “Notes”), pursuant to "
                               "an underwriting agreement dated November 2, 2026.\n")
        event, = draft(self.root, self.spec)['events']
        self.assertEqual(event['event_type'], 'debt_issuance')
        self.assertEqual((event['amount'], event['unit'], event['amount_basis']),
                         ('1250000000', 'dollar', 'issued_principal_at_face'))
        self.assertEqual(event['through_date'], '2026-11-05')
        self.assertEqual(event['treatment'], 'reconcile_debt_principal_and_net_proceeds')
        self.assertEqual(event['entry_status'], 'unreviewed')
        self.assertEqual((event['evidence']['line'], event['evidence']['end_line']), (1, 2))
        self.assertEqual([item['amount'] for item in event['tranches']], ['500000000', '750000000'])

    def test_proposed_or_partly_recognized_debt_does_not_emit_a_subtotal(self):
        for line in (
            "On November 5, 2026, Issuer expects to complete the issuance and sale of "
            "$500,000,000 aggregate principal amount of its Floating Rate Notes due 2028.",
            "On November 5, 2026, Issuer has not consummated the issuance and sale of "
            "$500,000,000 aggregate principal amount of its Floating Rate Notes due 2028.",
            "On November 5, 2026, Issuer completed the issuance and sale of "
            "$500,000,000 aggregate principal amount of its Floating Rate Notes due 2028 and "
            "€750,000,000 aggregate principal amount of its 4.650% Notes due 2029.",
            "On November 5, 2026, Issuer completed the issuance and sale of "
            "$500,000,000 aggregate principal amount of its Floating Rate Notes due 2028 and",
        ):
            with self.subTest(line=line):
                self.filing.write_text(line + '\n')
                result = draft(self.root, self.spec)
                self.assertFalse(result['events'])
                self.assertEqual([row['line'] for row in result['unparsed_mentions']], [1])

    def test_earlier_agreement_date_is_not_the_issuance_date(self):
        self.filing.write_text("On November 2, 2026, Issuer signed an underwriting agreement. "
                               "On November 5, 2026, Issuer Inc. (“Issuer”) consummated the issuance and sale of "
                               "$500,000,000 aggregate principal amount of its Floating Rate Notes due 2028.")
        event, = draft(self.root, self.spec)['events']
        self.assertEqual(event['through_date'], '2026-11-05')

    def test_negated_or_conditional_dividend_is_not_a_candidate(self):
        for text in (
            "The board has not declared a cash dividend of $0.27 per share. "
            "The dividend is payable on November 5, 2026, if declared.",
            "The board has declared a cash dividend of $0.27 per share. "
            "The dividend is payable on November 5, 2026, to shareholders of record subject to approval.",
            "If the board declared a cash dividend of $0.27 per share. "
            "The dividend is payable on November 5, 2026.",
        ):
            with self.subTest(text=text):
                self.filing.write_text(text)
                self.assertFalse(draft(self.root, self.spec)['events'])

    def test_completed_security_names_and_maturity_dates(self):
        cases = (
            ('Issuer closed its public offering of', '$24 million', '4.500% Senior Notes due 2030', '24000000'),
            ('Issuer issued and sold', '$500,000', '4.500% Notes due March 15, 2030', '500000'),
            ('Issuer closed an offering of', '$750,000', 'Convertible Senior Notes due 2030', '750000'),
            ('Issuer closed its offering of', '$71 million', 'Green Bonds due 2030', '71000000'),
            ('Issuer issued and sold', '$350,000', 'Sustainability-Linked Subordinated Debentures due 2050', '350000'),
        )
        for verb, principal, terms, expected in cases:
            with self.subTest(terms=terms):
                self.filing.write_text(f'On November 5, 2026, {verb} {principal} aggregate principal amount of {terms}.')
                event, = draft(self.root, self.spec)['events']
                self.assertEqual((event['amount'], event['through_date'], event['currency']),
                                 (expected, '2026-11-05', 'USD'))
                self.assertEqual(event['tranches'][0]['notes'], terms)

    def test_disclosed_aggregate_requires_complete_matching_list(self):
        opening = ('On November 5, 2026 (the “Closing Date”), Example Inc. (the “Company”) closed its '
                   'public offering (the “Offering”) of $3.50 million aggregate principal amount of senior notes, '
                   'consisting of $2 million aggregate principal amount of 4.60% Senior Notes due 2029 and ')
        tail = '$1.50 million aggregate principal amount of 5% Senior Notes due 2030.'
        for ending, expected in ((tail, ['3500000.00']), (tail.replace('1.50', '1.49'), []),
                                 (tail.replace('$', '€'), [])):
            with self.subTest(ending=ending):
                self.filing.write_text(opening + ending)
                self.assertEqual([e['amount'] for e in draft(self.root, self.spec)['events']], expected)

    def test_two_completed_offerings_in_one_paragraph_have_independent_currency_and_coverage(self):
        first = ('On November 5, 2026, Example closed its public offering of '
                 '$7 million aggregate principal amount of 4.200% Senior Notes due 2029.')
        second = (' In addition, on November 5, 2026, Example Finance plc, a U.K.-based wholly-owned subsidiary '
                  'of Example (“EF”) closed its public offering of €3 million aggregate principal amount of '
                  '3.850% Senior Notes due 2034, which are fully and unconditionally guaranteed by Example.')
        self.filing.write_text(first + second)
        result = draft(self.root, self.spec)
        self.assertEqual([(e['amount'], e['currency']) for e in result['events']], [('7000000', 'USD'), ('3000000', 'EUR')])
        self.assertFalse(result['unparsed_mentions'])
        self.filing.write_text(first + second.replace('Senior Notes', 'structured instruments'))
        result = draft(self.root, self.spec)
        self.assertEqual([e['currency'] for e in result['events']], ['USD'])
        self.assertEqual([row['line'] for row in result['unparsed_mentions']], [1])

    def test_malformed_or_conditional_issue_is_unresolved(self):
        for paragraph in (
            'On November 5, 2026 (if it closes), Example closed its public offering of $40 million aggregate principal amount of Senior Notes due 2030.',
            'On November 5, 2026, Example (if agreement becomes final) closed its public offering of $40 million aggregate principal amount of Senior Notes due 2030.',
            'On November 5, 2026, Example expected to confirm that it issued and sold $40 million aggregate principal amount of Senior Notes due 2030.',
            'On November 5, 2026, Example issued and sold $40 million aggregate principal amount of Senior Notes due November 40, 2030.',
            'On November 5, 2026, Example closed its public offering of $40 million aggregate principal amount of senior notes due 2030 (subject to government approval).',
            'On November 5, 2026, Example issued and sold $40 million aggregate principal amount of Senior Notes due 2030, pursuant to an agreement subject to approval.',
        ):
            with self.subTest(paragraph=paragraph):
                self.filing.write_text(paragraph)
                result = draft(self.root, self.spec)
                self.assertFalse(result['events'])
                self.assertEqual([row['line'] for row in result['unparsed_mentions']], [1])

    def test_board_approval_uses_the_payment_date_and_native_currency(self):
        for verb, marker, currency in (('approved', '$', 'USD'), ('authorized', 'HK$', 'HKD'),
                                       ('declared', 'RMB ', 'CNY'), ('approved', '€', 'EUR')):
            with self.subTest(currency=currency):
                self.source['currency'] = currency
                self.filing.write_text(
                    f"On October 29, 2026, the Company's Board of Directors {verb} a quarterly cash dividend "
                    f"of {marker}0.30 per common share, payable November 5, 2026, to holders of record November 2, 2026.")
                event, = draft(self.root, self.spec)['events']
                self.assertEqual((event['amount'], event['unit'], event['currency'], event['through_date']),
                                 ('0.30', 'per_share', currency, '2026-11-05'))
                self.assertEqual((event['amount_basis'], event['entry_status']), ('announced_payment_rate', 'unreviewed'))

    def test_ambiguous_unconfirmed_or_conditional_payment_is_not_a_dividend_candidate(self):
        for statement in (
            'The company refused to confirm whether it will pay a cash dividend of $0.15 per common share on November 5, 2026.',
            'The company will pay a cash dividend of $0.15 per common share on November 5, 20260.',
            'The company will pay a cash dividend of $0.15 per common share on November 5, 2026, if approved.',
            'The Board approved a cash dividend of $0.15 per share, payable November 5, 2026 subject to regulatory approval.',
            'The Board approved a cash dividend of $0.15 per share, payable November 5, 2026 provided that it is confirmed.',
        ):
            with self.subTest(statement=statement):
                self.filing.write_text(statement)
                self.assertFalse(draft(self.root, self.spec)['events'])
        self.source['currency'] = 'HKD'
        self.filing.write_text('The Board approved a quarterly dividend of $0.30 per share, payable on November 5, 2026.')
        self.assertFalse(draft(self.root, self.spec)['events'])

    def test_thousands_and_share_and_per_share_unit_headers(self):
        expected = (
            ('(In millions, except share and per share data)', '648'),
            ('Amounts in millions', '648'),
            ('(in thousands)', '0.648'),
            ('in thousands', '0.648'),
            ('Amounts in thousands', '0.648'),
        )
        for title, value in expected:
            with self.subTest(title=title):
                self.filing.write_text(title + '\n'
                                       'Dollar-value of shares repurchased October 1, 2026 through October 26, 2026 | $ | 648 |\n')
                event, = draft(self.root, self.spec)['events']
                self.assertEqual((event['amount'], event['unit'], event['unit_line']), (value, 'million', 1))
                if value == '0.648':
                    self.assertEqual((event['source_amount'], event['source_unit']), ('648', 'thousand'))

    def as_html(self, html):
        self.source['file'] = 'issuer.htm'
        self.filing = self.root / self.source['file']
        self.filing.write_text(html, encoding='utf-8')

    def test_html_suppresses_hidden_values_and_keeps_original_visible_locator(self):
        self.as_html(
            '<html><head><title>Issuer</title></head>\n'
            '<script>Issuer will pay a cash dividend of $77 per share on November 5, 2026.</script>\n'
            '<ix:hidden>Issuer will pay a cash dividend of $55 per share on November 5, 2026.</ix:hidden>\n'
            '<div style="display:none"><p>Issuer will pay a cash dividend of $11 per share on November 5, 2026.</p></div>\n'
            '<p>The Board approved a quarterly dividend of <ix:nonFraction>$0.30</ix:nonFraction> '
            'per common share, payable November&nbsp;5, 2026.</p></html>')
        event, = draft(self.root, self.spec)['events']
        self.assertEqual(event['amount'], '0.30')
        self.assertEqual((event['evidence']['line'], event['evidence']['column']), (5, 4))

    def test_html_does_not_pair_separate_paragraphs_even_at_column_one(self):
        self.as_html('<p>\nIssuer declared a cash dividend of $0.27 per share.\n</p>'
                     '<p>\nThe dividend is payable on November 5, 2026.\n</p>')
        result = draft(self.root, self.spec)
        self.assertFalse(result['events'])
        self.assertEqual([row['line'] for row in result['unparsed_mentions']], [2, 4])

    def test_item_two_counterparty_rows_use_only_labeled_economic_columns(self):
        self.as_html(
            '<h2>Part II. Other Information</h2>\n'
            '<h3>Item 2. Unregistered Sales of Equity Securities and Use of Proceeds</h3>\n'
            '<table>\n'
            '<tr><th>Period</th><th>Total Number of Shares Purchased (in thousands)</th>'
            '<th colspan="2">Average Price Paid per Share</th><th>Total Number of Shares Purchased as Part '
            'of Publicly Announced Plans or Programs</th><th>Remaining Authorization</th></tr>\n'
            '<tr><td>October 1, 2026 to October 31, 2026:</td><td colspan="5"></td></tr>\n'
            '<tr><td>Open market purchases</td><td>25</td><td>$</td><td>30.00</td><td>19</td><td>99,999</td></tr>\n'
            '<tr><td>ASRs</td><td>50</td><td colspan="2">(4)</td><td>39</td><td>88,888</td></tr>\n'
            '<tr><td>Total</td><td>75</td><td>$</td><td>12.50</td><td>50</td><td>77,777</td></tr>\n'
            '</table>\n'
            '<h3>Item 3. Defaults Upon Senior Securities</h3><table>\n'
            '<tr><td>November 2026</td><td>32</td><td>$</td><td>24.00</td><td>22</td><td>45,555</td></tr></table>')
        result = draft(self.root, self.spec)
        event, = result['events']
        self.assertEqual((event['from_date'], event['through_date'], event['amount'], event['unit']),
                         ('2026-10-01', '2026-10-31', '0.75', 'million'))
        self.assertEqual(event['amount_basis'], 'estimated_purchase_value_shares_times_average_price')
        self.assertEqual((event['shares_purchased'], event['average_price_per_share'], event['share_unit_line']),
                         ('25000', '30.00', 4))
        self.assertEqual(event['evidence']['line'], 6)
        self.assertEqual([row['line'] for row in result['unparsed_mentions']], [7])

    def test_complex_or_unknown_buyback_columns_surface_rows_for_manual_review(self):
        for header, data in (
            ('<th>Total Number of Shares Purchased</th><th>Average Price Paid per Share</th>',
             '<td rowspan="2">5</td><td>$3.00</td>'),
            ('<th>Shares Under Public Programs</th><th>Remaining Authorization</th>', '<td>5</td><td>$3.00</td>'),
        ):
            with self.subTest(header=header):
                self.as_html(
                    '<h2>Purchases of Equity Securities by the Issuer</h2>\n'
                    '<table><tr><th>Period</th>' + header + '</tr>\n'
                    '<tr><td>October 2026</td>' + data + '</tr></table>')
                result = draft(self.root, self.spec)
                self.assertFalse(result['events'])
                self.assertIn(3, [row['line'] for row in result['unparsed_mentions']])

    def test_repeated_terms_do_not_collapse_independent_issuers(self):
        terms = ' issued and sold $5 million aggregate principal amount of 4.200% Senior Notes due 2029.'
        first = 'On November 5, 2026, Example' + terms
        second = 'On November 5, 2026, Other' + terms
        self.filing.write_text('\n\n'.join((first, second, first)))
        first_event, second_event = draft(self.root, self.spec)['events']
        self.assertEqual((first_event['evidence']['line'], second_event['evidence']['line']), (1, 3))
        self.assertEqual(first_event['evidence']['repeated_evidence'][0]['line'], 5)
        self.assertNotIn('repeated_evidence', second_event['evidence'])
