"""The existing ticket-bound local load can precede a C14 consumer."""
from copy import deepcopy
import io

import pytest

from data_agent.agent.local_analysis_permission import recorded_local_input_allowed
from data_agent.agent.publication.contracts import ContractError
from data_agent.agent.execution_authorization import require_tool_permission
from tests.test_shared_contract_normal_chains import _Main, _app, _events
from tests.test_n2_request_delivery import RemainingReview
from tests.test_trusted_publication_semantics import engine  # noqa: F401


def test_local_load_handoff_rechecks_the_original_ticket_and_actual_before_write_identity(engine):
    main = _Main([], [])
    reviewer = RemainingReview()
    reviewer.authorization_permissions = 'all'
    app, manager = _app(main, reviewer)
    sid = 'local_load_handoff'
    with app.test_client() as http:
        uploaded = http.post('/api/upload', data={'file': (io.BytesIO(b'amount\n10\n20\n'), 'prior.csv')},
                             content_type='multipart/form-data').get_json()
        other = http.post('/api/upload', data={'file': (io.BytesIO(b'amount\n999\n'), 'other.csv')},
                          content_type='multipart/form-data').get_json()
        consume = {'name': 'local_source_doubled', 'record_count': False, 'sum_columns': ['doubled']}
        main.actions = [
            ('load_data', {'source': 'upload:' + uploaded['upload_id'], 'name': 'local_source'}),
            ('start_analysis', {'datasets': ['local_source']}),
            ('derive_field', {'name': 'local_source', 'field_name': 'doubled', 'expression': 'amount * 2'}),
            ('describe_dataset', consume),
        ]
        main.batch_actions = True
        main.coalesce_tools = {name for name, _ in main.actions}
        events = _events(http.post('/api/chat', json={'session_id': sid, 'uploads': [uploaded],
            'message': '请将prior.csv加载为local_source。另将local_source的amount乘2派生成doubled，报告派生合计。'}))
    end, = [row for name, row in events if name == 'turn_end']
    assert end['status'] == 'completed', events
    loop = manager.get(sid)
    state = loop.context.analysis_state
    loaded, = [r for r in state.tool_receipts if r['tool_name'] == 'load_data']
    root = next(r for r in state.answer_requirements if r['id'] == loaded['request_requirement_id'])
    assert len(reviewer.authorization_requests) == 1
    assert recorded_local_input_allowed(loop, root, loaded)
    assert any(r['tool_name'] == 'describe_dataset' and r['arguments'] == consume for r in state.tool_receipts)
    from data_agent.config import get_config
    import json
    result_receipt = next(r for r in state.tool_receipts if r['tool_name'] == 'describe_dataset')
    result = json.loads((get_config().sessions_resolved / sid / result_receipt['detail_ref']['path']).read_text('utf-8'))
    assert next(c for c in result['field_statistics'] if c['name'] == 'doubled')['stats']['sum'] == 60
    from data_agent.agent.local_analysis_permission import authorized_request_inputs
    assert authorized_request_inputs(loop, root)['local_source'] == root['source_data_identities']['local_source']
    unrequested = deepcopy(root)
    unrequested['source_data_identities']['invented_alias'] = root['source_data_identities']['local_source']
    assert 'invented_alias' not in authorized_request_inputs(loop, unrequested)
    transformed = deepcopy(root)
    transformed['source_data_identities']['local_source'] = loop.context.workspace._publication_data_identity('local_source_doubled')
    assert 'local_source' not in authorized_request_inputs(loop, transformed)
    for fault in ('sha', 'source_id', 'existing_alias', 'other_ticket'):
        row = deepcopy(loaded)
        if fault in {'sha', 'source_id'}:
            row['operation_binding']['input_file']['sha256' if fault == 'sha' else 'source_id'] = 'sha256:' + '0' * 64
        elif fault == 'existing_alias':
            row['operation_binding']['target_before'] = {'version_id': 'already_exists'}
        else:
            row['arguments']['source'] = 'upload:' + other['upload_id']
        assert not recorded_local_input_allowed(loop, root, row), fault
    before = len(state.tool_receipts)
    own_request = loaded['request_requirement_id']
    loaded['request_requirement_id'] = 'another_request'
    try:
        with pytest.raises(ContractError):
            require_tool_permission(loop, 'describe_dataset', consume)
    finally:
        loaded['request_requirement_id'] = own_request
    assert len(state.tool_receipts) == before


