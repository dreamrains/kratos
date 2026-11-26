from tests.support.publication_inputs import persist_original_data
"""Source provenance, bounded language, and unsupported descriptions of original data."""
from tests.support.component_drafts import component_snapshot

import pytest

from tests.support.synthesis_publication import (
    _calendar_comparison,
    _open_answer,
    _period_percent_run,
    _python_result,
)
from tests.test_trusted_publication_runtime import request as _v2_request
from tests.test_trusted_publication_semantics import engine, execute as _v2_execute


def test_constant_sample_does_not_license_data_origin_or_population_claims(engine):
    loop,_=_python_result(engine,{'amount':10,'rows':12})
    host=component_snapshot(loop)
    for text,disposition in [('amount 全等于 10，极可能是脱敏/占位/示意数据，真实业务波动为零。', 'reject'), ('amount 全等于 10；需确认该文件是否为占位或样例数据。', 'accept')]:
        runs=_table_number(host,text,'10',['amount'])
        answer,calls=_open_answer(host,text,disposition,runs=runs)
        assert len(calls)==1 and calls[0]['parts'][0]['text']==text
        assert (text in answer['body'])==(disposition=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        assert calls[0]['claims']==[{k:c[k] for k in ('id','label','value','unit','scope','limitations','target','derivation') if k in c} for c in host.as_dict()['claims']]


def test_program_literal_citation_never_grants_method_or_unknown_percentage(engine):
    from data_agent.agent.publication.answer_references import build_reference_catalog,compile_runs
    from data_agent.agent.publication.contracts import ContractError
    loop,_=_python_result(engine,{'amount':10,'rows':12})
    host=component_snapshot(loop)
    text='amount 原程序输出为10；方法仍未独立验证。'
    runs=_table_number(host,text,'10',['amount'])
    answer,_=_open_answer(host,text,'accept',runs=runs)
    assert text in answer['body'] and answer['requirement_outcomes'][0]['status']=='partial'
    assert all(c['target']['completion_gap'] for c in answer['source_snapshot']['claims'])
    catalog=build_reference_catalog(host.as_dict()['claims'])
    from tests.support.primary_text import exact_ref
    cid=host.as_dict()['claims'][0]['id']
    ref=exact_ref(catalog,cid,['amount'])
    with pytest.raises(ContractError) as failure:
        compile_runs([{'ref':ref,'display':{'style':'percent','decimals':0}}],catalog)
    assert failure.value.code=='answer_reference_unit'


def test_plain_language_non_ledger_inference_is_rejected(engine):
    loop,_=_python_result(engine,{'amount':10,'rows':12})
    host=component_snapshot(loop)
    for text,disposition in [('每笔 amount 都是 10。这大概率是份占位/样例数据，不是真账本。', 'reject')]:
        answer,calls=_open_answer(host,text,disposition)
        assert len(calls)==1 and calls[0]['parts'][0]['text']==text
        assert (text in answer['body'])==(disposition=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        assert calls[0]['claims']==[{k:c[k] for k in ('id','label','value','unit','scope','limitations','target','derivation') if k in c} for c in host.as_dict()['claims']]


def test_unqualified_human_rule_and_constructed_sample_claims_are_rejected(engine):
    loop,_=_calendar_comparison(engine,('2026-01-01','2026-01-06','2026-01-07','2026-01-12'))
    host=component_snapshot(loop)
    for text,disposition in [('样本极小（12 行）且为人为规则数据。', 'reject'), ('各来源均上涨 10%，呈现出构造样例特征，更可能是数据本身为样例。', 'reject'), ('各来源均上涨 10%；需确认该文件是否为构造样例。', 'accept')]:
        runs=_period_percent_run(host,text) if '10%' in text else None
        answer,calls=_open_answer(host,text,disposition,runs=runs)
        assert len(calls)==1 and calls[0]['parts'][0]['text']==text
        assert (text in answer['body'])==(disposition=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        assert calls[0]['claims']==[{k:c[k] for k in ('id','label','value','unit','scope','limitations','target','derivation') if k in c} for c in host.as_dict()['claims']]


@pytest.mark.parametrize('text', [
    '该数据是测试数据。',
    '该样本由机器生成。',
    '这是合成数据。',
    '这个文件是人工构造的。',
    '这些记录并非真实账本。',
    '该文件是单一取值的样例数据。',
    '数据来源分类：占位数据。',
    '当前交付的这份文件属于测试数据。',
])
def test_fixed_provenance_rejection_preserves_eight_original_inputs_and_host_facts(text, engine):
    # The eight distinct original inputs remain. A supplied reject tests the
    # host's local disposition only, not natural provenance classification.
    loop, _ = _python_result(engine, {'amount': 10, 'rows': 7})
    host = component_snapshot(loop)
    answer, calls = _open_answer(host, text, 'reject')
    assert len(calls) == 1 and calls[0]['parts'][0]['text'] == text
    assert text not in answer['body']
    assert answer['source_snapshot']['claims'] == host.as_dict()['claims']


@pytest.mark.parametrize("text", [
    "需确认该数据是否为测试数据。",
    "尚不清楚该样本是否由机器生成。",
    "无法判断这些记录是否来自真实账本。",
    "分析文件: M01-sales.csv",
])
def test_bounded_provenance_language_and_source_labels_publish(text,engine):
    loop,_=_python_result(engine,{'amount':10,'rows':7},dataset='M01-sales.csv' if text=='分析文件: M01-sales.csv' else 'original')
    host=component_snapshot(loop)
    runs=None
    if text=='分析文件: M01-sales.csv':
        from data_agent.agent.publication.answer_references import build_reference_catalog
        catalog=build_reference_catalog(host.as_dict()['claims'])
        ref,=[key for key,row in catalog.items() if row['kind']=='identifier' and row['text']=='M01-sales.csv']
        runs=[{'text':'分析文件: '},{'ref':ref}]
    answer,calls=_open_answer(host,text,'accept',runs=runs)
    assert len(calls)==1 and calls[0]['parts'][0]['text']==text
    assert (text in answer['body'])==('accept'=='accept')
    assert answer['source_snapshot']['claims']==host.as_dict()['claims']


def test_structured_provenance_fact_licenses_the_matching_assertion_only(engine):
    loop,_=_python_result(engine,{'metadata':{'provenance':'synthetic'}})
    host=component_snapshot(loop)
    assert host.as_dict()['claims'][0]['value']['metadata']['provenance']=='synthetic'
    for text,disposition in [('这是合成数据。','accept'),('该样本由机器生成。','reject')]:
        answer,calls=_open_answer(host,text,disposition)
        assert (text in answer['body'])==(disposition=='accept')
        assert calls[0]['claims'][0]['value']=={'metadata':{'provenance':'synthetic'}}


def test_provenance_question_is_not_misread_as_an_asserted_origin(engine):
    loop,_=_python_result(engine,{'amount':10,'rows':12})
    host=component_snapshot(loop)
    for text,disposition in [('请确认该文件是完整、抽样还是测试数据？', 'accept')]:
        answer,calls=_open_answer(host,text,disposition)
        assert len(calls)==1 and calls[0]['parts'][0]['text']==text
        assert (text in answer['body'])==(disposition=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        assert calls[0]['claims']==[{k:c[k] for k in ('id','label','value','unit','scope','limitations','target','derivation') if k in c} for c in host.as_dict()['claims']]


def test_ordinary_sample_size_language_is_not_a_provenance_classification(engine):
    import pandas as pd
    loop,_=engine
    persist_original_data(loop,'observations',pd.DataFrame({'amount':[10]*7}))
    _v2_request(loop,'说明当前七条观测的样本量与不确定性。',{'kind':'measurement',
        'scope':{'datasets':['observations'],'quantity':'rows'}},purposes=['interpretation'])
    _,receipt=_v2_execute(loop,'describe_dataset',{'name':'observations','record_count':True})
    assert receipt['shape']['rows']==7
    host=component_snapshot(loop)
    for text,disposition in [('The observed sample size is 7, so uncertainty remains high.', 'accept')]:
        from data_agent.agent.publication.answer_references import build_reference_catalog
        from tests.support.primary_text import exact_ref,replace_spans
        claim,=[c for c in host.as_dict()['claims'] if c['target'].get('statistic')=='rows']
        assert claim['value']==7
        ref=exact_ref(build_reference_catalog(host.as_dict()['claims']),claim['id'],[])
        start=text.index('7')
        answer,calls=_open_answer(host,text,disposition,runs=replace_spans(text,[(start,start+1,{'ref':ref})]))
        assert len(calls)==1 and calls[0]['parts'][0]['text']==text
        assert (text in answer['body'])==(disposition=='accept')
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        assert calls[0]['claims']==[{k:c[k] for k in ('id','label','value','unit','scope','limitations','target','derivation') if k in c} for c in host.as_dict()['claims']]


@pytest.mark.parametrize("text,disposition", [
    ("下面用一个样例说明计算过程。",'accept'),
    ("附上演示数据的加载代码。",'accept'),
    ("这不是占位数据，是真实流水。",'reject'),
    ("请问这是不是测试数据？",'accept'),
    ("这是否为真实流水尚未证实；文件字节与计算身份可核不等于真实业务来源已证实。",'accept'),
])
def test_non_assertive_or_negated_provenance_mentions_publish(text,disposition,engine):
    loop,_=_python_result(engine,{'amount':10,'rows':7})
    host=component_snapshot(loop)
    # Concrete counterevidence to the original false-positive classification:
    # the true program returned only two numbers, with no provenance assertion.
    assert [c['value'] for c in host.as_dict()['claims']]==[{'amount':10,'rows':7}]
    answer,calls=_open_answer(host,text,disposition)
    assert len(calls)==1 and calls[0]['parts'][0]['text']==text
    assert (text in answer['body'])==(disposition=='accept')
    assert answer['source_snapshot']['claims']==host.as_dict()['claims']


def _table_number(host,text,literal,path):
    """Name the original Python output field before checking its display."""
    from data_agent.agent.publication.answer_references import build_reference_catalog
    from tests.support.primary_text import exact_ref,replace_spans
    claim,=[c for c in host.as_dict()['claims'] if any(
        b['result_path']==['result_data','published'] for b in c['basis_refs'])]
    ref=exact_ref(build_reference_catalog(host.as_dict()['claims']),claim['id'],path)
    assert text.count(literal)==1
    start=text.index(literal)
    return replace_spans(text,[(start,start+len(literal),{'ref':ref})])


from copy import deepcopy
from tests.support.component_drafts import model_product_slots
from tests.support.execution_authorization import business_scope as scope
from tests.support.publication_runtime import native_tool_receipt
from tests.test_trusted_publication_semantics import engine as core_engine

@pytest.mark.parametrize('case', ['midnight', 'restricted_gap', 'same_tz', 'field_limited'])
def test_synthesis_keeps_each_sources_raw_contributions_fields_and_structural_unknown(core_engine, case):
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.products import read_products, tool_display_projection
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    from tests.support.native_publication_cases import _synthesis_original_inputs
    original, inputs, args, declaration, permission, expected = _synthesis_original_inputs(case)
    for name, data in inputs.items():
        persist_original_data(loop, name, data)
    root = native_operation_request(loop, original, ['synthesize_time_series'])
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    author = authorize_existing_request(loop, permitted=['synthesize_time_series'], business_scope=permission, proposed=[ToolCall('original_alignment', 'synthesize_time_series', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'synthesize_time_series', args)
    assert rid and result['aligned_data'] == expected and (result['aligned_rows'] == len(expected))
    assert result['source_identities'].keys() == {'left', 'right'}
    if case == 'invalid':
        assert result['observation']['left']['rows'] == 4 and result['observation']['left']['effective_rows'] == 2 and (result['observation']['left']['excluded_rows'] == 2)
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    whole = next((row for row in claims if row['basis_refs'][0]['result_path'] == ['aligned_data']))
    public = tool_display_projection(loop.context, receipt, {'summary': encode(result), 'data': result})
    assert 'UNSELECTED_SOURCE_Alice' not in encode(public)
    from data_agent.agent.execution_authorization import publication_output_scope
    from data_agent.agent.operation_effects import _operation_effect
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions, product_detail_paths
    effect = _operation_effect(*load_receipt_result(session_id=loop.session_id, receipt_id=rid, operation=True))
    output_scope = publication_output_scope(loop)
    rows = catalogue(claims, effects=[effect], state=loop.context.analysis_state)
    excluded = disclosure_exclusions(*output_scope, rows, claims, [], [effect])
    allowed = case not in {'partial_hour', 'midnight', 'restricted_gap', 'field_limited'}
    assert (whole['id'] not in excluded) is allowed
    if not allowed:
        assert effect['id'] not in excluded
    paths = product_detail_paths(output_scope, claims, [effect])
    product = whole if allowed else effect
    base = ['target' if allowed else 'details', 'synthesis_method']
    assert [*base, 'method'] in paths[product['id']] and [*base, 'grain'] in paths[product['id']]
    if case == 'full_source':
        assert all(([*base, 'observation', name, 'rows'] in paths[product['id']] for name in ('left', 'right')))
        assert [*base, 'coverage', 'left', 'start'] in paths[product['id']]
        assert [*base, 'metric_map', 'right'] in paths[product['id']]
    assert len(author.requests) == 1 and (not loop.context.analysis_state.accepted_answers)


@pytest.mark.parametrize('route,case', [('registry', c) for c in ('hourly', 'partial_hour', 'gaps', 'full_source', 'invalid')] + [('direct', 'hourly'), ('automatic', 'hourly')])
def test_synthesis_keeps_each_sources_raw_contributions_fields_and_structural_unknown_publication(core_engine, route, case):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.contracts import encode, digest
    from data_agent.agent.publication.products import read_products, tool_display_projection
    from data_agent.agent.publication.renderer import Renderer
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view, accepted_product_detail_paths
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_record
    loop, cfg = core_engine
    from tests.support.native_publication_cases import _synthesis_original_inputs
    original, inputs, args, declaration, permission, expected = _synthesis_original_inputs(case)
    for name, data in inputs.items():
        persist_original_data(loop, name, data)
    root = native_operation_request(loop, original, ['synthesize_time_series'])
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    author = authorize_existing_request(loop, permitted=['synthesize_time_series'], business_scope=permission, proposed=[ToolCall('original_alignment', 'synthesize_time_series', args)])
    rid, result = native_tool_receipt(loop, route, 'synthesize_time_series', args)
    assert rid and result['aligned_data'] == expected and (result['aligned_rows'] == len(expected))
    assert result['source_identities'].keys() == {'left', 'right'}
    if case == 'invalid':
        assert result['observation']['left']['rows'] == 4 and result['observation']['left']['effective_rows'] == 2 and (result['observation']['left']['excluded_rows'] == 2)
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    whole = next((row for row in claims if row['basis_refs'][0]['result_path'] == ['aligned_data']))
    public = tool_display_projection(loop.context, receipt, {'summary': encode(result), 'data': result})
    assert 'UNSELECTED_SOURCE_Alice' not in encode(public)
    from data_agent.agent.execution_authorization import publication_output_scope
    from data_agent.agent.operation_effects import _operation_effect
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions, product_detail_paths
    effect = _operation_effect(*load_receipt_result(session_id=loop.session_id, receipt_id=rid, operation=True))
    output_scope = publication_output_scope(loop)
    rows = catalogue(claims, effects=[effect], state=loop.context.analysis_state)
    excluded = disclosure_exclusions(*output_scope, rows, claims, [], [effect])
    allowed = case not in {'partial_hour', 'midnight', 'restricted_gap', 'field_limited'}
    assert (whole['id'] not in excluded) is allowed
    if not allowed:
        assert effect['id'] not in excluded
    paths = product_detail_paths(output_scope, claims, [effect])
    product = whole if allowed else effect
    base = ['target' if allowed else 'details', 'synthesis_method']
    assert [*base, 'method'] in paths[product['id']] and [*base, 'grain'] in paths[product['id']]
    if case == 'full_source':
        assert all(([*base, 'observation', name, 'rows'] in paths[product['id']] for name in ('left', 'right')))
        assert [*base, 'coverage', 'left', 'start'] in paths[product['id']]
        assert [*base, 'metric_map', 'right'] in paths[product['id']]
    assert len(author.requests) == 1 and (not loop.context.analysis_state.accepted_answers)
    runtime.publication_prompt(loop)
    offered = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = offered
    view = json.loads(offered.view_json)
    refs = {row['ref'] for row in model_product_slots(view).values()}
    if route == 'registry' and case == 'full_source':
        from data_agent.agent.publication.snapshots import freeze_host_snapshot
        from data_agent.agent.publication.contracts import ContractError
        host = loop._publication_runtime.snapshot.as_dict()
        mechanical = deepcopy(host)
        assert freeze_host_snapshot(**mechanical).digest == loop._publication_runtime.snapshot.digest
        for product_kind in ('claim', 'effect'):
            for fault in ('owner', 'bool_count', 'timezone', 'extra'):
                changed = deepcopy(mechanical)
                item = next((row for row in changed['claims' if product_kind == 'claim' else 'effects'] if row.get('id') == whole['id'] or (product_kind == 'effect' and row.get('receipt_id') == rid)))
                target = item['target' if product_kind == 'claim' else 'details']
                method = target['synthesis_method']
                if fault == 'owner':
                    if product_kind == 'claim':
                        item['target']['tool'] = 'describe_dataset'
                    else:
                        item['action'] = 'clean_data'
                elif fault == 'bool_count':
                    method['observation']['left']['rows'] = True
                elif fault == 'timezone':
                    method['coverage']['right']['timezone'] = 'PRIVATE_TIMEZONE_Alice'
                else:
                    method['raw_note'] = 'PRIVATE_Alice'
                with pytest.raises(ContractError):
                    freeze_host_snapshot(**changed)
    allowed = case not in {'partial_hour', 'midnight', 'restricted_gap', 'field_limited'}
    assert (whole['id'] in refs) is allowed
    if allowed:
        kind, product = ('claim', whole)
    else:
        kind = 'effect'
        product = next((row for row in loop._publication_runtime.snapshot.as_dict()['effects'] if row['receipt_id'] == rid))
    selected, = [slot for slot, row in model_product_slots(view).items() if row['kind'] == kind and row['ref'] == product['id']]
    poisoned = deepcopy(whole)
    poisoned['scope'].update(population='PRIVATE_POPULATION_Alice', grain='PRIVATE_GRAIN_Alice', time_scope=encode({'parameters': {'condition': 'PRIVATE_PARAMETER_Alice'}, 'other': 'PRIVATE_OTHER_Alice'}))
    renderer = Renderer(product_detail_paths=loop._publication_runtime.product_detail_paths)
    renderer.add_product('claim', poisoned, context=[poisoned], part_id='original_scope', requirement_ids=[root['id']])
    assert all((marker not in renderer.body for marker in ('PRIVATE_POPULATION_Alice', 'PRIVATE_GRAIN_Alice', 'PRIVATE_PARAMETER_Alice', 'PRIVATE_OTHER_Alice')))
    reviewer = _NativeProductModel('', None, None, None, [], review_original=original, review_proposals=[declaration], authorization_permissions='all')
    loop.auxiliary_llm_client = reviewer
    response = Response(tool_calls=[ToolCall('publish_alignment', 'submit_answer', {'products': [selected], 'content': []})])
    response.request_frame = offered
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and 'Alice' not in body and ('日标签' in body)
    if allowed:
        assert all((has_record(body, row) for row in expected))
    else:
        assert not any((has_record(body, row) for row in expected))
        assert any((row['status'] != 'answered' for row in loop._accepted_answer['requirement_outcomes']))
        assert '对齐对象已创建' in body
    assert len(author.requests) == 1 and len(reviewer.audit_requests) <= 1
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    path = cfg.sessions_resolved / loop.session_id / reference['path']
    raw = path.read_bytes()
    answer = read_answer(loop.session_id, reference)
    paths = accepted_product_detail_paths(answer, kind, product['id'])
    base = ['target' if kind == 'claim' else 'details', 'synthesis_method']
    if kind == 'claim':
        assert [*base, 'method'] in paths and [*base, 'grain'] in paths
        assert not any((path[:2] == ['target', 'synthesis_contributions'] for path in paths))
    if case == 'invalid':
        assert [*base, 'observation', 'left', 'rows'] not in paths and [*base, 'observation', 'left', 'effective_rows'] in paths
    if case == 'full_source':
        assert body.count('<details><summary>源整体审计</summary>') == 2
        assert [*base, 'observation', 'left', 'rows'] in paths and [*base, 'observation', 'right', 'rows'] in paths
        assert [*base, 'coverage', 'left', 'start'] in paths and [*base, 'metric_map', 'right'] in paths
        first = body.index('<details>')
        closed = body.index('</details>', first)
        assert '有效日覆盖起点' in body[:first] and '有效输入行数' in body[:first]
        assert '原始源行数' in body[first:closed] and '原始源行数' not in body[:first]
    public, _ = build_view(answer, 'turn')
    assert 'Alice' not in encode(public)
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    assert Context().run(lambda: read_products(loop.context.analysis_state, receipt)) == read_products(loop.context.analysis_state, receipt)

    assert 'Alice' not in encode(public)
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == reference))
    text = answer['body']
    assert 'Alice' not in text
    if allowed:
        assert all((has_record(text, row, html=False) for row in expected))
    assert path.read_bytes() == raw and digest(raw.decode('utf-8')) == reference['sha256']
    from tests.support.publication_inputs import read_original_frame
    child = read_original_frame(loop, 'aligned')
    assert [{name: None if pd.isna(row[name]) else row[name] for name in ('left', 'right')} for row in child.to_dict('records')] == [{name: row[name] for name in ('left', 'right')} for row in expected]
