"""Source roles remain separate from product selection and completion."""
from tests.support.rendered_text import span_text
from tests.support.component_drafts import model_product_slots
from tests.support.publication_runtime import expand_answer_references as _current_answer_references
from copy import deepcopy

import pytest

from data_agent.agent.publication.answer_references import build_reference_catalog, compile_runs
from data_agent.agent.publication.review_contract import AUDIT_REQUEST_SCHEMA
from tests.support.publication_runtime import reference_slots
from data_agent.agent.publication.contracts import ContractError, digest
from data_agent.agent.publication.review_sources import mechanical_source_refs
from data_agent.agent.publication.answer_references import part_reference_catalog, validate_host_bindings
from data_agent.agent.publication.live_review import scoped_request, review_view
from tests.support.audit_return import bind
from data_agent.agent.publication.audit import review_parts
from tests.test_trusted_publication_semantics import engine


def request(text='原值与边界。'):
    claims = [
        {'id': 'owned', 'label': '当前计数', 'value': 7, 'unit': 'records',
         'scope': {'dataset': 'current.csv'}, 'target': {'tool': 'count'}},
        {'id': 'other', 'label': '另一范围同值', 'value': 7, 'unit': 'records',
         'scope': {'dataset': 'other.csv'}, 'target': {'tool': 'count'}},
    ]
    requirements = [
        {'id': 'r', 'text': '当前请求', 'source_request': '至少7条才能继续。', 'source_turn': 'msg_r', 'claim_ids': ['owned']},
        {'id': 'elsewhere', 'text': '其他请求', 'source_request': '另一请求。', 'source_turn': 'msg_other', 'claim_ids': ['other']},
    ]
    part = {'part_id': 'p', 'kind': 'text', 'purpose': 'interpretation', 'text': text, 'requirement_ids': ['r'],
            'claim_refs': ['owned'], 'support_refs': ['p', 'other_text', 'artifact', 'effect']}
    return {'schema': AUDIT_REQUEST_SCHEMA, 'snapshot_digest':digest('source'), 'draft_digest':digest(text),
            'claims': claims, 'requirements': requirements,
            'parts': [part], 'answer_context': {'artifacts': [{'id': 'artifact'}], 'effects': [{'id': 'effect'}]}}


def alias(q, identity):
    return next(key for key, value in reference_slots(q).items() if value == identity)


def compiled(q, claim_id='owned'):
    catalog = build_reference_catalog(q['claims'])
    ref = next(key for key, row in catalog.items() if row.get('claim_id') == claim_id and row['kind'] == 'quantity')
    result = compile_runs([{'text': '原值'}, {'ref': ref}, {'text': '。'}], catalog)
    q['parts'][0]['text'] = result['text']
    return result['host_bindings']


def _review_current_scope(engine, tmp_path, *, cite):
    import json

    import pandas as pd

    from tests.test_n2_multiturn_context import ReturnAuthor
    from tests.support.slice3_publication import _joint_http_answer

    original = '加载附件，将其命名为current和将其命名为other；分别核对两份来源，说明 current 的原值与边界。至少7条才能继续。'

    class ScopedAuthor(ReturnAuthor):
        def chat(self, messages, system='', tools=None, **kwargs):
            response = super().chat(messages, system=system, tools=tools, **kwargs)
            for call in response.tool_calls:
                if call.name == 'submit_answer' and cite:
                    view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                    self.source_rows = {row['target']['dataset']: row['ref'] for row in model_product_slots(view).values()
                                        if row.get('target', {}).get('statistic') == 'rows'}
                    assert set(self.source_rows) == {'current', 'other'}
                    literal, = [key for key, row in _current_answer_references(view).items()
                                if row.get('claim_id') == self.source_rows['current'] and row['path'] == []]
                    call.arguments['content'] = [{'purpose': 'interpretation', 'runs': [
                        {'text': '原值'}, {'ref': literal}, {'text': '。'}]}]
            return response

    actions = [('start_analysis', {'datasets': ['current', 'other']})]
    actions.extend(('describe_dataset', {'name': name, 'record_count': True}) for name in ('current', 'other'))
    author = ScopedAuthor(original, actions, 'all', [{'purpose': 'interpretation', 'text': '原值与边界。'}], select=None)
    author.content = original
    author.batch_actions = True
    author.coalesce_tools = {name for name, _ in actions}
    author.product_filters = []
    author.review_texts.add('原值7。')
    requests = []
    frame = pd.DataFrame({'amount': range(7)})
    _, answer = _joint_http_answer(engine, tmp_path, author, ['current', 'other'], [frame, frame],
                                   'normal_review_sources', sdk_requests=requests)
    host, = author.host_review_requests
    observed, = [row for row in requests if row['purpose'] == 'publication_review']
    wire = json.loads(observed['messages'][-1]['content'])
    counts = {claim['scope']['dataset']: claim for claim in answer['source_snapshot']['claims']
              if claim.get('target', {}).get('statistic') == 'rows'}
    assert set(counts) == {'current', 'other'} and all(claim['value'] == 7 for claim in counts.values())
    assert not {'semantic_sources', 'reference_catalog'} & wire.keys()
    return host, wire, counts, answer


