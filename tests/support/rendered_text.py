"""Read visible Markdown text/tables for presentation assertions only."""
from html.parser import HTMLParser
from decimal import Decimal, InvalidOperation
from functools import lru_cache


def span_text(answer, row):
    """Independent presentation observation from the saved body's character span."""
    start,end=row.get('start'),row.get('end')
    if start is None and end is None:
        return None
    assert type(start) is int and type(end) is int and 0<=start<end<=len(answer['body'])
    return answer['body'][start:end]


class _Visible(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts=[]; self.tables=[]; self.table=None; self.row=None; self.cell=None; self.hidden=0
    def handle_starttag(self,tag,attrs):
        if tag in {'head','script','style'}:self.hidden+=1;return
        if self.hidden:return
        if tag=='table':self.table=[];self.tables.append(self.table)
        elif tag=='tr':self.row=[]
        elif tag in {'td','th'}:self.cell=[]
    def handle_data(self,data):
        if self.hidden:return
        self.parts.append(data)
        if self.cell is not None:self.cell.append(data)
    def handle_endtag(self,tag):
        if tag in {'head','script','style'}:self.hidden-=1;return
        if self.hidden:return
        if tag in {'td','th'} and self.cell is not None:
            if self.row is not None:self.row.append(''.join(self.cell))
            self.cell=None
        elif tag=='tr' and self.row is not None:
            if self.table is not None:self.table.append(self.row)
            self.row=None
        elif tag=='table':self.table=None

def _read(markdown,*,html=False):
    # One parse per distinct input. Seven query functions assert on the same
    # saved body, and re-parsing it for each one repeated identical work; the
    # cache is keyed by the exact text and mode, so a changed answer is a
    # different entry rather than a stale result.
    return _parsed(markdown, bool(html))


@lru_cache(maxsize=64)
def _parsed(text, html):
    import mistune
    parser=mistune.create_markdown(escape=False,plugins=['table','strikethrough'])
    result=_Visible();result.feed(text if html else parser(text))
    # Rows and tables stay lists: the query helpers compare them with list
    # literals, and the shape is part of what they assert.
    return (tuple(result.parts), tuple([list(row) for row in table]
                                      for table in result.tables))


def _view(markdown,*,html=False):
    parts, tables = _parsed(markdown, bool(html))
    return parts, tables


def visible_text(markdown,*,html=False):return ''.join(_view(markdown,html=html)[0])
def table_rows(markdown,*,html=False):return _view(markdown,html=html)[1]

def has_pair(markdown,label,value):
    return any(row==[label,value] for table in table_rows(markdown) for row in table)

def _same_number(cell,value):
    try:return Decimal(cell.split('（',1)[0].split(' ',1)[0])==Decimal(str(value))
    except InvalidOperation:return False


def has_number(markdown,label,value):
    for table in table_rows(markdown):
        if any(len(row)==2 and row[0]==label and _same_number(row[1],value) for row in table):return True
        if table and label in table[0]:
            column=table[0].index(label)
            if any(len(row)>column and _same_number(row[column],value) for row in table[1:]):return True
    # Scalar host facts remain valid outside a multi-claim table.
    import re
    pattern=re.escape(label)+r'：([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)'
    return any(Decimal(m)==Decimal(str(value)) for m in re.findall(pattern,visible_text(markdown)))


def has_numeric_literal(markdown, value,*,html=False):
    """Find a visible numeric value without treating opaque IDs as numbers."""
    import re
    text = ' '.join(_view(markdown,html=html)[0])
    pattern = (r'(?<![A-Za-z0-9_.])'
               r'[+-]?(?:\d{1,3}(?:,\d{3})+(?:\.\d*)?|\d+(?:\.\d*)?|\.\d+)'
               r'(?:[eE][+-]?\d+)?(?![A-Za-z0-9_]|\.(?!$|\s|[)\]}]))')
    expected = Decimal(str(value))
    return any(Decimal(token.replace(',', '')) == expected
               for token in re.findall(pattern, text))


def has_record(markdown,expected,*,html=False):
    def equal(cell,value):
        if type(value) in {int,float}:return _same_number(cell,value)
        shown='未知' if value is None else 'true' if value is True else 'false' if value is False else str(value)
        return cell==shown
    for table in table_rows(markdown,html=html):
        if not table or not all(key in table[0] for key in expected):continue
        columns={key:table[0].index(key) for key in expected}
        if any(all(len(row)>col and equal(row[col],expected[key]) for key,col in columns.items()) for row in table[1:]):return True
    return False

def has_matrix_cell(markdown,row_label,column_label,value):
    for table in table_rows(markdown):
        if not table or column_label not in table[0][1:]:continue
        column=table[0].index(column_label)
        if any(row and row[0]==row_label and len(row)>column and row[column]==value for row in table[1:]):return True
    return False
