"""The runtime projection shows what the formal answer published (P3-3)."""
from tests.support.publication_runtime import declare_review_original
from tests.test_trusted_publication_semantics import engine


def test_current_results_render_the_published_formal_claims(engine):
    from data_agent.agent.trust_view import build_trust_view
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_native_business_contracts import seed
    from tests.test_n2_publication_simplification import ReceiptAuthor
    from tests.test_n2_request_delivery import RemainingReview
    loop, _ = engine
    seed(loop)
    # This author selects only the actual current rows identity; an available
    # sum or an omitted terminal selection cannot manufacture a formal fact.
    loop.client = ReceiptAuthor(
        [('start_analysis', {'datasets':['orders']}),
         ('describe_dataset', {'name':'orders','record_count':True})],
        lambda row: row.get('target', {}).get('statistic') == 'rows')
    loop.auxiliary_llm_client = RemainingReview()
    loop.auxiliary_llm_client.review_originals.add('只报告当前orders记录数。')
    declare_review_original(loop,original='只报告当前orders记录数。')
    loop.run_turn_structured('只报告当前orders记录数。')
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    claims = {c['id']: c for c in answer['source_snapshot']['claims']}
    published = [claims[t['ref']] for t in answer['render_trace']
                 if t.get('kind') == 'claim' and t.get('disposition') == 'accepted' and t['ref'] in claims]
    assert published, 'formal answer published claims'
    assert {claim['value'] for claim in published} == {12}
    view = build_trust_view(loop.context.analysis_state, session_id=loop.session_id)
    # Formal facts belong to the exact accepted-answer cards; a completed
    # producer's optional preview is not an alternate current calculation.
    cards = {row['id']:row for row in view['workbench']['verified_conclusions']}
    assert not view['workbench']['current_results']
    for claim in published:
        assert claim['id'] in cards
        card = cards[claim['id']]
        value = claim.get('value')
        dataset = claim.get('scope', {}).get('dataset')
        assert value is not None and str(value) in card['summary'], claim['id']
        assert dataset and dataset == card['dataset'], claim['id']
        assert card['answer_id'] == answer['answer_id']
