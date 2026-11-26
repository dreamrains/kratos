from tests.support.publication_inputs import persist_original_data
"""The accepted plan, actual SDK tool view and invocation must agree."""
from copy import deepcopy
import json
from pathlib import Path

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine


def _original_business(loop):
    from io import BytesIO
    from data_agent.web.app import create_app
    from data_agent.session.uploads import bind_uploads_to_session,stage_bound_uploads
    from data_agent.agent.publication.turns import admit_native_call
    from data_agent.tools.registry import registry,EXECUTION_DOMAINS
    from data_agent.llm.client import ToolCall
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt,kernel_request_frame
    from tests.support.execution_authorization import authorize_existing_request
    original=json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text('utf-8'))['scenario_inputs']['M05']['prompts'][0]
    asset=Path('tests/fixtures/s5-refactor-diag02/M01-sales.csv')
    with create_app().test_client() as http:
        upload=http.post('/api/upload',data={'file':(BytesIO(asset.read_bytes()),asset.name)})
    assert upload.status_code==200;ticket=upload.get_json()
    turn_context=stage_bound_uploads(loop,bind_uploads_to_session(loop.session_id,[ticket]))
    loop._reset_turn_tracking()
    loop._begin_turn_input(original,turn_context=turn_context)
    loop._prepare_analysis_turn(original)
    kernel_request_frame(loop,[])
    args={'source':'upload:'+ticket['upload_id'],'name':'M01-sales'}
    methods=('load_data','start_analysis','describe_dataset','top_n')
    scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':sorted({EXECUTION_DOMAINS[n] for n in methods}),'fields':None,'row_scope':None,'allow_derived':True} for _source_name in ['M01-sales']],
        'operations':sorted({EXECUTION_DOMAINS[n] for n in methods}),
        'parameter_limits':[],
        'files':[{'path':'upload:'+ticket['upload_id'],'sha256':ticket['sha256']}],
        'method_limits':[{'operation':domain,'methods':sorted(n for n in methods if EXECUTION_DOMAINS[n]==domain)}
            for domain in sorted({EXECUTION_DOMAINS[n] for n in methods})],
        'answer_refs':[],
        'output_limits':[]}
    author=authorize_existing_request(loop,permitted='all',
        proposed=[ToolCall('actual_input','load_data',args)],business_scope=scope)
    loaded,result=native_tool_receipt(loop,'registry','load_data',args)
    assert loaded and result['status']=='loaded',result
    assert len(author.requests)==1
    from tests.support.publication_inputs import read_original_frame
    source=read_original_frame(loop,'M01-sales')
    assert len(source)==12 and source['amount'].sum()==120
    arguments={'name':'M01-sales','record_count':True,'sum_columns':['amount']}
    call=ToolCall('actual_native_admission','describe_dataset',arguments)
    frame=kernel_request_frame(loop,['describe_dataset'])
    admitted=admit_native_call(loop,frame,call,registry.get(call.name),arguments)
    assert admitted['method_parameters']==registry.get('describe_dataset').effective_arguments(arguments) and set(admitted['input_data_identities'])=={'M01-sales'}


def test_original_accepted_diag02_method_is_in_next_actual_sdk_request(engine):
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from types import SimpleNamespace as NS
    from data_agent.tools.registry import registry
    loop, _ = engine
    _original_business(loop)
    assert 'eda' not in loop.context.active_tool_groups
    actual = []
    def transport(**kwargs):
        actual.append(kwargs)
        return NS(choices=[NS(message=NS(content='', tool_calls=[]), finish_reason='stop')])
    loop.client = LLMClient(model_id='private/m05-offline', max_tokens=4096, transport=transport, request_policy=ONE_SHOT)
    events = list(loop._model_round(1, streaming=False))
    assert any(e['type'] == '_response' for e in events), events
    definitions = {t['function']['name']: t['function'] for t in actual[0]['tools']}
    response = next(e['response'] for e in events if e['type']=='_response')
    offered = next(t for t in json.loads(response.request_frame.tools_json) if t['name']=='describe_dataset')
    assert definitions['describe_dataset'] == offered
    expected = registry.get('describe_dataset').to_llm_schema()
    units = expected['parameters']['properties']['source_unit_columns']
    if 'anyOf' in units:
        units = next(branch for branch in units['anyOf'] if branch.get('type')=='object')
    offered_units = offered['parameters']['properties']['source_unit_columns']
    if 'anyOf' in offered_units:
        offered_units = next(branch for branch in offered_units['anyOf'] if branch.get('type')=='object')
    units['additionalProperties']['enum'] = ['channel', 'order_id']
    units['description'] = offered_units['description']
    assert offered == expected
    assert 'eda' not in loop.context.active_tool_groups


