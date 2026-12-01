"""Find traceable capital-event candidates in saved issuer disclosures."""
import argparse
from calendar import monthrange
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from capital_bridge_html import Record, html_records
from delivery_dependencies import read_file
from evidence_gate import timestamp

MONTHS = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
          'September', 'October', 'November', 'December')
MONTH = rf'(?:{"|".join(MONTHS)})'
DATE = rf'{MONTH} \d{{1,2}}, \d{{4}}(?!\d)'
AMOUNT = r'(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?'
CURRENCY = r'(?:USD(?:\$)?|US\$|HKD(?:\$)?|HK\$|EUR|€|CNY|RMB|CN[¥￥]|\$)'
CURRENCY_CODES = {'USD': 'USD', 'USD$': 'USD', 'US$': 'USD', 'HKD': 'HKD', 'HKD$': 'HKD',
                  'HK$': 'HKD', 'EUR': 'EUR', '€': 'EUR', 'CNY': 'CNY', 'RMB': 'CNY',
                  'CN¥': 'CNY', 'CN￥': 'CNY'}
CURRENCIES = set(CURRENCY_CODES.values())
SCALES = {'thousand': Decimal(1000), 'million': Decimal(1000000), 'billion': Decimal(1000000000)}
MONEY = rf'(?P<marker>{CURRENCY})\s*(?P<value>{AMOUNT})'
BUYBACK = re.compile(rf'^Dollar-value of shares repurchased (?P<start>{DATE}) through '
                     rf'(?P<end>{DATE})\s*[|\s]+(?P<marker>{CURRENCY})\s*[|\s]*(?P<value>{AMOUNT})[|\s]*$', re.I)
ISSUER_NAME = (r"(?:(?:the )?(?:issuer|company)|"
               r"(?-i:[A-Z0-9][\w&’'./-]*(?:,? [A-Z0-9][\w&’'./-]*){0,10})(?: plc)?)")
DIVIDEND_ACTOR = (r"(?:(?:(?:the|(?:the )?[\w&'’\-]+['’]s) )?board(?: of directors)?|"
                  r'(?:the )?(?:issuer|company))')
DIVIDEND = re.compile(
    rf'(?:^|(?<=[.!?]) )(?:On {DATE}, )?(?:{DIVIDEND_ACTOR}|{ISSUER_NAME}) '
    rf'will pay (?:its |the )?(?:next |a )*(?:quarterly )?cash dividend of '
    rf'{MONEY} per (?:common |ordinary )?share on (?P<end>{DATE})(?=[,. ;]|$)', re.I)
DECLARED_DIVIDEND = re.compile(
    rf'(?:^|(?<=[.!?]) )(?:On {DATE}, )?{DIVIDEND_ACTOR} (?:has )?(?:declared|approved|authorized) '
    rf'(?:a )?(?:quarterly |regular |interim |final |special )?(?:cash )?dividend of '
    rf"{MONEY} per (?:common |ordinary )?share(?: of (?:the company['’]s|its) common stock)?"
    rf'(?:, (?:which is )?payable|\.\s+(?:The|This) dividend is payable) (?:on )?(?P<end>{DATE})'
    r'(?=[,. ;]|$)', re.I)
CONDITIONAL = re.compile(r'\b(?:if|unless|whether|subject to|conditional upon|provided that|pending)\b', re.I)
DEBT_ACTION = (r'(?:consummated|completed) the issuance and sale of |'
               r'closed (?:its |an |a )?(?:underwritten )?(?:public )?offering(?: \([^()]+\))? of |'
               r'issued and sold ')
ISSUER = (rf'{ISSUER_NAME}(?: \([^()]+\))?'
          rf'(?:, a (?:[A-Za-z.]+-based )?wholly[ -]owned subsidiary of {ISSUER_NAME}(?: \([^()]+\))?,?)?')
DEBT_OPENING = re.compile(
    rf'(?:^|(?<=[.!?]) )(?:In addition, )?On (?P<end>{DATE})(?: \([^()]+\))?, '
    rf'(?P<issuer>{ISSUER}) (?:{DEBT_ACTION})', re.I)
DEBT_CLOSING = re.compile(
    r', (?:pursuant to|which (?:notes )?are fully and unconditionally guaranteed by)\b|\.(?=\s|$)', re.I)
