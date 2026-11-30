"""The host identifies a Markdown rewrite by the old-answer products a draft binds."""
from types import SimpleNamespace

from data_agent.agent.publication.turns import _bound_rewrite

VIEW = {'answer_slots': {'answer_0': 'ans_old', 'answer_1': 'ans_other'},
        'answer_materials': {'answer_0': {}, 'answer_1': {}},
        'product_slots': {'product_0': {'kind': 'claim', 'ref': 'c_old', 'accepted_answer_ids': ['ans_old'],
                                         'read_source': True},
                          'product_1': {'kind': 'claim', 'ref': 'c_other', 'accepted_answer_ids': ['ans_other'],
                                         'read_source': True},
                          'product_2': {'kind': 'claim', 'ref': 'c_carried', 'accepted_answer_ids': ['ans_old']},
                          'product_3': {'kind': 'claim', 'ref': 'c_new', 'accepted_answer_ids': []}}}
# c_carried (a prior delivery) and c_new are this request's own slots; the other two are offered
# only through an answer read this turn. Old claims with published quantities are frozen products
# of this request too (the read's scalar context), so membership there cannot decide identity.
FRAME = SimpleNamespace(request_id='msg_1')


def loop(*, evidence=(), style=None):
    requirements = [{'id': 'rq_style', 'lifecycle_status': 'active', 'presentation_role': 'style',
                     'presentation_style': style, 'presentation_scope': 'session'}] if style else []
    return SimpleNamespace(context=SimpleNamespace(analysis_state=SimpleNamespace(answer_requirements=requirements)),
                           _turn_successful_publication_tools=set(evidence))


def draft(*slots, refs=()):
    return {'content': [{'kind': 'product', 'slot': slot} for slot in slots]
            + [{'kind': 'text', 'runs': [{'ref': ref} for ref in refs]}]}


def test_bound_old_product_identifies_its_answer():
    assert _bound_rewrite(loop(), FRAME, VIEW, draft('product_0')) == {
        'answer_id': 'ans_old', 'scope': 'turn', 'audience': 'plain'}


def test_scalar_citation_and_carried_delivery_are_an_answer_of_this_turn():
    assert _bound_rewrite(loop(), FRAME, VIEW, draft(refs=('q1ab2c3d4', 'r07392d5a'))) is None
    assert _bound_rewrite(loop(), FRAME, VIEW, draft('product_2', 'product_3')) is None
    assert _bound_rewrite(loop(), FRAME, VIEW, draft()) is None


def test_several_old_answers_leave_the_choice_to_the_author():
    assert _bound_rewrite(loop(), FRAME, VIEW, draft('product_0', 'product_1')) is None


def test_a_turn_that_produced_evidence_is_not_a_rewrite():
    assert _bound_rewrite(loop(evidence={'describe_dataset'}), FRAME, VIEW, draft('product_0')) is None


def test_an_answer_not_read_this_turn_is_not_bound():
    view = {**VIEW, 'answer_materials': {'answer_1': {}}}
    assert _bound_rewrite(loop(), FRAME, view, draft('product_0')) is None


def test_registered_presentation_preference_is_kept():
    identified = _bound_rewrite(loop(style='business'), FRAME, VIEW, draft('product_0'))
    assert identified['audience'] == 'business'
