"""Scoped disclosures, truthful progress and historical receipt reconstruction."""
from tests.support.publication_runtime import declare_review_original
from copy import deepcopy
from tests.test_trusted_publication_semantics import engine
from tests.test_n2_publication_simplification import ReceiptAuthor
from tests.test_n2_request_delivery import RemainingReview


def test_common_disclosure_keeps_each_source_unit_and_specific_limit():
    from data_agent.agent.publication.renderer import Renderer
    claims=[]
    for i,unit in [(1,'元'),(2,'条')]:
        claims.append({'id':str(i),'label':'原统计量','value':i,'unit':unit,
            'scope':{'dataset':'source'+str(i),'population':'各自原范围','time_scope':'','grain':'原粒度'},
            'target':{'tool':'describe_dataset'},'basis_refs':[{'receipt_id':str(i),'result_path':['value']}],
            'limitations':['共同观测边界。','仅来源'+str(i)+'适用的限制。']})
    before=deepcopy(claims);r=Renderer();r.bind_products(claims)
    for c in claims:r.add_claim(c,context=claims,part_id=c['id'],ref=c['id'],requirement_ids=['root'])
    assert r.body.count('共同观测边界。')==1
    assert 'source1' in r.body and 'source2' in r.body and '元' in r.body and '条' in r.body
    assert r.body.count('仅来源1适用的限制。')==r.body.count('仅来源2适用的限制。')==1
    assert claims==before
    limit,=[t for t in r.trace if t['kind']=='limitation']
    assert [s['dataset'] for s in limit['limitation_scope']['scopes']]==['source1','source2']


def test_tool_progress_precedes_real_dispatch_and_each_pair_remains_unique(engine,monkeypatch):
    from tests.test_native_business_contracts import seed
    loop,_=engine;seed(loop)
    main=ReceiptAuthor([('start_analysis',{'datasets':['orders']}),('describe_dataset',{'name':'orders','record_count':True})],
        lambda row:row.get('target',{}).get('statistic')=='rows', authorization_permissions='all')
    loop.client,loop.auxiliary_llm_client=main,RemainingReview(authorization_permissions='all')
    original=loop._invoke_tool;observed=set();invoked=[]
    def invoke(call,*a,**kw):
        assert call.id in observed
        invoked.append(call.id)
        return original(call,*a,**kw)
    monkeypatch.setattr(loop,'_invoke_tool',invoke)
    events=[]
    loop.auxiliary_llm_client.review_originals.add('报告orders记录数。')
    declare_review_original(loop,original='报告orders记录数。')
    for event in loop.stream_turn('报告orders记录数。'):
        events.append(event)
        if event['type']=='tool_call':
            assert event['progress_label'] and event['tool_call_id'] not in observed
            observed.add(event['tool_call_id'])
    assert invoked and all(sum(e['type']=='tool_result' and e['tool_call_id']==cid for e in events)==1 for cid in invoked)
    assert not main.errors and loop._accepted_answer


def test_old_seal_rebuilds_original_proof_without_reexecuting_tool(engine,monkeypatch):
    from tests.test_native_business_contracts import seed
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication import products,native
    loop,_=engine;seed(loop)
    main=ReceiptAuthor([('start_analysis',{'datasets':['orders']}),('describe_dataset',{'name':'orders','record_count':True})],
        lambda row:row.get('target',{}).get('statistic')=='rows', authorization_permissions='all')
    loop.client,loop.auxiliary_llm_client=main,RemainingReview(authorization_permissions='all')
    loop.auxiliary_llm_client.review_originals.add('报告orders记录数。')
    declare_review_original(loop,original='报告orders记录数。')
    loop.run_turn_structured('报告orders记录数。')
    state=loop.context.analysis_state
    receipt,=[r for r in state.tool_receipts if r['tool_name']=='describe_dataset']
    assert receipt.get('product_ref')
    before=deepcopy(state.tool_receipts)
    with use_agent_context(loop.context):
        expected=products.read_products(state,receipt)
        monkeypatch.setattr(products,'_implementation',lambda:'different-verifier')
        original = native._native_products
        rebuilt = []

        def verify(context, actual, result, binding, **kwargs):
            rebuilt.append(actual['id'])
            return original(context, actual, result, binding, **kwargs)

        monkeypatch.setattr(native, '_native_products', verify)
        assert products.read_products(state, receipt) == expected
    assert rebuilt == [receipt['id']] and state.tool_receipts == before


