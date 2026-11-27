"""Retired persisted execution bindings have no authority after cold restore."""
from contextvars import Context
from copy import deepcopy
import hashlib
import io
import json

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine


QUESTION = ('加载附件将其命名为orders；报告orders的amount合计和记录数，只统计2026-09-01。'
            '执行前请先澄清amount的业务含义。')
CARD = {'question': 'amount代表销售金额还是退款金额？', 'confirmation_type': 'scope_confirmation',
        'blocking_reason': '原问要求先澄清真实业务含义。',
        'options': [{'label': '销售金额', 'value': 'sales'}, {'label': '退款金额', 'value': 'refunds'}]}


@pytest.mark.parametrize('proposal,retired_protocol', [
    pytest.param('sum', 'request_execution_authorization.v4', id='sum-v4'),
    pytest.param('terminal', 'request_execution_authorization.v4', id='terminal-v4'),
    pytest.param('current', None, id='current'),
    pytest.param('sum', 'request_execution_authorization.v3', id='sum-v3'),
    pytest.param('terminal', 'request_execution_authorization.v3', id='terminal-v3'),
])
def test_cold_confirmation_resume_rejects_retired_binding_without_rebinding(http_engine, tmp_path, proposal, retired_protocol):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import _NativeProductModel, published_refs
    from tests.test_shared_contract_normal_chains import _app, _events

    _, cfg = http_engine
    class OriginalScopeModel(_NativeProductModel):
        def chat(self,messages,system='',tools=None,**kwargs):
            response=super().chat(messages,system,tools,**kwargs)
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(tools):
                for source in response.tool_calls[0].arguments['business_scope']['sources']:
                    source.update(fields=['date','amount'],row_scope={
                        'start_date':'2026-09-01','end_date':'2026-09-01','filters':{'date_column':'date'}})
                response.tool_calls[0].raw_arguments=json.dumps(response.tool_calls[0].arguments,ensure_ascii=False)
            return response
    first = OriginalScopeModel(QUESTION, 'orders', 'ask_user_question', CARD, [],
                               [('start_analysis', {'datasets': ['orders']})], authorization_permissions='all')
    reviewer = OriginalScopeModel('', None, None, None, [], expected_result_available=False,review_original=QUESTION, authorization_permissions='all')
    app, manager = _app(first, reviewer)
    sid = 'binding_retirement_' + proposal
    with app.test_client() as http:
        upload = http.post('/api/upload', data={'file': (io.BytesIO(
            b'date,amount\n2026-09-01,10\n2026-09-02,170\n'), 'orders.csv')},
            content_type='multipart/form-data').get_json()
        first.ticket = upload
        events = _events(http.post('/api/chat', json={'session_id': sid, 'message': QUESTION, 'uploads': [upload]}))
    suspended, = [d for n, d in events if n == 'suspended']
    original = manager.get(sid)
    root = next(r for r in original.context.analysis_state.answer_requirements if r.get('request_root'))
    initial_authorization_requests=deepcopy(reviewer.authorization_requests)
    assert len(initial_authorization_requests)==1
    assert all(source['fields']==['date','amount'] and source['row_scope']=={
        'start_date':'2026-09-01','end_date':'2026-09-01','filters':{'date_column':'date'}}
        for source in root['execution_authorization']['business_scope']['sources'])
    assert root['execution_authorization']['schema']=='request_execution_authorization.v5'
    if proposal != 'current':
        # The durable current execution record itself has a retired protocol;
        # the immutable request/response originals are deliberately unchanged.
        root['execution_authorization']['schema']=retired_protocol
        original.context.analysis_state.save()
    saved_root = deepcopy(root)
    state_path = cfg.sessions_resolved / sid / 'analysis_state.json'
    assert next(r for r in json.loads(state_path.read_bytes())['answer_requirements']
                if r.get('request_root')) == saved_root

    def cold():
        prefix = [('transform_data', {'name': 'orders', 'operation': 'filter',
                  'condition': "date >= '2026-09-01' and date <= '2026-09-01'", 'save_as': 'day_one'})]
        after = _NativeProductModel(QUESTION, 'orders',
            None if proposal == 'terminal' else 'describe_dataset',
            None if proposal == 'terminal' else {'name': 'day_one' if proposal == 'current' else 'orders',
                                               'record_count': True, 'sum_columns': ['amount']}, [],
            prefix if proposal == 'current' else [], expected_result_available=proposal == 'current', authorization_permissions='all',
            product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'day_one','statistic':'rows'},
                             {'kind':'claim','tool':'describe_dataset','dataset':'day_one','statistic':'sum','metric':'amount'}])
        app2, manager2 = _app(after, reviewer)
        with app2.test_client() as http:
            resumed = _events(http.post('/api/chat/resume', json={'session_id': sid,
                'confirmation_id': suspended['confirmation_id'], 'expected_version': suspended['version'],
                'idempotency_key': 'cold_once', 'user_response': 'sales'}))
        restored = manager2.get(sid)
        with use_agent_context(restored.context):
            answers = [read_answer(sid, ref) for ref in restored.context.analysis_state.accepted_answers]
        return restored, after, resumed, answers

    restored, after, resumed, answers = Context().run(cold)
    receipts = [r for r in restored.context.analysis_state.tool_receipts if r['tool_name'] == 'describe_dataset']
    (tmp_path / 'binding-retirement.json').write_text(json.dumps({'saved_root': saved_root,
        'events': resumed, 'receipts': receipts, 'answers': answers, 'calls': after.calls},
        ensure_ascii=False, indent=2), encoding='utf-8')
    assert not after.authorization_requests
    if proposal != 'current':
        assert reviewer.authorization_requests==initial_authorization_requests
        assert not receipts and not answers and not after.calls
        assert after.step == 0 and not getattr(after, 'request_sources', [])
        assert not after.audit_requests and not reviewer.audit_requests
        assert next(r for r in restored.context.analysis_state.answer_requirements if r.get('request_root')) == saved_root
        assert any(n == 'error' for n, _ in resumed), resumed
        return
    answer, = answers
    shown = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    assert [(c['value'], c['target']['statistic']) for c in shown
            if c['target'].get('statistic') in {'sum', 'rows'}] == [(1, 'rows'), (10, 'sum')]
    assert len(receipts) == 1 and len(after.audit_requests) + len(reviewer.audit_requests) == 1
    assert len(reviewer.authorization_requests) == 1

    # An old completed binding is still data: refresh, cold read and exact evidence
    # retain the exact accepted answer, without invoking a model.
    root = next(r for r in restored.context.analysis_state.answer_requirements if r.get('request_root'))
    root['execution_authorization']['schema']='request_execution_authorization.v4'
    restored.context.analysis_state.save()
    ref, = restored.context.analysis_state.accepted_answers
    raw_path = cfg.sessions_resolved / sid / ref['path']
    raw_hash = hashlib.sha256(raw_path.read_bytes()).hexdigest()
    def historical():
        app3, manager3 = _app(object(), object())
        with app3.test_client() as http:
            response = http.get('/api/sessions/' + sid)
            assert response.status_code == 200
            cold = manager3.get_or_create(session_id=sid)
            with use_agent_context(cold.context):
                assert read_answer(sid, ref) == answer
            assert any(m.get('answer_ref') == ref and m['content'] == answer['body']
                       for m in response.get_json()['messages'])
            message,=[m for m in response.get_json()['messages'] if m.get('answer_ref')==ref]
            evidence=http.get('/api/sessions/'+sid+'/replies/'+message['reply_id']+'/evidence')
            assert evidence.status_code==200
            assert evidence.get_json()['body']==answer['body'] and evidence.get_json()['answer_id']==answer['answer_id']
            assert evidence.headers['X-Accepted-Answer-SHA256']==ref['sha256']
            assert '180' not in evidence.get_json()['body']
        assert hashlib.sha256(raw_path.read_bytes()).hexdigest() == raw_hash
    Context().run(historical)

    def rewrite_historical():
        from tests.support.publication_runtime import NativeRewriteModel
        rewrite = NativeRewriteModel('plain')
        rewrite_reviewer = NativeRewriteModel('plain')
        app4, manager4 = _app(rewrite, rewrite_reviewer)
        with app4.test_client() as http:
            rewritten = _events(http.post('/api/chat', json={'session_id': sid,
                'message': '把刚才正式答复改成通俗版，保留原范围和数值，不重新计算。'}))
        current = manager4.get(sid)
        with use_agent_context(current.context):
            last = read_answer(sid, current.context.analysis_state.accepted_answers[-1])
            assert last['answer_id'] != answer['answer_id'], rewritten
            assert any(r.get('answer_style', {}).get('source_answer_id') == answer['answer_id']
                       for r in last['source_snapshot']['requirements'])
            assert read_answer(sid, ref) == answer
        claims = [c for c in last['source_snapshot']['claims'] if c['id'] in published_refs(last, 'claim')]
        assert sorted((c['target']['statistic'], c['value']) for c in claims
                      if c['target'].get('statistic') in {'sum', 'rows'}) == [('rows', 1), ('sum', 10)]
        assert not any(r['tool_name'] in {'describe_dataset', 'transform_data'}
                       and r['id'] not in {old['id'] for old in restored.context.analysis_state.tool_receipts}
                       for r in current.context.analysis_state.tool_receipts)
        assert raw_path.read_bytes() and hashlib.sha256(raw_path.read_bytes()).hexdigest() == raw_hash
    Context().run(rewrite_historical)


