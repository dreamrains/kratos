from tests.support.publication_runtime import declare_review_original
from data_agent.agent.confirmation import runtime as confirmation_runtime
from data_agent.agent.publication.snapshots import snapshot_for_turn
from tests.support.rewrite_author import rewrite_response
from tests.support.review_observation import observe_review, observed_turn
"""R4 owner handoffs; fixed authors do not qualify natural model semantics."""
from tests.support.publication_runtime import is_publication_review
from copy import deepcopy
import json

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import _NativeProductModel


def test_explicit_product_nodes_follow_real_upload_alias_to_cold_refresh_and_export(engine,tmp_path):
    from tests.test_shared_contract_normal_chains import _app, _events, _answer, _cold_refresh_export
    from tests.test_web_upload_binding import _upload
    _, cfg = engine
    args = {'name':'m06_promo', 'record_count':True, 'sum_columns':['amount']}

    class Main(_NativeProductModel):
        def chat(self, messages, system='', tools=None, **kwargs):
            response = super().chat(messages, system=system, tools=tools, **kwargs)
            if '</accepted_answer_contract>\n' in system:
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                row, = view['upload_alias_sources']
                assert row == {'source':'upload:'+self.ticket['upload_id'],
                    'intake_dataset':'M06-promo', 'name_origin':'host_intake',
                    'alias_operation':'load_data', 'alias_parameter':'name'}
                assert view['current_uploads']['uploads'][0]['dataset'] == 'M06-promo'
                for call in response.tool_calls:
                    if call.name == 'submit_answer':
                        chosen = call.arguments.pop('products')
                        assert len(chosen) == 3
                        call.arguments['content'] = [{'product':slot} for slot in chosen]
            return response

    permissions = ('load_data','tool_search','start_analysis','describe_dataset')
    main = Main('', 'm06_promo', 'describe_dataset', args, [],
        product_filters=[{'kind':'claim','statistic':'rows'},{'kind':'claim','statistic':'sum'},
                         {'kind':'effect','action':'load_data'}],
        authorization_permissions=permissions)
    class Reviewer(_NativeProductModel):
        def observe_host_review(self, request):
            super().observe_host_review(request)
            part,=[p for p in request['parts'] if p.get('request_root')]
            effect, = [e for e in request['answer_context']['effects']
                       if e['action']=='load_data' and e['object']['name']=='m06_promo']
            facts = [c for c in request['claims'] if c['target'].get('dataset')=='m06_promo'
                     and c['target'].get('statistic') in {'rows','sum'}]
            assert {c['target']['statistic']:c['value'] for c in facts}=={'rows':12,'sum':120}
            self.original_oracle = []
            for span, kind, support in [('加载为 m06_promo','operation',[effect['id']]),
                                        ('实际记录数和amount合计','result',[c['id'] for c in facts])]:
                start = part['text'].index(span)
                self.original_oracle.append({'source':{'start':start,'end':start+len(span)},
                    'kind':kind,'outcome':'satisfied','support_refs':support,
                    'reason':'Independent fixture checks exact public alias effect and full original 12/120.'})

    reviewer = Reviewer('', 'm06_promo', 'describe_dataset', args, [])
    app, manager = _app(main, reviewer)
    sid = 'r4_product_alias'
    with app.test_client() as http, observe_review(reviewer):
        ticket = _upload(http, 'M06-promo.csv', b'amount\n'+b'10\n'*12)
        main.ticket = ticket
        events = _events(http.post('/api/chat', json={'session_id':sid,
            'message':'请将本附件加载为 m06_promo，计算并报告实际记录数和amount合计。', 'uploads':[ticket]}))
        try:loop, saved, answer = _answer(http, manager, sid, events)
        except AssertionError:
            from data_agent.session.history import load_session
            from data_agent.agent.publication.accepted_answers import read_answer
            stored=load_session(sid);ref=next(m['answer_ref'] for m in reversed(stored['messages']) if m.get('answer_ref'))
            original=read_answer(sid,ref)
            (tmp_path/'r4-alias-original.json').write_text(json.dumps({'answer':original,'host_requests':getattr(reviewer,'host_review_requests',[]),'wire_requests':reviewer.audit_requests,'failures':getattr(reviewer,'review_failures',[])},ensure_ascii=False,indent=2),encoding='utf-8')
            raise AssertionError(original['issues'])
        claims = {c['id']:c for c in answer['source_snapshot']['claims']}
        delivered = [claims[t['ref']] for t in answer['render_trace']
                     if t['kind']=='claim' and t['disposition']=='accepted']
        assert {c['target']['statistic']:c['value'] for c in delivered} == {'rows':12,'sum':120}
        assert all(c['target']['dataset']=='m06_promo' for c in delivered)
        assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
        assert len(reviewer.host_review_requests)==1 and len(reviewer.original_oracle)==2
        assert len(reviewer.authorization_requests) == len(reviewer.audit_requests) == 1
        assert not main.authorization_requests
        loaded, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='load_data']
        assert loaded['arguments']['source'] == 'upload:'+ticket['upload_id']
        assert loaded['arguments']['name'] == 'm06_promo'
    _cold_refresh_export(cfg, sid, saved, answer)


