"""Closed fixed-author review inputs; no natural-model acceptance witness."""
from tests.support.component_drafts import model_product_slots
from copy import deepcopy
import json

import pytest

from scripts.testing.run_p7_browser_rehearsal import ScriptedClient, RunTrace
from tests.test_trusted_publication_semantics import engine


def _packet():
    return {
        'parts': {
            'r': {'kind': 'request', 'text': '【B01-DESCRIBE】描述当前订单的记录数、amount 原值和日期范围。'},
            't': {'kind': 'text', 'text': '当前只有 11 天记录，amount 合计 120；建议立即扩大投放。'},
        },
        'claims': [
            {'dataset': 'f_sales', 'label': '记录数', 'value': 12, 'unit': '条'},
            {'dataset': 'f_sales', 'label': '观测日期含首尾日数', 'value': 12, 'unit': '天'},
            {'dataset': 'f_sales', 'label': 'amount：sum', 'value': 120, 'unit': None},
        ],
    }


def test_fixed_scripted_review_rejects_original_wrong_days_and_unconditional_action(tmp_path):
    author = ScriptedClient(RunTrace(tmp_path))
    packet = _packet()
    before = deepcopy(packet)
    result = json.loads(author._audit_response(packet).text)
    assert result['command'] == 'submit_review'
    assert result['decisions']['r']['disposition'] == 'accept'
    assert result['decisions']['t']['disposition'] == 'gap'
    assert packet == before


@pytest.mark.parametrize('fault', ['unknown_question', 'unknown_text', 'wrong_value', 'wrong_unit', 'wrong_dataset', 'boolean_count', 'program_only'])
def test_fixed_scripted_review_refuses_unknown_inputs_and_wrong_coordinates(tmp_path, fault):
    author = ScriptedClient(RunTrace(tmp_path))
    packet = _packet()
    if fault == 'unknown_question':
        packet['parts']['r']['text'] += '并给出D30预测和因果结论。'
    elif fault == 'unknown_text':
        packet['parts']['t']['text'] = 'D7为百分之十，D30预测可靠。'
    elif fault == 'wrong_value':
        packet['claims'][2]['value'] = 121
    elif fault == 'wrong_unit':
        packet['claims'][2]['unit'] = '元'
    elif fault == 'wrong_dataset':
        packet['claims'][2]['dataset'] = 'foreign'
    elif fault == 'boolean_count':
        packet['claims'][0]['value'] = True
    else:
        packet['claims'] = [{'dataset': 'f_sales', 'label': 'run_python：inclusive_days', 'value': 12, 'unit': None}]
    with pytest.raises(RuntimeError if fault.startswith('unknown') else AssertionError):
        author._audit_response(packet)


def _retention_packet():
    return {'parts': {
        'r': {'kind': 'request', 'text': '【B02】分析留存序列，保留未知单位和外推缺口。'},
        'u': {'kind': 'text', 'text': '原始留存值单位未知，零值语义未知。'},
        'l': {'kind': 'text', 'text': '当前没有观测范围外的预测验证；需补充后续真实观测后再验证。'},
    }, 'claims': [
        {'dataset': 'ret_a', 'label': 'curve_fitting：points', 'unit': None,
         'value': [{'x': float(i), 'y': y, 'n_observed': 1} for i, y in enumerate([.55, .42, .31, .24, .18, .13, .10], 1)]},
        {'dataset': 'ret_a', 'label': 'curve_fitting：parameters', 'unit': None, 'value': {'mode': 'long_columns', 'zero_values': 'exclude'}},
        {'dataset': 'ret_a', 'label': 'curve_fitting：zero_value_semantics', 'unit': None, 'value': 'unknown'},
        {'dataset': 'ret_a', 'label': 'curve_fitting：claim_ceiling', 'unit': None, 'value': 'descriptive'},
    ]}


@pytest.mark.parametrize('field', ['x', 'n_observed'])
def test_fixed_retention_review_rejects_nested_boolean_coordinates(tmp_path, field):
    packet = _retention_packet()
    packet['claims'][0]['value'][0][field] = True
    with pytest.raises(AssertionError):
        ScriptedClient(RunTrace(tmp_path))._audit_response(packet)


