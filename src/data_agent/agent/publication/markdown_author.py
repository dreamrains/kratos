"""Frozen Markdown author entry: plain Markdown, optional markers, one optional declaration.

The main model ends a turn with ordinary Markdown. This module only reads that
text into internal content blocks; it binds no product, computes nothing and
decides nothing about the answer:

- ``[[product:NAME]]`` standing alone in a paragraph selects that product and
  marks where it is shown;
- ``[[value:NAME]]`` inline names a scalar the host offers or a declared value;
- the first top-level fenced block, when its info string is ``calculations``,
  declares ``[{"id", "op", "inputs"}]`` ahead of the values that use them.

Markers expand only in ordinary text. Inline code, fenced or indented code,
block quotes and backslash escapes keep their literal meaning, so an author
can show the syntax as an example. Any other ``[[...]]`` stays plain text.
"""
from dataclasses import dataclass, field
import json
import re

CALCULATIONS = 'calculations'
PRESENTATION = 'presentation'
# The four approved display kinds; no fifth.
PRESENTATION_KEYS = frozenset({'product', 'title', 'columns', 'rows', 'note'})
BINARY_OPERATIONS = ('difference', 'ratio', 'percent_change', 'percentage_point_change')
VARIADIC_OPERATIONS = ('sum', 'product')
DECLARED_OPERATIONS = BINARY_OPERATIONS + VARIADIC_OPERATIONS

_NAME = r'[A-Za-z0-9_][A-Za-z0-9_.\-]*'
MARKER = re.compile(r'\[\[(product|value):(' + _NAME + r')\]\]')
_PRODUCT_ALONE = re.compile(r' *\[\[product:(' + _NAME + r')\]\] *')
_FENCE = re.compile(r"( {0,3})(`{3,}|~{3,})\s*([^`]*?)\s*$")
_HEADING = re.compile(r'#{1,6}(?:\s|$)')
_BREAK = re.compile(r'(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})$')
_LIST_ITEM = re.compile(r" {0,3}(?:[-+*]|\d{1,9}[.)])(?:\s|$)")
_TABLE_SEPARATOR = re.compile(r" {0,3}\|?(?:\s*:?-{1,}:?\s*\|)+\s*:?-{0,}:?\s*\|?\s*$")


@dataclass
class AuthorDraft:
    """Internal content blocks in document order, with the declaration and local diagnostics."""

    blocks: list = field(default_factory=list)
    calculations: list | None = None
    presentation: list | None = None
    diagnostics: list = field(default_factory=list)
    indivisible: bool = False  # a declaration fence did not close; the rest cannot be told apart


def _indented(line):
    return len(line) - len(line.lstrip(' '))


def _starts_block(line):
    return bool(_FENCE.match(line) or _HEADING.match(line.lstrip(' '))
                or _BREAK.match(line.lstrip(' ')) or _LIST_ITEM.match(line)
                or line.lstrip(' ').startswith('>') or _indented(line) >= 4)