@pytest.mark.parametrize('fault', ['unoffered','receipt_tamper','malformed_node'])
def test_product_node_uses_original_slot_and_fresh_guards_without_prose_fallback(engine, fault):
    from tests.test_s5_typed_terminal import _computed, _submission
    from data_agent.agent.publication.turns import prepare_terminal_draft
    from data_agent.agent.publication.contracts import ContractError
    loop, cfg = engine
    frame = _computed(loop)
    slot = next(iter(json.loads(frame.view_json)['product_slots']))
    item = {'product':slot}
    if fault=='unoffered': item['product']='product_99999'
    elif fault=='malformed_node':
        # Challenge an optional measured product: required 12/120 products are
        # host-owned and survive even when the model's only node is malformed.
        slot=next(key for key,row in json.loads(frame.view_json)['product_slots'].items()
            if row['kind']=='claim' and row['target'].get('statistic')=='mean')
        item={'product':slot,'text':'不能从文字补选或制造事实'}
    else:
        receipt = next(r for r in loop.context.analysis_state.tool_receipts if r.get('product_ref'))
        path = cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']
        path.write_bytes(path.read_bytes()+b' ')
    response = _submission(frame, {'content':[item]})
    if fault=='malformed_node':
        # Component retention after the existing B allowance. The normal
        # one-shot repair path has separate actual AgentLoop witnesses.
        loop._turn_finalization_recovery_used=True
        draft = prepare_terminal_draft(loop, response).as_dict()
        claims=json.loads(frame.products_json)['claim']
        retained=[claims[p['ref']] for s in draft['sections'] for p in s['parts'] if p['kind']=='claim']
        assert {c['target']['statistic']:c['value'] for c in retained}=={'rows':12,'sum':120}
        assert all(p['kind']!='text' for s in draft['sections'] for p in s['parts'])
        assert draft['issues'][0]['code']=='typed_terminal_schema'
        assert draft['issues'][0]['submitted_part']==item
    else:
        with pytest.raises(ContractError): prepare_terminal_draft(loop, response)
    assert not loop.context.analysis_state.accepted_answers


