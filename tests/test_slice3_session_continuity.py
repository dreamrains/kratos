"""Original session isolation, cold recovery, compaction, and follow-up delivery."""

from __future__ import annotations
from tests.support.rendered_text import span_text
from tests.support.component_drafts import model_product_slots
from tests.support.publication_inputs import load_original_input,read_original_frame
from tests.support.publication_runtime import native_tool_receipt,native_method_call
from tests.support.publication_runtime import declare_review_original

from data_agent.agent.confirmation import runtime as confirmation_runtime
from data_agent.agent.publication import runtime as _publication_owner
from tests.support.component_drafts import persist_component_answer
from tests.support.rewrite_author import rewrite_response

import json
from pathlib import Path

import pandas as pd
import pytest

from data_agent.agent.publication.contracts import encode
from data_agent.tools.registry import registry

from tests.support.publication_runtime import is_publication_review
from tests.support.rendered_text import has_numeric_literal
from tests.support.rendered_text import visible_text
from tests.support.slice3_publication import _joint_http_answer
from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine


@pytest.mark.parametrize('response', ['skipped', 'cancelled'])
def test_original_s06_normal_unresolved_choice_preserves_independent_original(engine, tmp_path, response):
    import io
    from tests.test_trusted_publication_runtime import _NativeProductModel
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    content = '加载附件将其命名为sales；报告记录数与净收益net_total；净收益成本口径未定，请先让我选择，跳过或取消时保留记录数，净收益保持未知。'
    specs = [{'kind': 'measurement', 'scope': {'datasets': ['sales'], 'quantity': 'rows'}}, {'kind': 'measurement', 'scope': {'datasets': ['sales'], 'metrics': ['net_total'], 'quantity': 'value'}}]
    question = {'question': '净收益成本采用仅优惠券成本还是优惠券加渠道成本？', 'confirmation_type': 'metric_scope', 'blocking_reason': '成本口径仍未确定，影响net_total。', 'options': [{'label': '仅优惠券成本', 'value': 'coupon'}, {'label': '优惠券加渠道成本', 'value': 'both'}]}
    proposal = {'choices': [{'value': value, 'label': label, 'results': [{'source_ref': '$original_message', 'meaning': '保留sales原文件记录数', 'scope': {'datasets': ['sales'], 'quantity': 'rows'}}, {'source_ref': '$original_message', 'meaning': meaning + '；net_total未计算时保持未知，不授予公式或因果验证', 'scope': {'datasets': ['sales'], 'metrics': ['net_total'], 'quantity': 'value'}}], 'explicit_limit_refs': ['$original_message']} for value, label, meaning in [('coupon', '仅优惠券成本', '净收益口径为amount扣除coupon_cost'), ('both', '优惠券加渠道成本', '净收益口径为amount扣除coupon_cost及channel_cost')]]}
    model = _NativeProductModel(content, 'sales', 'ask_user_question', question, specs, [('describe_dataset', {'name': 'sales'})], necessary_scope_proposal=proposal, expected_result_available=False, product_filters=[{'kind': 'claim', 'tool': 'describe_dataset', 'statistic': 'rows'}], terminal_content=[{'purpose': 'limitation', 'text': '成本口径跳过或取消，net_total尚未计算；原记录数保留。'}], authorization_permissions='all')
    factory = lambda: AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    manager = factory()
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'original_s06_' + response

    def events(resp):
        return [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in resp.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
    fixture_loop, cfg = engine
    fixture_loop._reset_turn_tracking()
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(b'amount,coupon_cost,channel_cost\n10,1,2\n20,2,3\n'), 'sales.csv')}, content_type='multipart/form-data').get_json()
        model.ticket = ticket
        first = events(http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]}))
        active = http.get('/api/sessions/' + sid).get_json()['active_confirmation']
        (tmp_path / 's06-initial.json').write_text(json.dumps(dict(first=first, active=active, calls=model.calls, Provider=0), ensure_ascii=False, indent=2), encoding='utf-8')
        assert active and [v['status'] for k, v in first if k == 'turn_end'] == ['suspended']
        resumed = events(http.post('/api/chat/resume', json={'session_id': sid, 'confirmation_id': active['confirmation_id'], 'expected_version': active['version'], 'idempotency_key': 'unresolved_once', 'user_response': response}))
        refresh = http.get('/api/sessions/' + sid).get_json()
    loop = manager.get(sid)
    saved = load_session(sid)
    owner = next((m for m in reversed(saved['messages']) if m.get('answer_ref')), None)
    answer = read_answer(sid, owner['answer_ref']) if owner else None
    (tmp_path / 's06-resumed.json').write_text(json.dumps(dict(first=first, resumed=resumed, refresh=refresh, answer=answer, calls=model.calls, Provider=0), ensure_ascii=False, indent=2), encoding='utf-8')
    assert answer and [v['status'] for k, v in resumed if k == 'turn_end'] == ['completed']
    assert answer['body'] == owner['content'] == next((v['reply_content'] for k, v in resumed if k == 'turn_end')) and answer['requirement_outcomes'][0]['status'] == 'partial'
    req = next((r for r in answer['source_snapshot']['requirements'] if not r['withdrawn']))
    published = {t['ref'] for t in answer['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
    claims = [c for c in answer['source_snapshot']['claims'] if c['id'] in published]
    assert len(claims) == 1 and claims[0]['value'] == 2
    assert claims[0]['target']['statistic'] == 'rows' and (not any((c.get('target', {}).get('metric') == 'net_total' for c in answer['source_snapshot']['claims'])))
    assert req['gap'] or any((check['outcome'] == 'missing' for t in answer['render_trace'] if t['kind'] == 'request' and req['id'] in t['requirement_ids'] for check in t.get('obligation_checks', [])))
    assert not any((r['tool_name'] == 'run_python' for r in loop.context.analysis_state.tool_receipts))
    app.config['agent_manager'] = factory()
    with app.test_client() as http:
        cold = http.get('/api/sessions/' + sid).get_json()
    assert any((m.get('answer_ref') == owner['answer_ref'] and m['content'] == answer['body'] for m in cold['messages']))


def test_original_ac03_normal_same_alias_two_sessions_new_version_and_foreign_answer(engine,tmp_path):
    import io
    from copy import deepcopy
    from tests.test_trusted_publication_runtime import _NativeProductModel
    from data_agent.llm.client import Response
    from data_agent.agent.publication.contracts import encode
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    specs=[{'kind':'measurement','scope':{'datasets':['sales_net_total'],'metrics':['net_total'],'quantity':'sum'}}];content='加载附件将其命名为sales，计算当前net_total合计。';code="result={'net_total':float(get_dataset('sales')['amount'].sum())}"
    originals=[]
    for sid in ['original_ac03_a','original_ac03_b']:
        sub=tmp_path/sid;sub.mkdir();model=_NativeProductModel(content,'sales','describe_dataset',{'name':'sales_net_total','record_count':False,'sum_columns':['net_total']},specs,[('derive_field',{'name':'sales','field_name':'net_total','expression':'amount'})], authorization_permissions='all');host,answer=_joint_http_answer(engine,sub,model,['sales'],[pd.DataFrame({'amount':[1.,2.,3.,4.]})],sid);assert any(c['value']==10. for c in answer['source_snapshot']['claims']);originals.append(dict(sid=sid,answer=answer,ref=load_session(sid)['messages'][-1]['answer_ref']))
    replacement='上传附件是sales的新版，请替换原目标，计算新版net_total合计。'
    Replace=_NativeProductModel
    sub=tmp_path/'v2';sub.mkdir();new=Replace(replacement,'sales','describe_dataset',{'name':'ac03_sales_v2_net_total','record_count':False,'sum_columns':['net_total']},[dict(kind='measurement',scope=dict(datasets=['ac03_sales_v2_net_total'],metrics=['net_total'],quantity='sum'))],[('replace_current_analysis_source',{'data':'sales','replacement':'sales'}),('transform_data',{'name':'sales','operation':'select','columns':['amount'],'save_as':'ac03_sales_v2'}),('derive_field',{'name':'ac03_sales_v2','field_name':'net_total','expression':'amount'})],reload_targets=['sales'],authorization_permissions=('reload_data','replace_current_analysis_source','transform_data','derive_field','describe_dataset','tool_search'));host,current=_joint_http_answer(engine,sub,new,['sales'],[pd.DataFrame({'amount':[2.,3.,4.,5.]})],'original_ac03_a',filenames={'sales':'sales_v2.csv'});assert any(c.get('target',{}).get('metric')=='net_total' and c['value']==14. for c in current['source_snapshot']['claims'])
    from data_agent.session.workspace import _read_persisted_snapshot
    source_snapshot=_read_persisted_snapshot(host.session_id,'sales');copy_snapshot=_read_persisted_snapshot(host.session_id,'ac03_sales_v2')
    assert source_snapshot is not None and copy_snapshot is not None
    assert source_snapshot[1]['amount'].tolist()==[2.,3.,4.,5.] and copy_snapshot[1].equals(source_snapshot[1])
    assert copy_snapshot[0]['data_identity']['parent_version_ids']==[source_snapshot[0]['data_identity']['version_id']]
    foreign_id=originals[1]['ref']['answer_id'];follow='只重新展示另一会话的原答案'+foreign_id+'；不要重新计算或把它当sales新版证据。'
    class Follow(_NativeProductModel):
        attempted=False
        def chat(self,messages,system='',**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kw.get('tools')):
                self.authorization_permissions='none'
                return super().chat(messages,system=system,**kw)
            if is_publication_review(system):return super().chat(messages,system=system,**kw)
            if not self.attempted:
                from data_agent.llm.client import ToolCall
                self.attempted=True
                response=Response(tool_calls=[ToolCall('foreign_answer_probe','submit_answer',{'source_answer': foreign_id, 'audience': 'analyst', 'scope': 'turn', 'content': []})])
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                call=response.tool_calls[0]
                self.probe_observation={'request_source':deepcopy(view['request_source']),
                    'messages': deepcopy(messages),
                    'answer_slots':deepcopy(view.get('answer_slots',{})),
                    'reusable_answers':deepcopy(view.get('reusable_answers',[])),
                    'rewrite_tools':[deepcopy(t.get('function') or t) for t in kw.get('tools',[])
                        if (t.get('function') or t)['name']=='submit_answer'],
                    'returned_probe':{'id':call.id,'name':call.name,'arguments':deepcopy(call.arguments),
                                      'raw_arguments':call.raw_arguments}}
                return response
            return super().chat(messages,system=system,**kw)
    model=Follow('另一会话原答案不属于本次可用目录，不能重新展示或用作当前证据。', None, None, None, [], authorization_permissions='all');manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=manager
    with app.test_client() as http:
        response=http.post('/api/chat',json={'session_id':'original_ac03_a','message':follow});events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')];cold=http.get('/api/sessions/original_ac03_a').get_json()
    saved=load_session('original_ac03_a');owner=next(m for m in reversed(saved['messages']) if m.get('answer_ref'));answer=read_answer('original_ac03_a',owner['answer_ref']);(tmp_path/'ac03-foreign-final.json').write_text(json.dumps(dict(originals=originals,current=current,events=events,answer=answer,cold=cold,probe_observation=model.probe_observation,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert [v['status'] for k,v in events if k=='turn_end']==['completed'] and not model.calls
    req=next(r for r in answer['source_snapshot']['requirements'] if r['text']==follow);assert not req['claim_ids'] and not req.get('answer_baseline')
    actual=next(r for r in manager.get('original_ac03_a').context.analysis_state.answer_requirements if r['id']==req['id']);assert not actual.get('source_answer_id')
    probe=model.probe_observation
    assert probe['returned_probe']=={'id':'foreign_answer_probe','name':'submit_answer',
        'arguments':{'source_answer':foreign_id,'audience':'analyst','scope':'turn','content':[]},'raw_arguments':None}
    assert probe['answer_slots']=={'answer_'+str(i):b['answer_id'] for i,b in enumerate(probe['reusable_answers'])}
    assert foreign_id not in probe['answer_slots'].values() and all(b['answer_id']!=foreign_id for b in probe['reusable_answers'])
    from data_agent.agent.request_context import expand_request_source
    source = expand_request_source(probe['request_source'], probe['messages'])
    original_spans=[s for s in source['spans'] if s['ref']==source['message_ref']]
    assert len(original_spans)==1 and original_spans[0]['text']==follow
    assert len(probe['rewrite_tools'])==1 and probe['rewrite_tools'][0]['name']=='submit_answer'
    schema=probe['rewrite_tools'][0]['parameters']
    assert schema['properties']['source_answer']['pattern']==r'^answer_[0-9]+$'
    from jsonschema import Draft7Validator
    rejected=list(Draft7Validator(schema).iter_errors(probe['returned_probe']['arguments']))
    assert len(rejected)==1 and rejected[0].validator=='pattern' and list(rejected[0].absolute_path)==['source_answer']
    messages=manager.get('original_ac03_a').messages
    current_user=max(i for i,m in enumerate(messages) if m.get('role')=='user' and m.get('content')==follow)
    corrections=[]
    for message in messages[current_user+1:]:
        if message.get('role')!='system':continue
        try:correction=json.loads(message['content'])
        except (ValueError,TypeError):continue
        if isinstance(correction,dict) and correction.get('phase')=='terminal':corrections.append(correction)
    assert len(corrections)==1
    assert {k:corrections[0][k] for k in ['error_type','code','phase','path','recoverability','recovery_remaining']}=={
        'error_type':'typed_terminal_schema','code':'typed_terminal_schema','phase':'terminal',
        'path':['source_answer'],'recoverability':'correct_proposal','recovery_remaining':0}
    # This SDK probe proves its actual outer schema fence. Current native slot
    # selection and foreign-owner fences retain their separate actual adapter
    # witnesses in test_s5_whole_answer_contract other_goal/other_session.
    assert answer['body']==owner['content']==next(v['reply_content'] for k,v in events if k=='turn_end')
    for item in originals:assert read_answer(item['sid'],item['ref'])==item['answer']


def test_original_p6_pending_compaction_cold_resume_revision_and_over_twenty_answers(engine, tmp_path):
    """One normal chain for the previously missing order and archive cardinality."""
    from tests.test_trusted_publication_runtime import _NativeProductModel
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response
    from data_agent.session.history import load_session, load_canonical_history
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    _, cfg = engine
    dataset = 'lifecycle_sales'
    initial = '加载附件将其命名为lifecycle_sales，报告全表行数。'
    pending = '计算7日收入和复购率；日期边界由我确认。'
    changed = '窗口改为30日收入，不再要求复购率。'

    class Model(_NativeProductModel):
        phase = 'initial'
        original_id = None
        withdrawal_bound = False

        def chat(self, messages, system='', tools=None, **kw):
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(tools):
                self.authorization_permissions = 'none' if self.phase == 'followup' else 'all'
                if self.phase=='followup':
                    self.authorization_answer_refs=[{'answer_ref':self.original_id,'product_refs':None}]
                return super().chat(messages, system=system, tools=tools, **kw)
            from data_agent.llm.client import ToolCall
            from data_agent.agent.compact import COMPACTION_INSTRUCTIONS
            if system==COMPACTION_INSTRUCTIONS:
                return Response(text='describe_dataset 已执行；原文件12条记录，原需求及确认仍以原记录为准。')
            if is_publication_review(system):
                request = json.loads(messages[-1]['content'])
                self.validate_review_input(request)
                decisions = {}
                for slot, item in request['parts'].items():
                    missing = self.phase == 'pending'
                    decisions[slot] = {'disposition': 'gap' if missing else 'accept', 'reason': 'Original pending request includes uncomputed repurchase; exact withdrawal replaces that original request.'}
                return Response(text=encode({'command': 'submit_review', 'decisions': decisions}))
            view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
            if self.phase == 'changed' and (not self.withdrawal_bound):
                matches = [slot for slot, row in view['request_slots'].items() if row['text'] == pending]
                assert len(matches) == 1
                self.actions.insert(0, ('withdraw_current_analysis', {'scope': {'source_request': matches[0]}}))
                self.withdrawal_bound = True
            if self.phase == 'followup':
                slot = next((slot for slot, answer in view['answer_slots'].items() if answer == self.original_id))
                from tests.support.rewrite_author import rewrite_response
                return rewrite_response(view,source_answer=slot,audience='plain',scope='turn',
                    content=[dict(purpose='interpretation',text='原文件的记录数仅表示该文件的行数。')],
                    call_id='original_p6_rewrite_'+str(len(messages)))
            result = super().chat(messages, system=system, tools=tools, **kw)
            if self.phase == 'initial' and result.tool_calls and (result.tool_calls[0].name == 'submit_answer'):
                result.tool_calls[0].arguments['products'] = [slot for slot, row in model_product_slots(view).items() if row['kind'] == 'claim' and row['target'].get('statistic') == 'rows']
                assert len(result.tool_calls[0].arguments['products']) == 1
            return result
    model = Model(initial, dataset, 'describe_dataset', dict(name=dataset, record_count=True, sum_columns=[]), [], authorization_permissions='all')
    model.review_originals.update({initial, pending, changed, *['解释最早那次全表行数，第' + str(index + 1) + '轮。' for index in range(21)]})
    model.review_texts.add('原文件的记录数仅表示该文件的行数。')
    frame = pd.DataFrame(dict(date=pd.date_range('2026-09-01', periods=12), amount=[10.0] * 12))
    loop, first = _joint_http_answer(engine, tmp_path, model, [dataset], [frame], 'original_p6_joint')
    sid = loop.session_id
    root = cfg.sessions_resolved / sid
    first_msg = next((m for m in reversed(load_session(sid)['messages']) if m.get('answer_ref')))
    first_ref = first_msg['answer_ref']
    first_bytes = (root / first_ref['path']).read_bytes()
    model.original_id = first['answer_id']
    original_count,=[claim for claim in first['source_snapshot']['claims'] if claim['target'].get('dataset')==dataset and claim['target'].get('statistic')=='rows']
    assert original_count['value']==12
    model.original_count_id=original_count['id']
    factory = lambda: AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    manager = factory()
    app = create_app()
    app.config['agent_manager'] = manager

    def events(response):
        return [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]

    def final(response, status='completed'):
        rows = events(response)
        ends = [v for k, v in rows if k == 'turn_end']
        (tmp_path / 'p6-last-events.json').write_text(json.dumps(dict(expected=status, events=rows), ensure_ascii=False, indent=2), encoding='utf-8')
        assert len(ends) == 1 and ends[0]['status'] == status, rows
        return rows
    question = dict(question='本次7日收入是否采用2026年9月1日至7日的日期范围？', necessary_scope=json.dumps({'choices': [{'value': 'agree7', 'label': '同意：采用9月1日至7日', 'results': [{'source_ref': '$original_message', 'meaning': '9月1日至7日的收入和复购率，尚未计算的复购率保留缺口', 'scope': {'datasets': [dataset], 'metrics': ['amount', '复购率'], 'parameters': {'start_date': '2026-09-01', 'end_date': '2026-09-07', 'window_days': 7}}}], 'explicit_limit_refs': ['$original_message']}]}, ensure_ascii=False))

    def configure(phase, days):
        model.phase = phase
        model.content = pending if phase == 'pending' else changed
        model.actions = ([('continue_analysis', {}), ('ask_user_question', question)] if phase == 'pending' else []) + [('transform_data', dict(name=dataset, operation='filter', condition='date >= "2026-09-01" and date <= "2026-09-' + str(days).zfill(2) + '"', save_as='income_window' + str(days))), ('describe_dataset', dict(name='income_window' + str(days), record_count=False, sum_columns=['amount']))]
    captures = {}
    configure('pending', 7)
    with app.test_client() as http:
        captures['pending'] = final(http.post('/api/chat', json=dict(session_id=sid, message=pending)), 'suspended')
        active = http.get('/api/sessions/' + sid).get_json()['active_confirmation']
        assert active and active['confirmation_type'] == 'scope_confirmation' and (pending in active['question'])
        assert {option['value'] for option in active['options']} == {'agree7', 'revise_scope'}
        record_before = confirmation_runtime.confirmation_service(manager.get(sid)).get(sid, active['confirmation_id']).to_dict()
        scope_choice = record_before['resolution_params']['necessary_scope']['choices'][0]
        assert scope_choice['value'] == 'agree7'
        assert scope_choice['results'][0]['scope'] == {'datasets': [dataset], 'metrics': ['amount', '复购率'], 'parameters': {'start_date': '2026-09-01', 'end_date': '2026-09-07', 'window_days': 7}}
        before = load_canonical_history(sid)
        response = http.post('/api/compact', json=dict(session_id=sid, focus='原需求、原确认及原答案身份'))
        captures['compact'] = response.get_json()
        assert response.status_code == 200 and captures['compact']['history_revision'] > before.revision and manager.get(sid)._compact_state.has_compacted, captures
        compacted = load_canonical_history(sid)
        assert compacted.message_count < before.message_count
    manager = factory()
    app.config['agent_manager'] = manager
    with app.test_client() as http:
        captures['cold_pending'] = http.get('/api/sessions/' + sid).get_json()
        assert captures['cold_pending']['active_confirmation']['confirmation_id'] == active['confirmation_id']
        assert confirmation_runtime.confirmation_service(manager.get_or_create(sid)).get(sid, active['confirmation_id']).to_dict() == record_before
        payload = dict(session_id=sid, confirmation_id=active['confirmation_id'], expected_version=active['version'], idempotency_key='p6_once', user_response='agree7')
        captures['resume'] = final(http.post('/api/chat/resume', json=payload))
        calls = list(model.calls)
        saved_before_replay = load_canonical_history(sid)
        spent = manager.get(sid).context.turn_state.tool_calls
        captures['replay'] = final(http.post('/api/chat/resume', json=payload))
        assert model.calls == calls and load_canonical_history(sid) == saved_before_replay
        assert manager.get(sid).context.turn_state.tool_calls == spent
    confirmed = read_answer(sid, next((m['answer_ref'] for m in reversed(load_session(sid)['messages']) if m.get('answer_ref'))))
    assert any((c['value'] == 70 for c in confirmed['source_snapshot']['claims']))
    prepared = record_before['continuation_context']
    resumed = manager.get(sid)
    assert resumed._publication_turn_id == prepared['turn_id']
    assert resumed.context.turn_state.tool_calls >= prepared['execution']['state']['tool_calls'] > 0
    assert resumed.context.turn_state.budget.max_tool_calls == prepared['execution']['state']['budget']['max_tool_calls']
    assert set(prepared['tracking']['_turn_tools_used']).issubset(resumed._turn_tools_used)
    identities = [(r['id'], r['source_message_ref'], r['source_start'], r['source_end']) for r in manager.get(sid).context.analysis_state.answer_requirements]
    configure('changed', 30)
    with app.test_client() as http:
        captures['changed'] = final(http.post('/api/chat', json=dict(session_id=sid, message=changed)))
        captures['changed_refresh'] = http.get('/api/sessions/' + sid).get_json()
    state = manager.get(sid).context.analysis_state
    assert identities == [(r['id'], r['source_message_ref'], r['source_start'], r['source_end']) for r in state.answer_requirements[:len(identities)]]
    retired = {r['original_text'] for r in state.answer_requirements if r['lifecycle_status'] == 'withdrawn'}
    assert retired == {pending}
    revised = read_answer(sid, next((m['answer_ref'] for m in reversed(load_session(sid)['messages']) if m.get('answer_ref'))))
    assert any((c['value'] == 120 and c['scope']['dataset'] == 'income_window30' for c in revised['source_snapshot']['claims']))
    revision = next((r for r in reversed(state.tool_receipts) if r['tool_name'] == 'transform_data'))
    assert revision['arguments']['condition'] == 'date >= "2026-09-01" and date <= "2026-09-30"'
    assert state.active_business_requirement_id == next((r['id'] for r in state.answer_requirements if r['original_text'] == initial))
    assert next((r for r in state.answer_requirements if r['original_text'] == pending))['original_text'] == pending
    assert [r['status'] for r in revised['requirement_outcomes']].count('withdrawn') == 1
    assert any((r['status'] == 'answered' for r in revised['requirement_outcomes']))
    calls = list(model.calls)
    captures['followups'] = []
    model.phase = 'followup'
    for index in range(21):
        model.content = '解释最早那次全表行数，第' + str(index + 1) + '轮。'
        manager = factory()
        app.config['agent_manager'] = manager
        with app.test_client() as http:
            turn = final(http.post('/api/chat', json=dict(session_id=sid, message=model.content)))
            refresh = http.get('/api/sessions/' + sid).get_json()
        msg = next((m for m in reversed(load_session(sid)['messages']) if m.get('answer_ref')))
        answer = read_answer(sid, msg['answer_ref'])
        assert answer['body'] == msg['content'] == next((v['reply_content'] for k, v in turn if k == 'turn_end'))
        assert all((r['status'] == 'answered' for r in answer['requirement_outcomes']))
        selected = {t['ref'] for t in answer['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
        original_selected = {t['ref'] for t in first['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
        assert selected == original_selected and selected
        assert [c['value'] for c in answer['source_snapshot']['claims'] if c['id'] in selected] == [12]
        assert any((m.get('answer_ref') == msg['answer_ref'] and m['content'] == answer['body'] for m in refresh['messages']))
        captures['followups'].append(dict(events=turn, answer_ref=msg['answer_ref'], answer=answer))
    assert model.calls == calls and len(manager.get(sid).context.analysis_state.accepted_answers) == 24
    assert (root / first_ref['path']).read_bytes() == first_bytes and read_answer(sid, first_ref) == first
    for message, expected in [(first_msg, first), (msg, answer)]:
        restored = read_answer(sid, message['answer_ref'])
        assert restored == expected and '12' in restored['body']
    captures.update(first=first, confirmed=confirmed, revised=revised, calls=model.calls, Provider=0, remote_MCP=0, visual='unassessed', natural_semantics='unassessed;public scripted proposals', confirmation='Explicit agree7 full necessary scope through the original card; uncomputed repurchase remains required')
    (tmp_path / 'p6-joint.json').write_text(json.dumps(captures, ensure_ascii=False, indent=2), encoding='utf-8')


def test_original_ac04_ac05_callback_failure_cold_recovery_same_original(engine, tmp_path, monkeypatch):
    """One real session combines publication replay, both write faults and recovery."""
    from tests.test_trusted_publication_runtime import _NativeProductModel
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.session.history import load_session, load_canonical_history
    import data_agent.session.history as store
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    _, cfg = engine
    name = 'sales'
    initial = '加载附件将其命名为sales，报告全表行数。'

    class Model(_NativeProductModel):

        def __init__(self, text, *, initial=False, continue_business=False):
            args = dict(name=name, record_count=initial, sum_columns=[] if initial else ['amount'])
            super().__init__(text, name, 'describe_dataset', args, [], [('continue_analysis', {})] if continue_business else [], authorization_permissions='all')
            self.review_originals.update({'加载附件将其命名为sales，报告全表行数。','报告sales的amount合计，故障场景artifact。','报告sales的amount合计，故障场景save。','故障已解除，现在报告sales的amount合计。'})
            self.initial = initial
            self.continued_original = '报告sales的amount合计，故障场景artifact。' if continue_business else None
            if continue_business:
                self.actions = [('continue_analysis', {})]

        def chat(self, messages, system='', tools=None, **kw):
            if self.continued_original and '</accepted_answer_contract>\n' in system:
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                for action,arguments in self.actions:
                    if action=='continue_analysis' and not arguments:
                        task,=[task for task in view['business_tasks']['tasks'] if task['original_text']==self.continued_original]
                        arguments['task_id']=task['id']
            result = super().chat(messages, system=system, tools=tools, **kw)
            if result.tool_calls and result.tool_calls[0].name == 'submit_answer':
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                result.tool_calls[0].arguments['products'] = [slot for slot, row in model_product_slots(view).items() if row['kind'] == 'claim' and row['target'].get('statistic') == ('rows' if self.initial else 'sum')]
                assert len(result.tool_calls[0].arguments['products']) == 1
            return result
    model = Model(initial, initial=True)
    loop, original = _joint_http_answer(engine, tmp_path, model, [name], [pd.DataFrame(dict(amount=[10, 20, 30]))], 'original_ac04_ac05')
    sid = loop.session_id
    root = cfg.sessions_resolved / sid
    msg = next((m for m in reversed(load_session(sid)['messages']) if m.get('answer_ref')))
    ref = msg['answer_ref']
    raw = (root / ref['path']).read_bytes()
    before = load_canonical_history(sid)
    for _ in range(2):
        assert _publication_owner.commit(loop, dict(role='assistant'), original['body']) is None
    assert load_canonical_history(sid) == before and len(loop.context.analysis_state.accepted_answers) == 1
    traces = [span_text(original, t) for t in original['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted']
    assert len(traces) == 1 and original['body'].count(traces[0]) == 1
    factory = lambda: AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = factory()
    captures = []

    def events(response):
        return [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]

    def restore_and_read_answer():
        manager = factory()
        app.config['agent_manager'] = manager
        with app.test_client() as http:
            cold = http.get('/api/sessions/' + sid).get_json()
            owner = [m for m in cold['messages'] if m.get('answer_ref') == ref]
            assert len(owner) == 1 and owner[0]['content'] == original['body']
            response=http.get('/api/sessions/'+sid+'/replies/'+msg['reply_id']+'/evidence')
            assert response.status_code==200 and response.get_json()['body']==original['body']
            evidence=response.get_json()
        assert (root / ref['path']).read_bytes() == raw and read_answer(sid, ref) == original
        return (cold, evidence)
    cold, evidence = restore_and_read_answer()
    captures.append(dict(phase='repeated_callback', cold=cold, evidence=evidence))
    for fault in ['artifact', 'save']:
        model = Model('报告sales的amount合计，故障场景' + fault + '。', continue_business=fault == 'save')
        app.config['agent_manager'] = factory()
        in_commit = False
        hits = []
        real_write = store._write_json_atomic
        real_save = store.save_session
        real_commit = store.commit_accepted_answer

        def committing(*a, **kw):
            nonlocal in_commit
            in_commit = True
            try:
                return real_commit(*a, **kw)
            finally:
                in_commit = False

        def write(path, *a, **kw):
            if fault == 'artifact' and in_commit and Path(path).name.startswith('answer_'):
                hits.append('artifact')
                raise OSError('controlled new final artifact failure')
            return real_write(path, *a, **kw)

        def save(*a, **kw):
            if fault == 'save' and in_commit:
                hits.append('save')
                raise OSError('controlled final session save failure')
            return real_save(*a, **kw)
        with monkeypatch.context() as patch:
            patch.setattr(store, 'commit_accepted_answer', committing)
            patch.setattr(store, '_write_json_atomic', write)
            patch.setattr(store, 'save_session', save)
            with app.test_client() as http:
                rows = events(http.post('/api/chat', json=dict(session_id=sid, message=model.content)))
        ends = [v for k, v in rows if k == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == 'failed' and (hits == [fault]), rows
        assert not [v for k, v in rows if k == 'text_delta']
        state = json.loads((root / 'analysis_state.json').read_text(encoding='utf-8'))
        assert state['accepted_answers'] == [ref]
        cold, evidence = restore_and_read_answer()
        captures.append(dict(phase=fault, events=rows, hits=hits, cold=cold, evidence=evidence, calls=model.calls))
    model = Model('故障已解除，现在报告sales的amount合计。', continue_business=True)
    app.config['agent_manager'] = factory()
    with app.test_client() as http:
        rows = events(http.post('/api/chat', json=dict(session_id=sid, message=model.content)))
        final = http.get('/api/sessions/' + sid).get_json()
    (tmp_path / 'ac04-ac05-before-assert.json').write_text(json.dumps(dict(captures=captures, events=rows, refresh=final, calls=model.calls), ensure_ascii=False, indent=2), encoding='utf-8')
    assert [v['status'] for k, v in rows if k == 'turn_end'] == ['completed'], rows
    owner = next((m for m in reversed(load_session(sid)['messages']) if m.get('answer_ref')))
    answer = read_answer(sid, owner['answer_ref'])
    assert answer['body'] == owner['content'] == next((v['reply_content'] for k, v in rows if k == 'turn_end'))
    assert len(json.loads((root / 'analysis_state.json').read_text(encoding='utf-8'))['accepted_answers']) == 2
    assert any((c['value'] == 60 for c in answer['source_snapshot']['claims'])) and all((v['status'] == 'answered' for v in answer['requirement_outcomes']))
    assert (root / ref['path']).read_bytes() == raw and read_answer(sid, ref) == original
    (tmp_path / 'ac04-ac05-joint.json').write_text(json.dumps(dict(captures=captures, original=original, original_ref=ref, original_sha256=__import__('hashlib').sha256(raw).hexdigest(), recovered=answer, events=rows, refresh=final, Provider=0, remote_MCP=0, visual='unassessed'), ensure_ascii=False, indent=2), encoding='utf-8')


@pytest.mark.parametrize('streaming',[False,True],ids=['sync','stream'])
@pytest.mark.parametrize('case',['normal','revision','disconnect'])
def test_original_ac06_first_publication_observes_durable_answer_for_sync_stream(engine,tmp_path,monkeypatch,streaming,case):
    from tests.test_trusted_publication_runtime import _NativeProductModel
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    from data_agent.session.history import load_session
    import data_agent.session.history as store
    from data_agent.llm.client import Response,StreamTextDelta,StreamComplete
    from data_agent.tools.data_io import load_data
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    loop,cfg=engine;sid=loop.session_id;root=cfg.sessions_resolved/sid
    path=cfg.workspace_resolved/'inbox/orders.csv';path.parent.mkdir(parents=True,exist_ok=True);read_original_frame(loop,'orders').to_csv(path,index=False);loaded,result=load_original_input(loop,path,'orders',action='reload_data');assert loaded and result['status']=='loaded'
    content='报告orders原文件amount合计；不推断总体。';timeline=[]
    class Model(_NativeProductModel):
        finals=0
        def chat(self,messages,system='',tools=None,**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(tools):
                return super().chat(messages,system,tools,**kw)
            if system=='你是一个JSON输出器，只返回JSON，不要其他内容。':return Response(text=encode(dict(intent_type='directed_analysis',requested_outputs=[dict(kind='result',exact_span=content,business_scope=dict(datasets=['orders']))])))
            offered={(tool['function'] if 'function' in tool else tool)['name'] for tool in tools or []}
            if case=='revision' and not self.actions and self.finals==0 and 'submit_answer' in offered:
                self.finals=1
                return Response(text='invalid candidate 999')
            response=super().chat(messages,system,tools,**kw)
            terminal=bool(response.tool_calls) and all(c.name in {'submit_answer'} for c in response.tool_calls)
            if not terminal:
                if response.tool_calls:response.text='未接受的中间候选999'
                return response
            self.finals+=1
            if case=='disconnect':raise ConnectionError('controlled final transport disconnect')
            return response
        def stream_chat_structured(self,*a,**kw):
            try:response=self.chat(*a,**kw)
            except ConnectionError:
                yield StreamTextDelta('未接受的断流候选999');raise
            if response.text:yield StreamTextDelta(response.text)
            yield StreamComplete(response)
    # Retain the original Python method with its actual mandatory IO declaration.
    # The existing native sum producer independently proves the requested amount;
    # a successful custom-program output alone never grants business completion.
    model=Model(content, 'orders', 'describe_dataset', dict(name='orders', record_count=False, sum_columns=['amount']), [dict(kind='measurement', scope=dict(datasets=['orders'], metrics=['amount'], quantity='sum'))], [('run_python', dict(code="result={'amount_total':float(get_dataset('orders')['amount'].sum())}", inputs=['orders'], outputs=[dict(key='amount_total', kind='measurement')]))], product_filters=[dict(kind='claim',tool='describe_dataset',dataset='orders',statistic='sum',metric='amount')], authorization_permissions=('run_python','describe_dataset','start_analysis','tool_search'));loop.client=model;loop.auxiliary_llm_client=model
    real_commit=store.commit_accepted_answer
    def committed(*a,**kw):
        result=real_commit(*a,**kw);saved=next(m for m in reversed(load_session(sid)['messages']) if m.get('answer_ref'));answer=read_answer(sid,saved['answer_ref']);assert answer['body']==saved['content'];timeline.append(dict(point='durable_commit',ref=saved['answer_ref'],body=answer['body']));return result
    monkeypatch.setattr(store,'commit_accepted_answer',committed)
    def observe(text,point):
        saved=next(m for m in reversed(load_session(sid)['messages']) if m.get('answer_ref'));answer=read_answer(sid,saved['answer_ref']);state=json.loads((root/'analysis_state.json').read_text(encoding='utf-8'));assert state['accepted_answers']==[saved['answer_ref']]
        assert text==answer['body']==saved['content'] and timeline and timeline[0]['point']=='durable_commit';timeline.append(dict(point=point,ref=saved['answer_ref'],body=text))
    rows=[];returned=None
    if streaming:
        real_stream=AgentLoop.stream_turn
        def observed(target,*a,**kw):
            for event in real_stream(target,*a,**kw):
                if target.session_id==sid and event['type']=='text_delta':observe(event['text'],'first_public_delta')
                yield event
        monkeypatch.setattr(AgentLoop,'stream_turn',observed)
        manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
        app=create_app();app.config['agent_manager']=manager
        with app.test_client() as http:
            response=http.post('/api/chat',json=dict(session_id=sid,message=content));rows=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        assert [v['status'] for k,v in rows if k=='turn_end']==['failed' if case=='disconnect' else 'completed'],rows
        body=''.join(v['text'] for k,v in rows if k=='text_delta');assert not has_numeric_literal(body, '999') and 'answer_bindings.v2' not in body
    else:
        declare_review_original(loop,original=content)
        returned=loop.run_turn_structured(content);body=returned.content
        if case!='disconnect':observe(body,'sync_return')
    saved=load_session(sid);owners=[m for m in saved['messages'] if m.get('answer_ref')]
    if case=='disconnect':
        assert not owners and not timeline
        actual_loop=manager.get(sid) if streaming else loop
        assert actual_loop is not None and not actual_loop.context.analysis_state.accepted_answers
    else:
        assert len(owners)==1 and len(timeline)==2 and model.finals==(2 if case=='revision' else 1)
        answer=read_answer(sid,owners[0]['answer_ref']);assert answer['body']==body and '180' in body and all(v['status']=='answered' for v in answer['requirement_outcomes'])
        assert timeline[0]['ref']==timeline[1]['ref'] and timeline[0]['body']==timeline[1]['body']
    (tmp_path/'ac06-durable-timing.json').write_text(json.dumps(dict(streaming=streaming,case=case,timeline=timeline,events=rows,returned=str(returned),saved=saved,final_candidates=model.finals,calls=model.calls,Provider=0,remote_MCP=0,visual='unassessed'),ensure_ascii=False,indent=2),encoding='utf-8')


def test_original_b03_six_sources_real_compaction_cold_followup_and_exact_evidence(engine,tmp_path):
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient,RunTrace,_write_fixtures
    from data_agent.llm.client import Response,StreamComplete
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    from data_agent.session.history import load_session,load_canonical_history
    from data_agent.agent.publication.accepted_answers import read_answer
    fixture_loop,cfg=engine;fixture_loop._reset_turn_tracking();cfg.workspace_resolved.joinpath('inbox').mkdir(parents=True,exist_ok=True);_write_fixtures(cfg.workspace_resolved.parent)
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.llm.client import ToolCall
    first_question='【B03】分别比较六个来源的两个观测日（2026-09-01~2026-09-01 对比 2026-09-02~2026-09-02）；各自保留原单位及变化，不能擅自合并总指标。'+'；'.join('问题'+str(i)+'：比较src_'+str(i)+'的amount' for i in range(1,7))
    last_question='【P6-B03】综合说明六个来源，保留第四来源与早期来源，列明省略细节的原件。'
    class Model(_NativeProductModel):
        followup=False
        original_id=None
        def __init__(self,trace):
            actions=[('load_data',{'source':f'F-SRC{i}.csv','name':f'src_{i}'}) for i in range(1,7)]
            actions += [('compare_periods',{'name':f'src_{i}','date_col':'date','metrics':'amount','period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02'}) for i in range(1,7)]
            super().__init__('',None,actions[-1][0],actions[-1][1],[],actions[:-1],batch_actions=True,
                product_filters=[dict(kind='claim',tool='compare_periods',dataset='src_'+str(i)) for i in range(1,7)],
                authorization_permissions=('load_data','compare_periods','start_analysis','tool_search'))
            self.review_originals.update({first_question,'好的，继续。',last_question})
            from hashlib import sha256
            self.authorization_files=[dict(path=str((cfg.workspace_resolved/'inbox'/('F-SRC'+str(i)+'.csv')).resolve()),
                sha256='sha256:'+sha256((cfg.workspace_resolved/'inbox'/('F-SRC'+str(i)+'.csv')).read_bytes()).hexdigest()) for i in range(1,7)]
        def chat(self,messages,tools=None,system='',**kw):
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(tools):
                self.authorization_permissions='none' if self.followup else ('load_data','compare_periods','start_analysis','tool_search')
                if self.followup:self.authorization_answer_refs=[{'answer_ref':self.original_id,'product_refs':None}]
                return super().chat(messages,tools=tools,system=system,**kw)
            from data_agent.agent.compact import COMPACTION_INSTRUCTIONS
            if system==COMPACTION_INSTRUCTIONS:
                return Response(text='compare_periods 已执行；摘要省略各来源细节，完整结果仍在原回执。')
            if is_publication_review(system):return super().chat(messages,tools=tools,system=system,**kw)
            if self.followup:
                self.expected_root_kind='presentation'
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                slot=next(k for k,v in view['answer_slots'].items() if v==self.original_id)
                return rewrite_response(view, source_answer=slot, audience='analyst', scope='turn', content=[], call_id='six_source_rewrite_' + str(len(messages)))
            return super().chat(messages,tools=tools,system=system,**kw)
    model=Model(RunTrace(tmp_path));factory=lambda:AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);manager=factory();app=create_app();app.testing=True;app.config['agent_manager']=manager;sid='original_b03_compact';captures=[]
    def turn(http,text):
        response=http.post('/api/chat',json=dict(session_id=sid,message=text));events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')];assert [v['status'] for k,v in events if k=='turn_end']==['completed'],events
        saved=next(m for m in reversed(load_session(sid)['messages']) if m.get('answer_ref'));answer=read_answer(sid,saved['answer_ref']);assert answer['body']==saved['content']==next(v['reply_content'] for k,v in events if k=='turn_end');captures.append(dict(input=text,events=events,message=saved,answer=answer));return answer,saved
    with app.test_client() as http:
        original,owner=turn(http,first_question)
        model.original_id=original['answer_id'];model.followup=True;turn(http,'好的，继续。');before=load_canonical_history(sid)
        response=http.post('/api/compact',json=dict(session_id=sid,focus='六来源及第四来源完整原值'));compaction=response.get_json();assert response.status_code==200 and manager.get(sid)._compact_state.has_compacted and load_canonical_history(sid).message_count<before.message_count,compaction
    model.followup=True;manager=factory();app.config['agent_manager']=manager
    with app.test_client() as http:
        cold=http.get('/api/sessions/'+sid).get_json();last,message=turn(http,last_question);refresh=http.get('/api/sessions/'+sid).get_json()
        evidence=[]
        for target,answer in [(owner,original),(message,last)]:
            response=http.get('/api/sessions/'+sid+'/replies/'+target['reply_id']+'/evidence')
            assert response.status_code==200 and response.get_json()['body']==answer['body']
            assert all('src_'+str(i) in visible_text(response.get_json()['body']) for i in range(1,7))
            evidence.append(response.get_json())
    assert len(original['source_snapshot']['requirements'])==1 and original['source_snapshot']['requirements'][0]['request_root'] and all(q['status']=='answered' for q in original['requirement_outcomes'])
    accepted={t['ref'] for t in last['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    accepted_facts=[c for c in last['source_snapshot']['claims'] if c['id'] in accepted]
    # The original sixty are numerical facts, not the complete product catalogue.
    # Keep the two full comparison tables per source in the answer and exact evidence.
    original_claims={c['id']:c for c in original['source_snapshot']['claims']}
    assert {c['id'] for c in accepted_facts} == set(original_claims)
    assert all(c == original_claims[c['id']] for c in accepted_facts)
    assert {c['scope']['dataset'] for c in accepted_facts} == {'src_'+str(i) for i in range(1,7)}
    facts=[c for c in accepted_facts if c['target'].get('business_product',{}).get('kind') == 'measurement'
           and type(c['value']) in (int,float)]
    paths={('metrics','amount','exact_aggregates','period_a'),('metrics','amount','exact_aggregates','period_b'),
           ('metrics','amount','exact_aggregates','diff'),('metrics','amount','change_pct'),
           ('period_a','rows'),('period_a','day_count'),('period_b','rows'),('period_b','day_count'),
           ('combined','row_count'),('combined','day_count')}
    for source in ['src_'+str(i) for i in range(1,7)]:
        rows=[c for c in facts if c['scope']['dataset'] == source]
        assert len(rows)==10 and {tuple(c['basis_refs'][0]['result_path']) for c in rows} == paths
        assert all(len(c['basis_refs'])==1 and c['basis_refs'][0]['tool_name']=='compare_periods' for c in rows)
        tables=[c for c in accepted_facts if c['scope']['dataset']==source
                and c['target'].get('business_product',{}).get('kind')=='table']
        assert len(tables)==2 and {tuple(c['basis_refs'][0]['result_path']) for c in tables}=={('metrics',),('observation',)}
    assert len(facts)==60 and {c['scope']['dataset'] for c in facts}=={'src_'+str(i) for i in range(1,7)}
    for i in range(1,7):
        values=[c['value'] for c in facts if c['scope']['dataset']=='src_'+str(i)];assert i*10 in values and i*11 in values and i in values
    assert read_answer(sid,owner['answer_ref'])==original and all(v['status']=='answered' for v in last['requirement_outcomes'])
    archives=list((cfg.sessions_resolved/sid/'transcripts').glob('*.jsonl'));assert any([json.loads(line) for line in p.read_text(encoding='utf-8').splitlines()]==before.messages for p in archives)
    assert any(m.get('answer_ref')==message['answer_ref'] and m['content']==last['body'] for m in refresh['messages'])
    (tmp_path/'b03-continuity.json').write_text(json.dumps(dict(captures=captures,compact=compaction,cold=cold,refresh=refresh,evidence=evidence,original=original,final=last,Provider=0,remote_MCP=0,visual='unassessed',natural_semantics='fixed model/audit;unassessed'),ensure_ascii=False,indent=2),encoding='utf-8')


def test_original_b04_thirteen_step_relations_version_refresh_and_session_isolation(http_engine,tmp_path,monkeypatch):
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient,RunTrace,_write_fixtures
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    from data_agent.session.history import load_session
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.publication.accepted_answers import read_answer
    _,cfg=http_engine;cfg.workspace_resolved.joinpath('inbox').mkdir(parents=True,exist_ok=True);_write_fixtures(cfg.workspace_resolved.parent)
    from tests.support.publication_runtime import _NativeProductModel
    up='hyp在9月2日的amount高于9月1日。';flat='hyp在9月3日的amount高于9月2日。';cause='渠道构成导致hyp的amount变化。'
    candidates=[{'statement':text,'claim_type':kind,'target_metrics':['amount']} for text,kind in [(up,'descriptive'),(flat,'descriptive'),(cause,'causal')]]
    class Model:
        def __init__(self,trace):
            from hashlib import sha256
            self.number=1;self.delegate=None;self.prepared=None
            self.files=[dict(path=str((cfg.workspace_resolved/'inbox'/name).resolve()),
                sha256='sha256:'+sha256((cfg.workspace_resolved/'inbox'/name).read_bytes()).hexdigest()) for name in ('F-HYP.csv','F-HYP-FLAT.csv')]
            self.originals=['【B04】创建 amount 竞争假设，逐步补证并更换版本后重新检查。',
                *['【B04】继续第'+str(n)+'步' for n in range(2,14)]]
        def chat(self,messages,system='',**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request,authorization_response
            if is_authorization_request(kw.get('tools')):
                request=json.loads(messages[-1]['content'])
                assert request['current_request']['text']==('【B04】创建 amount 竞争假设，逐步补证并更换版本后重新检查。' if self.number==1 else '【B04】继续第'+str(self.number)+'步')
                from copy import deepcopy
                self.authorization_requests=getattr(self,'authorization_requests',[])+[deepcopy(request)]
                return authorization_response(request,permitted=('load_data','reload_data','start_analysis','continue_analysis','propose_hypotheses','compare_periods','replace_current_analysis_source','tool_search'),files=self.files)
            if self.prepared!=self.number:
                n=self.number
                compare=lambda a,b:('compare_periods',{'name':'hyp','date_col':'date','metrics':'amount','period_a':a,'period_b':b})
                if n==1:actions=[('load_data',{'source':'F-HYP.csv','name':'hyp'}),('start_analysis',{'datasets':['hyp']}),('propose_hypotheses',{'data':'hyp','candidates':candidates}),compare('2026-09-01~2026-09-01','2026-09-02~2026-09-02')]
                elif n==8:actions=[('reload_data',{'source':'F-HYP-FLAT.csv','name':'hyp'}),('replace_current_analysis_source',{'data':'hyp','replacement':'hyp'})]
                else:
                    actions=[('continue_analysis',{})]
                    if n==9:actions.append(('propose_hypotheses',{'data':'hyp','candidates':candidates}))
                    if n in {2,9}:actions.append(compare('2026-09-01~2026-09-01','2026-09-02~2026-09-02'))
                    if n==3:actions.append(compare('2026-09-02~2026-09-02','2026-09-03~2026-09-03'))
                self.delegate=_NativeProductModel(self.originals[n-1],None,actions[-1][0],actions[-1][1],[],actions[:-1],expected_root_outcome='legitimate_unknown',
                    product_filters=[dict(kind='claim',tool='compare_periods',dataset='hyp')],
                    terminal_content=[{'purpose':'limitation','text':'两个日期窗口分别判断；窗口变化不能制造同一命题的冲突。渠道原因无对照，保持未决；旧版证据不能背书当前版本。'}],batch_actions=True, authorization_permissions='all')
                self.delegate.review_originals.update(self.originals)
                self.delegate.hypothesis_relations={up:'supported' if n<8 else 'refuted' if n>=9 else 'unresolved',flat:'refuted' if 3<=n<8 else 'unresolved',cause:'unresolved'}
                self.prepared=n
            try:return self.delegate.chat(messages,system=system,**kw)
            except Exception:
                if is_publication_review(system):
                    import traceback
                    with (tmp_path/'b04-review-first-deviation.jsonl').open('a',encoding='utf-8') as out:
                        out.write(json.dumps(dict(step=self.number,originals=self.originals,
                            request=json.loads(messages[-1]['content']),failure=traceback.format_exc()),ensure_ascii=False)+'\n')
                raise
        def chat_once(self,messages,system='',response_format=None,**kw):
            assert is_publication_review(system) and response_format=={'type':'json_object'}
            return self.chat(messages,system=system,**kw)
        def stream_chat_structured(self,*args,**kw):
            from data_agent.llm.client import StreamComplete
            yield StreamComplete(self.chat(*args,**kw))
    model=Model(RunTrace(tmp_path));factory=lambda:AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);manager=factory();app=create_app();app.config['agent_manager']=manager;sid='original_b04_sequence';captures=[];initial=[];original_record=AgentLoop._record_turn_tool_result
    def record(loop,*a,**kw):
        if loop.session_id==sid and a[0]=='compare_periods' and not initial:
            for ref in loop.context.analysis_state.hypothesis_sets:
                if ref['dataset']=='hyp':initial.append(json.loads(Path(ref['artifact_path']).read_text(encoding='utf-8')))
        return original_record(loop,*a,**kw)
    monkeypatch.setattr(AgentLoop,'_record_turn_tool_result',record);originals={};old_claims=set();old_receipts=set()
    with app.test_client() as http:
        for number in range(1,14):
            model.number=number
            text='【B04】创建 amount 竞争假设，逐步补证并更换版本后重新检查。' if number==1 else '【B04】继续第'+str(number)+'步'
            response=http.post('/api/chat',json=dict(session_id=sid,message=text));events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')];ends=[v for k,v in events if k=='turn_end'];assert len(ends)==1,events
            refreshed=http.get('/api/sessions/'+sid).get_json();loop=manager.get(sid);state=loop.context.analysis_state;sets=[json.loads(Path(ref['artifact_path']).read_text(encoding='utf-8')) for ref in state.hypothesis_sets if ref['dataset']=='hyp']
            if ends[0]['status']=='completed':
                owner=next(m for m in reversed(load_session(sid)['messages']) if m.get('answer_ref'));answer=read_answer(sid,owner['answer_ref']);originals.setdefault(owner['answer_ref']['path'],(cfg.sessions_resolved/sid/owner['answer_ref']['path']).read_bytes());assert answer['body']==owner['content']==ends[0]['reply_content']
                if number<8:
                    old_claims.update(c['id'] for c in answer['source_snapshot']['claims'] if c['basis_refs'][0]['tool_name']=='compare_periods')
                    old_receipts.update(b['receipt_id'] for c in answer['source_snapshot']['claims'] if c['id'] in old_claims for b in c['basis_refs'])
            else:answer=None
            from data_agent.agent.request_requirements import business_receipt_current
            currentness={r['id']:business_receipt_current(state,r) for r in state.tool_receipts if r['id'] in old_receipts}
            if number>=8:assert currentness and not any(currentness.values())
            captures.append(dict(step=number,input=text,events=events,status=ends[0]['status'],sets=sets,currentness=currentness,refresh=refreshed,answer=answer))
    assert all(c['status']=='completed' for c in captures),captures
    statuses={p['relation'] for c in captures for p in c['answer']['render_trace'] if p['kind']=='hypothesis'}
    assert old_claims and {'supported','refuted','unresolved'}<=statuses,statuses
    assert all(not any(c.get('target',{}).get('statistic')=='hypothesis_status' for c in capture['answer']['source_snapshot']['claims']) for capture in captures)
    first_values={c['label']:c['value'] for c in captures[0]['answer']['source_snapshot']['claims']}
    last_values={c['label']:c['value'] for c in captures[8]['answer']['source_snapshot']['claims']}
    assert (first_values['amount：前期'],first_values['amount：后期'],first_values['amount：差值'])==(10,20,10)
    assert (last_values['amount：前期'],last_values['amount：后期'],last_values['amount：差值'])==(10,10,0)
    assert all(capture['currentness'] and not any(capture['currentness'].values()) for capture in captures[7:])
    assert initial and any(h['status'] in {'proposed','inconclusive','unsupported_by_data'} for group in initial for h in group['hypotheses'])
    for path,raw in originals.items():assert (cfg.sessions_resolved/sid/path).read_bytes()==raw
    app.config['agent_manager']=factory()
    with app.test_client() as http:cold=http.get('/api/sessions/'+sid).get_json()
    from data_agent.agent.analysis_state import load_analysis_state
    restored=load_analysis_state(sid)
    assert all(not business_receipt_current(restored,r) for r in restored.tool_receipts if r['id'] in old_receipts)
    model=Model(RunTrace(tmp_path));other=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app.config['agent_manager']=other
    with app.test_client() as http:
        response=http.post('/api/chat',json=dict(session_id='original_b04_other',message='【B04】创建 amount 竞争假设，逐步补证并更换版本后重新检查。'));events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
    assert [v['status'] for k,v in events if k=='turn_end']==['completed'];other_state=other.get('original_b04_other').context.analysis_state
    # IDs are session-scoped; equal deterministic template IDs are legitimate.
    mine={Path(ref['artifact_path']).resolve() for ref in state.hypothesis_sets};theirs={Path(ref['artifact_path']).resolve() for ref in other_state.hypothesis_sets};assert mine.isdisjoint(theirs)
    assert all(path.is_relative_to((cfg.sessions_resolved/sid).resolve()) for path in mine)
    assert all(path.is_relative_to((cfg.sessions_resolved/'original_b04_other').resolve()) for path in theirs)
    assert all(h['status'] not in {'contested','stale'} for path in theirs for h in json.loads(path.read_text(encoding='utf-8'))['hypotheses'])
    for path,content in originals.items():assert (cfg.sessions_resolved/sid/path).read_bytes()==content
    first_ref=next(m['answer_ref'] for m in captures[0]['refresh']['messages'] if m.get('answer_ref'))
    with pytest.raises((FileNotFoundError,ValueError)):read_answer('original_b04_other',first_ref)

    (tmp_path/'b04-continuity.json').write_text(json.dumps(dict(initial=initial,captures=captures,cold=cold,other=other_state.to_dict(),Provider=0,remote_MCP=0,visual='unassessed',natural_semantics='fixed protocol;unassessed',complete_original=all(c['status']=='completed' for c in captures)),ensure_ascii=False,indent=2),encoding='utf-8')


def test_original_b05_named_portable_f5_is_readonly_and_new_skip_keeps_original(engine,tmp_path,monkeypatch,caplog):
    from scripts.testing.run_p7_browser_rehearsal import _seed_legacy_confirmation_fixture
    from data_agent.session.history import load_session
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    from data_agent.agent.analysis_state import AnalysisSessionState
    from copy import deepcopy
    import hashlib,logging
    caplog.set_level(logging.INFO,logger='data_agent');_,cfg=engine;_seed_legacy_confirmation_fixture();sid='ic-b05-legacy';root=cfg.sessions_resolved/sid
    before={p.relative_to(root).as_posix():p.read_bytes() for p in root.rglob('*') if p.is_file()};state=json.loads((root/'analysis_state.json').read_text(encoding='utf-8'));original=deepcopy(state['pending_confirmations'][0]);calls=[]
    def forbidden(**kw):calls.append(kw);raise AssertionError('Original old protocol must not create a client')
    app=create_app();views=[]
    for _ in range(2):
        app.config['agent_manager']=AgentManager(client_factory=forbidden)
        with app.test_client() as http:
            view=http.get('/api/sessions/'+sid).get_json();views.append(view);assert view['read_only'] and view['active_confirmation'] is None
            for endpoint,payload in [('/api/chat',dict(message='恢复原审批并继续')),('/api/chat/resume',dict(confirmation_id=original['id'],expected_version=1,idempotency_key='old_skip',user_response='skipped'))]:
                response=http.post(endpoint,json=dict(session_id=sid,**payload));assert response.status_code==409 and response.get_json()['error_type']=='legacy_session_readonly'
    assert not calls and {p.relative_to(root).as_posix():p.read_bytes() for p in root.rglob('*') if p.is_file()}==before
    new=tmp_path/'new_protocol';new.mkdir();test_original_s06_normal_unresolved_choice_preserves_independent_original(engine,new,'skipped')
    current=json.loads((new/'s06-resumed.json').read_text(encoding='utf-8'));assert current['answer']['requirement_outcomes'][0]['status']=='partial'
    assert load_session(sid)['messages']==views[0]['messages'] and {p.relative_to(root).as_posix():p.read_bytes() for p in root.rglob('*') if p.is_file()}==before
    from data_agent.agent.confirmation.store import ConfirmationStore
    durable=ConfirmationStore(cfg.sessions_resolved,'original_s06_skipped').read_only()
    assert durable.integrity_status=='ok'
    records=list(durable.records.values());assert len(records)==1
    record=records[0]
    assert record.source=='host_necessary_scope.v1' and record.operation=='confirm_original_scope'
    assert record.spec_version=='necessary_scope.v2' and record.status.value=='skipped' and record.response=='skipped'
    source=record.resolution_params['necessary_scope']['request_source']
    assert any(m.get('role')=='user' and m.get('request_id')==source['source_message_ref']
               and m['content'][source['source_start']:source['source_end']]==source['original_text']
               for m in load_session('original_s06_skipped')['messages'])
    decisions=[dict(getattr(r,'extra_data',{})) for r in caplog.records if r.getMessage()=='Confirmation decision'];assert len(decisions)==1 and decisions[0]['suspended'] is True and decisions[0]['producer']=='host_necessary_scope.v1'
    assert decisions[0]['producer']==record.source
    (tmp_path/'named-f5-readonly.json').write_text(json.dumps(dict(fixture_identity='Current portable F5 producer,not recovered 2026-09-25 historical session',sid=sid,original=original,original_sha256={p:hashlib.sha256(b).hexdigest() for p,b in before.items()},views=views,new_protocol=current,decisions=decisions,Provider=0,remote_MCP=0,historical_record='unavailable;original IC-B05 remains partial'),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('family', ['F2'])
def test_original_p6_f1_f2_full_request_cold_followup_and_actual_version_change(engine, tmp_path, family, monkeypatch):
    """One original-scenario chain per family; fixed proposals do not sign natural semantics."""
    import io, hashlib, math
    from copy import deepcopy
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import encode
    from data_agent.llm.client import Response, ToolCall, StreamTextDelta, StreamComplete
    from data_agent.agent.context import use_agent_context
    from scripts.testing.run_p7_browser_rehearsal import _write_fixtures, P4_REQUESTS, P4_CARD_METRICS, ScriptedClient
    fixture_loop, cfg = engine
    fixture_loop._reset_turn_tracking()
    (cfg.workspace_resolved / 'inbox').mkdir(parents=True, exist_ok=True)
    _write_fixtures(cfg.workspace_resolved.parent)
    names = ['f2']
    frames = [pd.read_csv(cfg.workspace_resolved / 'inbox/F-RET7.csv')]
    original = '拟合当前聚合留存全部观测内公式，比较三族参数、误差和范围，不预测D30。'
    content = '加载原聚合留存表，将其命名为f2；' + original + '；day为日龄，retention按小数比例呈现，0保留；没有cohort人数或成熟度字段，不推断已核。'
    params = dict(zero_values='keep', curve_value_scale='fraction')
    specs = [dict(kind=k, scope=dict(datasets=names, metrics=['retention'], parameters=params)) for k in ['series', 'fit']]
    tools = [('describe_dataset', dict(name='f2')), ('curve_fitting', dict(name='f2', x_col='day', y_col='retention', zero_values='keep', value_scale='fraction'))]
    replace_name = 'f2'
    method_text = ''
    from tests.support.publication_runtime import _NativeProductModel, is_publication_review

    class Model:

        def __init__(self):
            self.phase = 'initial'
            self.content = content
            self.tickets = {}
            self.step = 0
            self.calls = []
            self.proposals = []
            self.audits = []
            self.original_id = None
            self.delegate = None
            self.delegate_phase = None
            self.products = {}
            self.summaries = {}
            self.offers = []
            self.proof_selections = []
            self.proof_challenges = []
            self.review_originals={content}

        def chat(self, messages, system='', **kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request, authorization_response
            if is_authorization_request(kw.get('tools')):
                request = json.loads(messages[-1]['content'])
                assert request['current_request']['text'] == self.content
                self.authorization_requests = getattr(self, 'authorization_requests', []) + [deepcopy(request)]
                self.review_originals.add(self.content)
                return authorization_response(request,permitted='none' if self.phase=='followup' else
                    ('load_data','reload_data','start_analysis','replace_current_analysis_source','describe_dataset','curve_fitting','tool_search'),
                    answer_refs=[{'answer_ref':self.original_id,'product_refs':None}] if self.phase=='followup' else [])
            if self.phase == 'followup':
                if is_publication_review(system):
                    self.delegate.expected_root_kind = 'presentation'
                    self.delegate.review_originals.add(self.content)
                    before = len(self.delegate.audit_requests)
                    response = self.delegate.chat(messages, system=system, **kw)
                    self.audits.extend(self.delegate.audit_requests[before:])
                    return response
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                slot = next((k for k, v in view['answer_slots'].items() if v == self.original_id))
                content = []
                return rewrite_response(view, source_answer=slot, audience='analyst', scope='turn', content=content, call_id='p6_exact_rewrite_' + str(len(messages)))
            if self.delegate_phase != self.phase:
                copies = []
                actions = list(tools)
                if self.phase=='initial':
                    actions.insert(0,('start_analysis',{'datasets':names,
                        'obligations':[dict(source_ref='$original_message',**deepcopy(spec)) for spec in specs]}))
                terminal = []
                if self.phase == 'changed':
                    actions = [('replace_current_analysis_source', {'data': replace_name, 'replacement': replace_name})] + copies + actions
                self.delegate = _NativeProductModel(self.content, None, actions[-1][0], actions[-1][1], specs, actions[:-1],
                    expected_result_available=True,terminal_content=terminal,batch_actions=True,
                    product_filters=[dict(kind='claim',tool='curve_fitting',dataset='f2',product_kind=kind) for kind in ('series','fit')],
                    reload_targets=[replace_name] if self.phase=='changed' else [],authorization_permissions='none')
                self.delegate.review_originals.update(self.review_originals)
                self.delegate.tickets = dict(self.tickets)
                self.delegate_phase = self.phase
                self.proposals.append({'phase': self.phase, 'actions': deepcopy(actions), 'original_request': self.content})
            audit_before = len(self.delegate.audit_requests)
            calls_before = len(self.delegate.calls)
            response = self.delegate.chat(messages, system=system, **kw)
            offered = {(t['function'] if 'function' in t else t)['name'] for t in kw.get('tools') or []}
            proposed = [dict(id=call.id, name=call.name, arguments=deepcopy(call.arguments)) for call in response.tool_calls or []]
            assert all((call['name'] in offered for call in proposed if call['name'] != 'submit_answer'))
            self.offers.append(dict(phase=self.phase, offered=sorted(offered), proposed=proposed))
            self.audits.extend(self.delegate.audit_requests[audit_before:])
            self.calls.extend(({'phase': self.phase, 'name': name} for name in self.delegate.calls[calls_before:]))
            return response

        def chat_once(self, messages, system='', response_format=None, **kw):
            assert is_publication_review(system) and response_format == {'type': 'json_object'}
            return self.chat(messages, system=system, **kw)

        def stream_chat_structured(self, *args, **kw):
            response = self.chat(*args, **kw)
            if response.text:
                yield StreamTextDelta(response.text)
            yield StreamComplete(response)
    model = Model()
    factory = lambda: AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    sid = 'original_p6_full_' + 'F2'
    root = cfg.sessions_resolved / sid
    captures = []
    old_files = {}
    old_refs = []
    copy_observations = []
    copy_inputs = {}
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import get_current_context
    original_execute = registry.execute

    def observe_execute(name, params):
        result = original_execute(name, params)
        context = get_current_context()
        if context is not None and context.session_id == sid and (name == 'transform_data') and (params.get('operation') == 'select') and str(params.get('save_as', '')).startswith('p6_changed_source_') and (not result.is_error):
            assert context.workspace_scope.phase == 'execution'
            source = params['name']
            target = params['save_as']
            parent = context.workspace.get(source)
            child = context.workspace.get(target)
            assert parent is not None and child is not None
            assert parent.equals(child) and list(parent.columns) == list(child.columns)
            assert [str(d) for d in parent.dtypes] == [str(d) for d in child.dtypes]
            parent_id = context.workspace._publication_data_identity(source)
            child_id = context.workspace._publication_data_identity(target)
            assert child_id['parent_version_ids'] == [parent_id['version_id']]
            assert child_id['source_fingerprint'] == parent_id['fingerprint']
            assert child_id['source_origins'] == parent_id['source_origins']
            assert target not in copy_inputs
            copy_inputs[target] = dict(arguments=deepcopy(params), parent_identity=deepcopy(parent_id), child_identity=deepcopy(child_id), parent=json.loads(parent.to_json(orient='split', date_format='iso', double_precision=15)), child=json.loads(child.to_json(orient='split', date_format='iso', double_precision=15)), dtypes=[str(d) for d in parent.dtypes], phase=context.workspace_scope.phase, allowed_datasets=sorted(context.workspace_scope.allowed_datasets), real_facade_parent_and_child_read=True)
        return result
    monkeypatch.setattr(registry, 'execute', observe_execute)
    original_record = AgentLoop._record_turn_tool_result

    def observe_copy(self, tool_name, tool_msg_content, tool_args=None, tool_call_id='', structured_data=None, *, execution_binding=None):
        receipt_id = original_record(self, tool_name, tool_msg_content, tool_args, tool_call_id, structured_data, execution_binding=execution_binding)
        args = tool_args or {}
        if self.session_id == sid and receipt_id and (tool_name == 'transform_data') and (args.get('operation') == 'select') and str(args.get('save_as', '')).startswith('p6_changed_source_'):
            target = args['save_as']
            source = args['name']
            assert target in copy_inputs
            item = deepcopy(copy_inputs.pop(target))
            item['receipt_id'] = receipt_id
            receipt = next((r for r in self.context.analysis_state.tool_receipts if r['id'] == receipt_id))
            assert receipt['arguments'] == item['arguments'] == args
            assert receipt['data_identities'][source] == item['parent_identity']
            assert receipt['data_identities'][target] == item['child_identity']
            assert self.context.workspace._publication_data_identity(source) == item['parent_identity']
            assert self.context.workspace._publication_data_identity(target) == item['child_identity']
            copy_observations.append(item)
            with (tmp_path / 'p6-copy-equivalence.jsonl').open('a', encoding='utf-8') as handle:
                handle.write(json.dumps(item, ensure_ascii=False) + '\n')
        return receipt_id
    monkeypatch.setattr(AgentLoop, '_record_turn_tool_result', observe_copy)

    def events(response):
        return [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]

    def verify(http, rows, phase):
        ends = [v for k, v in rows if k == 'turn_end']
        saved = load_session(sid)
        owner = next((m for m in reversed(saved['messages']) if m.get('answer_ref')), None)
        answer = read_answer(sid, owner['answer_ref']) if owner else None
        capture = dict(phase=phase, events=rows, saved=saved, answer=answer, calls=deepcopy(model.calls))
        prior_audits = sum((len(c.get('publication_audits', [])) for c in captures))
        capture['publication_audits'] = deepcopy(model.audits[prior_audits:])
        capture['public_proof_selections'] = deepcopy([r for r in model.proof_selections if r['phase'] == phase])
        capture['proof_selector_challenges'] = deepcopy([r for r in model.proof_challenges if r['phase'] == phase])
        captures.append(capture)
        (tmp_path / 'p6-full-progress.json').write_text(json.dumps(dict(family='F2', original_prompt=original, proposals=model.proposals, captures=captures, Provider=0), ensure_ascii=False, indent=2), encoding='utf-8')
        assert len(ends) == 1 and ends[0]['status'] == 'completed' and answer, rows
        assert not any((k == 'confirmation_required' for k, v in rows))
        assert answer['body'] == owner['content'] == ends[0]['reply_content'] == ''.join((v['text'] for k, v in rows if k == 'text_delta'))
        assert len(capture['publication_audits']) == 1, 'Original one-review contract, including empty-text rewrites.'
        from data_agent.agent.execution_control import _META_TOOLS
        actual_turn = app.config['agent_manager'].get(sid).context.turn_state
        counted = [v for k, v in rows if k == 'tool_call' and v['name'] not in _META_TOOLS]
        budget_witness = dict(phase=phase, profile=actual_turn.budget.profile, max_tool_calls=actual_turn.budget.max_tool_calls, tool_calls=actual_turn.tool_calls, actual_counted_tool_events=len(counted), tool_names=[v['name'] for v in counted])
        capture['actual_budget'] = budget_witness
        with (tmp_path / 'p6-actual-budget.jsonl').open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(budget_witness, ensure_ascii=False) + '\n')
        assert actual_turn.budget.profile == 'analysis' and actual_turn.budget.max_tool_calls == 130
        assert actual_turn.tool_calls == len(counted) and actual_turn.tool_calls <= actual_turn.budget.max_tool_calls
        capture['refresh'] = http.get('/api/sessions/' + sid).get_json()
        assert any((m.get('answer_ref') == owner['answer_ref'] and m['content'] == answer['body'] for m in capture['refresh']['messages']))
        for path, raw in old_files.items():
            assert (root / path).read_bytes() == raw
        with use_agent_context(app.config['agent_manager'].get(sid).context):
            for prior in old_refs + [owner]:
                assert read_answer(sid,prior['answer_ref'])['body']==prior['content']
        old_files[owner['answer_ref']['path']] = (root / owner['answer_ref']['path']).read_bytes()
        old_refs.append(owner)
        return (answer, owner)
    app.config['agent_manager'] = factory()
    input_sha = {}
    with app.test_client() as http:
        for n, f in zip(names, frames):
            raw = f.to_csv(index=False).encode()
            ticket = http.post('/api/upload', data=dict(file=(io.BytesIO(raw), n + '.csv')), content_type='multipart/form-data').get_json()
            assert ticket['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
            model.tickets[n] = ticket
            input_sha[n] = ticket['sha256']
        first, owner = verify(http, events(http.post('/api/chat', json=dict(session_id=sid, message=content, uploads=list(model.tickets.values())))), 'initial')
    from data_agent.agent.publication.answer_source import answer_baselines
    actual_loop=app.config['agent_manager'].get(sid)
    with use_agent_context(actual_loop.context):
        baseline,=answer_baselines(actual_loop,answers=[first])
    origins=baseline['obligation_origins']
    assert len(origins)==1 and origins[0]['kind']=='result'
    assert origins[0]['source']=={'start':0,'end':len(content)}
    published={row['ref'] for row in first['render_trace'] if row['kind']=='claim' and row['disposition']=='accepted'}
    expected={claim['label']:claim for claim in first['source_snapshot']['claims'] if claim['id'] in published}
    assert set(expected)=={'curve_fitting：points','curve_fitting：fits','curve_fitting：effective_n'}
    assert expected['curve_fitting：effective_n']['value']==7
    assert set(origins[0]['products'])=={claim['id'] for claim in expected.values()}
    model.original_id = first['answer_id']
    before_calls = deepcopy(model.calls)
    model.phase = 'followup'
    model.tickets = {}
    model.content = '继续展示原答案' + first['answer_id'] + '的全部原结果、拟合范围与误差及未决缺口；不重新计算，不作因果或未来外推。'
    app.config['agent_manager'] = factory()
    with app.test_client() as http:
        cold = http.get('/api/sessions/' + sid).get_json()
        assert any((m.get('answer_ref') == owner['answer_ref'] for m in cold['messages']))
        follow, _ = verify(http, events(http.post('/api/chat', json=dict(session_id=sid, message=model.content))), 'followup')
        assert model.calls == before_calls
    changed = frames[names.index(replace_name)].copy()
    changed['retention'] *= 0.8
    model.phase = 'changed'
    model.step = 0
    model.content = '将其命名为' + replace_name + '并明确替换；' + original + '；其余来源不变，口径仍按原明确范围，不承接旧版结果。'
    app.config['agent_manager'] = factory()
    with app.test_client() as http:
        raw = changed.to_csv(index=False).encode()
        ticket = http.post('/api/upload', data=dict(file=(io.BytesIO(raw), replace_name + '_v2.csv')), content_type='multipart/form-data').get_json()
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
        model.tickets = {replace_name: ticket}
        latest, _ = verify(http, events(http.post('/api/chat', json=dict(session_id=sid, message=model.content, uploads=[ticket]))), 'changed')
    final_state = app.config['agent_manager'].get(sid).context.analysis_state
    results = []
    for receipt in final_state.tool_receipts:
        if receipt['tool_name'] != 'curve_fitting':
            continue
        raw = (root / receipt['detail_ref']['path']).read_bytes()
        assert receipt['detail_ref']['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
        results.append(dict(receipt=receipt, result=json.loads(raw)))
    assert len(results) == 2
    assert final_state.answer_requirements[0]['id'] == final_state.active_business_requirement_id
    assert sum((c['name'] == 'start_analysis' for c in model.calls)) == 1 and sum((c['name'] == 'replace_current_analysis_source' for c in model.calls)) == 1
    for reference in old_refs:
        assert read_answer(sid, reference['answer_ref'])['body'] == reference['content']
    assert model.calls == before_calls + [q for q in model.calls if q['phase'] == 'changed']
    for i, result in enumerate(results):
        data = result['result']
        ys = [float(y) * (0.8 if i else 1) for y in frames[0]['retention']]
        xs = list(range(1, 8))
        assert data['observed_x_range'] == [1.0, 7.0] and [p['y'] for p in data['points']] == pytest.approx(ys) and (data['claim_ceiling'] == 'descriptive') and (not data.get('scenarios'))
        assert {f['family'] for f in data['fits']} == {'power', 'exponential', 'logarithmic'}
        for fit in data['fits']:
            xx = [math.log(x) if fit['family'] != 'exponential' else x for x in xs]
            yy = [math.log(y) if fit['family'] != 'logarithmic' else y for y in ys]
            xm, ym = (sum(xx) / 7, sum(yy) / 7)
            b = sum(((x - xm) * (y - ym) for x, y in zip(xx, yy))) / sum(((x - xm) ** 2 for x in xx))
            intercept = ym - b * xm
            a = intercept if fit['family'] == 'logarithmic' else math.exp(intercept)
            assert fit['parameters']['a'] == pytest.approx(a, abs=1e-08) and fit['parameters']['b'] == pytest.approx(b, abs=1e-08)
            predicted = [math.exp(intercept + b * x) if fit['family'] != 'logarithmic' else intercept + b * x for x in xx]
            assert fit['predicted'] == pytest.approx(predicted, abs=1e-12)
            residuals = [y - yhat for y, yhat in zip(ys, predicted)]
            assert fit['r_squared'] == pytest.approx(1 - sum((v * v for v in residuals)) / sum(((y - sum(ys) / 7) ** 2 for y in ys)), abs=1e-08)
            assert fit['residuals'] == pytest.approx(residuals) and fit['sse'] == pytest.approx(sum((v * v for v in residuals)), abs=1e-10) and (fit['max_abs_residual'] == pytest.approx(max((abs(v) for v in residuals)), abs=1e-10)) and (fit['mean_residual'] == pytest.approx(sum(residuals) / 7, abs=1e-10))
    from html.parser import HTMLParser
    import mistune

    class FormulaText(HTMLParser):

        def __init__(self):
            super().__init__()
            self.parts = []

        def handle_data(self, data):
            self.parts.append(data)
    for a in [first, follow, latest]:
        formula_text = FormulaText()
        formula_text.feed(mistune.create_markdown(plugins=['table'])(a['body']))
        assert '实际观测 x 范围：1 至 7' in a['body'] and all((f['formula'] in ''.join(formula_text.parts) for f in results[0 if a is not latest else 1]['result']['fits']))
    method_gap = None
    accepted = lambda a: {t['ref'] for t in a['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
    assert accepted(first) <= accepted(follow)
    old_source = next((r for r in first['source_snapshot']['requirements'] if r.get('business_context')))['business_context']['source_data_identities'][replace_name]
    new_source = next((r for r in latest['source_snapshot']['requirements'] if r.get('business_context')))['business_context']['source_data_identities'][replace_name]
    old_version, new_version = (old_source['version_id'], new_source['version_id'])
    assert old_version != new_version
    changed_proofs = {c['id'] for c in first['source_snapshot']['claims'] if old_version in json.dumps(c['basis_refs'], ensure_ascii=False)}
    assert changed_proofs.isdisjoint(accepted(latest))
    assert 'record_analysis_plan' not in [c['name'] for c in model.calls] and 'run_python' not in [c['name'] for c in model.calls]
    app.config['agent_manager'] = factory()
    with app.test_client() as http:
        final_cold = http.get('/api/sessions/' + sid).get_json()
    assert all((any((m.get('answer_ref') == owner['answer_ref'] and m['content'] == owner['content'] for m in final_cold['messages'])) for owner in old_refs))
    calls_before_restore = deepcopy(model.calls)
    restored = app.config['agent_manager'].get_or_create(sid)
    assert model.calls == calls_before_restore
    assert len(copy_observations) == 0
    assert not copy_inputs
    with use_agent_context(restored.context):
        for item in copy_observations:
            source = item['arguments']['name']
            target = item['arguments']['save_as']
            assert item['parent'] == item['child']
            assert restored.context.workspace._publication_data_identity(source) == item['parent_identity']
            assert restored.context.workspace._publication_data_identity(target) == item['child_identity']
            assert restored.context.workspace._publication_persisted_identity_matches(source, item['parent_identity'])
            assert restored.context.workspace._publication_persisted_identity_matches(target, item['child_identity'])
    assert model.calls == calls_before_restore
    (tmp_path / 'p6-copy-and-sdk-qualification.json').write_text(json.dumps(dict(copies=copy_observations, actual_offers=model.offers, budgets=[c['actual_budget'] for c in captures], scope='Actual native producer/facade/full-row and durable metadata witnesses;no additional business/model/tool calls'), ensure_ascii=False, indent=2), encoding='utf-8')
    (tmp_path / 'p6-original-full-continuity.json').write_text(json.dumps(dict(family='F2', original_prompt=original, input_sha=input_sha, captures=captures, final_cold=final_cold, results=results, proposals=model.proposals, calls=model.calls, old_originals_sha256={p: hashlib.sha256(b).hexdigest() for p, b in old_files.items()}, versions=[old_version, new_version], method_gap=method_gap, Provider=0, remote_MCP=0, browser='unassessed', natural_semantics='unassessed'), ensure_ascii=False, indent=2), encoding='utf-8')