@pytest.mark.parametrize('protocol', ['request_execution_authorization.v4','request_execution_authorization.v5'])
def test_new_request_cannot_take_withdrawal_permission_from_retired_owner(engine, protocol):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_native_business_contracts import seed, run

    loop, cfg = engine
    seed(loop)
    run(loop, '报告orders的amount原合计。', [
        ('start_analysis', {'datasets': ['orders']}),
        ('describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': ['amount']})], authorization_permissions='all')
    state = loop.context.analysis_state
    ref = deepcopy(state.accepted_answers[-1])
    original = read_answer(loop.session_id, ref)
    owner = next(r for r in state.answer_requirements if r.get('request_root'))
    assert owner['execution_authorization']['schema']=='request_execution_authorization.v5'
    owner['execution_authorization']['schema']=protocol
    state.save()
    raw_path = cfg.sessions_resolved / loop.session_id / ref['path']
    original_bytes = raw_path.read_bytes()
    scope = {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}
    author, result = run(loop, '只撤回orders的amount合计，保留历史结果。',
                         [('withdraw_current_analysis', {'scope': scope})], authorization_permissions='all')
    assert len(author.authorization_requests) == 1, result
    assert read_answer(loop.session_id, ref) == original and raw_path.read_bytes() == original_bytes
    assert any(r['tool_name'] == 'withdraw_current_analysis' for r in state.tool_receipts), result
    assert any(r.get('request_root') and r['id'] != owner['id'] and r['original_text'].startswith('只撤回')
               for r in state.answer_requirements)
    assert owner['business_changes'][-1]['scope'] == scope