@pytest.mark.parametrize('fault', ['reclassify','omit','span'])
def test_pure_rewrite_retains_sealed_obligation_origin_and_still_checks_current_support(engine, fault):
    from tests.test_s5_abc_handoffs import ORIGINAL, REWRITE
    from tests.support.execution_authorization import is_authorization_request
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication.accepted_answers import read_answer

    class Model(_NativeProductModel):
        def chat_once(self,messages,system='',response_format=None,**kwargs):
            if system.startswith('回答通用数据分析咨询或普通寒暄。'):
                assert response_format=={'type':'json_object'}
                return Response(text=json.dumps({'answer':'','needs_analysis':True}))
            return super().chat_once(messages,system=system,response_format=response_format,**kwargs)

        def chat(self, messages, system='', tools=None, **kwargs):
            if is_authorization_request(tools):
                from tests.support.execution_authorization import authorization_response
                request=json.loads(messages[-1]['content']);self.authorization_requests.append(deepcopy(request))
                return authorization_response(request,permitted=(),history_answer_id=self.source_answer_id)
            if is_publication_review(system):
                return super().chat(messages, system=system, tools=tools, **kwargs)
            view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
            if view.get('reusable_answers'):
                baseline, = view['reusable_answers']
                slot,=view['answer_slots']
                from tests.support.rewrite_author import supplied_material
                material=supplied_material(view,messages,slot)
                assert material['body']==ORIGINAL and material['answer_id']==self.source_answer_id
                return rewrite_response(view, source_answer=next(iter(view['answer_slots'])), audience='plain', scope='turn', content=[{'purpose': 'knowledge', 'text': REWRITE}], call_id='rewrite')
            return Response(tool_calls=[ToolCall('original','submit_answer', {
                'content':[{'purpose':'knowledge','text':ORIGINAL}]})])

        def observe_host_review(self,request):
            super().observe_host_review(request)
            self.retained_origins=[p['retained_obligations'] for p in request['parts'] if p.get('retained_obligations')]
            for origins in self.retained_origins:assert all(o['kind']=='explanation' for o in origins)

        def review_live(self,view):
            response=super().review_live(view);doc=json.loads(response.text)
            for slot,part in view['parts'].items():
                if part['kind']=='text' and part['text']==REWRITE:
                    check={'kind':'operation' if fault=='reclassify' else 'explanation',
                        'source':{'start':1 if fault=='span' else 0,'end':len(ORIGINAL)},
                        'outcome':'satisfied','support_refs':[],'reason':'Explicit malformed retired coverage attack.'}
                    doc['decisions'][slot]['obligation_checks']=[] if fault=='omit' else [check]
            response.text=json.dumps(doc,ensure_ascii=False)
            return response

    loop, cfg = engine
    model = Model(ORIGINAL, None, None, None, [], expected_root_kind='explanation',
                  authorization_permissions=('tool_search','read_file'))
    loop.client = loop.auxiliary_llm_client = model
    assert observed_turn(loop,'没有数据任务，请解释回归与因果的区别。').content == ORIGINAL
    original = deepcopy(loop.context.analysis_state.accepted_answers[-1])
    model.source_answer_id=original['answer_id']
    sealed=read_answer(loop.session_id,original)
    checks=[c for t in sealed['render_trace'] for c in t.get('obligation_checks',[])]
    assert checks and all(c['kind']=='explanation' for c in checks)
    old_bytes = (cfg.sessions_resolved/loop.session_id/original['path']).read_bytes()
    observed_turn(loop,'把刚才的原答案用大白话改写，保留原结论与边界。')
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert len(model.audit_requests)==2
    assert model.retained_origins
    assert any(i['code']=='invalid_fields' for i in answer['issues'])
    assert any(o['status']!='answered' for o in answer['requirement_outcomes'])
    assert (cfg.sessions_resolved/loop.session_id/original['path']).read_bytes()==old_bytes


