"""Frozen Markdown author entry (C03): the parser reads blocks and never guesses."""
import pytest

from data_agent.agent.publication.markdown_author import bind_author_draft, parse_author_markdown

CONTRACT = """```calculations
[
  {
    "id": "d1",
    "op": "difference",
    "inputs": ["p1.current", "p1.previous"]
  }
]
```

本期值为 [[value:p1.current]]，较前期增加 [[value:d1]]。

[[product:p1]]

这个比较尚不能区分季节性与促销影响。
"""


def _blocks(draft, kind='text'):
    return [block for block in draft.blocks if block['kind'] == kind]


def test_contract_example_reads_declaration_values_and_product_position():
    draft = parse_author_markdown(CONTRACT)

    assert draft.calculations == [{'id': 'd1', 'op': 'difference', 'inputs': ['p1.current', 'p1.previous']}]
    assert draft.diagnostics == [] and not draft.indivisible
    # the declaration fence is consumed, never shown as code
    assert [block['kind'] for block in draft.blocks] == ['text', 'product', 'text']
    values, product, closing = draft.blocks
    assert values['runs'] == [{'text': '本期值为 '}, {'ref': 'p1.current'},
                              {'text': '，较前期增加 '}, {'ref': 'd1'}, {'text': '。'}] and values['line'] == 11
    assert product == {'kind': 'product', 'name': 'p1', 'style': 'paragraph', 'line': 13, 'runs': [{'ref': 'p1'}]}
    assert closing['runs'] == [{'text': '这个比较尚不能区分季节性与促销影响。'}]
    assert closing['line'] == 15


def test_plain_consultation_needs_no_declaration_and_numbers_stay_text():
    draft = parse_author_markdown('p 值是在零假设成立时得到同样或更极端结果的概率。\n\n0.05、100 次、2016 年都是普通文字。')

    assert draft.calculations is None and draft.diagnostics == []
    assert [block['runs'] for block in _blocks(draft)] == [
        [{'text': 'p 值是在零假设成立时得到同样或更极端结果的概率。'}],
        [{'text': '0.05、100 次、2016 年都是普通文字。'}]]


def test_empty_or_whitespace_output_has_no_blocks_and_no_diagnostics():
    for text in ('', '   \n\n  ', None):
        assert parse_author_markdown(text).blocks == []
        assert parse_author_markdown(text).diagnostics == [] and parse_author_markdown(text).calculations is None


def test_markers_shown_as_examples_keep_their_literal_meaning():
    text = ('行内代码 `[[value:not_expanded]]` 与 [[value:kept]]。\n\n'
            '```python\nprint("[[value:in_fence]]")\n```\n\n'
            '    indented [[value:indented]]\n\n'
            '> 引用里的 [[value:quoted]]\n\n'
            '转义 \\[[value:escaped]] 结束。')
    draft = parse_author_markdown(text)

    references = {run['ref'] for block in _blocks(draft) for run in block['runs'] if 'ref' in run}
    assert references == {'kept'} and draft.diagnostics == []
    literal = '\n'.join(block['text'] for block in draft.blocks)
    for shown in ('[[value:not_expanded]]', '[[value:in_fence]]', '[[value:quoted]]', '[[value:escaped]]'):
        assert shown in literal
    assert [block['kind'] for block in draft.blocks] == ['text', 'fence', 'code', 'quote', 'text']


def test_only_the_first_top_level_fence_can_declare():
    later = '说明。\n\n```python\npass\n```\n\n```calculations\n[{"id": "d1", "op": "ratio", "inputs": ["a", "b"]}]\n```\n\n比值 [[value:d1]]。'
    draft = parse_author_markdown(later)

    assert draft.calculations is None
    assert [block['info'] for block in draft.blocks if block['kind'] == 'fence'] == ['python', 'calculations']
    assert any(run == {'ref': 'd1'} for block in _blocks(draft) for run in block['runs'])
    # a fence inside a list or quote is not top-level either
    nested = '- 项一\n\n  ```calculations\n  [{"id": "d1", "op": "ratio", "inputs": ["a", "b"]}]\n  ```\n'
    assert parse_author_markdown(nested).calculations is None
    assert parse_author_markdown('> ```calculations\n> []\n> ```').calculations is None


