

def test_legacy_analysis_entry_points_are_absent_from_the_application():
    from importlib.util import find_spec

    for name in ('analysis_entry', 'intent_refinement', 'question_need_detector', 'trust_workflow_runtime',
                 'analysis_flow_controller', 'llm_playbook', 'method_playbooks'):
        assert find_spec(f'data_agent.agent.{name}') is None
from data_agent.agent.analysis_state import AnalysisSessionState


# ── P2 (D06/I11): host scope is never widened by request text ──