DEBT_NAME = (r'(?:Floating Rate |[0-9]+(?:\.[0-9]+)?% )?'
             r'(?:(?:Senior|Subordinated|Unsecured|Secured|Convertible|Exchangeable|Green|Sustainability-Linked|Euro) )*'
             r'(?:Notes?|Bonds?|Debentures?)')
PRINCIPAL = rf'{MONEY}(?: (?P<scale>thousand|million|billion))? (?:in )?aggregate principal amount of (?:its |the )?'
TRANCHE = re.compile(rf'{PRINCIPAL}(?P<notes>{DEBT_NAME} due (?P<maturity>{DATE}|[0-9]{{4}}))'
                     r'(?: \([^()$€£¥￥;]*\))?', re.I)
ISSUE_SUMMARY = re.compile(rf'{PRINCIPAL}{DEBT_NAME}, consisting of ', re.I)
TRANCHE_SEPARATOR = re.compile(r'(?:, (?:and )?| and )', re.I)
AUTHORIZATION = re.compile(rf'\bAs of (?P<end>{DATE}), the remaining authorization under share repurchase '
                           rf'programs[^.]*?was {MONEY} (?P<unit>million|billion)\b', re.I)
TABLE_UNIT = re.compile(
    r'^\|?\s*(?:\(in (?P<parenthetical>thousands|millions|billions), except '
    r'(?:(?:share(?:s| amounts)?|number of shares) and )?per[ -]share (?:data|amounts)\)'
    r'|\(?amounts in (?P<explicit>thousands|millions)(?:, except (?:(?:share(?:s| amounts)?|number of shares) and )?'
    r'per[ -]share (?:data|amounts))?\)?|\(?in (?P<simple>thousands|millions)\)?)\s*\|?$', re.I)
OTHER_UNIT = re.compile(r'\bin\s+(?:units?|thousands?|millions?|billions?|trillions?)\b', re.I)
CAPITAL_LANGUAGE = re.compile(r'\b(?:repurchas\w*|dividends?|convertible|acquisition|treasury stock|'
                              r'stock-based compensation|debt (?:offering|issuance)|'
                              r'issued (?:notes|bonds|shares)|issuance and sale|'
                              r'aggregate principal amount)\b', re.I)

ISSUER_TABLE = re.compile(r'^(?:Issuer Purchases of Equity Securities|'
                          r'Purchases of Equity Securities by the Issuer)(?: and Affiliated Purchasers)?\.?$', re.I)
ITEM = re.compile(r'^(?:Part II[. —–-]+)?Item\s+([0-9]+[A-Z]?)\b', re.I)
BUYBACK_ITEM = re.compile(r'^(?:Part II[. —–-]+)?Item\s+2\b.*Unregistered Sales of Equity Securities and Use of Proceeds', re.I)
SHARES_HEADER = re.compile(r'^Total Number of Shares(?: or Units)? Purchased(?: \([^()]*\))?$', re.I)
PRICE_HEADER = re.compile(r'^Average Price Paid per (?:Share|Unit)(?: \([^()]*\))?$', re.I)
SCOPED_SHARE_SCALE = re.compile(r'\bin (thousands|millions|units)\b', re.I)
WINDOW = re.compile(rf'(?P<start>{DATE}) (?:to|through|[-–—]) (?P<end>{DATE}):?', re.I)
MONTH_WINDOW = re.compile(rf'(?P<month>{MONTH}) (?P<year>[0-9]{{4}}):?', re.I)
ITEM_NUMBER = re.compile(AMOUNT)
NONCASH_ROW = re.compile(r'\b(?:ASRs?|accelerated|withhold|tax|employee|vesting|noncash|non-cash)\b', re.I)


def disclosed_date(value):
    month, day, year = value.replace(',', '').split()
    months = [name.lower() for name in MONTHS]
    return date(int(year), months.index(month.lower()) + 1, int(day))


def event_row(event_type, end, amount, unit, basis, start=None):
    end = disclosed_date(end)
    start = disclosed_date(start) if start else end
    if start > end:
        raise ValueError('capital event window ends before it starts')
    return dict(event_type=event_type, from_date=start.isoformat(), through_date=end.isoformat(),
                amount=str(amount), unit=unit, amount_basis=basis)


def source_currency(marker, filing_currency):
    # The bare dollar symbol is only interpreted under a declared USD filing.
    # Explicit currency markers can identify a separate foreign-currency event.
    if marker == '$':
        return 'USD' if filing_currency == 'USD' else None
    return CURRENCY_CODES.get(marker.upper())


