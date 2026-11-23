"""Pure component witnesses for effective revisions; no receipt or permission is forged."""
from tests.support.publication_runtime import declare_review_original
from copy import deepcopy

import pytest
from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('replacement', ['orders','replacement'])
def test_actual_source_change_rebinds_result_duty_but_never_reauthors_old_task_action(replacement):
    from data_agent.agent.delivery_contracts import normalize_delivery
    from data_agent.agent.request_requirements import _project_request_obligations
    origin={'source':{'start':0,'end':10},'kind':'result','delivery':normalize_delivery({
        'requirement_id':'root','kind':'measurement','label':'amount sum',
        'scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}})}
    old={'version_id':'old','fingerprint':'old-fingerprint'}
    new={'version_id':'new','fingerprint':'new-fingerprint'}
    task={'source':{'start':10,'end':20},'kind':'operation','action_call_id':'original_create',
        'delivery':{'id':'historical_action','kind':'operation','scope':{'operation':{
            'action':'task_create','arguments':{'subject':'keep original action'}}}}}
    raw=[{'id':'root','request_root':True,'source_message_ref':'original','source_history_revision':1,
        'business_requirement_id':'root','request_obligations':[origin,task],
        'local_analysis_binding_version':6,'local_analysis_sources':{'orders':old},
        'local_analysis_binding':{'orders':{'filename':'orders.csv','measurements':[]}},
        'business_changes':[{'operation':'replace_source','data':'orders','replacement':replacement,
            'old_identity':old,'new_identity':new,'source_message_ref':'change'}]},
        {'id':'change','request_root':True,'source_message_ref':'change','source_history_revision':2}]
    before=deepcopy(raw)
    projected=_project_request_obligations(deepcopy(raw))[0]
    result,operation=projected['request_obligations']
    assert result['delivery']['scope']=={'datasets':[replacement],'metrics':['amount'],'quantity':'sum'}
    assert projected['local_analysis_sources']=={replacement:new}
    assert set(projected['local_analysis_binding'])=={replacement}
    assert operation==task and raw==before


def test_effective_withdrawal_keeps_the_uncovered_metric_sibling_and_new_independent_request():
    from data_agent.agent.delivery_contracts import normalize_delivery
    from data_agent.agent.request_requirements import _project_request_obligations
    delivery=normalize_delivery({'requirement_id':'root','kind':'measurement','label':'two original sums',
        'scope':{'datasets':['orders'],'metrics':['amount','cost'],'quantity':'sum'}})
    raw=[{'id':'root','request_root':True,'source_message_ref':'original','source_history_revision':1,
        'business_requirement_id':'root','request_obligations':[{'source':{'start':0,'end':20},
            'kind':'result','delivery':delivery}],
        'business_changes':[{'operation':'withdraw','source_message_ref':'change',
            'scope':{'datasets':['orders'],'metrics':['cost'],'quantity':'sum'}}]},
        {'id':'change','request_root':True,'source_message_ref':'change','source_history_revision':2},
        {'id':'independent','request_root':True,'source_message_ref':'later','source_history_revision':3,
         'business_requirement_id':'root','request_obligations':[{'source':{'start':0,'end':20},
             'kind':'result','delivery':deepcopy(delivery)}]}]
    projected=_project_request_obligations(deepcopy(raw))
    assert projected[0]['request_obligations'][0]['delivery']['scope']['metrics']==['amount']
    assert projected[2]['request_obligations']==raw[2]['request_obligations']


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
    assert state.accepted_answers,events
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    retained={row['ref'] for row in answer['render_trace'] if row['kind']=='claim' and row['disposition']=='accepted'}
    assert [(claim['target'].get('statistic'),claim['value']) for claim in answer['source_snapshot']['claims']
            if claim['id'] in retained]==[('rows',12)]
    assert len({claim['id'] for claim in answer['source_snapshot']['claims']}-retained)>=9
    assert len(author.audit_requests)==1 and len(author.authorization_requests)==1
    roots=[r for r in answer['source_snapshot']['requirements'] if r.get('request_root')]
    open_origin,=[o for o in roots[0]['obligation_origins'] if o.get('proposed_delivery',{}).get('kind')=='interpretation']
    assert 'products' not in open_origin
    assert (explanation in answer['body']) is with_explanation
    assert all(o['status']=='answered' for o in answer['requirement_outcomes']) is with_explanation
    if not with_explanation:
        assert '方法与结果解释未核' in answer['body']


def test_typed_only_continuation_retains_current_source_without_copying_its_proposals(engine):
    from data_agent.agent.request_requirements import qualify_continued_measurements, analysis_obligation_sources
    from data_agent.agent.request_context import LOCAL_ANALYSIS_BINDING_VERSION
    loop,_=engine
    identity=loop.context.workspace._publication_data_identity('orders')
    original='补充orders的amount合计。'
    root={'id':'continuation','original_text':original,'source_message_ref':'new-request'}
    binding,proposals=qualify_continued_measurements(loop,root,{'source_data_identities':{'orders':identity}},
        [{'kind':'measurement','scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}}])
    current={**root,'local_analysis_binding_version':LOCAL_ANALYSIS_BINDING_VERSION,
        'local_analysis_sources':binding['source_data_identities'],'local_analysis_binding':binding['bindings'],
        'request_obligations':proposals}
    assert analysis_obligation_sources(current)=={'orders':identity}
    assert binding['bindings']=={'orders':{'filename':'orders','measurements':[]}}
    assert len(proposals)==1 and proposals[0]['delivery']['scope']['metrics']==['amount']
