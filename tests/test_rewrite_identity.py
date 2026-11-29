"""The host identifies a Markdown rewrite by the old-answer products a draft binds."""
from types import SimpleNamespace

from data_agent.agent.publication.turns import _bound_rewrite

VIEW = {'answer_slots': {'answer_0': 'ans_old', 'answer_1': 'ans_other'},
        'answer_materials': {'answer_0': {}, 'answer_1': {}},
        'product_slots': {'product_0': {'kind': 'claim', 'ref': 'c_old', 'accepted_answer_ids': ['ans_old']},
                          'product_1': {'kind': 'claim', 'ref': 'c_other', 'accepted_answer_ids': ['ans_other']},
                          'product_2': {'kind': 'claim', 'ref': 'c_carried', 'accepted_answer_ids': ['ans_old']},
                          'product_3': {'kind': 'claim', 'ref': 'c_new', 'accepted_answer_ids': []}}}
# c_carried and c_new are offered by this request itself; the other two only through old answers.
PRODUCTS = {'claim': {'c_carried': {}, 'c_new': {}}, 'artifact': {}, 'effect': {}}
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
    assert _bound_rewrite(loop(), FRAME, VIEW, draft('product_0'), PRODUCTS) == {
        'answer_id': 'ans_old', 'scope': 'turn', 'audience': 'plain'}


def test_scalar_citation_and_carried_delivery_are_an_answer_of_this_turn():
    assert _bound_rewrite(loop(), FRAME, VIEW, draft(refs=('q1ab2c3d4', 'r07392d5a')), PRODUCTS) is None
    assert _bound_rewrite(loop(), FRAME, VIEW, draft('product_2', 'product_3'), PRODUCTS) is None
    assert _bound_rewrite(loop(), FRAME, VIEW, draft(), PRODUCTS) is None


def test_several_old_answers_leave_the_choice_to_the_author():
    assert _bound_rewrite(loop(), FRAME, VIEW, draft('product_0', 'product_1'), PRODUCTS) is None


def test_a_turn_that_produced_evidence_is_not_a_rewrite():
    assert _bound_rewrite(loop(evidence={'describe_dataset'}), FRAME, VIEW, draft('product_0'), PRODUCTS) is None


def test_an_answer_not_read_this_turn_is_not_bound():
    view = {**VIEW, 'answer_materials': {'answer_1': {}}}
    assert _bound_rewrite(loop(), FRAME, view, draft('product_0'), PRODUCTS) is None


def test_registered_presentation_preference_is_kept():
    identified = _bound_rewrite(loop(style='business'), FRAME, VIEW, draft('product_0'), PRODUCTS)
    assert identified['audience'] == 'business'