def amount(value):
    return Decimal(value.replace(',', ''))


def principal_value(match):
    value = amount(match['value'])
    if match['scale']:
        value *= SCALES[match['scale'].lower()]
    return value


def note_currency(event, currency, filing_currency):
    if currency != filing_currency:
        event['currency'] = currency
    return event


def completed_debt(text, opening, filing_currency):
    # The date and completed action must modify the issuer, not a report about
    # plans, quotes from another sentence, or a contingent/negated completion.
    if CONDITIONAL.search(opening[0]):
        return None, 0
    company = re.sub(r' \([^()]*\)', '', opening['issuer'])
    company = re.sub(r', a (?:[A-Za-z.]+-based )?wholly[ -]owned subsidiary of .+$', '', company, flags=re.I)
    if not re.fullmatch(r'(?:(?:the )?[A-Z0-9][\w&’\'. /,-]*)', company):
        return None, 0
    if (len(company.split()) > 12
            or re.search(r'\b(?:not|said|expects?|plans?|would|could|may|will|might|reported|announced|to)\b', company, re.I)
            or re.search(r'(?<!Inc)(?<!Corp)(?<!Ltd)(?<!Co)(?<!U\.S)\. ', company)):
        return None, 0

    offset = opening.end()
    summary = ISSUE_SUMMARY.match(text, offset)
    if summary:
        offset = summary.end()
    tranches = []
    currency = None
    while match := TRANCHE.match(text, offset):
        if CONDITIONAL.search(match[0]):
            return None, 0
        this_currency = source_currency(match['marker'], filing_currency)
        if this_currency is None or (currency and currency != this_currency):
            return None, 0
        currency = this_currency
        if len(match['maturity']) > 4:
            disclosed_date(match['maturity'])
        value = principal_value(match)
        tranches.append(dict(amount=str(value), notes=match['notes']))
        close = DEBT_CLOSING.match(text, match.end())
        if close:
            total = sum(Decimal(tranche['amount']) for tranche in tranches)
            if summary and (source_currency(summary['marker'], filing_currency) != currency
                            or total != principal_value(summary)):
                return None, 0
            if text[close.start()] == ',':
                tail = re.split(r'[.!?](?=\s|$)', text[close.end():], maxsplit=1)[0]
                if CONDITIONAL.search(tail):
                    return None, 0
            unit = 'dollar' if currency in {'USD', 'HKD'} else 'currency_unit'
            event = event_row('debt_issuance', opening['end'], total, unit, 'issued_principal_at_face')
            return note_currency(dict(event, tranches=tranches, _issuer=company.casefold()), currency, filing_currency), close.end()
        separator = TRANCHE_SEPARATOR.match(text, match.end())
        if separator is None:
            break
        offset = separator.end()
    return None, 0


def period_of(value):
    match = WINDOW.fullmatch(value)
    if match is not None:
        return match['start'], match['end']
    match = MONTH_WINDOW.fullmatch(value)
    if match is not None:
        month, year = MONTHS.index(match['month'].title()) + 1, int(match['year'])
        return f"{match['month']} 1, {year}", f"{match['month']} {monthrange(year, month)[1]}, {year}"
    return None


def column_values(cells):
    position = 0
    for span, text in cells:
        yield position, position + span, text
        position += span


def in_column(columns, bounds):
    start, end = bounds
    if any(text and left < end and start < right and (left < start or right > end)
           for left, right, text in columns):
        return None
    return ' '.join(text for left, right, text in columns if start <= left and right <= end and text)