@pytest.mark.parametrize('registered', [False, True])
def test_actual_sdk_export_is_valid_schema_before_and_after_registration(engine, registered):
    """diag09 was rejected before a stream: validate the actual SDK boundary."""
    import jsonschema
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from types import SimpleNamespace as NS
    from tests.support.m05_transport import ExplicitAuthorizationTransport
    loop, _ = engine
    if registered:
        _original_business(loop)
    else:
        loop._reset_turn_tracking()
        loop.messages.append({'role': 'user', 'content': '计算订单记录数与amount总额',
                              'request_id': 'schema_export_original'})
        loop._auto_save()
        loop._prepare_analysis_turn(loop.messages[-1]['content'])
    captured = []
    def transport(**kwargs):
        captured.append(kwargs)
        for tool in kwargs['tools']:
            jsonschema.Draft202012Validator.check_schema(tool['function']['parameters'])
        return NS(choices=[NS(message=NS(content='', tool_calls=[]), finish_reason='stop')])
    loop.client = LLMClient(model_id='private/m05-offline', max_tokens=65536,
                           transport=ExplicitAuthorizationTransport(transport,permitted=('start_analysis','describe_dataset')),
                           request_policy=ONE_SHOT)
    loop.auxiliary_llm_client=loop.client.for_purpose()
    events = list(loop._model_round(1, streaming=False))
    assert captured
    assert any(e['type'] == '_response' for e in events), events


@pytest.mark.parametrize('mode', ['unoffered', 'changed_contract'])
def test_actual_request_admission_rejects_before_hooks_budget_and_group_expansion(engine, monkeypatch, mode):
    from data_agent.tools.registry import registry
    from data_agent.llm.client import ToolCall
    loop, _ = engine
    _original_business(loop)
    request = loop._prepare_provider_request()
    # Capture through the real model adapter so this test also checks the frame
    # receives the definitions from the request it actually sends.
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from types import SimpleNamespace as NS
    if mode == 'unoffered':
        request['tools'] = [t for t in request['tools'] if t['name'] != 'describe_dataset']
    monkeypatch.setattr(loop, '_prepare_provider_request', lambda: request)
    loop.client = LLMClient(model_id='private/m05-offline', max_tokens=4096,
        transport=lambda **_: NS(choices=[NS(message=NS(content='', tool_calls=[]), finish_reason='stop')]), request_policy=ONE_SHOT)
    response = next(e['response'] for e in loop._model_round(2, streaming=False) if e['type'] == '_response')
    seen = []
    monkeypatch.setattr(registry, '_before_hooks', [lambda *args: seen.append(args)])
    tool = registry.get('describe_dataset')
    if mode == 'changed_contract':
        changed = deepcopy(tool.parameters)
        changed['properties']['name']['minLength'] = 2
        monkeypatch.setattr(tool, 'parameters', changed)
    groups = set(loop.context.active_tool_groups)
    budget_calls = []
    monkeypatch.setattr(loop.context.turn_state, 'record_tool_call', lambda *a, **kw: budget_calls.append((a, kw)))
    receipts = deepcopy(loop.context.analysis_state.tool_receipts)
    if mode=='changed_contract':
        # Preserve the original offered-frame owner rejection independently.
            # Public dispatch must preserve the first offered-frame rejection;
            # permission cannot turn a changed executable contract into a call.
        from data_agent.agent.publication.contracts import ContractError
        with pytest.raises(ContractError) as original_guard:
            response.request_frame.require_offered_tool(loop,registry,'describe_dataset')
        assert original_guard.value.code=='tool_contract_changed'
    events = loop._invoke_tool(ToolCall(id='unoffered', name='describe_dataset', arguments={'name': 'M01-sales'}), 2, response.request_frame)
    if mode == 'unoffered':
        issue, = [e['issue'] for e in events if e.get('type') == 'tool_issue']
        assert (issue['code'], issue['phase'], issue['fault_scope'], issue['recoverability']) == (
            'tool_not_offered', 'admission', 'call', 'correct_proposal')
    else:
        issues=[e['issue'] for e in events if e.get('type')=='tool_issue']
        assert len(issues)==1 and issues[0]['code']=='tool_contract_changed',events
        assert issues[0]['phase']=='admission' and issues[0]['fault_scope']=='turn'
        assert issues[0]['recoverability']=='stop'
    assert not seen and loop.context.active_tool_groups == groups
    assert not budget_calls
    assert loop.context.analysis_state.tool_receipts == receipts