@pytest.mark.parametrize('fault',['current','report_count','explicit_load_list','swapped_ticket','duplicate_position',
                                'named_only','read_forbidden','cardinal_read_forbidden','conflicting_load_list'])
def test_original_ordinal_aliases_bind_actual_ticket_order_before_any_alias_write(engine,fault):
    from data_agent.agent.context import use_agent_context
    main=_Main([],[]);review=RemainingReview();review.authorization_permissions='all'
    app,manager=_app(main,review);sid='ordinal_alias_'+fault
    with app.test_client() as http:
        tickets=[http.post('/api/upload',data={'file':(io.BytesIO(raw),'same.csv')},
            content_type='multipart/form-data').get_json() for raw in [b'amount\n10\n',b'amount\n20\n']]
        indices=[1,0] if fault=='swapped_ticket' else [0,1]
        main.actions=[('load_data',{'source':'upload:'+tickets[index]['upload_id'],'name':alias})
            for index,alias in zip(indices,['first','second'])]
        first='第二' if fault=='duplicate_position' else '第一'
        declaration=first+'份附件将其命名为first，第二份附件将其命名为second'
        message=declaration+'；仅加载这两份附件，不做统计。'
        if fault=='report_count':message=declaration+'；报告两份已加载对象各自记录数。'
        if fault=='explicit_load_list':message=declaration+'；加载first、second两份附件。'
        if fault=='named_only':message=declaration+'。'
        if fault=='read_forbidden':message=declaration+'；报告两份已加载对象各自记录数；不要读取或加载任何附件。'
        if fault=='cardinal_read_forbidden':message='加载first、second两份附件。不要读取任何附件。'
        if fault=='conflicting_load_list':message=declaration+'；加载second、first两份附件。'
        events=_events(http.post('/api/chat',json={'session_id':sid,'uploads':tickets,'message':message}))
    loop=manager.get(sid);state=loop.context.analysis_state
    loads=[r for r in state.tool_receipts if r['tool_name']=='load_data']
    with use_agent_context(loop.context):
        if fault in {'current','report_count','explicit_load_list'}:
            assert len(loads)==2
            for index,alias in enumerate(['first','second']):
                receipt=next(r for r in loads if r['arguments']['name']==alias)
                assert receipt['arguments']['source']=='upload:'+tickets[index]['upload_id']
                assert receipt['operation_binding']['input_file']['sha256']==tickets[index]['sha256']
                assert loop.context.workspace.get(alias)['amount'].tolist()==[10 if index==0 else 20]
        else:
            assert not loads and not loop.context.workspace.exists('first') and not loop.context.workspace.exists('second')
            issues=[v for k,v in events if k=='tool_issue']
            assert len(issues)==2 and all(v['code']=='execution_not_authorized' for v in issues)


@pytest.mark.parametrize('quoted,accepted', [('orders', True), ('otherorders', False),
                                          ('myorders', False), ('orders_archive', False)])
def test_explicit_open_method_quote_requires_exact_dataset_token(engine, quoted, accepted):
    from data_agent.agent.publication.requirements import bind_proposed_analysis_obligations

    loop, _ = engine
    original = f'请评估 {quoted} 的变化。'
    root = {'original_text': original, 'request_upload_sources': {}}
    arguments = {'datasets':['orders'], 'obligations':[{'dataset':'orders','source_text':original}]}
    before = deepcopy(loop.context.analysis_state.answer_requirements)
    if accepted:
        sources, bindings = bind_proposed_analysis_obligations(loop, root, arguments)
        assert sources == {'orders':loop.context.workspace._publication_data_identity('orders')}
        assert bindings['orders']['measurements'] == []
    else:
        with pytest.raises(ContractError) as rejected:
            bind_proposed_analysis_obligations(loop, root, arguments)
        assert rejected.value.code == 'business_obligation_origin'
    assert loop.context.analysis_state.answer_requirements == before
    assert not loop.context.analysis_state.tool_receipts


