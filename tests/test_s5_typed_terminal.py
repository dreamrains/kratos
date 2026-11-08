"""diag05 originals and the main SDK's typed terminal/host product boundary."""
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_s5_request_tool_contract import _original_plan
from tests.test_s5_method_parameters import _actual_frame


@pytest.mark.parametrize('index', [4, 5])
@pytest.mark.parametrize('streaming', [False, True])
def test_diag05_unedited_terminal_content_cannot_reenter_a_text_fallback(engine, index, streaming):
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.publication.turns import prepare_terminal_draft
    from data_agent.agent.publication.contracts import ContractError
    loop, _ = engine
    _original_plan(loop)
    original = Path(f'tests/fixtures/s5-refactor-diag05/original-final-{index:02}.txt').read_text('utf-8')
    def transport(**kwargs):
        if not kwargs.get('stream'):
            return NS(choices=[NS(message=NS(content=original, tool_calls=[]),finish_reason='stop')])
        def pieces():
            for offset in range(0,len(original),13):
                yield NS(choices=[NS(delta=NS(content=original[offset:offset+13],tool_calls=None),finish_reason=None)])
            yield NS(choices=[NS(delta=NS(content=None,tool_calls=None),finish_reason='stop')])
        return pieces()
    loop.client = LLMClient(model_id='private/m05-offline',max_tokens=4096,transport=transport,request_policy=ONE_SHOT)
    response=next(e['response'] for e in loop._model_round(1,streaming=streaming) if e['type']=='_response')
    assert response.text==original
    before=deepcopy(loop.context.analysis_state.__dict__)
    with pytest.raises(ContractError) as error: prepare_terminal_draft(loop,response)
    assert error.value.code=='typed_terminal_required'
    assert loop.context.analysis_state.__dict__==before


def _submission(frame, payload=None, *, extra=None, text=''):
    from data_agent.llm.client import Response,ToolCall
    calls=[ToolCall('terminal','submit_answer',payload if payload is not None else {'content':[],'products':list(json.loads(frame.view_json).get('product_slots',{}))})]
    if extra is not None: calls.append(ToolCall('extra',extra,{}))
    response=Response(text=text,tool_calls=calls)
    response.request_frame=frame
    return response


def _computed(loop):
    from data_agent.llm.client import ToolCall
    _original_plan(loop)
    frame=_actual_frame(loop)
    events=loop._invoke_tool(ToolCall('describe','describe_dataset',{'name':'M01-sales','record_count':True,'sum_columns':['amount']}),1,frame)
    assert not any(e['type']=='error' for e in events),events
    return _actual_frame(loop)


def test_actual_sdk_offers_typed_terminal_and_host_binds_required_products(engine):
    from data_agent.agent.publication.turns import prepare_terminal_draft
    loop,_=engine
    frame=_computed(loop)
    offered={d['name']:d for d in json.loads(frame.tools_json)}
    assert 'submit_answer' in offered
    from jsonschema import Draft7Validator
    Draft7Validator(offered['submit_answer']['parameters']).validate({'content':[]})
    receipt_before=deepcopy(loop.context.analysis_state.tool_receipts)
    slots=json.loads(frame.view_json)['product_slots']
    chosen=[slot for slot,product in slots.items() if product['kind']=='claim'
            and product['target'].get('statistic') in {'rows','sum'}]
    draft=prepare_terminal_draft(loop,_submission(frame,{'content':[],'products':chosen})).as_dict()
    assert draft['schema']==CURRENT_ANSWER_SCHEMA
    # Independent original oracle; no model repeats any claim or requirement ID.
    from data_agent.agent.publication.runtime import snapshot_for_turn
    claims={c['id']:c for c in snapshot_for_turn(loop).as_dict()['claims']}
    selected=[claims[p['ref']] for s in draft['sections'] for p in s['parts'] if p['kind']=='claim']
    assert len(selected)==2
    assert any(c['value']==12 and c['target']['statistic']=='rows' for c in selected)
    assert any(c['value']==120 and c['target']['statistic']=='sum' for c in selected)
    assert all(s['requirement_ids']==loop.context.turn_requirement_ids for s in draft['sections'])
    assert loop.context.analysis_state.tool_receipts==receipt_before


