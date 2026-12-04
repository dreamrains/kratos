"""C06 exact readback: a missing ``readback`` never expands old members.

The current request asks for one already-delivered measurement.  A bare
``continue_analysis`` previously carried every old product (record count 12 and
sum 180) into review.  The structured proposal owns the read set; without it
the host keeps a named gap and asks for the legal readback shape, and the
runtime does not fall back to the full prior projection.
"""

from data_agent.session.history import committed_answer_refs
from tests.support.publication_runtime import declare_review_original
from copy import deepcopy
import json

import pytest

from data_agent.agent.publication.accepted_answers import read_answer
from tests.test_native_business_contracts import seed
from tests.test_trusted_publication_semantics import engine
from tests.test_n2_multiturn_context import A, C, COUNT, SUM, ReturnAuthor, fixed_client, run
from tests.test_unknown_first_answer_review import _sdk_transport


FOLLOW = '请重述这个业务之前给出的 amount 合计，保留原口径。'
CUMULATIVE = '请把前两轮已分别交付的记录数与 amount 合计一起列出，并保留各自来源。'
def sum_readback(loop,reference):
    from tests.support.publication_runtime import published_refs
    answer=read_answer(loop.session_id,reference)
    visible=published_refs(answer,'claim')
    members=[claim['id'] for claim in answer['source_snapshot']['claims']
        if claim['id'] in visible and claim['target'].get('statistic')=='sum'
        and claim['target'].get('metric')=='amount']
    assert len(members)==1
    return 'continue_analysis',{'readback':{'answer_ref':reference['answer_id'],
        'product_refs':members,'source_ref':'$original_message'}}


def deliver_count_and_sum(loop):
    requests = []
    state = loop.context.analysis_state
    start = ('start_analysis', {'datasets': ['orders']})
    for original, actions, statistic in (
            (A, [start, COUNT], 'rows'), (C, [('continue_analysis', {}), SUM], 'sum')):
        run(loop, ReturnAuthor(original, actions,
                               ('start_analysis', 'continue_analysis', 'describe_dataset'),
                               [], statistic=statistic), requests, streaming=True)
    count_ref, sum_ref = deepcopy(committed_answer_refs(state.session_id))
    return requests, count_ref, sum_ref


def publish_followup(loop, requests, question, actions, statistic='sum'):
    author = ReturnAuthor(question, actions, ('continue_analysis',), [], select=None, statistic=statistic)
    loop.client = loop.auxiliary_llm_client = fixed_client(author, requests)
    declare_review_original(loop,original=question)
    result = loop.run_turn_structured(question)
    return author, result


def _issues(loop):
    return {row.get('tool_issue', {}).get('tool_name'): row['tool_issue']['code']
            for row in loop.messages if row.get('tool_issue')}


def test_missing_readback_is_refused_and_old_members_do_not_expand(engine):
    loop, _ = engine
    seed(loop)
    requests, count_ref, sum_ref = deliver_count_and_sum(loop)
    offset = len(requests)
    author, result = publish_followup(loop, requests, FOLLOW, [('continue_analysis', {})])

    # The host keeps a named gap with the legal shape instead of guessing.
    answer = read_answer(loop.session_id, committed_answer_refs(loop.session_id)[-1])
    published = {c['value'] for c in answer['source_snapshot']['claims']
                 if c['id'] in {t.get('ref') for t in answer['render_trace']
                                if t.get('disposition') == 'accepted'}
                 and c.get('target', {}).get('statistic') in {'rows', 'sum'}}
    assert 12 not in published, published
    assert published <= {180}, published
    failed = [o for o in answer['requirement_outcomes'] if o['status'] != 'answered']
    assert failed and any('readback' in (o.get('reason') or '') for o in failed), \
        (answer['requirement_outcomes'], answer['issues'])

    # No old member (the count answer) may stand in for the requested read.
    audit = [row for row in requests[offset:] if row['purpose'] == 'publication_review']
    for call in audit:
        view = json.loads(call['messages'][-1]['content'])
        assert not [d for d in view.get('historical_delivery', [])
                    if d.get('answer_id') == count_ref['answer_id']], view.get('historical_delivery')


def test_explicit_readback_publishes_only_the_sum_and_its_exact_answer(engine):
    loop, _ = engine
    seed(loop)
    requests, count_ref, sum_ref = deliver_count_and_sum(loop)
    offset = len(requests)
    author, result = publish_followup(loop, requests, FOLLOW, [sum_readback(loop,sum_ref)])

    assert 'prior_measurement_readback_required' not in _issues(loop).values()
    answer = read_answer(loop.session_id, committed_answer_refs(loop.session_id)[-1])
    review, = [row for row in requests[offset:] if row['purpose'] == 'publication_review']
    view = json.loads(review['messages'][-1]['content'])
    delivery, = view['historical_delivery']
    assert delivery['answer_id'] == sum_ref['answer_id'] != count_ref['answer_id']
    slots = {view['products'][slot]['source'] for slot in delivery['products']
             if view['products'][slot]['kind'] == 'claim'}
    assert [c['value'] for c in view['claims'] if c['id'] in slots] == [180]
    from tests.support.rendered_text import has_numeric_literal
    assert not has_numeric_literal(answer['body'],12)


def test_explicit_cumulative_request_keeps_both_precise_members(engine):
    loop, _ = engine
    seed(loop)
    requests, count_ref, sum_ref = deliver_count_and_sum(loop)
    author, result = publish_followup(loop, requests, CUMULATIVE, [('continue_analysis', {})])

    assert 'prior_measurement_readback_required' not in _issues(loop).values()
    answer = read_answer(loop.session_id, committed_answer_refs(loop.session_id)[-1])
    values = {c['value'] for c in answer['source_snapshot']['claims']}
    assert {12, 180} <= values, answer['source_snapshot']['claims']