@pytest.mark.parametrize('original,quote', [
    ('不要分析 orders 的趋势。','分析 orders 的趋势'),
    ('请不要评估 orders 的变化。','评估 orders 的变化'),
    ('orders 只作备用。','orders 只作备用。'),
])
def test_explicit_source_quote_cannot_drop_prohibition_or_invent_an_action(engine, original, quote):
    from data_agent.agent.publication.requirements import bind_proposed_analysis_obligations

    loop, _ = engine
    root = {'original_text':original,'request_upload_sources':{}}
    with pytest.raises(ContractError) as rejected:
        bind_proposed_analysis_obligations(loop,root,{
            'datasets':['orders'],'obligations':[{'dataset':'orders','source_text':quote}]})
    assert rejected.value.code == 'business_obligation_origin'
    assert not loop.context.analysis_state.tool_receipts


@pytest.mark.parametrize('prefix', ['', 'other', 'my', 'other/', 'other\\'])
def test_explicit_open_method_quote_requires_exact_uploaded_filename(engine, prefix):
    from data_agent.agent.publication.requirements import bind_proposed_analysis_obligations
    from data_agent.agent.publication.turns import current_request_root
    from tests.support.publication_runtime import kernel_request_frame
    from tests.test_upload_object_binding import _single_business_upload

    loop, _ = engine
    _single_business_upload(loop, 400, 'orders.csv')
    original = f'请评估 {prefix}orders.csv 的变化。'
    kernel_request_frame(loop, [], content=original)
    root = current_request_root(loop.context.analysis_state, loop.messages)
    dataset, = root['request_upload_sources']
    arguments = {'datasets':[dataset], 'obligations':[{'dataset':dataset,'source_text':original}]}
    before = deepcopy(loop.context.analysis_state.answer_requirements)
    if not prefix:
        sources, bindings = bind_proposed_analysis_obligations(loop, root, arguments)
        assert sources == {dataset:root['request_upload_sources'][dataset]['identity']}
        assert bindings[dataset]['measurements'] == []
    else:
        with pytest.raises(ContractError) as rejected:
            bind_proposed_analysis_obligations(loop, root, arguments)
        assert rejected.value.code == 'business_obligation_origin'
    assert loop.context.analysis_state.answer_requirements == before


@pytest.mark.parametrize('fault', ['plain', 'group', 'parent_state', 'child_state',
    'child_state_json', 'parent_mapping', 'child_mapping', 'child_upload_binding'])
