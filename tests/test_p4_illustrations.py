"""Original numeric capabilities with a separate, host-checked authority."""
from copy import deepcopy
from decimal import Decimal

import pytest

from data_agent.agent.publication.answer_references import compile_runs, validate_host_bindings
from data_agent.agent.publication.contracts import ContractError
from data_agent.agent.publication.review_contract import quantity_atoms
from tests.test_single_review_v8 import request, scoped, live_evaluate


def conversion_example():
    return {'label': '示例：', 'constants': {'population': 100, 'converted': 10}, 'runs': [
        {'text': '示例：'}, {'constant': 'population'}, {'text': ' 人中 '},
        {'constant': 'converted'}, {'text': ' 人转化，比例为 '},
        {'calculation': {'op': 'ratio', 'inputs': ['converted', 'population']},
         'display': {'style': 'percent', 'decimals': 0}}, {'text': '。'}]}


def correction_example():
    return {'label': '原文', 'constants': {'population': 22400, 'rate': .051}, 'runs': [
        {'label': '2026-09-07', 'kind': 'date'}, {'text': '使用版本'},
        {'label': 'v2', 'kind': 'version'}, {'text': '。原文‘'},
        {'denied_quote': '22400人×5.1%约1.14万人', 'denial': '是错误说法'},
        {'text': '’是错误说法；正确约'},
        {'calculation': {'op': 'product', 'inputs': ['population', 'rate']},
         'display': {'style': 'raw', 'decimals': 0}}, {'text': '人。'}]}


def test_original_ratio_example_is_bound_without_any_product():
    example = conversion_example()
    assert Decimal(10) / Decimal(100) == Decimal('.1')
    compiled = compile_runs([{'example': example}], {})
    assert compiled['text'] == '示例：100 人中 10 人转化，比例为 10%。'
    assert compiled['claim_refs'] == compiled['selected_claim_refs'] == []
    q = scoped(compiled['text'], curve=False)
    q['parts'][0]['host_bindings'] = compiled['host_bindings']
    assert quantity_atoms(q, q['parts'][0]) == []
    result, status = live_evaluate(q, {'p': 'accept'})
    assert status == 'reviewed' and result['p']['disposition'] == 'accept', result


def test_original_correction_keeps_denied_quote_separate_from_correct_arithmetic():
    compiled = compile_runs([{'example': correction_example()}], {})
    exact = Decimal(22400) * Decimal('.051')
    assert exact == Decimal('1142.4') and exact.quantize(Decimal(1)) == Decimal(1142)
    assert compiled['text'] == '2026-09-07使用版本v2。原文‘22400人×5.1%约1.14万人’是错误说法；正确约1142人。'
    q = request(compiled['text'], curve=False)
    q['parts'][0]['host_bindings'] = compiled['host_bindings']
    assert not quantity_atoms(q, q['parts'][0])
    assert all(binding['proof']['authority'] == 'illustration_only_not_result_or_rule'
               for binding in validate_host_bindings(q, q['parts'][0]))


@pytest.mark.parametrize('fault', ['bare_number', 'zero', 'nonfinite', 'foreign', 'wrong_result', 'partial_label', 'lost_denial'])
def test_example_proofs_reject_invalid_or_tampered_declarations(fault):
    example = conversion_example()
    if fault == 'bare_number': example['runs'].append({'text': '实际结果20。'})
    elif fault == 'zero': example['constants']['population'] = 0
    elif fault == 'nonfinite': example['constants']['population'] = float('nan')
    elif fault == 'foreign': example['runs'][5]['calculation']['inputs'][0] = 'real_claim'
    elif fault == 'partial_label': example['runs'].append({'label': '2026-09', 'kind': 'date'})
    elif fault == 'lost_denial':
        example = correction_example()
        example['runs'][5]['text'] = '’；正确约'
    if fault != 'wrong_result':
        with pytest.raises(ContractError): compile_runs([{'example': example}], {})
        return
    compiled = compile_runs([{'example': example}], {})
    q = request(compiled['text'], curve=False)
    q['parts'][0]['host_bindings'] = deepcopy(compiled['host_bindings'])
    q['parts'][0]['host_bindings'][0]['proof']['roles'][-1]['literal'] = '20%'
    with pytest.raises(ContractError): validate_host_bindings(q, q['parts'][0])