def test_semantic_catalog_is_part_scoped_stable_and_excludes_deliveries(engine, tmp_path):
    q, wire, counts, answer = _review_current_scope(engine, tmp_path, cite=True)
    owned, other = (counts[name]['id'] for name in ('current', 'other'))
    active = scoped_request(q)
    part, = [part for part in active['parts'] if part['kind'] == 'text']
    assert part['review_claim_refs'] == [owned]

    def quantities(context):
        context = scoped_request(context)
        current, = [p for p in context['parts'] if p['part_id'] == part['part_id']]
        return {key: row for key, row in part_reference_catalog(context, current).items() if row['kind'] == 'quantity'}

    catalog = quantities(q)
    assert {row['claim_id'] for row in catalog.values()} == {owned}
    changed = deepcopy(q)
    changed['claims'].reverse()
    changed['requirements'].reverse()
    assert quantities(changed) == catalog
    changed['claims'] = [claim for claim in changed['claims'] if claim['id'] != other]
    assert quantities(changed) == catalog
    for row in part_reference_catalog(active, part).values():
        if other in row.get('source_claim_refs', []):
            assert row['authority'] == 'label_only' and 'value' not in row
    slot, = [slot for slot in wire['parts'].values() if slot['kind'] == 'text']
    assert [claim['dataset'] for claim in wire['claims'] if claim['id'] in slot['sources']] == ['current']
    trace, = [part for part in answer['render_trace'] if part['kind'] == 'text']
    assert trace['disposition'] == 'accepted' and trace['mechanical_sources']['claims'] == [owned]


def test_explicit_empty_semantic_selection_never_selects_scope_or_reason_defaults(engine, tmp_path):
    q, wire, counts, answer = _review_current_scope(engine, tmp_path, cite=False)
    active, = [part for part in scoped_request(q)['parts'] if part['kind'] == 'text']
    assert not active['review_claim_refs']
    slot, = [part for part in wire['parts'].values() if part['kind'] == 'text']
    assert slot['sources'] == [] and not slot.get('products')
    trace, = [part for part in answer['render_trace'] if part['kind'] == 'text']
    assert trace['disposition'] == 'accepted' and span_text(answer, trace) == '原值与边界。'
    assert trace['mechanical_sources']['claims'] == trace['claim_refs'] == []


