"""Republish after invalidation must keep the answer's still-valid optionals."""
from copy import deepcopy


def _answer():
    return {
        'answer_id': 'ans_1',
        'artifact_refs': [],
        'render_trace': [
            {'kind': 'claim', 'ref': 'c_need', 'disposition': 'accepted', 'requirement_ids': ['r1']},
            {'kind': 'claim', 'ref': 'c_opt', 'disposition': 'accepted', 'requirement_ids': ['r1']},
            {'kind': 'claim', 'ref': 'c_dead', 'disposition': 'accepted', 'requirement_ids': ['r1']},
            {'kind': 'claim', 'ref': 'c_other', 'disposition': 'rejected', 'requirement_ids': ['r1']},
            {'kind': 'effect', 'ref': 'e_ok', 'disposition': 'accepted', 'requirement_ids': ['r1']},
        ],
    }


def _requirements():
    return [{
        'id': 'r1', 'text': '比较两个窗口。', 'source_turn': 't0', 'claim_ids': [],
        'open_purposes': [], 'artifact_ids': [], 'gap': None, 'withdrawn': False,
        'request_root': True, 'direct_product_refs': ['c_need'],
    }]


def test_published_product_refs_collects_accepted_rows():
    from data_agent.agent.publication.runtime import _published_product_refs
    published = _published_product_refs(_answer())
    assert published['claim'] == ['c_need', 'c_opt', 'c_dead']
    assert published['effect'] == ['e_ok']
    assert published['artifact'] == []


def test_seed_prior_delivery_carries_only_fresh_valid_optionals():
    from data_agent.agent.publication.runtime import seed_prior_delivery
    fresh_ids = {'claim': {'c_need', 'c_opt'}, 'artifact': set(), 'effect': {'e_ok'}}
    seeded = seed_prior_delivery(_requirements(), _answer(), fresh_ids)
    prior = seeded[0]['prior_delivery']
    assert prior['answer_id'] == 'ans_1'
    assert set(prior['products']['claim']) == {'c_need', 'c_opt'}
    assert prior['products']['effect'] == ['e_ok']


def test_seed_skips_requirements_whose_direct_refs_are_not_carried():
    from data_agent.agent.publication.runtime import seed_prior_delivery
    fresh_ids = {'claim': {'c_opt'}, 'artifact': set(), 'effect': set()}  # c_need invalidated
    seeded = seed_prior_delivery(_requirements(), _answer(), fresh_ids)
    assert 'prior_delivery' not in seeded[0]


def test_seed_leaves_secondary_requirements_alone():
    from data_agent.agent.publication.runtime import seed_prior_delivery
    requirements = _requirements() + [{
        'id': 'r2', 'text': '旧问。', 'source_turn': 't0', 'claim_ids': [],
        'open_purposes': [], 'artifact_ids': [], 'gap': None, 'withdrawn': False,
        'request_root': True, 'direct_product_refs': [],
    }]
    fresh_ids = {'claim': {'c_need', 'c_opt'}, 'artifact': set(), 'effect': {'e_ok'}}
    seeded = seed_prior_delivery(requirements, _answer(), fresh_ids)
    assert 'prior_delivery' in seeded[0] and 'prior_delivery' not in seeded[1]
