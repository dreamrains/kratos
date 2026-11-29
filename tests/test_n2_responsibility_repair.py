from tests.support.component_drafts import model_product_slots
from tests.support.publication_inputs import persist_original_data
"""Original-loop proposal faults; fixed authors do not certify natural meaning."""
from tests.support.publication_runtime import declare_review_original
from copy import deepcopy
import json

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_native_business_contracts import seed
from tests.test_n2_request_delivery import DirectMain, RemainingReview


GOOD = '这里说明已经观察到的结果，不作因果推断。'
FIXED = '当前结果只描述观测范围，尚不能推出其他范围的结论。'


@pytest.mark.parametrize('foreign', [False, True])
def test_chart_missing_ticket_continues_independent_calls_but_foreign_stops(engine, monkeypatch, foreign):
    from tests.support.publication_runtime import _NativeProductModel
    loop, _ = engine
    seed(loop)
    import plotly.graph_objects as go
    def unavailable_optional_png(*args, **kwargs):
        raise RuntimeError('Explicit local optional-PNG fault; HTML remains real')
    monkeypatch.setattr(go.Figure, 'to_image', unavailable_optional_png)
    args = {'chart_type': 'bar', 'data': 'orders', 'x_col': 'day', 'y_col': 'amount', 'purpose': 'insight'}
    if foreign:
        args['evidence_ids'] = 'foreign-product'
    model = _NativeProductModel('', 'orders', 'create_chart',
        {**args, 'purpose': 'exploratory', 'evidence_ids': '', 'title': 'Independent actual chart'}, [],
        preparatory_calls=[('start_analysis', {'datasets': ['orders']}), ('create_chart', args)], batch_actions=True)
    model.coalesce_tools = {'start_analysis', 'create_chart'}
    loop.client = loop.auxiliary_llm_client = model
    declare_review_original(loop,original='为orders交付两个独立图表。')
    loop.run_turn_structured('为orders交付两个独立图表。')
    messages = [m for m in loop.messages if m.get('name') == 'create_chart' and m.get('role') == 'tool']
    assert len(messages) == 2
    first = messages[0]['tool_issue']
    assert (first['fault_scope'], first['recoverability']) == (('turn', 'stop') if foreign else ('call', 'correct_proposal'))
    if foreign:
        assert json.loads(messages[1]['content'])['error_type'] == 'early_termination'
        assert not any(r['tool_name'] == 'create_chart' for r in loop.context.analysis_state.tool_receipts)
    else:
        assert first['code'] == 'chart_evidence_required' and first['path'] == ['evidence_ids']
        assert not messages[1].get('tool_issue')
        receipts = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'create_chart']
        assert len(receipts) == 1 and receipts[0]['arguments']['title'] == 'Independent actual chart'


class ExplicitUnitReview(RemainingReview):
    def __init__(self, original, decision='accept', paragraph_action=None, *, texts=()):
        super().__init__(originals=[original], texts=texts)
        self.original, self.decision, self.paragraph_action = original, decision, paragraph_action

    def chat(self, messages, system='', **kwargs):
        from data_agent.agent.publication.live_review import INSTRUCTIONS
        from data_agent.llm.client import Response
        if system != INSTRUCTIONS:
            return super().chat(messages, system=system, **kwargs)
        q = json.loads(messages[-1]['content'])
        self.wire.append(q)
        self.validate_review_input(q)
        roots = [slot for slot, part in q['parts'].items() if part['kind'] == 'request']
        assert len(roots) == 1 and q['parts'][roots[0]]['text'] == self.original
        root = q['parts'][roots[0]]
        assert all(q['parts'][slot]['kind'] in {'text', 'hypothesis'} for slot in root['segments'])
        assert 'duties' not in q
        rows = {slot: {'disposition': 'accept', 'reason': 'Independent fixture judgement; no natural-model sign-off.'}
                for slot in q['parts']}
        if self.decision == 'missing':
            rows.pop(roots[0])
        else:
            rows[roots[0]]['disposition'] = self.decision
        if self.paragraph_action:
            slot = root['segments'][-1]
            rows[slot] = ({'disposition': 'fix', 'fixed_text': '无原证明的数量为999。', 'reason': 'Deliberately invalid correction.'}
                          if self.paragraph_action == 'bad_fix' else
                         {'disposition': 'gap', 'reason': 'Optional paragraph intentionally excluded.'})
        return Response(text=json.dumps({'command': 'submit_review', 'decisions': rows}, ensure_ascii=False))


