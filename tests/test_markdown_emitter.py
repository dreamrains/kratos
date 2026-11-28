"""The shared emitter turns the typed author arguments into the frozen Markdown unchanged."""
import pytest

from tests.support.markdown_emitter import UnsupportedAuthorInput, markdown_from_typed


def test_text_and_products_keep_the_composed_order():
    arguments = {'content': [{'purpose': 'interpretation', 'text': '前文。', 'position': 'before_products'},
                             {'product': 'product_0'},
                             {'purpose': 'limitation', 'text': '后文。'}],
                 'products': ['product_2', 'product_0']}

    assert markdown_from_typed(arguments) == '前文。\n\n[[product:product_0]]\n\n[[product:product_2]]\n\n后文。'


def test_runs_become_value_markers_and_declarable_expressions_become_one_fence():
    arguments = {'content': [{'purpose': 'interpretation', 'runs': [
        {'text': '本期 '}, {'ref': 'q1a2b3c4d5'}, {'text': '，前期 '}, {'ref': 'q9z8y7x6w5'},
        {'text': '，差 '}, {'expression': {'op': 'difference', 'inputs': ['q1a2b3c4d5', 'q9z8y7x6w5']}},
        {'text': '，两倍于 '}, {'expression': {'op': 'ratio', 'inputs': ['q1a2b3c4d5', 'q9z8y7x6w5']}},
        {'text': '，原值 '}, {'expression': {'op': 'raw', 'inputs': ['q1a2b3c4d5']}}, {'text': '。'}]}]}

    assert markdown_from_typed(arguments) == (
        '```calculations\n[\n  {\n    "id": "c1",\n    "op": "difference",\n'
        '    "inputs": [\n      "q1a2b3c4d5",\n      "q9z8y7x6w5"\n    ]\n  },\n  {\n    "id": "c2",\n'
        '    "op": "ratio",\n    "inputs": [\n      "q1a2b3c4d5",\n      "q9z8y7x6w5"\n    ]\n  }\n]\n```\n\n'
        '本期 [[value:q1a2b3c4d5]]，前期 [[value:q9z8y7x6w5]]，差 [[value:c1]]，两倍于 [[value:c2]]，原值 [[value:q1a2b3c4d5]]。')


def test_round_trip_through_the_production_parser_keeps_content_and_selection():
    from data_agent.agent.publication.markdown_author import bind_author_draft, parse_author_markdown

    text = markdown_from_typed({'content': [{'purpose': 'interpretation', 'runs': [
        {'text': '合计 '}, {'ref': 'q1a2b3c4d5'}, {'text': '。'}]}, {'product': 'product_1'}]})
    draft = parse_author_markdown(text)
    view = {'answer_references': {'q1a2b3c4d5': {'kind': 'quantity', 'value': 1}},
            'product_slots': {'product_1': {'kind': 'claim', 'ref': 'c'}}}
    bound = bind_author_draft(draft, view)

    assert draft.diagnostics == [] and bound['products'] == ['product_1']
    # text without a position follows the products, as the typed entry composed it
    assert [item['kind'] for item in bound['content']] == ['product', 'text']
    assert bound['content'][1]['runs'] == [{'text': '合计 '}, {'ref': 'q1a2b3c4d5'}, {'text': '。'}]


def test_program_results_and_coordinates_are_cited_or_shown_as_text():
    arguments = {'content': [{'purpose': 'interpretation', 'runs': [
        {'text': '第 '}, {'coordinate_label': 'D7'}, {'text': ' 天合计 '},
        {'program_arithmetic': {'runs': [{'ref': 'q111111111', 'decimals': 0},
                                         {'text': ' 与 '},
                                         {'calculation': {'op': 'difference', 'inputs': ['q111111111', 'q222222222'],
                                                          'result': 'q333333333'}, 'decimals': 2}]}},
        {'text': '。'}]}]}

    assert markdown_from_typed(arguments) == '第 D7 天合计 [[value:q111111111]] 与 [[value:q333333333]]。'


def test_a_hypothetical_example_is_ordinary_text():
    calculation = {'calculation': {'op': 'sum', 'inputs': ['base', 'increase']},
                   'display': {'style': 'raw', 'decimals': 0}}
    example = {'label': '示例', 'constants': {'base': 100, 'increase': 20},
               'runs': [{'text': '基数为 '}, {'constant': 'base'}, {'text': '，增加两成为 '}, calculation]}
    arguments = {'content': [{'purpose': 'conditional_action',
                              'runs': [{'text': '假设 '}, {'example': example}, {'text': '，仅为说明。'}]}]}

    text = markdown_from_typed(arguments)

    assert text == '假设 基数为 100，增加两成为 120，仅为说明。' and '[[value:' not in text and '```' not in text
    assert text.endswith('，仅为说明。')


def test_plain_consultation_is_plain_text():
    assert markdown_from_typed({'content': [{'purpose': 'knowledge', 'text': '0.05 只是文字。'}]}) == '0.05 只是文字。'
    assert markdown_from_typed({'content': []}) == ''


@pytest.mark.parametrize('run', [
    {'expression': {'op': 'negate', 'inputs': ['q1a2b3c4d5']}},
    {'expression': {'op': 'percentage_display', 'inputs': ['q1a2b3c4d5']}},
])
def test_inputs_without_a_frozen_carrier_are_refused_not_changed(run):
    with pytest.raises(UnsupportedAuthorInput, match='no frozen Markdown carrier'):
        markdown_from_typed({'content': [{'purpose': 'interpretation', 'runs': [run]}]})
    with pytest.raises(UnsupportedAuthorInput, match='presentation slots'):
        markdown_from_typed({'content': [], 'presentation': [{'slot': 'ps_1', 'text': 'x'}]})