def _split(lines):
    """Top-level blocks with their source line, in order."""
    blocks, index, total = [], 0, len(lines)
    while index < total:
        line = lines[index]
        if not line.strip():
            index += 1
            continue
        indent = _indented(line)
        fence = _FENCE.match(line)
        if fence:
            marker, info, start, index = fence.group(2), fence.group(3), index, index + 1
            closed = False
            while index < total:
                end = _FENCE.match(lines[index])
                if (end and end.group(2)[0] == marker[0] and len(end.group(2)) >= len(marker)
                        and not end.group(3)):
                    index += 1
                    closed = True
                    break
                index += 1
            blocks.append({'kind': 'fence', 'style': 'fence', 'info': info, 'closed': closed,
                           'text': '\n'.join(lines[start + 1:index - 1 if closed else index]),
                           # The whole fence exactly as the author wrote it: the
                           # body is what the parser reasons about, but the
                           # published answer keeps the markers and info string.
                           'raw': '\n'.join(lines[start:index]),
                           'line': start + 1})
            continue
        if indent >= 4:
            start = index
            while index < total and (not lines[index].strip() or _indented(lines[index]) >= 4):
                index += 1
            # The blank line that ends the block belongs to the block break, not
            # to the code itself; keeping it would add a phantom final newline.
            end = index
            while end > start and not lines[end - 1].strip():
                end -= 1
            block = {'kind': 'code', 'style': 'code', 'line': start + 1,
                     'text': '\n'.join(item[4:] for item in lines[start:end]),
                     'raw': '\n'.join(item[4:] for item in lines[start:end])}
            blocks.append(block)
            continue
        if line.lstrip(' ').startswith('>'):
            start = index
            while index < total and lines[index].lstrip(' ').startswith('>'):
                index += 1
            blocks.append({'kind': 'quote', 'style': 'quote', 'line': start + 1,
                           'text': '\n'.join(lines[start:index])})
            continue
        if _HEADING.match(line.lstrip(' ')):
            blocks.append({'kind': 'text', 'style': 'heading', 'line': index + 1, 'text': line})
            index += 1
            continue
        if _BREAK.match(line.lstrip(' ')):
            # A horizontal rule is the author's own text, not a paragraph break
            # to drop: the published answer keeps it where it was written.
            blocks.append({'kind': 'text', 'style': 'rule', 'line': index + 1,
                           'text': line.lstrip(' ')})
            index += 1
            continue
        if _LIST_ITEM.match(line):
            start, index = index, index + 1
            while index < total:
                item = lines[index]
                if not item.strip():
                    following = index + 1
                    while following < total and not lines[following].strip():
                        following += 1
                    if following < total and (_LIST_ITEM.match(lines[following]) or _indented(lines[following]) >= 2):
                        index = following
                        continue
                    break
                if _LIST_ITEM.match(item) or _indented(item) >= 2 or not _starts_block(item):
                    index += 1
                    continue
                break
            blocks.append({'kind': 'text', 'style': 'list', 'line': start + 1,
                           'text': '\n'.join(lines[start:index])})
            continue
        if '|' in line and index + 1 < total and _TABLE_SEPARATOR.match(lines[index + 1]):
            start, index = index, index + 2
            while index < total and lines[index].strip() and '|' in lines[index]:
                index += 1
            blocks.append({'kind': 'text', 'style': 'table', 'line': start + 1,
                           'text': '\n'.join(lines[start:index])})
            continue
        start, index = index, index + 1
        while index < total:
            item = lines[index]
            if (not item.strip() or _starts_block(item)
                    or '|' in item and index + 1 < total and _TABLE_SEPARATOR.match(lines[index + 1])):
                break
            index += 1
        blocks.append({'kind': 'text', 'style': 'paragraph', 'line': start + 1,
                       'text': '\n'.join(lines[start:index])})
    return blocks


def _inline(text, line, diagnostics):
    """Runs of literal text and value references; code spans and escapes stay literal."""
    runs, buffer, index, length = [], [], 0, len(text)

    def flush():
        if buffer:
            runs.append({'text': ''.join(buffer)})
            buffer.clear()

    while index < length:
        character = text[index]
        if character == '\\' and index + 1 < length:
            buffer.append(text[index:index + 2])
            index += 2
        elif character == '`':
            width = len(text[index:]) - len(text[index:].lstrip('`'))
            closing = text.find('`' * width, index + width)
            if closing < 0:
                buffer.append(character)
                index += 1
            else:
                buffer.append(text[index:closing + width])
                index = closing + width
        else:
            marker = MARKER.match(text, index)
            if not marker:
                buffer.append(character)
                index += 1
            elif marker.group(1) == 'value':
                flush()
                runs.append({'ref': marker.group(2)})
                index = marker.end()
            else:
                diagnostics.append({'code': 'product_marker_not_alone', 'line': line,
                                    'reason': '产品标记须独立成段。', 'name': marker.group(2)})
                buffer.append(marker.group(0))
                index = marker.end()
    flush()
    return runs