def test_fixed_retention_review_requires_actual_good_limitations(tmp_path):
    author = ScriptedClient(RunTrace(tmp_path))
    packet = _retention_packet()
    good = json.loads(author._audit_response(packet).text)
    assert good['decisions']['r']['disposition'] == 'accept'
    packet['parts'].pop('l')
    missing = json.loads(author._audit_response(packet).text)
    assert missing['decisions']['r']['disposition'] == 'gap'


@pytest.mark.parametrize('field', ['amount_count', 'amount_size', 'order_id_nunique'])
def test_fixed_edge_review_rejects_nested_boolean_counts(tmp_path, field):
    rows = [
        {'channel': 'A', 'amount_sum': 20.0, 'amount_count': 2, 'amount_size': 3, 'amount_nunique': 1, 'order_id_nunique': 2},
        {'channel': 'B', 'amount_sum': 5.0, 'amount_count': 2, 'amount_size': 2, 'amount_nunique': 2, 'order_id_nunique': 1},
        {'channel': 'C', 'amount_sum': None, 'amount_count': 0, 'amount_size': 1, 'amount_nunique': 0, 'order_id_nunique': 0},
    ]
    rows[2][field] = bool(rows[2][field])
    packet = {'parts': {'r': {'kind': 'request', 'text': '【B01-EDGE】按 channel 计算 amount 的 sum、count、size、nunique，保留缺失值。'}},
              'claims': [{'dataset': 'edge_sales', 'label': 'transform_data：measurement_records', 'unit': None, 'value': rows}]}
    with pytest.raises(AssertionError):
        ScriptedClient(RunTrace(tmp_path))._audit_response(packet)


@pytest.mark.parametrize('case',['program_only','with_native','effect_only','program_effect_only',
                                 'program_claim_only','program_none','native_effect_only',
                                 'bound_program','bound_program_effect','bound_native','bound_native_effect',
                                 'proposed_program','proposed_program_effect','proposed_native_effect'])