@pytest.mark.parametrize('wording', [
    '这不支持对观测范围之外的结论。',
    '不能据此得出观测范围之外的结论。',
    '第三十日的证据仍然缺失，结论保持未知。',
], ids=['not_support', 'cannot_infer', 'day_in_words'])
def test_original_request_unit_does_not_reclassify_synonyms_or_day_labels(engine, wording):
    loop, _ = engine
    seed(loop)
    original = '说明D30的证据边界，保留未知。'
    author = DirectMain('describe_dataset', {'name': 'orders'}, content=[{'purpose': 'interpretation', 'text': wording}])
    review = ExplicitUnitReview(original,texts=[wording])
    loop.client, loop.auxiliary_llm_client = author, review
    declare_review_original(loop,original=original)
    loop.run_turn_structured(original)
    assert loop._accepted_answer is not None
    assert wording in loop._accepted_answer['body']
    assert all(row['status'] == 'answered' for row in loop._accepted_answer['requirement_outcomes'])
    assert len(review.wire) == 1


@pytest.mark.parametrize('action,passed', [('bad_fix', False), ('gap_optional', True), ('missing_vote', False)])
def test_request_vote_uses_actual_retained_composition_and_cannot_be_inferred(engine, action, passed):
    loop, _ = engine
    seed(loop)
    original = '完整说明已经观察到的结果范围。'
    author = DirectMain('describe_dataset', {'name': 'orders'}, content=[
        {'purpose': 'interpretation', 'text': GOOD}, {'purpose': 'knowledge', 'text': '独立可选补充。'}])
    review = ExplicitUnitReview(original, decision='missing' if action == 'missing_vote' else 'accept',
                                paragraph_action=None if action == 'missing_vote' else action,texts=[GOOD,'独立可选补充。'])
    loop.client, loop.auxiliary_llm_client = author, review
    declare_review_original(loop,original=original)
    loop.run_turn_structured(original)
    answer = loop._accepted_answer
    assert answer and GOOD in answer['body'] and '999' not in answer['body']
    assert all(row['status'] == 'answered' for row in answer['requirement_outcomes']) is passed
    assert len(review.wire) == 1


@pytest.mark.parametrize('fault', [None, 'wrong_value', 'split_atom', 'foreign', 'overlap'])
def test_explicit_literal_declaration_preserves_original_prose_without_role_guess(fault):
    from tests.test_single_review_v8 import request, operands
    from data_agent.agent.publication.answer_references import compile_literal_references, part_reference_catalog
    from data_agent.agent.publication.contracts import ContractError
    q = request('第七日为0.1。', root=True)
    text = q['parts'][0]['text']
    catalog = part_reference_catalog(q, q['parts'][0])
    ref = operands(q)[7]
    rows = [{'start': text.index('0.1'), 'end': text.index('0.1') + 3, 'value': {'ref': ref}}]
    if fault == 'wrong_value':
        rows[0]['value']['ref'] = operands(q)[1]
    elif fault == 'split_atom':
        rows[0]['start'] += 2
    elif fault == 'foreign':
        rows[0]['value']['ref'] = 'other-request-ref'
    elif fault == 'overlap':
        rows.append(deepcopy(rows[0]))
    if fault:
        with pytest.raises(ContractError):
            compile_literal_references(text, rows, catalog)
    else:
        compiled = compile_literal_references(text, rows, catalog)
        assert compiled['text'] == text and len(compiled['host_bindings']) == 1
        assert compiled['host_bindings'][0]['run']['ref'] == ref