def test_an_indented_or_unclosed_fence_is_not_a_declaration():
    unclosed = '```calculations\n[{"id": "d1", "op": "ratio", "inputs": ["a", "b"]}]\n\n之后的正文 [[value:d1]]。'
    draft = parse_author_markdown(unclosed)

    assert draft.calculations is None and draft.indivisible
    assert [row['code'] for row in draft.diagnostics] == ['calculations_unclosed']


@pytest.mark.parametrize('body,code', [
    ('not json', 'calculations_json'),
    ('{}', 'calculations_shape'),
    ('[]', 'calculations_shape'),
    ('[{"id": "d1", "op": "difference", "inputs": ["a"]}]', 'calculations_declaration'),
    ('[{"id": "d1", "op": "difference", "inputs": ["a", "b", "c"]}]', 'calculations_declaration'),
    ('[{"id": "d1", "op": "mean", "inputs": ["a"]}]', 'calculations_declaration'),
    ('[{"id": "d1", "op": "sum", "inputs": []}]', 'calculations_declaration'),
    ('[{"id": "d1", "op": "difference", "inputs": ["a", "b"], "note": "x"}]', 'calculations_declaration'),
    ('[{"id": "d1", "op": "difference", "inputs": ["a", "b"]}, {"id": "d1", "op": "ratio", "inputs": ["a", "b"]}]',
     'calculations_declaration'),
])
def test_declaration_faults_are_local_diagnostics_and_the_text_is_still_read(body, code):
    draft = parse_author_markdown('```calculations\n' + body + '\n```\n\n正文里的 0.05 仍是文字。')

    assert [row['code'] for row in draft.diagnostics] == [code] and not draft.indivisible
    assert _blocks(draft)[0]['runs'] == [{'text': '正文里的 0.05 仍是文字。'}]


def test_a_valid_row_survives_beside_an_invalid_one():
    body = '[{"id": "ok", "op": "sum", "inputs": ["a", "b", "a"]}, {"id": "bad", "op": "exp", "inputs": ["a"]}]'
    draft = parse_author_markdown('```calculations\n' + body + '\n```\n')

    assert draft.calculations == [{'id': 'ok', 'op': 'sum', 'inputs': ['a', 'b', 'a']}]
    assert [(row['code'], row['id']) for row in draft.diagnostics] == [('calculations_declaration', 'bad')]


def test_a_declaration_must_precede_the_value_that_uses_it():
    draft = parse_author_markdown('前期差 [[value:d1]]。\n\n```calculations\n[{"id": "d1", "op": "difference", "inputs": ["a", "b"]}]\n```\n\n后期 [[value:d1]]。')

    assert [(row['code'], row['refs']) for row in draft.diagnostics] == [('calculation_forward_reference', ['d1'])]
    assert draft.calculations[0]['id'] == 'd1'


def test_product_marker_selects_and_places_a_product_only_on_its_own():
    draft = parse_author_markdown('前文。\n\n  [[product:p1]]  \n\n后文 [[product:p2]]。')

    assert draft.blocks[1] == {'kind': 'product', 'name': 'p1', 'style': 'paragraph', 'line': 3, 'runs': [{'ref': 'p1'}]}
    assert [row['code'] for row in draft.diagnostics] == ['product_marker_not_alone']
    assert draft.blocks[2]['runs'] == [{'text': '后文 [[product:p2]]。'}]


def test_lists_and_tables_are_blocks_and_expand_values_inside():
    text = ('| 列A | 列B |\n| --- | --- |\n| 1 | [[value:d1]] |\n\n'
            '- 第一点 [[value:d1]]\n- 第二点\n  续行 [[value:d2]]\n\n收尾。')
    draft = parse_author_markdown(text)

    assert [(block['style'], block['line']) for block in _blocks(draft)] == [('table', 1), ('list', 5), ('paragraph', 9)]
    table, items, tail = _blocks(draft)
    assert [run for run in table['runs'] if 'ref' in run] == [{'ref': 'd1'}]
    assert [run['ref'] for run in items['runs'] if 'ref' in run] == ['d1', 'd2']
    assert items['text'].count('\n') == 2 and tail['runs'] == [{'text': '收尾。'}]


