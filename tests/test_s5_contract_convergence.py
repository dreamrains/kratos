
from data_agent.session.history import committed_answer_refs
from tests.support.component_drafts import model_product_slots
from data_agent.agent.publication.snapshots import snapshot_for_turn
"""diag07 unedited arguments and cross-interface responsibility boundaries."""
from copy import deepcopy
import json
from pathlib import Path

import pytest
from tests.test_trusted_publication_semantics import engine

ORIGINAL = Path('tests/fixtures/s5-refactor-diag07')


def test_original_upload_plan_has_no_current_public_execution_entry(engine):
    from data_agent.tools.registry import registry
    from tests.test_s5_method_parameters import _prepare,_actual_frame
    raw=json.loads((ORIGINAL/'original-plan-03.json').read_text('utf-8'))
    assert raw['plan_json']['turn_proposal']['upload_bindings']
    loop,_=engine;_prepare(loop);frame=_actual_frame(loop)
    assert 'record_analysis_plan' not in registry.tool_names
    assert all(d['name']!='record_analysis_plan' for d in json.loads(frame.tools_json))
    before=deepcopy(loop.context.analysis_state.__dict__)
    result=registry.execute('record_analysis_plan',raw)
    assert result.is_error and result.data['code']=='unknown_tool'
    assert loop.context.analysis_state.__dict__==before


@pytest.mark.parametrize('number', [6, 7])
def test_diag07_original_terminal_cannot_bind_old_goal_or_claim_ids_to_current_products(engine,number):
    from tests.test_s5_typed_terminal import _computed,_submission
    from data_agent.agent.publication.turns import prepare_terminal_draft
    loop,_=engine;frame=_computed(loop)
    raw=(ORIGINAL/f'original-terminal-{number:02}.json').read_text('utf-8')
    progress=(ORIGINAL/f'original-progress-{number:02}.txt').read_text('utf-8')
    response=_submission(frame,json.loads(raw),text=progress)
    response.tool_calls[0].raw_arguments=raw
    receipts=deepcopy(loop.context.analysis_state.tool_receipts)
    # This direct contract case checks retention after the existing B allowance;
    # normal one-shot repair is witnessed separately through AgentLoop.
    loop._turn_finalization_recovery_used=True
    candidate=prepare_terminal_draft(loop,response).as_dict()
    assert candidate['submission_trace']['raw_arguments']==raw
    assert candidate['issues']
    assert loop.context.analysis_state.tool_receipts==receipts
    assert not committed_answer_refs(loop.session_id)
    assert all(p['kind']!='text' for s in candidate['sections'] for p in s['parts'])


@pytest.mark.parametrize('fault', ['wrong_goal', 'wrong_claim', 'bad_part'])
def test_fresh_products_and_independent_valid_parts_survive_local_errors(engine, fault):
    from tests.test_s5_typed_terminal import _computed, _submission
    from data_agent.agent.publication.turns import prepare_terminal_draft
    from data_agent.agent.publication.service import PublicationService
    from data_agent.agent.publication.contracts import encode
    loop, _ = engine
    frame = _computed(loop)
    valid = {'purpose':'limitation', 'text':'当前快照的amount单位未知，不能外推。'}
    bad = {'purpose':'interpretation','text':'不得发表的坏片段'}
    if fault == 'wrong_goal': bad['goal_refs'] = ['d_order_rows']
    elif fault == 'wrong_claim': bad['claim_refs'] = ['not_an_offered_claim']
    elif fault == 'bad_part': bad['invented_parameter'] = 'cannot silently discard'
    slots=model_product_slots(json.loads(frame.view_json))
    chosen=[slot for slot,product in slots.items() if product["kind"]=="claim"
            and product["target"].get("statistic") in {"rows","sum"}]
    assert len(chosen)==2
    response = _submission(frame,{'content':[valid,bad],'products':chosen},text='internal progress only')
    loop._turn_finalization_recovery_used=True
    draft = prepare_terminal_draft(loop,response)
    calls=[]
    from tests.test_s5_retained_publication import fixed_review
    # Original action/explanation obligations are not completed by retaining
    # only a scope limitation. The valid adjacent part and 12/120 remain.
    auditor=fixed_review(calls,coverage='reject')
    publisher=PublicationService(snapshot_for_turn(loop),auditor=auditor)
    answer=publisher.publish(draft).as_dict()
    assert publisher.publish(draft).as_dict()==answer and len(calls)==1
    assert '单位未知' in answer['body'] and '不得发表' not in answer['body']
    assert 'internal progress' not in answer['body']
    assert answer['submission_trace']['execution_progress']=='internal progress only'
    assert answer['issues'][0]['path'][:2]==['content',1]
    assert answer['issues'][0]['submitted_part']==bad
    assert '12' in answer['body'] and '120' in answer['body']
    assert any(r['status']=='partial' for r in answer['requirement_outcomes'])
    assert all('不得发表' not in p['text'] for p in calls[0]['parts'])