class BuybackTable:
    """Track one Item 2 table, including explicit group dates and column spans."""

    def __init__(self):
        self.armed = False
        self.active = False
        self.part_two = False
        self.table = 0
        self.columns = None
        self.window = None
        self.share_scale = Decimal(1)
        self.share_scale_line = None
        self.header_line = None

    def reset(self, armed=False):
        part_two = self.part_two
        self.__init__()
        self.part_two = part_two
        self.armed = armed

    def inspect(self, record, index, currency):
        text = record.text
        if re.match(r'^Part II\b', text, re.I) and not record.cells:
            self.part_two = True
        elif re.match(r'^Part (?:I|III|IV)\b', text, re.I) and not record.cells:
            self.part_two = False
            self.reset()
        section = ITEM.match(text)
        if section and not record.cells and (self.active or self.armed):
            self.reset()
        if not record.cells and (ISSUER_TABLE.fullmatch(text)
                                 or (BUYBACK_ITEM.match(text) and (self.part_two or text.lower().startswith('part ii')))):
            self.reset(armed=True)
            return False, None
        if not record.cells:
            if self.active:
                self.reset()
            if self.armed:
                share_scale = re.search(r'(?:number of )?shares,? (?:which are (?:reflected|shown) )?in (thousands|millions)\b',
                                        text, re.I)
                explicit_data = re.search(r'\bexcept (?:number of )?shares? and per[ -]share', text, re.I)
                if share_scale or explicit_data:
                    self.share_scale = SCALES[share_scale[1].lower()[:-1]] if share_scale else Decimal(1)
                    self.share_scale_line = index
                elif OTHER_UNIT.search(text):
                    self.share_scale = None
                    self.share_scale_line = index
            return False, None
        if not (self.active or self.armed):
            return False, None
        if self.active and record.table != self.table:
            self.reset()
            return False, None
        columns = list(column_values(record.cells))
        populated = [(start, end, val) for start, end, val in columns if val]
        if not populated:
            return self.active, None
        share_cols = [(start, end, val) for start, end, val in populated if SHARES_HEADER.fullmatch(val)]
        price_cols = [(start, end) for start, end, val in populated if PRICE_HEADER.fullmatch(val)]
        if share_cols or price_cols:
            self.active, self.table, self.header_line = True, record.table, index
            if len(share_cols) == len(price_cols) == 1:
                start, end, label = share_cols[0]
                self.columns = ((start, end), price_cols[0])
                if scale := SCOPED_SHARE_SCALE.search(label):
                    explicit_scale = SCALES.get(scale[1].lower()[:-1], Decimal(1))
                    if self.share_scale_line is not None and self.share_scale not in {None, explicit_scale}:
                        self.share_scale = None
                    else:
                        self.share_scale, self.share_scale_line = explicit_scale, index
                elif OTHER_UNIT.search(label):
                    self.share_scale = None
            return True, None
        # A digit-bearing table encountered under the heading cannot disappear
        # just because its header or numeric format was not supported.
        self.active, self.table = True, record.table
        label = populated[0][2]
        window = period_of(label)
        if window and len(populated) == 1:
            self.window = window
            return True, None
        if re.fullmatch(r'(?:total|subtotal|reporting period)\b.*', label, re.I):
            return True, None
        if not re.search(r'\d|—|–', text):
            return True, None
        if (record.complex_table or not self.columns or not (window or self.window)
                or self.share_scale is None or NONCASH_ROW.search(label)):
            return True, False
        # The first column must be a label; never read an authorization or
        # program-share column as total shares or the average paid price.
        share_bounds, price_bounds = self.columns
        if populated[0][0] >= min(share_bounds[0], price_bounds[0]):
            return True, False
        shares = in_column(columns, share_bounds)
        price = in_column(columns, price_bounds)
        if not shares or not price:
            return True, False
        if shares in {'-', '—', '–'} and re.fullmatch(rf'(?:{CURRENCY}\s*)?[-—–]', price, re.I):
            return True, None
        price_match = re.fullmatch(rf'(?:(?P<marker>{CURRENCY})\s*)?(?P<value>{AMOUNT})', price, re.I)
        if not ITEM_NUMBER.fullmatch(shares) or not price_match:
            return True, False
        price_currency = source_currency(price_match['marker'], currency) if price_match['marker'] else currency
        if price_currency is None:
            return True, False
        shares_number = amount(shares) * self.share_scale
        average = amount(price_match['value'])
        if shares_number != shares_number.to_integral_value():
            return True, False
        if not shares_number:
            return True, None
        if not average:
            return True, False
        start, end = window or self.window
        row = event_row('repurchase', end, shares_number * average / SCALES['million'],
                        'million', 'estimated_purchase_value_shares_times_average_price', start)
        row.update(source_shares=shares, shares_purchased=str(shares_number), average_price_per_share=str(average),
                   table_header_line=self.header_line)
        if self.share_scale_line is not None:
            row['share_unit_line'] = self.share_scale_line
        return True, note_currency(row, price_currency, currency)