def test_current_offer_example_uses_real_quantity_slots_and_sanitizes_schema_reason(engine):
    from data_agent.agent.publication.turns import prepare_terminal_draft
    from jsonschema import Draft7Validator
    loop, _ = engine
    frame = _computed(loop)
    view = json.loads(frame.view_json)
    example = view['content_example']
    schema = next(d for d in json.loads(frame.tools_json) if d['name']=='submit_answer')['parameters']
    Draft7Validator(schema).validate(example)
    ref = example['content'][0]['runs'][1]['ref']
    assert ref in view['answer_references'] and not ref.startswith('product_')
    prepared = prepare_terminal_draft(loop, _submission(frame, example))
    assert not prepared.as_dict()['issues']
    padded = deepcopy(example)
    padded['content'][0]['runs'] += [{'text':''}]
    with_noop = prepare_terminal_draft(loop, _submission(frame, padded))
    assert not with_noop.as_dict()['issues']
    assert with_noop.as_dict()['sections'] == prepared.as_dict()['sections']
    assert json.loads(with_noop.as_dict()['submission_trace']['raw_arguments']) == padded
    marker = 'Traceback (most recent call last): private-original-payload'
    broken = {'content':[{'purpose':'interpretation','runs':{'program_arithmetic':{'runs':[{'text':marker}]}}}]}
    # Exercise exhausted-allowance retention; normal one-shot feedback has a
    # separate AgentLoop witness in test_n2_responsibility_repair.
    loop._turn_finalization_recovery_used = True
    rejected = prepare_terminal_draft(loop, _submission(frame, broken))
    issue, = [i for i in rejected.as_dict()['issues'] if i['code']=='typed_terminal_schema']
    assert issue['path'][:2] == ['content',0]
    assert 'array' in issue['reason'] and marker not in issue['reason']
    assert issue['submitted_part'] == broken['content'][0]  # Original diagnostic evidence remains exact.


def test_terminal_ref_must_be_in_actual_offer_even_when_claim_is_visible(engine, monkeypatch):
    from dataclasses import replace
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.turns import prepare_terminal_draft
    loop, _ = engine
    frame = _computed(loop)
    view = json.loads(frame.view_json)
    count_slot, = [row for row in view['product_slots'].values()
                   if row.get('target', {}).get('statistic') == 'rows']
    ref, = [key for key, item in view['answer_references'].items()
            if item.get('claim_id') == count_slot['ref'] and item.get('path') == []]
    payload = {'content': [{'purpose': 'interpretation',
        'runs': [{'text': '共计'}, {'ref': ref}, {'text': '条。'}]}]}
    accepted = prepare_terminal_draft(loop, _submission(frame, payload)).as_dict()
    assert any(p.get('text') == '共计12条。' for s in accepted['sections'] for p in s['parts'])

    # Remove only the offer. The same immutable claim remains visible and its
    # reference is still reproducible by the host.
    del view['answer_references'][ref]
    narrowed = replace(frame, view_json=encode(view))
    monkeypatch.setattr(loop, '_active_request_frame', narrowed)
    loop._turn_finalization_recovery_used = True
    rejected = prepare_terminal_draft(loop, _submission(narrowed, payload)).as_dict()
    issue, = rejected['issues']
    assert issue['code'] == 'answer_reference_foreign' and issue['submitted_part'] == payload['content'][0]
    assert all(p.get('text') != '共计12条。' for s in rejected['sections'] for p in s['parts'])


@pytest.mark.parametrize('products',[['product_99999'],['product_0','product_0'],['foreign_claim'],[True]])
def test_display_slots_reject_unoffered_or_malformed_choices_atomically(engine,products):
    from data_agent.agent.publication.turns import prepare_terminal_draft
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine;frame=_computed(loop)
    before=deepcopy(loop.context.analysis_state.__dict__)
    with pytest.raises(ContractError):
        prepare_terminal_draft(loop,_submission(frame,{'content':[],'products':products}))
    assert loop.context.analysis_state.__dict__==before