def _declaration(fence):
    """Read the first top-level fence as a declaration; local problems become diagnostics."""
    rows, diagnostics = None, []
    if not fence['closed']:
        # Nothing after an unclosed fence can be told apart, so its text is not
        # read as a declaration and the rest is not parsed as ordinary prose.
        return None, [{'code': 'calculations_unclosed', 'line': fence['line'],
                       'reason': '计算声明围栏未闭合，其后内容无法可靠区分。', 'indivisible': True}]
    try:
        parsed = json.loads(fence['text'])
    except ValueError:
        diagnostics.append({'code': 'calculations_json', 'line': fence['line'],
                            'reason': '计算声明不是合法JSON。'})
        return None, diagnostics
    if not isinstance(parsed, list) or not parsed:
        diagnostics.append({'code': 'calculations_shape', 'line': fence['line'],
                            'reason': '计算声明须为非空数组。'})
        return None, diagnostics
    identities = set()
    for row in parsed:
        problem = None
        if not isinstance(row, dict) or set(row) != {'id', 'op', 'inputs'}:
            problem = '每项须恰含id、op、inputs。'
        elif not isinstance(row['id'], str) or not re.fullmatch(_NAME, row['id']) or row['id'] in identities:
            problem = 'id须为唯一名称。'
        elif row['op'] not in DECLARED_OPERATIONS:
            problem = 'op不在六种一层派生内。'
        elif (not isinstance(row['inputs'], list)
              or not all(isinstance(name, str) and re.fullmatch(_NAME, name) for name in row['inputs'])
              or (row['op'] in BINARY_OPERATIONS and len(row['inputs']) != 2)
              or (row['op'] in VARIADIC_OPERATIONS and not row['inputs'])):
            problem = 'inputs须为名称数组；二元操作恰两个，sum与product至少一个。'
        if problem:
            diagnostics.append({'code': 'calculations_declaration', 'line': fence['line'],
                                'reason': problem, 'id': row.get('id') if isinstance(row, dict) else None})
            continue
        identities.add(row['id'])
        rows = (rows or []) + [{'id': row['id'], 'op': row['op'], 'inputs': list(row['inputs'])}]
    return rows, diagnostics


def _presentation(fence):
    """Read a presentation fence: the four approved display texts per product slot.

    Only the approved kinds exist here - a product title, column labels, row
    labels and one note. Anything else is a local diagnostic, never a silent
    widening of the author contract.
    """
    if not fence['closed']:
        return None, [{'code': 'presentation_unclosed', 'line': fence['line'],
                       'reason': '展示配置围栏未闭合，其后内容无法可靠区分。'}]
    try:
        parsed = json.loads(fence['text'])
    except ValueError:
        return None, [{'code': 'presentation_json', 'line': fence['line'],
                       'reason': '展示配置不是合法JSON。'}]
    if not isinstance(parsed, list) or not parsed:
        return None, [{'code': 'presentation_shape', 'line': fence['line'],
                       'reason': '展示配置须为非空数组。'}]
    rows, diagnostics = [], []
    for item in parsed:
        if not isinstance(item, dict) or set(item) != {'product', 'title'} and set(item) - PRESENTATION_KEYS:
            diagnostics.append({'code': 'presentation_entry', 'line': fence['line'],
                                'reason': '每项须含product，并只能有title／columns／rows／note。'})
            continue
        product = item.get('product')
        if not isinstance(product, str) or not re.fullmatch(_NAME, product):
            diagnostics.append({'code': 'presentation_entry', 'line': fence['line'],
                                'reason': 'product须为产品槽名。'})
            continue
        row = {'product': product}
        for key in ('title', 'note'):
            if key in item:
                text = item[key]
                if not isinstance(text, str) or not text.strip() or len(text) > 12000:
                    diagnostics.append({'code': 'presentation_text', 'line': fence['line'],
                                        'reason': f'{key}须为非空文本，至多12000字符。'})
                    continue
                row[key] = text
        for key, role in (('columns', 'column_label'), ('rows', 'row_label')):
            if key not in item:
                continue
            mapping = item[key]
            if (not isinstance(mapping, dict) or not mapping
                    or any(not isinstance(k, str) or not k for k in mapping)
                    or any(not isinstance(v, str) or not v.strip() or len(v) > 12000
                           for v in mapping.values())):
                diagnostics.append({'code': 'presentation_text', 'line': fence['line'],
                                    'reason': f'{key}须为字段名到非空文本的对象。'})
                continue
            row[key] = dict(mapping)
        rows.append(row)
    return rows, diagnostics


