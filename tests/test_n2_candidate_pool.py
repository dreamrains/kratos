"""The selection-agnostic candidate pool is the single admission universe."""
from data_agent.agent.publication.deliveries import candidate_products


def _req(**over):
    base = {'id': 'r1', 'text': '原问。', 'source_turn': 't0', 'claim_ids': [],
            'open_purposes': [], 'artifact_ids': [], 'gap': None, 'withdrawn': False}
    base.update(over)
    return base


def _claim(cid, dataset='orders', statistic='rows'):
    return {'id': cid, 'label': cid, 'value': 1, 'unit': None,
            'scope': {'dataset': dataset},
            'target': {'tool': 'describe_dataset', 'dataset': dataset,
                       'metric': 'amount', 'statistic': statistic}}


def _available(*claims, artifacts=(), effects=()):
    return {'claim': {c['id']: c for c in claims},
            'artifact': {a['id']: a for a in artifacts},
            'effect': {e['id']: e for e in effects}}


def test_pool_unions_required_declared_direct_and_prior():
    claims = [_claim('c_req'), _claim('c_decl'), _claim('c_direct'), _claim('c_prior')]
    requirements = [_req(claim_ids=['c_req'], product_claim_ids=['c_decl'],
                         direct_product_refs=['c_direct'],
                         prior_delivery={'answer_id': 'a1', 'products': {
                             'claim': ['c_prior'], 'artifact': [], 'effect': []}})]
    pool = candidate_products(requirements, _available(*claims))
    assert {ref for kind, ref in pool if kind == 'claim'} == {'c_req', 'c_decl', 'c_direct', 'c_prior'}


def test_pool_keeps_any_requirement_claim_semantics():
    good = _claim('c_ok')
    other = _req(id='r2', claim_ids=['c_ok'])
    pool = candidate_products([_req(), other], _available(good))
    assert ('claim', 'c_ok') in pool


def test_pool_gates_claims_by_result_product_and_display_scope():
    gap_claim = {'id': 'c_gap', 'label': 'c_gap', 'value': None, 'unit': None,
                 'scope': {}, 'target': {'tool': 'describe_dataset', 'completion_gap': 'x'}}
    scoped = _claim('c_scoped')
    requirements = [_req(claim_ids=['c_gap', 'c_scoped'],
                         display_product_refs=['c_scoped'])]
    pool = candidate_products(requirements, _available(gap_claim, scoped))
    assert ('claim', 'c_gap') not in pool
    assert ('claim', 'c_scoped') in pool


def test_pool_excludes_withdrawn_only_claims():
    gone = _claim('c_gone')
    requirements = [_req(claim_ids=[]), _req(claim_ids=['c_gone'], withdrawn=True)]
    pool = candidate_products(requirements, _available(gone))
    assert ('claim', 'c_gone') not in pool