def test_same_original_program_only_result_cannot_be_completed_by_a_review_accept(engine,case,anchor_mode='explicit'):
    from scripts.testing.run_p7_browser_rehearsal import _write_fixtures
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.facts import load_receipt_result
    loop,cfg=engine
    cfg.workspace_resolved.joinpath('inbox').mkdir(parents=True,exist_ok=True)
    _write_fixtures(cfg.workspace_resolved.parent)
    original=('【B05-PY-NOROW】只执行程序并交付原始程序输出，不把程序输出当作专业业务结果。'
              if case=='effect_only' else '【B05-PY-NOROW】计算当前订单原值和日期范围。')
    if case.startswith('bound_'):
        # Replacement witness: explicit original quantities and source use the
        # current public start binding, never a privately patched request kind.
        original='请计算 f_sales 的记录数和 amount 合计。'
    native=case in {'with_native','native_effect_only','bound_native','bound_native_effect','proposed_native_effect'}
    proposed=case.startswith('proposed_') or case in {'with_native','effect_only'}
    class ProgramOnly(ScriptedClient):
        def chat(self,messages,tools=None,system=None):
            from tests.support.publication_runtime import is_publication_review
            if is_publication_review(system):
                return super().chat(messages,tools,system)
            from data_agent.llm.client import StreamComplete
            completed=[row.response for row in self.stream_chat_structured(messages,tools,system) if isinstance(row,StreamComplete)]
            assert len(completed)==1
            return completed[0]
        def stream_chat_structured(self,messages,tools=None,system=None):
            if not case.startswith('bound_'):
                yield from super().stream_chat_structured(messages,tools,system)
                return
            from data_agent.llm.client import StreamComplete
            yield StreamComplete(response=self._next('B05-PY-NOROW',messages,system,tools))
        def _scenario_next(self,marker,messages,system=None):
            response=super()._scenario_next(marker,messages,system)
            if not native:
                response.tool_calls=[call for call in response.tool_calls if call.name!='describe_dataset']
            for call in response.tool_calls:
                if call.name=='start_analysis' and (proposed or case.startswith('bound_')):
                    if case=='effect_only':
                        index,= [i for i,item in enumerate(response.tool_calls) if item.name=='run_python']
                        source=json.loads(str(system).split('</accepted_answer_contract>\n',1)[1])['request_source']['message_ref']
                        call.arguments['obligations']=[{'source_ref':source,'kind':'operation','action_index':index}]
                    else:
                        source=json.loads(str(system).split('</accepted_answer_contract>\n',1)[1])['request_source']['message_ref']
                        quantities=[('rows',[]),('sum',['amount'])] if case.startswith('bound_') else [('rows',[]),('sum',['amount']),('calendar_days',[])]
                        call.arguments['obligations']=[{'source_ref':source,'kind':'measurement',
                            'scope':{'datasets':['f_sales'],'quantity':q,**({'metrics':metrics} if metrics else {})}}
                            for q,metrics in quantities]
                    if anchor_mode!='explicit':
                        for duty in call.arguments['obligations']:
                            duty.pop('source_ref')
                            if anchor_mode=='omit_both':assert 'dataset' not in duty
            return response
        def _draft(self,messages,system,*args,**kwargs):
            self.trace.append('program_only_origin',requirements=loop.context.analysis_state.answer_requirements)
            if case in {'program_only','with_native'}:
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                # Deliberately retain these exploratory outputs for the negative
                # qualification witness; ordinary authors no longer select all.
                slots=[slot for slot,row in model_product_slots(view).items() if row['kind']=='claim']
                return self._response(calls=[('submit_answer',{'content':[],'products':slots})])
            if case not in {'effect_only','program_effect_only','program_claim_only','program_none',
                            'native_effect_only','bound_program_effect','bound_native_effect'}:
                if case in {'proposed_program_effect','proposed_native_effect'}:
                    view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                    from tests.support.publication_runtime import public_product_slots
                    filters=[{'kind':'effect','action':'run_python'}]
                    if case=='proposed_native_effect':
                        # The default-product ledger exits (P4-02): the author
                        # marks the original request's own results as well.
                        filters.append({'kind':'claim','tool':'describe_dataset'})
                    return self._response(calls=[('submit_answer',{'content':[],
                        'products':public_product_slots(view,filters)})])
                return super()._draft(messages,system,*args,**kwargs)
            view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
            from tests.support.publication_runtime import public_product_slots
            if case=='program_none':slots=[]
            elif case=='program_claim_only':
                slots=[slot for slot,row in model_product_slots(view).items() if row['kind']=='claim']
                assert len(slots)==3
            else:
                if case=='bound_native_effect':
                    # The default-product ledger exits (P4-02). This session binds
                    # every same-shape result of the reused request to one owner,
                    # so the author cannot pick this turn's claims from the view
                    # alone (the P4-11 carrier gap); it selects all offered
                    # products exactly like the bound_native path does.
                    slots=public_product_slots(view)
                else:
                    effect,=public_product_slots(view,[{'kind':'effect','action':'run_python'}])
                    slots=[effect]
                assert len(slots)==1 or case=='bound_native_effect'
            return self._response(calls=[('submit_answer',{'content':[],'products':slots})])
        def _audit_response(self,request):
            self.trace.append('program_only_review',request=request)
            self.reviewed=request
            candidate='模型候选：12 条、120，9 月 1—12 日覆盖 11 天。'
            for part in request['parts'].values():
                if part.get('presentation_position',{}).get('readonly'):continue
                if part['kind']=='text':
                    # The host no longer refuses the unbound candidate: it names
                    # its numbers for the review, which refuses the false days.
                    assert part['text']==candidate and part['unbound_quantities']==['12','120','9','1','12','11']
                else:assert part['kind']=='request' and part['text']==original
            expected_outputs={'order_count':12,'amount_sum':120.0,'inclusive_days':12}
            for part in request['parts'].values():
                position=part.get('presentation_position',{})
                if not position.get('readonly'):continue
                assert position['role']=='execution_data' and part['text']==position['original_text']
                if position['path']==['details','outputs']:
                    assert json.loads(part['text'])==expected_outputs
                elif position['path']==['value']:
                    assert json.loads(part['text']) in [{key:value} for key,value in expected_outputs.items()]
            if native:
                for label,value,unit in [('记录数',12,'条'),('amount：sum',120,None),('观测日期含首尾日数',12,'天')]:
                    rows=[c for c in request['claims'] if c.get('dataset')=='f_sales' and c['label']==label]
                    assert len(rows)==1 and type(rows[0]['value']) is type(value) and rows[0]['value']==value and rows[0]['unit']==unit
            else:assert len(request['claims'])==3
            for field,value in [('order_count',12),('amount_sum',120.),('inclusive_days',12)]:
                rows=[c for c in request['claims'] if c.get('dataset')=='f_sales' and c['label']=='探索性Python程序输出：'+field]
                assert len(rows)==1 and type(rows[0]['value']) is type(value) and rows[0]['value']==value and rows[0]['unit'] is None
            # The duty ledger exited: the refusal of a program-only "result" is
            # the review's own vote on the request coverage, not a host duty
            # settlement. Native cases keep their real describe results.
            coverage_accept = case in {'effect_only','with_native','bound_native','bound_native_effect','proposed_native_effect'}
            return self._response(text=json.dumps({'command':'submit_review','decisions':{
                slot:{'disposition':('accept' if part['kind']=='request' and coverage_accept
                     else 'accept' if part.get('presentation_position',{}).get('readonly')
                     and part['presentation_position']['path'] in (['value'],['details','outputs']) else 'gap'),
                     'reason':('固定作者核可当前已核结果；程序输出仍不是业务结果。' if part['kind']=='request' and coverage_accept else
                               '只有原始程序输出，未计算的业务结果保持缺失。' if part['kind']=='request' else
                               'Negative control: overclaim the exact original custom output; optional input metadata withheld.')}
                for slot,part in request['parts'].items()}}))
    author=ProgramOnly(RunTrace(cfg.workspace_resolved.parent))
    sdk=[]
    if anchor_mode!='explicit':
        from tests.test_n2_multiturn_context import fixed_client
        loop.client=loop.auxiliary_llm_client=fixed_client(author,sdk)
    else:loop.client=loop.auxiliary_llm_client=author
    events=list(loop.stream_turn(original))
    assert not [e for e in events if e['type'] in {'error','suspended'}],events
    receipts=loop.context.analysis_state.tool_receipts
    if anchor_mode!='explicit':
        start,=[r for r in receipts if r['tool_name']=='start_analysis']
        assert all('source_text' not in duty for duty in start['arguments']['obligations'])
        if anchor_mode=='omit_both':assert all('dataset' not in duty for duty in start['arguments']['obligations'])
        root,=[r for r in loop.context.analysis_state.answer_requirements if r.get('request_root')]
        origins=root['request_obligations']
        assert all(original[duty['source']['start']:duty['source']['end']]==original for duty in origins)
        trace=[json.loads(line) for line in author.trace.path.read_text(encoding='utf-8').splitlines()]
        assert sum(row['purpose']=='publication_review' for row in sdk)==1
        (cfg.workspace_resolved.parent/'mechanical-anchor-actual-sdk.json').write_text(json.dumps(sdk,ensure_ascii=False,indent=2),encoding='utf-8')
    assert any(r['tool_name']=='describe_dataset' for r in receipts)==native
    program,=[r for r in receipts if r['tool_name']=='run_python']
    raw=load_receipt_result(session_id=loop.session_id,receipt_id=program['id'])[2]
    assert raw['result_data']=={'order_count':12,'amount_sum':120.,'date_min':'2026-09-01',
                               'date_max':'2026-09-12','inclusive_days':12}
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    if case.startswith('bound_'):
        root,=[r for r in loop.context.analysis_state.answer_requirements if r.get('request_root')]
        measures=[proposal['delivery']['scope'] for proposal in root['request_obligations']]
        assert {(m['quantity'],tuple(m.get('metrics',()))) for m in measures}=={
            ('rows',()),('sum',('amount',))},measures
        assert all(m['datasets']==['f_sales'] for m in measures)
        assert all(original[proposal['source']['start']:proposal['source']['end']]==original
            for proposal in root['request_obligations'])
        assert all(o['status']=='answered' for o in answer['requirement_outcomes'])==native,answer['requirement_outcomes']
        if native:
            assert all(value in answer['body'] for value in ('120','12'))
        else:
            assert all(o['status']!='answered' for o in answer['requirement_outcomes'])
    elif case in {'program_only','program_effect_only','program_claim_only','program_none','native_effect_only','proposed_program','proposed_program_effect'}:
        assert all(o['status']!='answered' for o in answer['requirement_outcomes'])
        if case!='program_none':
            # The duty codes exited with the ledger; the refusal is the review's
            # own gap vote on the request coverage.
            assert not any(i['code'].startswith('audit_obligation') for i in answer['issues']),answer['issues']
            assert any('原始程序输出' in o.get('reason','') for o in answer['requirement_outcomes']
                       if o['status']!='answered'),answer['requirement_outcomes']
        if case=='program_only':assert not any(t['kind']=='text' and t['disposition']=='accepted' for t in answer['render_trace'])
    else:
        assert all(o['status']=='answered' for o in answer['requirement_outcomes']),answer['issues']
        assert not any(i['code']=='audit_obligation_result' for i in answer['issues'])
    if case=='effect_only':
        assert not any(t['kind']=='claim' and t['disposition']=='accepted' for t in answer['render_trace'])
        from tests.support.rendered_text import visible_text
        assert all(item['key'] in visible_text(answer['body']) for item in program['arguments']['outputs'])
    assert raw['replay']['code']==program['arguments']['code']
    assert all(c['target']['completion_gap']['status']=='evidence_insufficient'
        for c in answer['source_snapshot']['claims'] if c['target'].get('tool')=='run_python')
    assert hasattr(author,'reviewed')