def test_local_ordinary_clarification_records_answers_without_state_or_data_authority(engine, fault):
    import json
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import ToolCall
    from tests.support.publication_runtime import kernel_request_frame

    loop, _ = engine
    child = {'question':'请选择实际来源。', 'confirmation_type':'file_scope',
             'options':[{'label':'第一份', 'value':'first'}, {'label':'第二份', 'value':'second'}]}
    arguments = deepcopy(child)
    if fault == 'parent_state':
        arguments['state_updates'] = '{"stage":"complete"}'
    if fault == 'parent_mapping':
        arguments['measurement_mapping'] = {'dataset':'orders'}
    if fault in {'group', 'child_state', 'child_state_json', 'child_mapping', 'child_upload_binding'}:
        if fault == 'child_state':child['state_updates'] = {'stage':'complete'}
        if fault == 'child_state_json':child['state_updates'] = '{"stage":"complete"}'
        if fault == 'child_mapping':child['measurement_mapping'] = {'dataset':'orders'}
        if fault == 'child_upload_binding':child['upload_object_binding'] = {'dataset':'orders'}
        arguments = {'questions':json.dumps([child], ensure_ascii=False), 'confirmation_type':'file_scope'}
    frame = kernel_request_frame(loop, ['ask_user_question'], '分析 orders 的 amount 合计；请先让我确认来源，未确认前不要计算。')
    state = loop.context.analysis_state
    before = deepcopy(state.to_dict())
    sources = loop.context.workspace._publication_source_identities()
    allowed = fault not in {'parent_state', 'parent_mapping'}
    with use_agent_context(loop.context):
        if allowed:
            require_tool_permission(loop, 'ask_user_question', arguments)
        else:
            with pytest.raises(ContractError) as rejected:
                require_tool_permission(loop, 'ask_user_question', arguments)
            assert rejected.value.code == 'execution_not_authorized'
        events = loop._invoke_tool(ToolCall('ordinary_' + fault, 'ask_user_question', arguments), 1, frame)
    assert loop.context.workspace._publication_source_identities() == sources
    assert state.stage == before['stage'] and state.active_scope == before['active_scope']
    assert not state.tool_receipts
    if allowed:
        assert any(event['type'] == 'suspended' for event in events), events
        record = loop._confirmation_runtime().checkpoint(loop.session_id)
        assert record is not None and not record.resolution_params.get('state_updates')
        if fault != 'plain':
            assert len(record.resolution_params['question_bindings']) == 1
            child_params = record.resolution_params['question_bindings'][0]['request']['resolution_params']
            assert not child_params.get('state_updates')
            assert not child_params.get('measurement_mapping') and not child_params.get('upload_object_binding')
    else:
        issues = [message['tool_issue'] for message in loop.messages if message.get('tool_issue')]
        assert issues and (fault == 'parent_mapping' or issues[-1]['code'] == 'execution_not_authorized'), events
        assert loop._confirmation_runtime().checkpoint(loop.session_id) is None


