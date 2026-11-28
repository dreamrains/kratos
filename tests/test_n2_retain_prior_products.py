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




def test_published_product_refs_collects_accepted_rows():
    from data_agent.agent.publication.runtime import _published_product_refs
    published = _published_product_refs(_answer())
    assert published['claim'] == {'c_need', 'c_opt', 'c_dead'}
    assert published['effect'] == {'e_ok'}
    assert published['artifact'] == set()