def test_headings_breaks_and_unknown_brackets_are_ordinary_text():
    draft = parse_author_markdown('## 标题 [[value:d1]]\n\n---\n\n参见 [[not a marker]] 与 [[value:]] 与 {{x}}。')

    styles = [(block['style'], block['runs']) for block in _blocks(draft)]
    assert styles[0] == ('heading', [{'text': '## 标题 '}, {'ref': 'd1'}])
    assert styles[1:] == [('rule', [{'text': '---'}]),
                          ('paragraph', [{'text': '参见 [[not a marker]] 与 [[value:]] 与 {{x}}。'}])]
    assert draft.diagnostics == []


def _view():
    return {'answer_references': {'q1a2b3c4d5': {'kind': 'quantity', 'value': 120, 'unit': '元'},
                                  'q9z8y7x6w5': {'kind': 'quantity', 'value': 12, 'unit': '条'},
                                  'i0p9o8i7u6': {'kind': 'identifier', 'text': 'orders'},
                                  't5t5t5t5t5': {'kind': 'execution_text', 'text': '程序'}},
            'product_slots': {'product_0': {'kind': 'claim', 'ref': 'c1'}, 'product_1': {'kind': 'artifact', 'ref': 'a1'}}}


def test_marker_names_are_the_slots_the_host_already_offers():
    draft = parse_author_markdown('本期 [[value:q1a2b3c4d5]] 元，标识 [[value:i0p9o8i7u6]]。\n\n[[product:product_1]]')
    bound = bind_author_draft(draft, _view())

    assert bound['diagnostics'] == []
    assert [item['kind'] for item in bound['content']] == ['text', 'product']
    assert bound['content'][0]['runs'] == [{'text': '本期 '}, {'ref': 'q1a2b3c4d5'}, {'text': ' 元，标识 '},
                                           {'ref': 'i0p9o8i7u6'}, {'text': '。'}]
    assert bound['products'] == ['product_1'] and bound['content'][1]['slot'] == 'product_1'


def test_unknown_names_stay_literal_with_a_local_diagnostic_and_nothing_is_guessed():
    draft = parse_author_markdown('合计 [[value:q000000000]] 与 [[value:t5t5t5t5t5]]。' + chr(10) * 2 + '[[product:product_9]]')
    bound = bind_author_draft(draft, _view())

    assert [(row['code'], row['name']) for row in bound['diagnostics']] == [
        ('value_reference_unknown', 'q000000000'), ('product_reference_unknown', 'product_9')]
    # each affected item carries its first problem and keeps the marker as text
    assert bound['content'][0]['issue'] == {'code': 'value_reference_unknown', 'name': 'q000000000',
                                           'reason': '引用不存在或不可读，不替换成相似对象。'}
    # The offered execution text binds as the contract says ('可用[[value:标量槽名]]引用'); only the unknown name stays literal.
    assert bound['content'][0]['runs'] == [{'text': '合计 [[value:q000000000]] 与 '}, {'ref': 't5t5t5t5t5'}, {'text': '。'}]
    assert bound['products'] == [] and bound['content'][1]['issue']['code'] == 'product_reference_unknown'
    assert bound['content'][1]['runs'] == [{'text': '[[product:product_9]]'}]


def test_a_declared_value_is_marked_for_the_arithmetic_owner_and_cannot_shadow_a_slot():
    text = ('```calculations\n[{"id": "d1", "op": "sum", "inputs": ["q1a2b3c4d5", "q9z8y7x6w5"]},\n'
            ' {"id": "q9z8y7x6w5", "op": "ratio", "inputs": ["q1a2b3c4d5", "q9z8y7x6w5"]}]\n```\n\n'
            '合计 [[value:d1]]。')
    bound = bind_author_draft(parse_author_markdown(text), _view())

    assert bound['content'][0]['runs'] == [{'text': '合计 '}, {'ref': 'd1', 'declared': True}, {'text': '。'}]
    assert [row['code'] for row in bound['diagnostics']] == ['calculation_id_collision']
    assert bound['diagnostics'][0]['refs'] == ['q9z8y7x6w5']


def test_code_and_quote_blocks_are_passed_through_as_literal_text():
    bound = bind_author_draft(parse_author_markdown('> 引用\n\n```\ncode\n```'), _view())

    assert [(item['kind'], item['text']) for item in bound['content']] == [('quote', '> 引用'), ('fence', 'code')]
    assert bound['calculations'] is None and bound['indivisible'] is False
