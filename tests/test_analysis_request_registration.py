"""Original requests, actual Registry discovery and explicit saved analysis plans."""
import json

from tests.test_trusted_publication_semantics import engine  # noqa: F401


def test_original_questions_do_not_create_a_method_choice_or_private_plan(engine):
    from tests.support.publication_runtime import prepare_original_request
    loop, _ = engine
    originals = ['review dataset structure and suggest useful analysis paths', 'why did revenue decline',
        'analyze where the conversion funnel loses the most users', 'will users keep purchasing after the first order',
        'forecast next month revenue and estimate ROI',
        'evaluate whether the savings card is worth long-term operation; include retention and cost']
    for original in originals:
        root = prepare_original_request(loop, original)
        assert root['original_text'] == original and not root.get('necessary_deliveries')
        assert not loop.context.analysis_state.analysis_spec and not loop.context.analysis_state.analysis_plan
    assert not loop.context.analysis_state.pending_confirmations


def test_normal_request_does_not_hide_the_actual_registry_capability(engine):
    from tests.support.publication_runtime import prepare_original_request
    from data_agent.tools.registry import tool_search
    loop, _ = engine
    original = 'why did revenue decline'
    root = prepare_original_request(loop, original)
    assert root['original_text'] == original and not root.get('necessary_deliveries')
    assert loop.context.analysis_state.analysis_spec is None
    assert 'contribute_decomposition' in {row['name'] for row in
        json.loads(tool_search('contribute_decomposition'))['tools']}


def test_explicit_specification_is_saved_without_creating_execution_tasks(engine):
    from data_agent.agent.publication.native import resolve_operation_effect
    from data_agent.session.task_manager import task_manager
    from tests.support.publication_runtime import prepare_original_request, native_tool_receipt
    loop, _ = engine
    original = '保存 forecast next month revenue and estimate ROI 的分析方案；此处只保存方案，不执行分析。'
    prepare_original_request(loop, original)
    specification = {'goal':'forecast next month revenue and estimate ROI', 'question_type':'forecast',
        'metrics':['revenue','ROI'], 'dimensions':['month'], 'required_data':['orders'],
        'method_plan':[{'step':'profile current revenue and cost', 'node_type':'data_check',
                        'required_capability':'data.profile', 'expected_output':'summary',
                        'evidence_requirements':['schema']}], 'limitations':['Future outcomes are unobserved.']}
    before = task_manager.list_for_scope(session_id=loop.session_id)
    receipt, result = native_tool_receipt(loop, 'automatic', 'record_analysis_spec',
                                        {'spec_json':json.dumps(specification)})
    assert receipt and result['type'] == 'analysis_spec', result
    assert result['analysis_spec_id'] == loop.context.analysis_state.analysis_spec['id']
    assert loop.context.analysis_state.analysis_spec['goal'] == specification['goal']
    assert resolve_operation_effect(session_id=loop.session_id, receipt_id=receipt)['action'] == 'record_analysis_spec'
    assert task_manager.list_for_scope(session_id=loop.session_id) == before == []