def parse_author_markdown(text: str) -> AuthorDraft:
    """Read the author's Markdown into internal blocks; never guess or repair it."""
    lines = str(text or '').replace('\r\n', '\n').replace('\r', '\n').split('\n')
    split = _split(lines)
    draft = AuthorDraft()
    fences = [block for block in split if block['kind'] == 'fence']
    # Declarations keep their original rule: only the first top-level fence can
    # be one. The display fence follows the same rule, so nothing later in the
    # document can silently become a control section.
    first = fences[0] if fences else None
    first_kind = first['info'].split(' ')[0] if first is not None else ''
    declared = first if first_kind == CALCULATIONS else None
    if declared is not None:
        draft.calculations, draft.diagnostics = _declaration(declared)
        draft.indivisible = any(row.get('indivisible') for row in draft.diagnostics)
    shown = None
    if declared is not None:
        later = [b for b in fences[1:] if b['info'].split(' ')[0] == PRESENTATION]
        shown = later[0] if later else None
    elif first_kind == PRESENTATION:
        shown = first
    if shown is not None:
        draft.presentation, rows = _presentation(shown)
        draft.diagnostics.extend(rows)
    identities = {row['id'] for row in draft.calculations or ()}
    for block in split:
        if block is declared:
            continue
        if block['kind'] != 'text':
            draft.blocks.append(block)
            continue
        alone = _PRODUCT_ALONE.fullmatch(block['text']) if block['style'] == 'paragraph' else None
        if alone:
            draft.blocks.append({'kind': 'product', 'style': 'paragraph', 'line': block['line'],
                                 'name': alone.group(1), 'runs': [{'ref': alone.group(1)}]})
            continue
        runs = _inline(block['text'], block['line'], draft.diagnostics)
        if declared is not None and block['line'] < declared['line']:
            forward = sorted({run['ref'] for run in runs if 'ref' in run} & identities)
            if forward:
                draft.diagnostics.append({'code': 'calculation_forward_reference', 'line': block['line'],
                                          'reason': '声明须先于依赖它的引用。', 'refs': forward})
        draft.blocks.append({**block, 'runs': runs})
    return draft


SCALAR_KINDS = frozenset({'quantity', 'coordinate', 'date', 'identifier', 'version', 'rule', 'request_literal', 'execution_text'})


def _joined(runs):
    """Merge neighbouring literal text so an unresolved marker reads as one span."""
    merged = []
    for run in runs:
        if 'text' in run and merged and 'text' in merged[-1]:
            merged[-1] = {'text': merged[-1]['text'] + run['text']}
        else:
            merged.append(dict(run))
    return merged


def bind_author_draft(draft: AuthorDraft, view: dict) -> dict:
    """Bind marker names to what this request offers and shape the internal content items.

    A name is the slot the host already shows the model: a product slot for a
    product marker; a scalar slot of the public reference catalogue, or a
    declared value, for a value marker. An item that names something not
    offered carries an ``issue`` and keeps the marker as literal text, so the
    entry can hold that block back with a diagnostic; nothing similar is
    chosen in its place.
    """
    # The same slots the terminal freezes: the catalogue with its shared tables expanded.
    from data_agent.agent.publication.answer_references import expand_reference_tables
    references = expand_reference_tables(view)
    products = view.get('product_slots') or {}
    declared = {row['id'] for row in draft.calculations or ()}
    diagnostics = list(draft.diagnostics)
    collisions = sorted(declared & (set(references) | set(products)))
    if collisions:
        diagnostics.append({'code': 'calculation_id_collision', 'refs': collisions,
                            'reason': '声明id不能覆盖真实产品或标量身份。'})
    content, selected = [], []
    for block in draft.blocks:
        issue = None
        if block['kind'] == 'product':
            if block['name'] in products:
                selected.append(block['name'])
                content.append({'kind': 'product', 'slot': block['name'], 'line': block['line']})
                continue
            issue = {'code': 'product_reference_unknown', 'name': block['name'],
                     'reason': '引用的产品不存在或不可读。'}
            runs = [{'text': '[[product:%s]]' % block['name']}]
        elif block['kind'] != 'text':
            item = {'kind': block['kind'], 'text': block['text'], 'line': block['line']}
            if block.get('raw') is not None:
                # Fenced and indented code publish exactly as written.
                item['raw'] = block['raw']
            content.append(item)
            continue
        else:
            runs = []
            for run in block['runs']:
                name = run.get('ref')
                if name is None:
                    runs.append(run)
                elif name in declared:
                    runs.append({'ref': name, 'declared': True})
                elif name in references and references[name].get('kind') in SCALAR_KINDS:
                    runs.append({'ref': name})
                elif issue is None:
                    issue = {'code': 'value_reference_unknown', 'name': name,
                             'reason': '引用不存在或不可读，不替换成相似对象。'}
                    runs.append({'text': '[[value:%s]]' % name})
                else:
                    runs.append({'text': '[[value:%s]]' % name})
            runs = _joined(runs)
        item = {'kind': 'text', 'style': block['style'], 'line': block['line'], 'runs': runs}
        if issue is not None:
            diagnostics.append({'code': issue['code'], 'line': block['line'], 'name': issue['name'],
                                'reason': issue['reason']})
            item['issue'] = issue
        content.append(item)
    return {'content': content, 'products': selected, 'calculations': draft.calculations,
            'presentation': draft.presentation,
            'diagnostics': diagnostics, 'indivisible': draft.indivisible}
