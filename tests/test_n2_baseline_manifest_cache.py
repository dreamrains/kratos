
from data_agent.session.history import committed_answer_refs
from tests.support.publication_runtime import declare_review_original
import data_agent.agent.publication.answer_source as _owner_data_agent_agent_publication_answer_source
from data_agent.agent.publication import accepted_answers as accepted_answer_owner
from tests.test_trusted_publication_semantics import engine


"""Identical sealed baselines are read once per loop (P6 item b)."""


def test_expected_views_read_each_sealed_answer_once(engine):
    from data_agent.agent.publication import runtime
    from tests.test_native_business_contracts import seed
    from tests.test_n2_request_delivery import DirectMain
    from tests.support.publication_runtime import _NativeProductModel
    loop, _ = engine
    seed(loop)
    loop.client = loop.auxiliary_llm_client = DirectMain(
        'describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']})
    declare_review_original(loop,original='只报告当前orders记录数。')
    loop.run_turn_structured('只报告当前orders记录数。')
    ref = committed_answer_refs(loop.session_id)[-1]

    calls = {'n': 0}
    original = accepted_answer_owner.read_answer

    def counting(session_id, answer_ref):
        calls['n'] += 1
        return original(session_id, answer_ref)

    accepted_answer_owner.read_answer = counting
    try:
        first = _owner_data_agent_agent_publication_answer_source._baseline_expected_views(loop, ref)
        second = _owner_data_agent_agent_publication_answer_source._baseline_expected_views(loop, ref)
    finally:
        accepted_answer_owner.read_answer = original
    assert first == second
    assert calls['n'] == 1, calls