def test_public_request_context_shares_whole_original_without_losing_refs(engine):
    from data_agent.agent.publication.contracts import encode
    from tests.support.publication_runtime import prepare_original_request
    from data_agent.agent.request_context import request_source_view, public_request_source, expand_request_source, compact_request_context, answer_request_text
    loop, _ = engine
    original = '比较当前窗口与原窗口；保留完整AND条件，缺失时停止。'
    prepare_original_request(loop, original)
    source = request_source_view(loop)
    old = {'message_ref': source['message_ref'], 'spans': [{'ref': p['ref'], 'text': p['text']} for p in source['spans']]}
    view = {'answer_request': {'text': original, 'claim_refs': []},
            'business_task': {'original_request': original, 'current_request': original}}
    messages = loop._provider_messages()
    compact_request_context(view, source, messages)
    assert expand_request_source(view['request_source'], messages) == old
    assert answer_request_text(view, messages) == original
    assert not any('text' in span for span in view['request_source']['spans'])
    assert original not in encode(view)
    assert messages[view['request_source']['text_in_history']]['content'] == original
    assert view['business_task']['original_request'] == {'source_ref': source['message_ref']}
    bad = deepcopy(public_request_source(source, messages))
    bad['spans'][-1]['end'] = len(original) + 1
    from data_agent.agent.publication.contracts import ContractError
    with pytest.raises(ContractError):
        expand_request_source(bad, messages)


def test_repeated_reference_roles_roundtrip_with_distinct_sources_values_and_units():
    from data_agent.agent.publication.answer_references import compact_reference_roles
    from tests.support.publication_runtime import expand_answer_references
    from data_agent.agent.publication.contracts import ContractError, encode
    role = {'kind': 'observed_value', 'producer': 'independent fixture producer',
            'method': 'A long method descriptor retains every parameter and boundary ' * 6}
    original = {f'q{i}': {'kind': 'quantity', 'claim_id': f'c{i}', 'path': [i], 'value': 0 if i < 4 else -i,
                           'unit': None if i % 2 else 'ratio', 'producer_role': deepcopy(role)} for i in range(8)}
    view = {'answer_references': deepcopy(original)}
    compact_reference_roles(view)
    assert len(encode(view)) < len(encode({'answer_references': original}))
    assert expand_answer_references(view) == original
    assert len(view['reference_roles']) == 1
    assert len({row['claim_id'] for row in view['answer_references'].values()}) == 8
    view['answer_references']['q0']['role_ref'] = True
    with pytest.raises(ContractError):
        expand_answer_references(view)


class ProjectionMain(DirectMain):
    def __init__(self,*args,only_count=False, **kwargs):
        super().__init__(*args,**kwargs)
        self.only_count=only_count
        if only_count:
            self.batch_actions=False
        self.projection_pending=False

    def chat(self, messages, system='', **kwargs):
        if self.projection_pending:
            from data_agent.llm.client import Response,ToolCall
            assert any('invalid_tool_arguments' in m.get('content','') and 'response_projection' in m.get('content','')
                for m in messages if m['role']=='tool')  # Actual SDK messages omit host-only tool_issue metadata.
            self.projection_pending=False
            name, arguments = self.actions.pop(0)
            assert name == 'describe_dataset'
            return Response(tool_calls=[ToolCall('legal_start_after_retired_projection','start_analysis',{'datasets':['orders']}),
                                        ToolCall('describe_after_retired_projection', name, arguments)])
        response = super().chat(messages, system=system, **kwargs)
        for call in response.tool_calls:
            if call.name == 'start_analysis' and self.only_count:
                self.projection_pending=True
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                call.arguments['response_projection'] = {'source_ref': view['request_source']['message_ref'], 'results': [
                    {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}},
                    {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}}]}
            if call.name == 'submit_answer':
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                call.arguments['products']=[slot for slot,row in model_product_slots(view).items()
                    if row.get('target',{}).get('statistic') in ({'rows'} if self.only_count else {'rows','sum'})]
        return response


class ProjectionReview(ExplicitUnitReview):
    def chat(self, messages, system='', **kwargs):
        from data_agent.agent.publication.live_review import INSTRUCTIONS
        from data_agent.llm.client import Response
        response = super().chat(messages, system=system, **kwargs)
        if system != INSTRUCTIONS:
            return response
        q = self.wire[-1]
        claims = {row['id']: row for row in q['claims']}
        selected=[claims[p['source']]['value'] for p in q['products'].values() if p['kind']=='claim']
        assert selected==[12] and all(p['kind']!='constraint' or not p.get('products') for p in q['parts'].values())
        return response