@pytest.mark.parametrize('grouped', [False, True])
def test_original_21_same_name_sources_keep_global_positions_and_group_choice_through_http(engine, tmp_path, grouped):
    import json
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import published_refs

    main = _Main([], [])
    review = RemainingReview()
    review.authorization_permissions = 'all'
    app, manager = _app(main, review)
    sid = 'ordinary_21_groups_' + str(grouped)
    inputs = [('unrelated', 'other.csv', 999)]
    inputs += [('sales_' + str(i), 'sales.csv', i * 10) for i in range(1, 22)]
    if grouped:inputs += [('cost_a', 'cost.csv', 100), ('cost_b', 'cost.csv', 200)]
    groups = [{'question':'请选择 sales.csv，使用全局上传顺序第2至22份中的实际文件。',
               'confirmation_type':'file_scope', 'options':[
                   {'label':f'全局第{i + 1}份 sales.csv：sales_{i}', 'value':'sales_' + str(i)}
                   for i in range(1, 22)]}]
    if grouped:
        groups.append({'question':'另请选择 cost.csv；销售组选项不能代答此组。',
                       'confirmation_type':'file_scope', 'options':[
                           {'label':f'全局第{i + 23}份 cost.csv：{name}', 'value':name}
                           for i, name in enumerate(('cost_a', 'cost_b'))]})
    card = ({'questions':json.dumps(groups, ensure_ascii=False), 'confirmation_type':'file_scope'}
            if grouped else groups[0])
    message = (('选择sales.csv与cost.csv，各自报告amount合计' if grouped else '选择sales.csv，报告amount合计')
               + '；未选择前不要计算。')
    uploads = []
    with app.test_client() as http:
        # The original large pool spans prior uploads, not one oversized request.
        for name, filename, value in inputs:
            ticket = http.post('/api/upload', data={
                'file':(io.BytesIO(f'amount\n{value}\n{2 * value}\n'.encode()), filename)},
                content_type='multipart/form-data').get_json()
            main.tickets = {name:ticket}
            loaded = _events(http.post('/api/chat', json={'session_id':sid,
                'message':f'加载{filename}为{name}。', 'uploads':[ticket]}))
            assert [v['status'] for k, v in loaded if k == 'turn_end'] == ['completed'], loaded
            uploads.append(ticket)
        main.tickets = {}
        main.actions = [('ask_user_question', card)]
        first = _events(http.post('/api/chat', json={'session_id':sid, 'message':message}))
        assert [v['status'] for k, v in first if k == 'turn_end'] == ['suspended'], first
        active = http.get('/api/sessions/' + sid).get_json()['active_confirmation']
        loop = manager.get(sid)
        assert not review.authorization_requests
        assert not any(r['tool_name'] in {'start_analysis', 'describe_dataset', 'compare_periods'}
                       for r in loop.context.analysis_state.tool_receipts)
        visible = json.loads(active['context']) if grouped else [active]
        assert len(visible[0]['options']) == 21
        assert [o['value'] for o in visible[0]['options']] == ['sales_' + str(i) for i in range(1, 22)]
        assert visible[0]['options'][-1]['label'].startswith('全局第22份')
        selections = ['sales_21', 'cost_b'] if grouped else ['sales_21']
        if grouped:
            store = loop._confirmation_runtime()._store(sid)
            original = store.events_path.read_bytes()
            wrong = [{'question_id':q['question_id'], 'question':q['question'],
                      'answer':'sales_21', 'is_free_input':False} for q in visible]
            refused = http.post('/api/chat/resume', json={'session_id':sid,
                'confirmation_id':active['confirmation_id'], 'expected_version':active['version'],
                'idempotency_key':'cross_group_refused', 'user_response':json.dumps(wrong, ensure_ascii=False)})
            refused_events = _events(refused)
            assert any(kind == 'error' for kind, _ in refused_events), refused_events
            assert store.events_path.read_bytes() == original
            assert not review.authorization_requests
        main.actions = [('start_analysis', {'datasets':selections})] + [
            ('describe_dataset', {'name':name, 'record_count':False, 'sum_columns':['amount']}) for name in selections]
        main.product_filters = [{'kind':'claim', 'tool':'describe_dataset', 'dataset':name,
                                 'statistic':'sum', 'metric':'amount'} for name in selections]
        response = (json.dumps([{'question_id':q['question_id'], 'question':q['question'],
                    'answer':selected, 'is_free_input':False} for q, selected in zip(visible, selections)], ensure_ascii=False)
                    if grouped else selections[0])
        resumed = _events(http.post('/api/chat/resume', json={'session_id':sid,
            'confirmation_id':active['confirmation_id'], 'expected_version':active['version'],
            'idempotency_key':'actual_selected_inputs', 'user_response':response}))
        assert [v['status'] for k, v in resumed if k == 'turn_end'] == ['completed'], resumed
        saved = load_session(sid)
        owner = next(m for m in reversed(saved['messages']) if m.get('answer_ref'))
        answer = read_answer(sid, owner['answer_ref'])
    measured = [r['arguments']['name'] for r in loop.context.analysis_state.tool_receipts
                if r['tool_name'] == 'describe_dataset']
    assert measured == selections
    assert len(review.authorization_requests) == 1
    shown = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    assert any(c['target']['dataset'] == 'sales_21' and c['value'] == 630 for c in shown), shown
    if grouped:assert any(c['target']['dataset'] == 'cost_b' and c['value'] == 600 for c in shown), shown
    assert owner['content'] == answer['body']
    (tmp_path/'original-21-source-choice.json').write_text(json.dumps({
        'inputs':inputs, 'uploads':uploads, 'first':first, 'active':active, 'resumed':resumed,
        'selected':selections, 'measured':measured, 'answer':answer, 'Provider':0},
        ensure_ascii=False, indent=2), encoding='utf-8')