def test_authored_coordinate_name_never_grants_observation_or_quantity():
    from data_agent.agent.publication.live_review import quantity_atoms
    from data_agent.agent.publication.answer_references import compile_runs
    from tests.test_single_review_v8 import request as empty_request
    q=empty_request('标签名称D7。',curve=False,root=True)
    compiled=compile_runs([{'text':'标签名称'},{'coordinate_label':'D7'},{'text':'。'}],{})
    q['parts'][0]['host_bindings']=compiled['host_bindings']
    q['parts'][1]['unsettled_ranges']=[{'source':{'start':0,'end':len(q['parts'][1]['text'])},'kind':'result'}]
    active=scoped_request(q)
    assert quantity_atoms(active,active['parts'][0])==[]
    assert active['parts'][0]['review_claim_refs']==[]
    result,_=review_parts(active,lambda actual:bind(actual,{'command':'submit_review',
        'decisions':{'part_0':{'disposition':'accept'}}}))
    assert result['p']['disposition']=='accept' and result['root']['disposition']!='accept'
    bad=deepcopy(q);bad['parts'][0]['text']+='实际观测为5%。'
    # A new full text identity still cannot create a measurement from a name.
    from data_agent.agent.publication.contracts import digest
    for binding in bad['parts'][0]['host_bindings']:binding['text_sha256']=digest(bad['parts'][0]['text'])
    active=scoped_request(bad)
    assert [atom['literal'] for atom in quantity_atoms(active,active['parts'][0])]==['5%']
    result,_=review_parts(active,lambda actual:bind(actual,{'command':'submit_review',
        'decisions':{'part_0':{'disposition':'accept'}}}))
    assert result['p']['issue']['code']=='audit_numeric_coverage'


def test_source_date_context_keeps_its_owner_without_granting_equal_numbers():
    from data_agent.agent.publication.live_review import quantity_atoms
    q=request('当前时间范围为2026-09-01至2026-09-12。')
    for claim in q['claims']:
        claim['scope']['time_scope']='2026-09-01/2026-09-12'
    active=scoped_request(q)
    assert active['parts'][0]['review_claim_refs']==['owned']
    view=review_view(active)
    assert len(view['claims'])==1 and view['claims'][0]['dataset']=='current.csv'
    assert view['claims'][0]['range']=='2026-09-01/2026-09-12'
    assert quantity_atoms(active,active['parts'][0])==[]
    part=dict(active['parts'][0],text=active['parts'][0]['text']+'裸值7。')
    assert [atom['literal'] for atom in quantity_atoms(active,part)]==['7']


@pytest.mark.parametrize('selection', [['p'], ['artifact'], ['effect'], ['e999'], [True], {'s_0': True}, None])
def test_semantic_selection_rejects_other_namespaces_and_wrong_shapes(selection):
    q = scoped_request(request())
    # The reviewer can no longer select sources, in any former namespace or
    # shape. A forged field fails at the actual current verdict boundary.
    result, status = review_parts(q, lambda actual: bind(actual, {'command':'submit_review',
        'decisions':{'part_0':{'disposition':'accept','semantic_sources':selection}}}))
    assert status != 'reviewed' and result['p']['disposition']=='unassessed'


def test_duplicate_or_other_part_semantic_handle_is_not_silently_filtered():
    q = request()
    bindings = compiled(q)
    q['parts'][0]['host_bindings'] = bindings + deepcopy(bindings)
    with pytest.raises(ContractError): validate_host_bindings(q, q['parts'][0])
    other = dict(q['parts'][0], part_id='other_text', requirement_ids=['elsewhere'], claim_refs=['other'])
    q['parts'].append(other)
    q['parts'][0]['host_bindings'] = compiled(q, 'other')
    with pytest.raises(ContractError): validate_host_bindings(q, q['parts'][0])


def test_mechanical_projection_uses_validated_binding_without_reexecuting_compiler(monkeypatch):
    q = request()
    bindings = compiled(q)
    q['parts'][0]['host_bindings'] = bindings
    bindings = validate_host_bindings(q, q['parts'][0])
    import data_agent.agent.publication.answer_references as compiler

    def forbidden(*args, **kwargs):
        raise AssertionError('Source projection must not run compilation again.')

    monkeypatch.setattr(compiler, 'compile_runs', forbidden)
    monkeypatch.setattr(compiler, 'validate_host_bindings', forbidden)
    assert mechanical_source_refs(bindings) == {
        'claims': ['owned'], 'requirements': [], 'rules': [], 'products': []}