def text_records(text):
    records = []
    for line, raw in enumerate(text.splitlines(), start=1):
        normalized = ' '.join(raw.split())
        cells = tuple((1, cell.strip()) for cell in normalized.strip('|').split('|')) if '|' in raw else ()
        records.append(Record(normalized, line, cells=cells))
    return records


def prose_events(context, first_line_length, currency):
    for pattern in (DIVIDEND, DECLARED_DIVIDEND):
        for match in pattern.finditer(context):
            if match.start() >= first_line_length:
                break
            sentence_start = max((m.end() for m in re.finditer(r'[.!?] ', context[:match.start()])), default=0)
            sentence_end = re.search(r'[.!?](?=\s|$)', context[match.end():])
            stop = match.end() + sentence_end.end() if sentence_end else len(context)
            if CONDITIONAL.search(context[sentence_start:stop]):
                continue
            actual_currency = source_currency(match['marker'], currency)
            if actual_currency is None:
                continue
            row = event_row('dividend', match['end'], amount(match['value']), 'per_share', 'announced_payment_rate')
            # For wrapped declared statements, include any record-date text in
            # the source span just as the old parser did.
            yield note_currency(row, actual_currency, currency), max(match.end(), stop)
    for match in AUTHORIZATION.finditer(context):
        if match.start() >= first_line_length:
            break
        actual_currency = source_currency(match['marker'], currency)
        if actual_currency is not None:
            row = event_row('authorization', match['end'], amount(match['value']), match['unit'].lower(),
                            'unused_authorization')
            yield note_currency(row, actual_currency, currency), match.end()
    for opening in DEBT_OPENING.finditer(context):
        if opening.start() >= first_line_length:
            break
        yield completed_debt(context, opening, currency)


def scan_records(records, currency, html=False):
    table_unit, unit_line, unit_table = None, 0, 0
    buybacks = BuybackTable()
    covered = set()
    for index, record in enumerate(records):
        line_number = index + 1
        line = record.text
        unit = TABLE_UNIT.fullmatch(line)
        if unit:
            table_unit, unit_line, unit_table = next(value for value in unit.groups() if value).lower()[:-1], line_number, record.table

        recognized = []
        unresolved = False
        table_handled = False
        try:
            if (match := BUYBACK.fullmatch(line)) and table_unit and unit_table in {0, record.table}:
                actual_currency = source_currency(match['marker'], currency)
                if actual_currency is not None:
                    value, effective_unit = amount(match['value']), table_unit
                    if table_unit == 'thousand':
                        value, effective_unit = value / Decimal(1000), 'million'
                    row = event_row('repurchase', match['end'], value, effective_unit, 'disclosed_purchase_value', match['start'])
                    row['unit_line'] = unit_line
                    if table_unit != effective_unit:
                        row['source_unit'] = table_unit
                        row['source_amount'] = match['value']
                    recognized.append((note_currency(row, actual_currency, currency), len(line)))
            table_handled, table_event = buybacks.inspect(record, line_number, currency)
            if table_event:
                recognized.append((table_event, len(line)))
            elif table_event is False:
                unresolved = True
            if line and not record.cells and '|' not in line:
                paragraph = [line]
                if not html:
                    for continuation in records[index + 1:index + 8]:
                        if not continuation.text or continuation.cells or '|' in continuation.text:
                            break
                        paragraph.append(continuation.text)
                context = ' '.join(paragraph)
                for event, end in prose_events(context, len(line), currency):
                    if event is None:
                        unresolved = True
                    else:
                        recognized.append((event, end))
        except ValueError:
            # An invalid date or row is still evidence requiring manual review.
            unresolved = True

        for event, end_offset in recognized:
            chars = len(line)
            last_index = index
            while chars < end_offset:
                last_index += 1
                chars += 1 + len(records[last_index].text)
            if last_index != index:
                event['end_line'] = last_index + 1
                covered.update(range(index + 1, last_index + 1))
            yield line_number, event
        if unresolved or (not recognized and index not in covered and not table_handled and CAPITAL_LANGUAGE.search(line)):
            yield line_number, None
        if not unit and ('|' not in line or OTHER_UNIT.search(line)):
            table_unit = None


def scan(text, currency='USD'):
    """Read normalized text and yield legacy 1-based line numbers."""
    for line, event in scan_records(text_records(text), currency):
        if event:
            event.pop('_issuer', None)
        yield line, event


