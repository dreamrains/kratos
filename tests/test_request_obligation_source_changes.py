"""Pure component witnesses for effective revisions; no receipt or permission is forged."""

from data_agent.session.history import committed_answer_refs
from tests.support.publication_runtime import declare_review_original
from copy import deepcopy

import pytest
from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('with_explanation',[False,True])
def test_open_duty_uses_the_same_actual_text_review_without_a_fake_product(engine,with_explanation):
    import json
    from tests.support.publication_runtime import _NativeProductModel
    from tests.test_native_business_contracts import seed
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import Response
    loop,_=engine;seed(loop)
    original='报告orders的记录数，并解释这个统计的适用范围。'
    explanation='记录数只描述当前表的行数，不能推断总体规模或因果。'
    class ClosedAuthor(_NativeProductModel):
        def review_live(self,request):
            response=super().review_live(request)
            present=any(part['kind']=='text' and part['text']==explanation for part in request['parts'].values())
            value=json.loads(response.text)
            for slot,part in request['parts'].items():
                if part['kind']=='request' and part['purpose']!='business_obligation' and not present:
                    value['decisions'][slot]={'disposition':'gap','reason':'原问同时需要范围解释，实际保留正文未提供。'}
            return Response(text=json.dumps(value,ensure_ascii=False))
    start={'datasets':['orders'],'obligations':[
        {'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}},
        {'kind':'interpretation','scope':{'datasets':['orders']}}]}
    author=ClosedAuthor(original,'orders','describe_dataset',{'name':'orders','record_count':True,'sum_columns':['amount']},[],
        [('start_analysis',start)],product_filters=[],review_proposals=start['obligations'],
        terminal_content=[{'purpose':'interpretation','text':explanation}] if with_explanation else [])
    loop.client=loop.auxiliary_llm_client=author
    declare_review_original(loop,original=original)
    events=list(loop.stream_turn(original))
    state=loop.context.analysis_state
    assert committed_answer_refs(state.session_id),events
    answer=read_answer(loop.session_id,committed_answer_refs(state.session_id)[-1])
    retained={row['ref'] for row in answer['render_trace'] if row['kind']=='claim' and row['disposition']=='accepted'}
    assert [(claim['target'].get('statistic'),claim['value']) for claim in answer['source_snapshot']['claims']
            if claim['id'] in retained]==[('rows',12)]
    assert len({claim['id'] for claim in answer['source_snapshot']['claims']}-retained)>=9
    roots=[r for r in answer['source_snapshot']['requirements'] if r.get('request_root')]
    open_origin,=[o for o in roots[0]['obligation_origins'] if o.get('proposed_delivery',{}).get('kind')=='interpretation']
    assert 'products' not in open_origin
    assert (explanation in answer['body']) is with_explanation
    assert all(o['status']=='answered' for o in answer['requirement_outcomes']) is with_explanation
    if not with_explanation:
        assert '方法与结果解释未核' in answer['body']
