"""Driver failures remain failures while independent real prerequisites continue."""
from tests.test_p08_http_matrix_driver import _driver


def test_partial_publication_is_scored_without_ending_a_trusted_session():
    driver = _driver()
    result = {'terminal': 'completed', 'terminal_payload': {'reply_id': 'reply', 'reply_content': 'retained'}}
    answer = {'body': 'retained', 'source_snapshot': {'requirements': [{'id': 'request', 'withdrawn': False, 'gap': None}]},
              'requirement_outcomes': [{'requirement_id': 'request', 'status': 'partial'}]}
    snapshot = {'session': {'messages': [{'reply_id': 'reply', 'answer_id': 'answer'}]}, 'accepted_answers': {'answer': answer}}
    score = driver._check_turn_publication(result, snapshot)
    assert score['status'] == 'failed' and score['unfinished'] == ['request']


def test_m04_partial_answer_does_not_erase_its_real_business_prerequisite():
    driver = _driver()
    state = {'answer_requirements': [{'id': 'v1', 'request_root': True, 'lifecycle_status': 'active',
        'business_requirement_id': 'v1', 'business_scope': {'datasets': ['v1-data']}}],
        'hypothesis_sets': [{'id': 'hypotheses', 'business_requirement_id': 'v1', 'dataset': 'v1-data'}]}
    snapshot = {'analysis': {'state': state}, 'accepted_answers': {}}
    dependencies = [{'kind': 'business', 'sources': ['v1-data'], 'hypotheses': True}]
    assert driver._dependency_problem(dependencies, snapshot, {}) is None
    state['hypothesis_sets'] = []
    assert driver._dependency_problem(dependencies, snapshot, {})


def test_m05_missing_exact_baseline_blocks_only_its_dependent_prompt():
    driver = _driver()
    snapshot = {'analysis': {'state': {}}, 'accepted_answers': {}}
    assert driver._dependency_problem([{'kind': 'accepted_answer', 'turn': 1}], snapshot, {})
    assert driver._dependency_problem([], snapshot, {}) is None  # M06 T2 remains independent.


def test_derived_current_output_is_not_required_to_be_a_business_input():
    driver=_driver()
    parent={'version_id':'input-v1','fingerprint':'input-sha'}
    child={'version_id':'derived-v1','fingerprint':'derived-sha'}
    req={'id':'request','withdrawn':False,'business_context':{'source_data_identities':{'input':parent}}}
    answer={'source_snapshot':{'requirements':[req],'data_identities':{'input':parent,'derived':child}}}
    snapshot={'accepted_answers':{'answer':answer},'analysis':{'state':{'answer_requirements':[
        {'id':'request','lifecycle_status':'active','source_data_identities':{'input':parent}}]}},
        'source_identity_checks':[
            {'dataset':'input','identity':parent,'current':True},
            {'dataset':'derived','identity':child,'current':True}]}
    observed={3:{'answer_id':'answer'}}
    dependencies=[{'kind':'accepted_answer','turn':3}]
    assert driver._dependency_problem(dependencies,snapshot,observed) is None
    snapshot['source_identity_checks'][1]['current']=False
    assert driver._dependency_problem(dependencies,snapshot,observed)