@pytest.mark.parametrize('fault',['mixed_batch','unoffered','changed_contract','source','plan','product_original'])
def test_terminal_rejects_bad_identity_or_envelope_before_publication(engine, monkeypatch, fault):
    from data_agent.agent.publication.turns import prepare_terminal_draft
    from data_agent.agent.publication.contracts import ContractError
    from dataclasses import replace
    loop,cfg=engine
    frame=_computed(loop)
    response=_submission(frame)
    if fault=='evidence_id': response=_submission(frame,{'content':[{'purpose':'limitation','text':'当前范围限制','claim_refs':['792d119cc4']}]})
    elif fault=='mixed_batch': response=_submission(frame,extra='describe_dataset')
    elif fault=='text_envelope': response=_submission(frame,text='先附一段正文')
    elif fault in {'unoffered','changed_contract'}:
        offered=json.loads(frame.tools_json)
        if fault=='unoffered': offered=[d for d in offered if d['name']!='submit_answer']
        else: next(d for d in offered if d['name']=='submit_answer')['parameters']['additionalProperties']=True
        frame=replace(frame,tools_json=json.dumps(offered,ensure_ascii=False,sort_keys=True,separators=(',',':')))
        loop._active_request_frame=frame
        response=_submission(frame)
    elif fault=='source':
        # Inject a version mismatch at the actual durable-source authority.
        # Live reload/version transitions have separate normal-chain tests.
        from importlib import import_module
        source_module=import_module('data_agent.session.workspace')
        actual=source_module.persisted_receipt_identity_matches
        def changed(session_id,name,identity,**kwargs):
            expected=deepcopy(identity)
            if name=='M01-sales':expected['version_id']='external_replacement'
            return actual(session_id,name,expected,**kwargs)
        monkeypatch.setattr(source_module,'persisted_receipt_identity_matches',changed)
    elif fault=='plan': loop.context.analysis_state.analysis_plan['plan_sha256']='changed'
    else:
        receipt=next(r for r in loop.context.analysis_state.tool_receipts if r.get('product_ref'))
        original=cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']
        original.write_bytes(original.read_bytes()+b' ')
    with pytest.raises(ContractError): prepare_terminal_draft(loop,response)
    assert not loop.context.analysis_state.accepted_answers


@pytest.mark.parametrize('streaming',[False,True])
def test_terminal_json_duplicate_keys_are_rejected_in_actual_sdk_adapter(engine, streaming):
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.publication.turns import prepare_terminal_draft
    from data_agent.agent.publication.contracts import ContractError
    loop,_=engine
    _original_plan(loop)
    raw='{"content":[],"content":[]}'
    def transport(**kwargs):
        call=NS(id='terminal',function=NS(name='submit_answer',arguments=raw))
        if not kwargs.get('stream'):
            return NS(choices=[NS(message=NS(content='',tool_calls=[call]),finish_reason='tool_calls')])
        return iter([NS(choices=[NS(delta=NS(content=None,tool_calls=[NS(index=0,id=call.id,function=call.function)]),finish_reason=None)]),
                     NS(choices=[NS(delta=NS(content=None,tool_calls=None),finish_reason='tool_calls')])])
    loop.client=LLMClient(model_id='private/m05-offline',max_tokens=4096,transport=transport,request_policy=ONE_SHOT)
    response=next(e['response'] for e in loop._model_round(1,streaming=streaming) if e['type']=='_response')
    with pytest.raises(ContractError) as error: prepare_terminal_draft(loop,response)
    assert error.value.code=='duplicate_json_key'