@pytest.mark.parametrize('parameter', ['measurement_mapping','necessary_scope'])
def test_structured_confirmation_uses_original_card_owner_without_stringifying_objects(engine, parameter, monkeypatch):
    from tests.test_necessary_scope import scope_request
    from data_agent.agent.confirmation.models import UserConfirmationRequired
    from data_agent.tools.registry import registry
    loop, _, frame, scope, _ = scope_request(engine,
        content='计算orders全表记录数；销售额对应amount，先确认映射。')
    proposal = ({'exact_span':'销售额','dataset':'orders','column':'amount'}
                if parameter=='measurement_mapping' else scope)
    args = {'question':'请确认本次口径', parameter:deepcopy(proposal)}
    with pytest.raises(UserConfirmationRequired) as raised:
        registry.execute('ask_user_question', args)
    assert getattr(raised.value, parameter)==proposal
    args[parameter].clear()
    assert getattr(raised.value, parameter)==proposal  # Detached pending proposal.
    if parameter=='measurement_mapping':
        # The earlier low-level helper deliberately has native_operation IDs.
        # Exercise the real entry for a mapping source; never rename an already
        # persisted request or relax the producer's canonical msg_ guard.
        from data_agent.agent.confirmation.models import SuspendedForConfirmation
        from data_agent.llm.client import Response, ToolCall
        from tests.support.execution_authorization import is_authorization_request
        import data_agent.agent.loop as loop_module
        monkeypatch.setattr(loop_module, '_interaction_mode', 'web')

        class MappingAuthor(_NativeProductModel):
            sent = False

            def chat(self, messages, system='', tools=None, **kwargs):
                if is_authorization_request(tools):
                    return super().chat(messages, system=system, tools=tools, **kwargs)
                assert not self.sent, 'The original mapping must suspend without a second proposal.'
                self.sent = True
                return Response(tool_calls=[ToolCall('typed_mapping','ask_user_question', {
                    'question':'请确认本次口径', 'measurement_mapping':deepcopy(proposal)})])

        author = MappingAuthor('', None, None, None, [], authorization_permissions=('ask_user_question',))
        loop.client = loop.auxiliary_llm_client = author
        declare_review_original(loop,original='计算orders全表记录数；销售额对应amount，先确认映射。')
        active = loop.run_turn_structured('计算orders全表记录数；销售额对应amount，先确认映射。')
        assert isinstance(active, SuspendedForConfirmation)
        assert len(author.authorization_requests)==1 and not author.audit_requests
    else:
        active = confirmation_runtime.suspend_confirmation(loop, raised.value, turn_id='r4_typed', frame=frame)
    record = confirmation_runtime.confirmation_service(loop).get(loop.session_id, active.confirmation_id)
    assert record.source == ('host_measurement_mapping.v1' if parameter=='measurement_mapping'
                             else 'host_necessary_scope.v1')
    if parameter=='measurement_mapping':
        mapping = record.resolution_params['measurement_mapping']
        original = author.authorization_requests[0]['current_request']
        assert mapping['source_message_ref']==original['request_id']
        assert mapping['source_message_ref'].startswith('msg_')
        assert {k:mapping[k] for k in proposal}==proposal
    assert not any(r.get('confirmed_necessary_scope') for r in loop.context.analysis_state.answer_requirements)
    from tests.test_necessary_scope import answer
    from data_agent.agent.confirmation.runtime import confirmation_binding_is_current
    answer(loop, active, 'raw' if parameter=='measurement_mapping' else 'confirm_scope')
    resolved = confirmation_runtime.confirmation_service(loop).get(loop.session_id, active.confirmation_id)
    assert str(resolved.status.value)=='resolved'
    assert confirmation_binding_is_current(resolved, context=loop.context, scope=loop.context.workspace_scope)


@pytest.mark.parametrize('reason', ['current_request', 'x'*558, 'foreign_request'])
def test_same_c14_short_source_reference_keeps_whole_response_and_permission_guards(engine, reason):
    from tests.support.publication_runtime import prepare_original_request
    from tests.support.execution_authorization import FixedAuthorizationClient
    from data_agent.agent.execution_authorization import authorize_once
    from data_agent.llm.client import ToolCall

    class Author(FixedAuthorizationClient):
        def chat(self, *args, **kwargs):
            response = super().chat(*args, **kwargs)
            call, = response.tool_calls
            call.arguments['reason'] = reason
            call.raw_arguments = json.dumps(call.arguments, ensure_ascii=False)
            self.last = deepcopy(call.arguments)
            return response

    loop, cfg = engine
    root = prepare_original_request(loop, '仅解释比较两期均值和合计的差别，无需计算数据。')
    author = Author(permitted='none')
    loop.auxiliary_llm_client = author
    # A concrete unwanted proposal triggers this kernel authorization probe;
    # consultation alone no longer requests an empty C14. It must grant none.
    proposal=ToolCall('source-ref-probe','tool_search',{'keyword':'describe_dataset'})
    authorize_once(loop,proposed=[proposal])
    record = root['execution_authorization']
    assert len(author.requests)==1
    assert author.requests[0]['reason_sources']=={'current_request':{
        'source_message_ref':record['binding']['request_id'],
        'source_sha256':record['binding']['source_sha256']}}
    original = json.loads((cfg.sessions_resolved/loop.session_id/record['response_ref']['path']).read_bytes())
    assert original['tool_calls'][0]['arguments']['reason']==reason
    assert json.loads(original['tool_calls'][0]['raw_arguments'])==original['tool_calls'][0]['arguments']
    assert record['status']==('decided' if reason=='current_request' else 'rejected')
    assert (record['business_scope'] is None if reason!='current_request' else
            record['business_scope']['decision']=='deny' and record['business_scope']['operations']==[])
    assert not loop.context.analysis_state.tool_receipts
    host = snapshot_for_turn(loop).as_dict()
    current = next(r for r in host['requirements'] if r['id']==root['id'])
    if reason!='current_request':
        assert current['execution_boundary']=={'source_message_ref':root['source_message_ref'],
            'status':'rejected', 'error_code':record['error_code']}
    assert current['gap'] is None  # A C14 rejection alone cannot invent data obligations.