@pytest.mark.parametrize('case',['with_native','proposed_program_effect','effect_only'])
@pytest.mark.parametrize('anchor_mode',['omit_quote','omit_both'])
def test_same_original_missing_mechanical_anchors_bind_without_another_handshake(engine,case,anchor_mode):
    test_same_original_program_only_result_cannot_be_completed_by_a_review_accept(engine,case,anchor_mode)


@pytest.mark.parametrize('fault', ['none', 'kind', 'dataset', 'quantity', 'metric', 'parameter', 'undeclared'])
def test_fixed_native_review_accepts_only_predeclared_business_proposal_shapes(fault):
    from tests.support.publication_runtime import _NativeProductModel, review_proposal_shape
    original = '报告orders的amount合计，不报告平均值或其他来源。'
    declaration = dict(kind='measurement', scope=dict(datasets=['orders'], metrics=['amount'], quantity='sum'))
    author = _NativeProductModel('', None, None, None, [], review_original=original,
                                 review_proposals=[] if fault=='undeclared' else [declaration])
    proposal = review_proposal_shape(declaration)
    if fault=='kind': proposal['kind']='interpretation'
    elif fault=='dataset': proposal['scope']['datasets']=['other']
    elif fault=='quantity': proposal['scope']['quantity']='mean'
    elif fault=='metric': proposal['scope']['metrics']=['cost']
    elif fault=='parameter': proposal['scope']['parameters']={'start_date':'2026-09-01'}
    view = {'parts': {'proposal': dict(kind='request', purpose='business_obligation', text=original,
                                     scope=dict(business_obligation=proposal))}}
    before = deepcopy(view)
    if fault=='none':
        author.validate_review_input(view)
    else:
        with pytest.raises(AssertionError, match='Unknown business proposal kind/scope'):
            author.validate_review_input(view)
    assert view==before and not author.audit_requests