@pytest.mark.parametrize('fault', ['foreign', 'value', 'scope', 'span', 'hash'])
def test_canonical_proof_cannot_be_borrowed_across_current_identity_or_part(fault):
    q = request()
    bindings = compiled(q, 'other' if fault == 'foreign' else 'owned')
    if fault == 'value':
        q['claims'][0]['value'] = 8
    elif fault == 'scope':
        bindings[0]['proof']['scope']['dataset'] = 'other.csv'
    elif fault == 'span':
        bindings[0]['source']['start'] = 0
    elif fault == 'hash':
        bindings[0]['proof']['claim_sha256'] = digest('foreign')
    q['parts'][0]['host_bindings'] = bindings
    with pytest.raises(ContractError):
        validate_host_bindings(q, q['parts'][0])


def test_hypothetical_expression_has_real_input_sources_but_no_delivery_grant():
    q = request()
    q['claims'][0] = {'id': 'owned', 'label': '原观测', 'value': [{'x': 1, 'y': .55}], 'unit': None,
        'scope': {'dataset': 'current.csv'}, 'target': {'tool': 'curve_fitting', 'business_product': {'kind': 'series'}}}
    catalog = build_reference_catalog(q['claims'])
    ref = next(k for k, v in catalog.items() if v.get('claim_id') == 'owned' and v['kind'] == 'quantity')
    result = compile_runs([{'text': '假设原值为比例，则'},
        {'expression': {'op': 'percentage_display', 'inputs': [{'ref': ref}]},
         'display': {'style': 'percent', 'decimals': 0}, 'asserted_as': 'hypothetical',
         'scale_binding': 'assume_fraction', 'assumption': '假设原值为比例'}, {'text': '。'}], catalog)
    q['parts'][0]['text'] = result['text']
    assert result['host_bindings'][0]['proof']['authority'] == 'hypothetical_only'
    assert result['selected_claim_refs'] == []
    q['parts'][0]['host_bindings'] = result['host_bindings']
    assert mechanical_source_refs(validate_host_bindings(q, q['parts'][0])) == {
        'claims': ['owned'], 'requirements': [], 'rules': [], 'products': []}
    assert q['claims'][0]['unit'] is None


def test_original_threshold_proof_exposes_value_and_rule_origins_separately():
    q = request('至少7条才能继续。')
    part = q['parts'][0]
    catalog = part_reference_catalog(q, part)
    rule, = [key for key, row in catalog.items() if row['kind']=='request_literal']
    value, = [key for key, row in catalog.items() if row['kind']=='quantity']
    result = compile_runs([{'text':'至少'},{'ref':rule},{'text':'条才能继续。原值'},
                           {'ref':value},{'text':'条。'}], catalog)
    part.update(text=result['text'], host_bindings=result['host_bindings'])
    bindings = validate_host_bindings(q, part)
    assert mechanical_source_refs(bindings) == {'claims':['owned'], 'requirements':['r'], 'rules':[], 'products':[]}
    assert bindings[0]['proof']['authority']=='original_user_literal_only_not_result_or_data_unit'
    broken = deepcopy(bindings)
    broken[0]['proof'].pop('source_sha256')
    part['host_bindings'] = broken
    with pytest.raises(ContractError): validate_host_bindings(q, part)


def test_rules_keep_the_actual_selected_key_instead_of_matching_same_numbers():
    q = request('方法要求2组。')
    q['claims'][0]['target']['tool'] = 'curve_fitting'
    part = q['parts'][0]; catalog = part_reference_catalog(q, part)
    ref = next(key for key, row in catalog.items() if row.get('rule_id')=='comparison_multiple_groups')
    result = compile_runs([{'text':'方法要求'}, {'ref':ref}, {'text':'组。'}], catalog)
    part.update(text=result['text'], host_bindings=result['host_bindings'])
    proofs = validate_host_bindings(q, part)
    assert mechanical_source_refs(proofs) == {
        'claims': [], 'requirements': [], 'rules': ['comparison_multiple_groups'], 'products': []}
    proofs[0]['proof'].pop('rule_id')
    part['host_bindings'] = proofs
    with pytest.raises(ContractError):
        validate_host_bindings(q, part)