def test_response_projection_cannot_shrink_original_and_rejected_display_keeps_other_facts(engine,tmp_path):
    from tests.support.publication_runtime import published_refs
    from tests.test_native_business_contracts import run
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg = engine
    seed(loop)
    run(loop,'报告orders的amount原合计。',[
        ('start_analysis',{'datasets':['orders']}),
        ('describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})],
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders',
                          'statistic':'sum','metric':'amount'}])
    previous_ref=deepcopy(loop.context.analysis_state.accepted_answers[-1])
    previous=read_answer(loop.session_id,previous_ref)
    previous_raw=(cfg.sessions_resolved/loop.session_id/previous_ref['path']).read_bytes()
    previous_receipts=deepcopy(loop.context.analysis_state.tool_receipts)
    receipt_originals={r[key]['path']:(cfg.sessions_resolved/loop.session_id/r[key]['path']).read_bytes()
                       for r in previous_receipts for key in ('detail_ref','product_ref') if key in r}
    assert any(c['value']==180 for c in previous['source_snapshot']['claims']
               if c['id'] in published_refs(previous,'claim'))
    original = '只报告orders记录数。'
    # The earlier explicitly requested SUM remains an actual historical
    # product. A retired projection cannot authorize it in this rows request.
    author = ProjectionMain('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': []}, only_count=True)
    review = ProjectionReview(original)
    loop.client, loop.auxiliary_llm_client = author, review
    declare_review_original(loop,original=original)
    loop.run_turn_structured(original)
    answer = loop._accepted_answer
    (tmp_path/'projection-current.json').write_text(json.dumps({'messages':loop.messages,'wire':review.wire},ensure_ascii=False),'utf-8')
    assert answer and len(review.wire) == 1,loop.messages[-4:]
    facts = {row['id']: row for row in answer['source_snapshot']['claims']}
    shown = published_refs(answer, 'claim')
    assert {facts[ref]['value'] for ref in shown} == {12}
    assert not any(row['value'] == 180 for row in facts.values())
    assert read_answer(loop.session_id,previous_ref)==previous
    assert (cfg.sessions_resolved/loop.session_id/previous_ref['path']).read_bytes()==previous_raw
    assert loop.context.analysis_state.tool_receipts[:len(previous_receipts)]==previous_receipts
    assert all((cfg.sessions_resolved/loop.session_id/path).read_bytes()==raw
               for path,raw in receipt_originals.items())
    root = next(r for r in loop.context.analysis_state.answer_requirements
                if r.get('request_root') and r['original_text']==original)
    assert root['original_text'] == original and not root.get('confirmed_necessary_scope')
    assert all(row['status'] == 'answered' for row in answer['requirement_outcomes'])


def test_unavailable_review_keeps_verified_facts_but_never_completes_natural_original(engine):
    from tests.support.publication_runtime import published_refs
    loop, _ = engine
    seed(loop)
    author = ProjectionMain('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']})
    class Unavailable:
        calls = 0
        def chat_once(self, *args, **kwargs):
            self.calls += 1
            raise RuntimeError('Explicit local unavailable semantic review; no Provider')
        def chat(self, *args, **kwargs):
            # Original independent execution authorization remains available.
            return FixedAuthorizationClient(permitted='all').chat(*args, **kwargs)
    reviewer = Unavailable()
    loop.client, loop.auxiliary_llm_client = author, reviewer
    declare_review_original(loop,original='报告orders记录数和amount合计。')
    loop.run_turn_structured('报告orders记录数和amount合计。')
    answer = loop._accepted_answer
    assert answer and answer['audit_status'] == 'unavailable' and reviewer.calls == 1
    facts = {row['id']: row for row in answer['source_snapshot']['claims']}
    assert {facts[ref]['value'] for ref in published_refs(answer, 'claim')} == {12, 180}
    assert all(row['status'] != 'answered' for row in answer['requirement_outcomes'])


