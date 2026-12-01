"""Read visible filing paragraphs and table rows with source HTML locations."""
from dataclasses import dataclass
from html.parser import HTMLParser
import re


@dataclass
class Record:
    text: str
    line: int
    column: int = 1
    cells: tuple = ()
    table: int = 0
    complex_table: bool = False


class FilingHTML(HTMLParser):
    blocks = {'p', 'div', 'li', 'section', 'article', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'br', 'hr'}
    hidden = {'head', 'script', 'style', 'noscript', 'template', 'ix:header', 'ix:hidden',
              'ix:resources', 'ix:references', 'svg'}
    void = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta',
            'param', 'source', 'track', 'wbr'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.records = []
        self.parts = []
        self.start = (1, 0)
        self.tables = []
        self.table_number = 0
        self.hidden_tags = []
        self.row = None
        self.cell = None
        self.xbrl_label = False
        self.prose_cell = False
        self.complex_tables = set()
        self.row_start = (1, 0)

    def add(self, text, position, cells=(), table=0):
        line, column = position
        self.records.append(Record(' '.join(text.split()), line, column + 1, cells, table))

    def flush(self):
        if self.parts:
            self.add(''.join(self.parts), self.start)
            self.parts.clear()

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if self.hidden_tags:
            if tag not in self.void:
                self.hidden_tags.append(tag)
            return
        if (tag in self.hidden or 'hidden' in attributes
                or (attributes.get('aria-hidden') or '').strip().lower() == 'true'
                or re.search(r'(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b',
                             attributes.get('style') or '', re.I)):
            if tag not in self.void:
                self.hidden_tags.append(tag)
            return

        if tag == 'table':
            self.flush()
            self.table_number += 1
            self.tables.append(self.table_number)
        elif not self.tables and tag in self.blocks:
            self.flush()
        elif len(self.tables) == 1 and tag == 'tr':
            self.row = []
            self.xbrl_label = False
            self.row_start = self.getpos()
        elif len(self.tables) == 1 and tag in {'td', 'th'} and self.row is not None:
            span = (attributes.get('colspan') or '1').strip()
            if (attributes.get('rowspan') or '1').strip() != '1':
                self.complex_tables.add(self.tables[-1])
            classes = set((attributes.get('class') or '').split())
            # SEC tabular XBRL viewers wrap a labelled disclosure text block
            # in a label cell followed by a text cell. The latter contains
            # real paragraphs and sometimes nested numeric tables.
            self.prose_cell = self.xbrl_label and 'text' in classes
            if not self.row:
                self.xbrl_label = 'pl' in classes
            self.cell = (min(int(span), 128) if re.fullmatch(r'[0-9]{1,3}', span) else 1, [])
        elif self.prose_cell and len(self.tables) == 1 and tag in self.blocks:
            self.flush()
        elif self.cell is not None and tag in self.blocks:
            self.cell[1].append(' ')

    def handle_endtag(self, tag):
        if self.hidden_tags:
            if tag in self.hidden_tags:
                while self.hidden_tags.pop() != tag:
                    pass
            return
        if tag == 'table' and self.tables:
            if len(self.tables) == 1:
                # Emit a boundary even when the table has no usable rows.
                self.add('', self.getpos())
                self.row = self.cell = None
            self.tables.pop()
        elif len(self.tables) == 1 and tag in {'td', 'th'} and self.cell is not None:
            if self.prose_cell:
                self.flush()
                self.prose_cell = False
            span, value = self.cell
            self.row.append((max(span, 1), ' '.join(''.join(value).split())))
            self.cell = None
        elif len(self.tables) == 1 and tag == 'tr' and self.row is not None:
            self.add(' | '.join(text for _, text in self.row), self.row_start, tuple(self.row), self.tables[-1])
            self.row = None
        elif not self.tables and tag in self.blocks:
            self.flush()
        elif self.prose_cell and len(self.tables) == 1 and tag in self.blocks:
            self.flush()
        elif self.cell is not None and tag in self.blocks:
            self.cell[1].append(' ')

    def handle_data(self, data):
        if self.hidden_tags:
            return
        if self.cell is not None and not self.prose_cell:
            if len(self.tables) == 1:
                self.cell[1].append(data)
        elif not self.tables or (self.prose_cell and len(self.tables) == 1):
            if not self.parts:
                if not data.strip():
                    return
                line, column = self.getpos()
                leading = data[:len(data) - len(data.lstrip())]
                newline_count = leading.count('\n')
                self.start = (line + newline_count,
                              len(leading.rsplit('\n', 1)[-1]) if newline_count else column + len(leading))
            self.parts.append(data)


def html_records(text):
    parser = FilingHTML()
    parser.feed(text)
    parser.close()
    parser.flush()
    for record in parser.records:
        record.complex_table = record.table in parser.complex_tables
    return parser.records