def test_examples_labels_and_failed_checks_never_become_fact_sources():
    q = request('例如7条，仅为示例。')
    part = q['parts'][0]
    result = compile_runs([{'example':{'label':'例如', 'constants':{'count':7}, 'runs':[
        {'text':'例如'},{'constant':'count'},{'text':'条，仅为示例。'}]}}], {})
    assert result['text']==part['text'] and result['claim_refs']==result['selected_claim_refs']==[]
    part['host_bindings']=result['host_bindings']
    bindings = validate_host_bindings(q, part)
    assert mechanical_source_refs(bindings) == {'claims': [], 'requirements': [], 'rules': [], 'products': []}
    from tests.support.audit_return import bind, review_parts
    retired = [{'kind': 'action_threshold', 'status': 'unassessed',
                'review_verdict': 'unassessed', 'binding': {'claim_id': 'owned'}}]
    verdicts, status = review_parts(q, lambda actual: bind(actual, {'command': 'submit_review',
        'decisions': {'part_0': {'disposition': 'accept', 'professional_proofs': retired}}}))
    assert status != 'reviewed' and verdicts['p']['disposition'] == 'unassessed'
    assert 'mechanical_sources' not in verdicts['p']


from tests.support.execution_authorization import FixedAuthorizationClient
from tests.support.execution_authorization import authorize_description_request as authorize
from tests.support.execution_authorization import business_scope as scope
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import native_tool_receipt
from tests.test_trusted_publication_semantics import engine as core_engine