def test_root_vote_covers_products_without_optional_positive_scope_rows(engine):
    from data_agent.llm.client import Response
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    class RootOnly(ExplicitUnitReview):
        def chat(self, messages, system='', **kwargs):
            response = super().chat(messages, system=system, **kwargs)
            if system == INSTRUCTIONS:
                q, document = self.wire[-1], json.loads(response.text)
                assert all(part['kind']!='constraint' or not part.get('products') for part in q['parts'].values())
                assert len([part for part in q['parts'].values() if part['kind']=='request' and part.get('products')])==1
                return Response(text=json.dumps(document, ensure_ascii=False))
            return response
    loop, _ = engine
    seed(loop)
    original = '报告orders记录数和amount合计。'
    loop.client = ProjectionMain('describe_dataset', {'name':'orders', 'record_count':True, 'sum_columns':['amount']})
    loop.auxiliary_llm_client = RootOnly(original)
    declare_review_original(loop,original=original)
    loop.run_turn_structured(original)
    answer = loop._accepted_answer
    assert answer and answer['audit_status'] == 'reviewed'
    assert all(row['status'] == 'answered' for row in answer['requirement_outcomes'])
    from tests.support.publication_runtime import published_refs
    values = {row['id']: row['value'] for row in answer['source_snapshot']['claims']}
    assert {values[ref] for ref in published_refs(answer, 'claim')} == {12, 180}


def _shared_reference_fixture():
    from data_agent.agent.publication.answer_references import compact_reference_tables
    values=[{'segment':f'segment_{i}','zero':0,'signed':-i,'unknown':None} for i in range(150)]
    references={f'opaque-{name}-{i}':{'kind':'quantity','claim_id':'c-actual-table',
        'path':[i,name],'value':row[name],'unit':None,'role_ref':0,
        'product_slots':['original_product_'+str(i)]}
        for i,row in enumerate(values) for name in ('zero','signed')}
    view={'claim_fields':['id','value'],'claims':[['c-actual-table',values]],
        'reference_roles':[{'kind':'observed_value','producer':'exact test producer'}],
        'answer_references':deepcopy(references)}
    compact_reference_tables(view)
    return view,references


def test_shared_reference_table_preserves_all_opaque_cells_and_independent_decoder():
    from data_agent.agent.publication.answer_references import expand_reference_tables
    from tests.support.publication_runtime import expand_answer_references
    from data_agent.agent.publication.contracts import encode
    view,original=_shared_reference_fixture()
    assert len(view['answer_reference_tables'])==1 and not view['answer_references']
    assert encode(expand_reference_tables(view))==encode(original)
    independent=expand_answer_references(view)
    assert len(independent)==300 and independent['opaque-signed-149']['value']==-149
    assert all(row['path'][1]!='unknown' for row in independent.values())
    assert all(row['producer_role']==view['reference_roles'][0] for row in independent.values())
    assert len(encode(view)) < len(encode({'answer_references':original}))


@pytest.mark.parametrize('fault',['boolean_slot','duplicate_slot','foreign_claim','boolean_field',
    'duplicate_field','row_width','duplicate_column','boolean_value','unknown_value','infinite_value',
    'boolean_role','negative_role','string_role','both_roles','foreign_path','boolean_path','missing_coordinate',
    'foreign_product_slot','invalid_product_links','overwritten_product_links'])
def test_shared_reference_table_strict_contract_rejects_forged_cells(fault):
    from data_agent.agent.publication.answer_references import expand_reference_tables
    from data_agent.agent.publication.contracts import ContractError
    view,_=_shared_reference_fixture()
    family=view['answer_reference_tables'][0]
    columns=family['columns']
    if fault=='foreign_product_slot':family['slot_products']['unoffered']=['original_product_0']
    elif fault=='invalid_product_links':family['slot_products'][family['row_slots'][0][0]]=True
    elif fault=='overwritten_product_links':columns[0]['reference']['product_slots']=['different_product']
    elif fault=='foreign_path':family['path']=['absent']
    elif fault=='boolean_path':family['path']=[True]
    elif fault=='missing_coordinate':columns[0]['coordinate_from_row']=True
    elif fault=='boolean_slot':family['row_slots'][0][0]=True
    elif fault=='duplicate_slot':family['row_slots'][1][0]=family['row_slots'][0][0]
    elif fault=='foreign_claim':family['claim_id']='c-foreign'
    elif fault=='boolean_field':view['claim_fields'][0]=True
    elif fault=='duplicate_field':view['claim_fields'][1]='id'
    elif fault=='row_width':family['row_slots'][0].pop()
    elif fault=='duplicate_column':columns[1]['key']=columns[0]['key']
    elif fault in {'boolean_value','unknown_value','infinite_value'}:
        view['claims'][0][1][0][columns[0]['key']]={'boolean_value':True,'unknown_value':None,'infinite_value':float('inf')}[fault]
    elif fault=='both_roles':columns[0]['reference']['producer_role']={'kind':'producer_value'}
    else:columns[0]['reference']['role_ref']={'boolean_role':True,'negative_role':-1,'string_role':'0'}[fault]
    with pytest.raises(ContractError):expand_reference_tables(view)