def test_long_reason_is_preserved_in_actual_saved_answer(engine):
    import json
    from tests.test_native_business_contracts import seed
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import Response
    loop,_=engine;seed(loop)
    reason='本次原问与所选实际产品、来源和边界均已核对。'*300
    class LongReview(RemainingReview):
        def chat(self,messages,system='',**kw):
            response=super().chat(messages,system=system,**kw)
            if system==INSTRUCTIONS:
                body=json.loads(response.text)
                for row in body['decisions'].values():row['reason']=reason
                return Response(text=json.dumps(body,ensure_ascii=False))
            return response
    loop.client=ReceiptAuthor([('start_analysis',{'datasets':['orders']}),('describe_dataset',{'name':'orders','record_count':True})],
        lambda row:row.get('target',{}).get('statistic')=='rows', authorization_permissions='all')
    loop.auxiliary_llm_client=LongReview(authorization_permissions='all')
    loop.auxiliary_llm_client.review_originals.add('报告orders记录数。')
    declare_review_original(loop,original='报告orders记录数。')
    loop.run_turn_structured('报告orders记录数。')
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    assert any(t['kind']=='request' and t['reason']==reason for t in answer['render_trace'])


def test_progress_recovery_is_bound_to_current_running_turn(engine):
    from data_agent.web.run_state import RunStates
    loop,_=engine;runs=RunStates();sid=loop.session_id
    runs.begin(sid,'current')
    runs.progress(sid,'other','错误归属')
    assert 'progress_message' not in runs.snapshot(sid)
    runs.progress(sid,'current','已处理：时段比较；正在整理结果。')
    assert runs.snapshot(sid)['progress_message']=='已处理：时段比较；正在整理结果。'
    runs.request_stop(sid, 'current', lambda: None)
    runs.progress(sid,'current','迟到进度')
    assert runs.snapshot(sid)['status']=='cancelling' and runs.snapshot(sid)['progress_message']!='迟到进度'
    runs.finish(sid,'current','cancelled')
    runs.progress(sid,'current','不能复活')
    assert runs.snapshot(sid)['status']=='cancelled' and 'progress_message' not in runs.snapshot(sid)


def test_partial_replacement_invalidates_only_its_actual_dependent_members():
    from data_agent.agent.publication.continuation_view import partial_delivery_refs
    from data_agent.agent.publication.contracts import digest,encode
    requirement={'id':'r','text':'原任务','source_request':'原任务','source_turn':'old','request_root':True,
        'withdrawn':False,'claim_ids':[],'artifact_ids':[],'open_purposes':[],'gap':None,
        'business_context':{'owner_id':'r','original_request':'原任务','source_data_identities':{'a':'old','b':'same'}}}
    current=deepcopy(requirement);current['business_context']['source_data_identities']['a']='new'
    current['business_context']['source_changes']=['a']
    old_claims=[{'id':'a','value':1},{'id':'b','value':2}]
    host={'requirements':[current,{'id':'new','request_root':True,'source_turn':'now','withdrawn':False,
        'business_context':{'owner_id':'r'}}],'claims':[{'id':'a','value':999},old_claims[1]],'artifacts':[],'effects':[]}
    baseline={'answer_id':'exact','requirements':[requirement],'requirement_outcomes':[{
        'requirement_id':'r','source_turn':'old','status':'partial','reason':'原来源 A 的必要交付尚未完成。'}],
        'published_products':[{'kind':'claim','ref':c['id'],'requirement_ids':['r'],'product_sha256':digest(encode(c))} for c in old_claims]}
    carried=partial_delivery_refs(host,'now',[baseline])
    original, = carried['r']
    assert original['products']=={'claim':['b'],'artifact':[],'effect':[]}
    # Current carry records retain exact members, never inherit the old
    # aggregate verdict as a new coverage decision. The original stays partial.
    assert 'outcome' not in original
    assert baseline['requirement_outcomes'][0] == {
        'requirement_id': 'r', 'source_turn': 'old', 'status': 'partial',
        'reason': '原来源 A 的必要交付尚未完成。'}
    host['requirements'][0]['text']='已修改的业务义务'
    assert partial_delivery_refs(host,'now',[baseline])=={}