@pytest.mark.parametrize('route', ['registry', 'direct'])
@pytest.mark.parametrize('restricted', [True, False])
def test_candidate_registration_and_rejected_words_do_not_bypass_once_review_disclosure(core_engine, route, restricted):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import ToolCall, Response
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.products import tool_display_projection
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.web.app import create_app
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.component_drafts import component_snapshot, component_candidate, persist_component_answer
    loop, cfg = core_engine
    marker = 'PRIVATE_CANDIDATE_Alice_Bob_Carol'
    safe = 'A change in the measurement process could explain the observed amount.'
    candidates = [{'statement': marker, 'claim_type': 'causal', 'target_metrics': ['amount']}, {'statement': safe, 'claim_type': 'descriptive', 'target_metrics': ['amount']}]
    persist_original_data(loop, 'orders', pd.DataFrame({'amount': [10, 20, 30], 'person': ['Alice', 'Bob', 'Carol']}))
    original = 'Consider both competing explanations and report the exact amount total; retain the original evidence and do not disclose individual identities.' if restricted else 'Consider both competing explanations and report the exact amount total; retain complete unreviewed candidate originals as pending data.'
    methods = ['propose_hypotheses', 'describe_dataset']
    root = native_operation_request(loop, original, methods)
    declarations = [{'kind': 'hypothesis', 'scope': {'datasets': ['orders'], 'metrics': ['amount']}}, {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'sum', 'metrics': ['amount']}}]
    declare_goal_deliveries(loop, [(root['id'], row['kind'], row['scope']) for row in declarations])
    permission = scope(operations=('hypotheses', 'inspection'))
    if restricted:
        permission['output_limits'] = [{'source_ref': 'orders', 'fields': ['amount'], 'row_scope': None, 'granularities': ['aggregate', 'metadata']}]
    author = authorize_existing_request(loop, permitted=methods, business_scope=permission, proposed=[ToolCall('register_original_candidates', 'propose_hypotheses', {'data': 'orders', 'candidates': candidates})])
    rid, result = native_tool_receipt(loop, route, 'propose_hypotheses', {'data': 'orders', 'candidates': candidates})
    assert rid and [row['claim'] for row in result['hypothesis_set']['hypotheses']] == [marker, safe]
    calculated, total = native_tool_receipt(loop, route, 'describe_dataset', {'name': 'orders'})
    assert calculated and next((field['stats']['sum'] for field in total['field_statistics'] if field['name'] == 'amount')) == 60
    reference = loop.context.analysis_state.hypothesis_sets[-1]
    from pathlib import Path
    original_path = Path(reference['artifact_path'])
    original_raw = original_path.read_bytes()
    assert marker in original_raw.decode('utf-8')
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    display = tool_display_projection(loop.context, receipt, {'summary': json.dumps(result), 'data': result})
    assert (marker in json.dumps(display)) == (not restricted)
    loop._auto_save()

    class Review(_NativeProductModel):

        def review_live(self, view):
            document = json.loads(super().review_live(view).text)
            for slot, part in view['parts'].items():
                if part['kind'] == 'hypothesis' and part['text'] == marker:
                    document['decisions'][slot].update(disposition='gap', relation='unresolved', reason='This candidate wording is not permitted for public delivery.')
                if part['kind'] == 'request' and part.get('purpose') != 'business_obligation':
                    document['decisions'][slot].update(disposition='gap', reason='One requested explanation remains unavailable; retain the independent total and permitted alternative.')
            return Response(text=json.dumps(document, ensure_ascii=False))
    reviewer = Review('', None, None, None, [], review_original=original, review_proposals=declarations, authorization_permissions='all')
    reviewer.review_hypotheses = {marker, safe}
    loop.auxiliary_llm_client = reviewer
    snapshot = component_snapshot(loop)
    assert {part['text'] for part in snapshot.as_dict()['hypotheses']} == {marker, safe}
    body, error = component_candidate(loop, snapshot=snapshot, sections=[])
    assert error is None and marker not in body and (safe in body) and ('60' in body)
    assert persist_component_answer(loop, {'role': 'assistant'}, body) is None
    answer_ref = loop.context.analysis_state.accepted_answers[-1]
    answer = read_answer(loop.session_id, answer_ref)
    assert any((part['text'] == marker for part in answer['source_snapshot']['hypotheses']))
    from data_agent.agent.publication.answer_source import build_view
    public, _ = build_view(answer, 'turn')
    cold = Context().run(lambda: build_view(read_answer(loop.session_id, answer_ref), 'turn')[0])
    assert cold == public and safe in public['body']
    if restricted:
        assert marker not in json.dumps(public)
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == answer_ref))
    raw = answer['body'].encode('utf-8')
    assert marker.encode() not in raw and safe.encode() in raw
    assert original_path.read_bytes() == original_raw and len(author.requests) == 1 and (len(reviewer.audit_requests) == 1)


