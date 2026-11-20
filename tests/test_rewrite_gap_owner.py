"""Exact answer outcomes and typed continuation proofs, without a semantic author."""
from copy import deepcopy

import pytest

from data_agent.agent.publication.continuation_view import exact_rewrite_scope
from data_agent.agent.publication.answer_source import _published_obligation_checks


@pytest.mark.parametrize('case', ['linked', 'empty_continue', 'repeated_value', 'unrelated_member',
                                  'absent_projection', 'ambiguous', 'source_failure', 'newer_answered'])
def test_partial_selected_answer_cannot_borrow_completion_from_products_or_ancestors(case):
    original={'id':'old','source_turn':'first','request_root':True,'withdrawn':False,
              'claim_ids':['old_total'],'artifact_ids':[],'effect_ids':[],
              'business_context':{'owner_id':'old'},'gap':None,
              'pending_deliveries':[{'id':'missing','kind':'measurement'}]}
    current=deepcopy(original)
    turn={'id':'current','source_turn':'now','request_root':True,'withdrawn':False,
          'claim_ids':['old_total'],'artifact_ids':[],'effect_ids':[]}
    if case in {'empty_continue','repeated_value','unrelated_member'}:
        turn['business_request']={'action':'continue_analysis','source_message_ref':'now','owner_id':'old'}
    if case in {'unrelated_member','absent_projection','ambiguous'}:
        current.update(claim_ids=['old_total','new_member'],pending_deliveries=[])
    if case=='source_failure':
        current['gap']=turn['gap']={'status':'evidence_insufficient','reason':'Actual source SHA failed.'}
    selected_status='answered' if case=='newer_answered' else 'partial'
    answer_ref={'answer_id':'selected','sha256':'exact_original_sha','content_sha256':'exact_body_sha'}
    current['prior_deliveries']=[{'answer_ref':answer_ref,'products':{'claim':['old_total']}}]
    if case=='absent_projection':current['prior_deliveries']=[]
    style={'id':'style','source_turn':'now','withdrawn':False,
           'answer_style':{'source_answer_id':'selected','source_requirement_ids':['old']},
           'answer_baseline':{'answer_id':'selected','answer_ref':answer_ref,'requirement_outcomes':[{
               'requirement_id':'old','source_turn':'first','status':selected_status,
               'reason':'Exact original outcome; missing total remains uncomputed.'}]}}
    requirements=[current,turn,style]
    if case=='ambiguous':requirements.append(dict(deepcopy(style),id='other_style'))
    before=deepcopy(requirements)
    scope=exact_rewrite_scope(requirements,turn)
    assert requirements==before  # Scope resolution never fabricates a generic gap.
    if case in {'linked','newer_answered'}:
        assert scope is not None and scope[2]['old']==style['answer_baseline']['requirement_outcomes'][0]
        assert scope[2]['old']['status']==selected_status and scope[3]['claim']=={'old_total'}
    else:assert scope is None


@pytest.mark.parametrize('coverage',['subset','whole','combined_whole','whitespace_between','trailing_whitespace'])
def test_partial_answer_keeps_independent_checks_without_forging_whole_completion(coverage):
    requirement={'id':'old','source_turn':'first','text':'count; total','source_request':'count; total'}
    if coverage=='whitespace_between':requirement.update(text='count total',source_request='count total')
    if coverage=='trailing_whitespace':requirement.update(text='count total  ',source_request='count total  ')
    spans=([(0,5)] if coverage=='subset' else [(0,12)] if coverage=='whole' else
           [(0,5),(6,11)] if coverage in {'whitespace_between','trailing_whitespace'} else [(0,5),(5,12)])
    checks=[{'source':{'start':start,'end':end},'kind':'result','outcome':'satisfied',
             'support_refs':['known'],'reason':'Verified independent member.'} for start,end in spans]
    answer={'requirement_outcomes':[{'requirement_id':'old','source_turn':'first','status':'partial'}],
            'render_trace':[{'kind':'request','requirement_ids':['old'],'semantic_reviewed':True,
                             'disposition':'accepted','obligation_checks':checks}]}
    observed=_published_obligation_checks(answer,requirement,{'known'})
    assert observed==(checks if coverage=='subset' else [])
