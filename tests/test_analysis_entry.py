

def test_legacy_analysis_entry_points_are_absent_from_the_application():
    from importlib.util import find_spec

    for name in ('analysis_entry', 'intent_refinement', 'question_need_detector', 'trust_workflow_runtime',
                 'analysis_flow_controller', 'llm_playbook', 'method_playbooks'):
        assert find_spec(f'data_agent.agent.{name}') is None
from data_agent.agent.analysis_state import AnalysisSessionState


def test_current_rehearsal_author_cannot_answer_retired_classifier_or_protocols(tmp_path):
    import json
    import pytest
    from scripts.testing.run_p7_browser_rehearsal import RunTrace, ScriptedClient

    author=ScriptedClient(RunTrace(tmp_path))
    with pytest.raises(RuntimeError,match='No current offline author'):
        author.chat([{'role':'user','content':'你是一个数据分析助手的意图分类器。用户输入:计算订单总额。'}])
    with pytest.raises(RuntimeError,match='No current offline author'):
        author.chat([{'role':'user','content':json.dumps({'schema':'publication_audit_request.v5'})}])
    with pytest.raises(AssertionError):
        author.chat([{'role':'user','content':json.dumps({'schema':'request_execution_authorization.v2'})}],
                    tools=[{'name':'submit_authorization'}])


# ── P2 (D06/I11): host scope is never widened by request text ──


def test_rehearsal_rewrite_submits_source_and_content_in_one_current_terminal(tmp_path):
    from data_agent.agent.publication.contracts import digest
    from scripts.testing.run_p7_browser_rehearsal import RunTrace, ScriptedClient
    body = '保留原答及其方法、范围和限制。'
    author = ScriptedClient(RunTrace(tmp_path))
    view = {'reusable_answers': [{'answer_id': 'first', 'original_requests': ['original']}],
            'answer_slots': {'answer_0': 'first'},
            'answer_materials': {'answer_0': {'answer_id': 'first', 'body_in_history': 0,
                                               'body_sha256': digest(body)}}}
    content = [{'purpose': 'interpretation', 'text': '向负责人解释原证据的决策边界。'}]
    response = author._rewrite_proposal(view, [{'role': 'assistant', 'content': body}],
        content=content, audience='business', group='fixed-original', original='original')
    call, = response.tool_calls
    assert call.name == 'submit_answer'
    assert call.arguments == {'source_answer': 'answer_0', 'audience': 'business',
                              'scope': 'turn', 'content': content}
    assert author._rewrite_pending_source == 'first'