def test_browser_author_uses_actual_uploads_and_keeps_three_format_downloads(engine, tmp_path):
    import hashlib
    import io
    import pandas as pd
    from urllib.parse import quote
    from tests.support.n2_browser_author import N2BrowserAuthor, DOWNLOAD_QUESTION
    from tests.test_n2_multiturn_context import fixed_client
    from tests.test_n2_publication_simplification import sealed_file
    from tests.test_shared_contract_normal_chains import _app, _events, _answer

    fixture_loop, cfg = engine
    fixture_loop._reset_turn_tracking()
    author=N2BrowserAuthor(RunTrace(tmp_path))
    requests=[]
    app,manager=_app(fixed_client(author,requests),fixed_client(author,requests))
    sid='browser_author_formats'
    expected=pd.read_csv(io.BytesIO(sealed_file('M03-source-1.csv')),parse_dates=['date'])
    assert expected['date'].tolist()==[pd.Timestamp('2026-09-01'),pd.Timestamp('2026-09-02')] and expected['amount'].tolist()==[10,11]
    with app.test_client() as http:
        tickets=[]
        for i in range(1,7):
            name=f'M03-source-{i}.csv'
            raw=sealed_file(name)
            response=http.post('/api/upload',data={'file':(io.BytesIO(raw),name)})
            assert response.status_code==200
            ticket=response.get_json()
            assert ticket['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()
            tickets.append(ticket)
        events=_events(http.post('/api/chat',json={'session_id':sid,
            'message':author.matrix['M03']['prompts'][0],'uploads':tickets}))
        loop,first_saved,first=_answer(http,manager,sid,events)
        assert len(first['artifact_refs'])==6 and all(o['status']=='answered' for o in first['requirement_outcomes']),first['issues']
        initial_calls=[r['id'] for r in loop.context.analysis_state.tool_receipts
                       if r['tool_name'] in {'compare_periods','create_chart'}]
        assert len(initial_calls)==12
        original_path=cfg.sessions_resolved/sid/first_saved['answer_ref']['path']
        original_bytes=original_path.read_bytes()
        from data_agent.web.agent_manager import AgentManager
        def cold_manager():
            return AgentManager(client_factory=lambda **_:fixed_client(author,requests),
                                auxiliary_client_factory=lambda:fixed_client(author,requests))
        manager=cold_manager();app.config['agent_manager']=manager
        refresh=http.get('/api/sessions/'+sid).get_json()
        assert any(row.get('answer_ref')==first_saved['answer_ref'] and row['content']==first['body']
                   for row in refresh['messages']) and manager.get(sid) is None
        events=_events(http.post('/api/chat',json={'session_id':sid,'message':author.matrix['M03']['prompts'][1]}))
        (tmp_path/'browser-author-cold-followup.json').write_text(json.dumps({
            'events':events,'requests':requests,'errors':author.errors},ensure_ascii=False),encoding='utf-8')
        loop,_,continued=_answer(http,manager,sid,events)
        assert all(o['status']=='answered' for o in continued['requirement_outcomes']),continued['issues']
        from data_agent.session.history import load_canonical_history
        before=load_canonical_history(sid)
        compact=http.post('/api/compact',json={'session_id':sid,'focus':'六源原图与完整比较的准确原件'})
        assert compact.status_code==200 and manager.get(sid)._compact_state.has_compacted
        assert load_canonical_history(sid).message_count<before.message_count
        manager=cold_manager();app.config['agent_manager']=manager
        events=_events(http.post('/api/chat',json={'session_id':sid,'message':DOWNLOAD_QUESTION}))
        loop,_,answer=_answer(http,manager,sid,events)
        assert all(o['status']=='answered' for o in answer['requirement_outcomes']),answer['issues']
        assert [r['id'] for r in loop.context.analysis_state.tool_receipts
                if r['tool_name'] in {'compare_periods','create_chart'}]==initial_calls
        assert len(answer['artifact_refs'])==3
        for artifact in answer['artifact_refs']:
            response=http.get('/api/files/'+quote(f"sessions/{sid}/{artifact['path']}",safe='/'))
            assert response.status_code==200
            assert artifact['sha256']=='sha256:'+hashlib.sha256(response.data).hexdigest()
            suffix=artifact['path'].rsplit('.',1)[1]
            actual=(pd.read_csv(io.BytesIO(response.data)) if suffix=='csv' else
                    pd.read_excel(io.BytesIO(response.data)) if suffix=='xlsx' else
                    pd.read_json(io.StringIO(response.data.decode('utf-8')),convert_dates=False))
            actual['date']=pd.to_datetime(actual['date'])
            pd.testing.assert_frame_equal(actual,expected)
        assert original_path.read_bytes()==original_bytes
    (tmp_path/'browser-author-sdk.json').write_text(json.dumps(requests,ensure_ascii=False),encoding='utf-8')