def test_sdk_owns_exact_contract_while_search_returns_summary(engine):
    from data_agent.tools.registry import registry, tool_search
    from data_agent.agent.context import use_agent_context
    loop,_=engine
    with use_agent_context(loop.context):
        results=json.loads(tool_search('describe dataset 数据集描述统计'))
    selected=next(t for t in results['tools'] if t['name']=='describe_dataset')
    tool=registry.get('describe_dataset')
    assert selected['description']==tool.description[:200]
    assert selected['description_truncated']==(len(tool.description)>200)
    assert 'tool_parameters' not in selected
    assert tool.to_llm_schema()['parameters']==tool.argument_schema()
    from data_agent.agent.publication.products import public_product_contracts
    contracts={c['method_ref']:c for c in public_product_contracts()}
    assert contracts['describe_dataset']['early_sealable'] is True
    assert contracts['compare_periods']['early_sealable'] is True  # P5 receipt sealing; actual current-proof guards are exercised separately.
    assert {'curve_fitting','what_if_simulation','compare_periods'}.issubset(contracts)


@pytest.mark.parametrize('kind,spec', [
    ('measurement', {'datasets':['orders'], 'metrics':['amount'], 'quantity':'difference',
        'parameters':{'period_a':'2026-09-01~2026-09-06','period_b':'2026-09-07~2026-09-12',
                      'comparison_date_col':'date','comparison_formulas':{'roi':{'operator':'ratio_of_sums','numerator':'revenue','denominator':'cost'}}}}),
    ('series', {'datasets':['orders','costs'], 'metrics':['amount','cost'],
        'parameters':{'synthesis_date_col':'date','synthesis_metrics':{'orders':'amount','costs':'cost'},'synthesis_output':'aligned_data'}}),
    ('fit', {'datasets':['curve'], 'metrics':['return'], 'parameters':{'x_start':1,'x_end':30,'zero_values':'exclude'}}),
    ('scenario', {'datasets':['curve'], 'metrics':['return'], 'parameters':{'scenario_points':[30,60,90]}}),
])
def test_public_and_original_plan_share_business_record_for_other_families(kind,spec):
    from data_agent.agent.delivery_contracts import business_spec_schema
    from jsonschema import Draft7Validator
    from data_agent.agent.delivery_contracts import normalize_delivery
    Draft7Validator(business_spec_schema(kind)).validate(spec)
    normalized=normalize_delivery({'requirement_id':'original','kind':kind,'label':'Original closed scope','scope':spec})
    assert normalized['scope']==spec
    bad=deepcopy(spec);bad['parameters']['scope_note']='No hidden string convention'
    assert not Draft7Validator(business_spec_schema(kind)).is_valid(bad)
    with pytest.raises(ValueError):normalize_delivery({'requirement_id':'original','kind':kind,'label':'Original closed scope','scope':bad})