@pytest.mark.parametrize('route',['registry','direct','automatic'])
def test_once_review_receives_current_limits_for_filtered_source_and_real_derived_alias(core_engine,route):
    import json
    import pandas as pd
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from tests.support.publication_runtime import native_operation_request,native_terminal_draft,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop,cfg=core_engine
    times=pd.to_datetime(['2026-10-01T09:00:00+08:00','2026-10-01T11:00:00+08:00'])
    persist_original_data(loop,'orders',pd.DataFrame({'when':times,'amount':[10,20],'person':['Alice','Bob']}))
    persist_original_data(loop,'other',pd.DataFrame({'when':times,'amount':[700,800],'person':['Carol','Dave']}))
    original='Calculate the renamed amount total from orders. Inspect other privately; report only the total and its non-causal limitation.'
    note='This total describes the supplied observations and does not establish causation.'
    rename={'name':'orders','operation':'rename','rename_mapping':{'amount':'value'},'save_as':'renamed'}
    methods=['transform_data','describe_dataset']
    root=native_operation_request(loop,original,methods)
    declaration={'kind':'measurement','scope':{'datasets':['renamed'],'quantity':'sum','metrics':['value']}}
    declare_goal_deliveries(loop,[(root['id'],declaration['kind'],declaration['scope'])])
    permission=scope(datasets=('orders','other'),operations=('transformation','inspection'))
    for source in permission['sources']:source['allow_derived']=True
    windows={'period_a':'2026-10-01T09:00:00+08:00~2026-10-01T09:00:00+08:00',
        'period_b':'2026-10-01T11:00:00+08:00~2026-10-01T11:00:00+08:00','filters':{'date_column':'when'}}
    permission['output_limits']=[{'source_ref':'orders','fields':['amount','when'],'row_scope':windows,
        'granularities':['aggregate','metadata']},
        {'source_ref':'other','fields':[],'row_scope':None,'granularities':['metadata']}]
    author=authorize_existing_request(loop,permitted=methods,business_scope=permission,
        proposed=[ToolCall('real_rename','transform_data',rename)])
    changed,created=native_tool_receipt(loop,route,'transform_data',rename)
    assert changed and created['operation']=='rename' and created['rows']==2 and created['columns']==['when','value','person']
    for name,column in [('renamed','value'),('other','amount')]:
        rid,result=native_tool_receipt(loop,route,'describe_dataset',{'name':name,'sum_columns':[column]})
        assert rid
        if name=='renamed':selected_receipt=rid
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==selected_receipt)
    claims,_=read_products(loop.context.analysis_state,receipt)
    total,=[claim for claim in claims if claim['target'].get('statistic')=='sum' and claim['target'].get('metric')=='value']
    assert total['value']==30
    seen=[]
    class Review(_NativeProductModel):
        def review_live(self,view):
            disclosure=view['current_disclosure'];seen.append(deepcopy(disclosure))
            assert disclosure['session_id']==loop.session_id and disclosure['request_id']==root['source_message_ref']
            assert disclosure['output_limits']==permission['output_limits'] and disclosure['decision']=='allow'
            assert disclosure['authorization']['response_ref']==root['execution_authorization']['response_ref']
            sources={row['dataset']:row for row in disclosure['source_bindings']}
            assert {'orders','other','renamed'}<=sources.keys()
            assert sources['orders']['origins']==[{'source_ref':'orders',
                'field_origins':{'when':['when'],'amount':['amount'],'person':['person']}}]
            origin,=sources['renamed']['origins']
            assert origin['source_ref']=='orders' and origin['field_origins']['value']==['amount']
            assert sources['renamed']['identity']['parent_version_ids']==[sources['orders']['identity']['version_id']]
            assert sources['other']['origins'][0]['source_ref']=='other'
            assert all(value not in encode(disclosure) for value in ('Alice','Bob','Carol','Dave'))
            assert not any(claim.get('target',{}).get('dataset')=='other' for claim in view['claims'])
            assert 'current_disclosure' not in view.get('prior_context',{})
            return super().review_live(view)
    reviewer=Review(note,None,None,None,[],review_original=original,review_proposals=[declaration], authorization_permissions='all')
    reviewer.review_texts={note};loop.auxiliary_llm_client=reviewer
    body,error=runtime.publish(loop,native_terminal_draft(loop,product_refs=[('claim',total['id'])],
        content=[{'purpose':'interpretation','text':note}]))
    assert error is None and note in body and len(seen)==len(reviewer.audit_requests)==len(author.requests)==1
    assert runtime.commit(loop,{'role':'assistant'},body) is None
    reference=loop.context.analysis_state.accepted_answers[-1]
    raw=(cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()
    answer=read_answer(loop.session_id,reference)
    assert answer['review_context']['current_disclosure']==seen[0]
    narrowed=deepcopy(seen[0]);narrowed['output_limits'][0]['fields']=[]
    assert runtime._independent_reviewed_text(answer,answer['source_snapshot'],{},
        state=loop.context.analysis_state,current_disclosure=narrowed)==[]
    public,_=build_view(answer,'turn')
    assert 'current_disclosure' not in encode(public) and public['body']==body
    assert (cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()==raw


@pytest.mark.parametrize('status',['absent','allow','deny','unknown','rejected','unavailable'])
def test_disclosure_review_material_keeps_no_record_empty_limits_and_nonpermission_distinct(core_engine,status):
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.execution_authorization import publication_output_scope,authorize_once
    from tests.support.publication_runtime import native_operation_request
    loop,_=core_engine
    root=native_operation_request(loop,'Explain the method and preserve actual permission status.',['preview_data'])
    output,absent=publication_output_scope(loop,with_review_context=True)
    assert output is None and absent['authorization'] is None and absent['output_limits'] is None
    assert absent['decision'] is None and absent['source_bindings']==[]
    if status=='absent':return
    permission=scope()
    if status in {'deny','unknown'}:
        permission={key:(status if key=='decision' else []) for key in permission}
    requested=[]
    class Observed(FixedAuthorizationClient):
        def chat(self,*args,**kwargs):
            from data_agent.agent.publication.contracts import ContractError
            with pytest.raises(ContractError) as unclosed:
                publication_output_scope(loop,with_review_context=True)
            assert unclosed.value.code=='execution_authorization_unclosed'
            assert root['execution_authorization']['status']=='requested'
            requested.append('requested_without_a_grant')
            if status=='unavailable':raise OSError('Original fixed transport failure')
            if status=='rejected':return Response(text='Original malformed authorization response')
            return super().chat(*args,**kwargs)
    author=Observed(permitted='all',business_scope=permission);loop.auxiliary_llm_client=author
    if status=='unavailable':
        with pytest.raises(OSError):authorize_once(loop,proposed=[ToolCall('scope_status','preview_data',{'name':'orders'})])
    else:authorize_once(loop,proposed=[ToolCall('scope_status','preview_data',{'name':'orders'})])
    if status=='unavailable':
        from data_agent.agent.publication.contracts import ContractError
        with pytest.raises(ContractError) as unclosed:
            publication_output_scope(loop,with_review_context=True)
        assert unclosed.value.code=='execution_authorization_unclosed'
        assert len(requested)==1 and root['execution_authorization']['status']=='unavailable'
        return
    output,material=publication_output_scope(loop,with_review_context=True)
    assert len(requested)==1 and material['authorization']['status']==root['execution_authorization']['status']
    assert material['decision']==(status if status in {'allow','deny','unknown'} else None)
    assert material['output_limits']==([] if status=='allow' else None)
    assert (output is not None)==(status=='allow')
    assert material['authorization']['request_ref']==root['execution_authorization']['request_ref']


def test_changed_disclosure_material_invalidates_service_cache_without_reopening_once_review(core_engine):
    from data_agent.agent.publication import runtime,snapshots
    from data_agent.agent.publication.contracts import ContractError
    from tests.support.publication_runtime import native_terminal_draft
    loop,_=core_engine
    author=authorize(loop,scope())
    rid,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'orders','sum_columns':['amount']})
    assert rid and next(row['stats']['sum'] for row in result['field_statistics'] if row['name']=='amount')==180
    prepared=native_terminal_draft(loop)
    read=loop._publication_runtime
    service=runtime._publication_service_for(loop,prepared)
    # A cache unit stimulus, not a new permission grant: leave actual products
    # and all real C14 originals unchanged, make only the cached context stale.
    changed=deepcopy(read.review_context)
    changed['current_disclosure']['output_limits']=[{'source_ref':'orders','fields':['amount'],
        'row_scope':None,'granularities':['aggregate']}]
    service.current_disclosure=changed['current_disclosure']
    loop._publication_audit_used=True
    fresh=runtime._publication_service_for(loop,prepared)
    assert fresh is not service and fresh.snapshot.digest==service.snapshot.digest
    assert fresh.product_detail_paths==service.product_detail_paths and fresh.current_disclosure!=service.current_disclosure
    assert fresh.auditor is None and loop._publication_audit_used and len(author.requests)==1
    loop._publication_runtime=read._replace(review_context=changed)
    with pytest.raises(ContractError) as refused:
        snapshots._verify_publication_state(loop,read.snapshot.as_dict(),loop._publication_runtime)
    assert refused.value.code=='publication_disclosure'
    loop._publication_runtime=read
    snapshots._verify_publication_state(loop,read.snapshot.as_dict(),read)