@pytest.mark.parametrize('fault',[None,'receipt','sha','identities','path','value'])
def test_effect_shares_only_the_same_receipt_output_without_mutating_host(fault):
    from data_agent.agent.publication.contracts import public_effect
    raw=[{'segment':f'segment_{i}','count':0,'revenue':-i} for i in range(150)]
    effect={'id':'effect-exact','action':'run_python','receipt_id':'receipt-exact',
        'result_sha256':'sha256:'+'a'*64,'data_identities':{'sales':{'version_id':'v-exact'}},
        'details':{'outputs':{'groups':deepcopy(raw)},'status':'complete'}}
    claim={'id':'claim-exact','value':deepcopy(raw),'basis_refs':[{
        'tool_name':'run_python','receipt_id':effect['receipt_id'],
        'result_sha256':effect['result_sha256'],'data_identities':deepcopy(effect['data_identities']),
        'result_path':['result_data','groups']}]}
    if fault=='value':claim['value'][0]['count']=1
    elif fault=='receipt':claim['basis_refs'][0]['receipt_id']='foreign'
    elif fault=='sha':claim['basis_refs'][0]['result_sha256']='sha256:'+'b'*64
    elif fault=='identities':claim['basis_refs'][0]['data_identities']['sales']['version_id']='v-other'
    elif fault=='path':claim['basis_refs'][0]['result_path']=['result','groups']
    frozen=deepcopy(effect)
    view=public_effect(effect,[claim])
    assert effect==frozen
    if fault is None:
        assert view['details']['outputs']=={}
        assert view['details_claim_refs']==[{'path':['outputs','groups'],'claim_id':claim['id']}]
        restored=deepcopy(view);link,=restored.pop('details_claim_refs')
        restored['details'][link['path'][0]][link['path'][1]]=claim['value']
        assert restored==effect
    else:assert view==effect


def test_capacity_fallback_keeps_actual_effect_values_when_claim_sharing_is_unavailable(engine,monkeypatch):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from tests.support.publication_runtime import native_operation_request,kernel_request_frame,native_tool_receipt
    from data_agent.agent.publication.runtime import publication_prompt
    from data_agent.agent.publication.snapshots import snapshot_for_turn
    loop,cfg=engine
    frame=pd.DataFrame({'segment':[f'segment_{i}' for i in range(150)],'amount':range(150)})
    persist_original_data(loop,'orders',frame)
    seed(loop)
    args={'code':"result={'groups':get_dataset('orders').to_dict('records')}",
          'inputs':['orders'],'outputs':[{'key':'groups','kind':'table'}]}
    start={'datasets':['orders']}
    native_operation_request(loop,'交付orders全部原记录；用Python读取完整表格，不推断其他总体。',
        ['start_analysis','run_python'],proposed=[ToolCall('start','start_analysis',start),ToolCall('table','run_python',args)])
    rid,result=native_tool_receipt(loop,'automatic','start_analysis',start)
    assert rid and result['status']=='started'
    kernel_request_frame(loop,['run_python'],proposed=[ToolCall('ready-table','run_python',args)])
    rid,result=native_tool_receipt(loop,'automatic','run_python',args)
    assert rid and result['result_data']['groups']==frame.to_dict('records'),result
    publication_prompt(loop)
    view=deepcopy(loop._publication_request_view)
    shared=[effect for effect in view['effects'] if effect.get('details_claim_refs')]
    assert shared
    expected=snapshot_for_turn(loop).as_dict()
    monkeypatch.setattr(cfg,'model_max_input_tokens',1)
    publication_prompt(loop)
    fallback=loop._publication_request_view
    assert fallback['model_view_issue']['code']=='publication_context_size' and fallback['claims']==[]
    assert all(not effect.get('details_claim_refs') for effect in fallback['effects'])
    restored,=[effect for effect in fallback['effects'] if effect['receipt_id']==rid]
    assert restored['details']['outputs']['groups']==frame.to_dict('records')
    assert restored==next(effect for effect in expected['effects'] if effect['receipt_id']==rid)
    assert snapshot_for_turn(loop).as_dict()==expected