def position(records, number, html=False):
    record = records[number - 1]
    if html:
        return {'line': record.line, 'column': record.column}
    return {'line': record.line}


def draft(root, spec):
    balance_date = date.fromisoformat(spec['balance_sheet_date'])
    shares_date = date.fromisoformat(spec['share_count_date'])
    quote = timestamp(spec['quote_at'], 'quote_at')
    cutoff = timestamp(spec['evidence_cutoff'], 'evidence_cutoff')
    if max(balance_date, shares_date) > quote.date() or quote > cutoff:
        raise ValueError('balance/share dates must be on or before the quote, which must be by the evidence cutoff')
    filings = spec['filings']
    if not isinstance(filings, list) or not filings:
        raise ValueError('provide at least one saved public disclosure')
    events, unparsed, sources = [], [], []
    for item in filings:
        source = urlsplit(item['source'])
        if source.scheme != 'https' or not source.hostname or source.username is not None or any(c.isspace() for c in item['source']):
            raise ValueError('source must be a public HTTPS disclosure URL')
        currency = item['currency']
        if currency not in CURRENCIES:
            raise ValueError('provide a filing currency of USD, HKD, CNY or EUR')
        if not isinstance(item['availability_locator'], str) or not item['availability_locator'].strip():
            raise ValueError('record the location of the public timing evidence')
        if timestamp(item['public_by'], 'public_by') > cutoff:
            raise ValueError('the disclosure was not established as public by the evidence cutoff')
        local_file = item['file']
        suffix = Path(local_file).suffix.lower()
        if suffix not in {'.txt', '.htm', '.html'}:
            raise ValueError('use saved UTF-8 TXT or HTML issuer disclosures')
        content, text, _ = read_file(root, local_file)
        reference = {key: item[key] for key in ('source', 'public_by', 'availability_locator')}
        reference.update(local_file=local_file, sha256=sha256(content).hexdigest())
        if currency != 'USD':
            reference['filing_currency'] = currency
        if reference in sources:
            continue
        sources.append(reference)
        html = suffix in {'.htm', '.html'}
        records = html_records(text) if html else text_records(text)
        debt_evidence = {}
        for line, event in scan_records(records, currency, html):
            location = dict(reference, **position(records, line, html))
            if event is None:
                unparsed.append(location)
                continue
            if 'end_line' in event:
                location['end_line'] = event.pop('end_line')
            if html:
                for field in ('unit_line', 'table_header_line', 'share_unit_line'):
                    if field in event:
                        locator = position(records, event[field], html)
                        event[field] = locator['line']
                        event[field.replace('_line', '_column')] = locator['column']
            start, end = (date.fromisoformat(event[key]) for key in ('from_date', 'through_date'))
            if end <= min(balance_date, shares_date) or start > quote.date():
                continue
            if event['event_type'] == 'authorization':
                treatment = 'authorization_only'
            elif end > quote.date() or any(start <= day < end for day in (balance_date, shares_date)):
                treatment = 'window_requires_reconciliation'
            elif event['event_type'] == 'debt_issuance':
                treatment = 'reconcile_debt_principal_and_net_proceeds'
            else:
                treatment = 'confirm_cash_shares_and_forecast'
            event_currency = event.pop('currency', currency)
            if event['event_type'] == 'debt_issuance':
                key = (event.pop('_issuer'), event_currency, end,
                       tuple((row['notes'], Decimal(row['amount'])) for row in event['tranches']))
                if key in debt_evidence:
                    debt_evidence[key].setdefault('repeated_evidence', []).append(location)
                    continue
                debt_evidence[key] = location
            events.append(dict(event, currency=event_currency, evidence=location, treatment=treatment,
                               entry_status='unreviewed'))
    return {'schema_version': 1, 'status': 'DRAFT', 'coverage': 'Supported text patterns only; review other disclosures and unmatched lines.',
            'anchors': {key: spec[key] for key in ('balance_sheet_date', 'share_count_date', 'quote_at', 'evidence_cutoff')},
            'sources': sources, 'events': events, 'unparsed_mentions': unparsed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, type=Path)
    parser.add_argument('--input', default='capital-bridge-sources.json')
    args = parser.parse_args()
    root = args.run.resolve()
    try:
        result = draft(root, read_file(root, args.input)[2])
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        parser.exit(2, f'capital bridge draft: {exc}\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