def test_discovery_offers_new_contract_only_in_next_request_and_keeps_schema_guard(engine, monkeypatch):
    from data_agent.llm.client import LLMClient, ToolCall
    from data_agent.llm.request_policy import ONE_SHOT
    from types import SimpleNamespace as NS
    from data_agent.tools.registry import registry
    loop, _ = engine
    _original_business(loop)
    loop.client = LLMClient(model_id='private/m05-offline', max_tokens=4096,
        transport=lambda **_: NS(choices=[NS(message=NS(content='', tool_calls=[]), finish_reason='stop')]), request_policy=ONE_SHOT)
    frame = next(e['response'].request_frame for e in loop._model_round(1, streaming=False) if e['type'] == '_response')
    assert not any(t['name'] == 'top_n' for t in json.loads(frame.tools_json))
    proposed_too_soon = {'name': 'M01-sales', 'sort_by': 'amount'}
    loop.messages.append({'role': 'assistant', 'content': '', 'tool_calls': [
        {'id': 'search', 'type': 'function', 'function': {'name': 'tool_search',
         'arguments': json.dumps({'keyword': 'top_n'})}},
        {'id': 'too_soon', 'type': 'function', 'function': {'name': 'top_n',
         'arguments': json.dumps(proposed_too_soon)}}]})
    search = loop._invoke_tool(ToolCall(id='search', name='tool_search', arguments={'keyword': 'top_n'}), 1, frame)
    assert not any(e['type'] == 'error' for e in search), search
    seen = []
    monkeypatch.setattr(registry, '_before_hooks', [lambda *args: seen.append(args)])
    old = loop._invoke_tool(ToolCall(id='too_soon', name='top_n', arguments=proposed_too_soon), 1, frame)
    assert any(e.get('issue', {}).get('code') == 'tool_not_offered' for e in old) and not seen
    # In M03, twelve later tool results pushed the search result out of the
    # uncompressed tail before the model could call the discovered tool.
    from data_agent.agent.compact import micro_compact
    from data_agent.agent.publication.answer_source import provided_outputs
    from data_agent.agent.execution_control import TurnExecutionState
    search_message = next(m for m in loop.messages if m.get('tool_call_id') == 'search')
    # The existing D contract compacts only results actually supplied in a
    # closed request. Exercise that real boundary before adding unseen results.
    next(e['response'] for e in loop._model_round(2, streaming=False) if e['type'] == '_response')
    loop.messages.extend({'role': 'tool', 'tool_call_id': f'prior-{i}', 'content': 'result'}
                         for i in range(12))
    micro_compact(loop.session_id, loop.messages, provided=provided_outputs(loop))
    assert search_message['content'].startswith('[Compacted:')
    loop.context.turn_state = TurnExecutionState.from_checkpoint(loop.context.turn_state.checkpoint())
    next_frame = next(e['response'].request_frame for e in loop._model_round(3, streaming=False) if e['type'] == '_response')
    assert any(t['name'] == 'top_n' for t in json.loads(next_frame.tools_json))
    invalid = loop._invoke_tool(ToolCall(id='invalid_args', name='top_n', arguments={'name': 'M01-sales', 'sort_by': 'amount', 'n': '12'}), 2, next_frame)
    assert any(e.get('issue', {}).get('code') == 'invalid_tool_arguments' for e in invalid), invalid
    assert not seen


def test_real_compound_query_does_not_offer_unrelated_admin_contracts(engine):
    from data_agent.llm.client import LLMClient, ToolCall
    from data_agent.llm.request_policy import ONE_SHOT
    from types import SimpleNamespace as NS
    from data_agent.tools.registry import registry
    from tests.support.m05_transport import ExplicitAuthorizationTransport
    from data_agent.tools.data_io import _record_trust_workflow
    loop, _ = engine
    data=pd.read_csv('tests/fixtures/s5-refactor-diag02/M01-sales.csv')
    persist_original_data(loop,'M01-sales',data)
    _record_trust_workflow(session_id=loop.session_id,state=loop.context.analysis_state,dataset='M01-sales',
        df=data,applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path='')
    original='查看当前数据可用的曲线拟合工具与完整参数合同，不执行拟合。'
    loop._reset_turn_tracking()
    loop.messages.append({'role':'user','content':original,'request_id':'compound-query-original'})
    loop._auto_save()
    loop._prepare_analysis_turn(original)
    def permitted(request):
        assert request['current_request']['text']==original
        # An explicit catalogue-wide fixture grant isolates discovery from
        # permission filtering. Only search actually executes; this witness
        # does not sign natural-language authorization semantics.
        return tuple(registry.tool_names)
    loop.client = LLMClient(model_id='private/m05-offline', max_tokens=4096,
        transport=ExplicitAuthorizationTransport(
            lambda **_: NS(choices=[NS(message=NS(content='',tool_calls=[]),finish_reason='stop')]),
            permitted=permitted),
        request_policy=ONE_SHOT)
    loop.auxiliary_llm_client=loop.client.for_purpose()
    first = next(e['response'].request_frame for e in loop._model_round(1, streaming=False)
                 if e['type']=='_response')
    query='curve_fitting parameters x_col y_col series_columns scenario_points R²'
    events=loop._invoke_tool(ToolCall(id='compound-search',name='tool_search',arguments={'keyword':query}),1,first)
    assert not any(e['type'] in {'error','tool_issue'} for e in events),events
    second=next(e['response'].request_frame for e in loop._model_round(2,streaming=False)
                if e['type']=='_response')
    definitions={d['name']:d for d in json.loads(second.tools_json)}
    assert 'curve_fitting' in definitions and 'create_chart' in definitions
    assert 'delete_skill' not in definitions and 'disable_mcp_server' not in definitions
    for name in ['curve_fitting','create_chart']:
        assert definitions[name]['parameters']==registry.get(name).argument_schema()
    assert 'curve_fitting' not in {d['name'] for d in json.loads(first.tools_json)}