@pytest.mark.parametrize('select', [False, True])
def test_multiple_native_proofs_preserve_values_and_honor_explicit_internal_binding(engine, select):
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute
    from data_agent.agent.publication.runtime import collect_products
    from data_agent.agent.publication.turns import prepare_terminal_draft
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.turns import bind_turn_owner
    import pandas as pd
    loop,_=engine
    # Existing isolated native fixture owns these two independently persisted
    # receipts. Normal main registration/execution is covered by the app test.
    loop.context.workspace.add('independent',pd.DataFrame({'amount':[1,2,3]}))
    request(loop,'计算orders的amount均值及independent的记录数',[
        {'kind':'measurement','scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'mean'}},
        {'kind':'measurement','scope':{'datasets':['independent'],'quantity':'rows'}}])
    execute(loop,'describe_dataset',{'name':'orders'})
    execute(loop,'describe_dataset',{'name':'orders'})
    execute(loop,'describe_dataset',{'name':'independent'})
    # Production snapshot_for_turn persists readable source originals before
    # product verification; this low-level fixture must do that lifecycle step.
    loop._auto_save()
    claims,_,gaps,_,_=collect_products(loop.context.analysis_state,loop.session_id)
    candidates=[c for c in claims if c['target'].get('metric')=='amount' and c['target'].get('statistic')=='mean']
    candidates=[c for c in candidates if c['scope']['dataset']=='orders']
    assert len(candidates)==2 and all(c['value']==15 for c in candidates), gaps
    independent=next(c for c in claims if c['scope']['dataset']=='independent' and c['target'].get('statistic')=='rows')
    assert independent['value']==3
    state=loop.context.analysis_state
    if select:
        from data_agent.agent.publication.requirements import record_execution_targets
        from data_agent.session.history import load_canonical_history
        delivery=next(d['id'] for d in state.answer_requirements[0]['necessary_deliveries'] if d['scope'].get('quantity')=='mean')
        record_execution_targets(state,load_canonical_history(loop.session_id),loop.context.workspace,{
            'requirement_revision':state.requirement_revision,
            'bindings':[{'delivery_id':delivery,'catalogue_ids':[candidates[1]['id']]}]})
    from data_agent.agent.publication.runtime import snapshot_for_turn
    host=snapshot_for_turn(loop).as_dict()
    bound=next(r for r in host['requirements'] if r['text']=='计算orders的amount均值及independent的记录数')
    assert independent['id'] in bound['claim_ids']
    assert set(bound['claim_ids']).intersection(c['id'] for c in candidates)==(
        {candidates[1]['id']} if select else {c['id'] for c in candidates})
    # Distinct execution proofs remain intact, without making a new user
    # obligation to choose between two identical observed means.
    assert {c['id'] for c in candidates}.issubset(c['id'] for c in host['claims'])


@pytest.mark.parametrize('invalid_position',[False,True])
def test_terminal_prose_placement_preserves_products_source_and_original_obligations(engine,invalid_position):
    from data_agent.agent.publication.turns import prepare_terminal_draft
    loop,_=engine;frame=_computed(loop)
    slots=json.loads(frame.view_json)['product_slots']
    chosen=[slot for slot,p in slots.items() if p['kind']=='claim' and p['target'].get('statistic') in {'rows','sum'}]
    before=deepcopy(loop.context.analysis_state.answer_requirements)
    payload={'products':chosen,'content':[
        {'purpose':'interpretation','text':'图表前的原范围说明。','position':'inline' if invalid_position else 'before_products'},
        {'purpose':'limitation','text':'产品后的原限制。','position':'after_products'}]}
    loop._turn_finalization_recovery_used = invalid_position
    draft=prepare_terminal_draft(loop,_submission(frame,payload)).as_dict()
    parts=[p for section in draft['sections'] for p in section['parts']]
    product_positions=[i for i,p in enumerate(parts) if p['kind'] in {'claim','artifact','effect'}]
    assert product_positions and parts[-1]['text']=='产品后的原限制。'
    if invalid_position:
        assert not any(p.get('text')=='图表前的原范围说明。' for p in parts)
        assert draft['issues'][0]['code']=='typed_terminal_schema'
    else:assert parts[0]['text']=='图表前的原范围说明。' and min(product_positions)>0
    assert loop.context.analysis_state.answer_requirements==before
    assert len([p for p in parts if p['kind']=='claim'])==len(chosen)
    assert {p['ref'] for p in parts if p['kind']=='claim'}=={slots[s]['ref'] for s in chosen}
