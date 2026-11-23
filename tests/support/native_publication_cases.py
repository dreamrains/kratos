"""Shared authored obligations, operation effects, and receipt observations."""

import json



def _save_native_case_observation(tmp_path,loop,name,**observations):
    # Test-local raw observations, not a production cache or completion ledger.
    folder=tmp_path/'native_publication_observations';folder.mkdir(exist_ok=True)
    with (folder/(name+'.json')).open('x',encoding='utf-8') as stream:
        json.dump({'session_id':loop.session_id,**observations},stream,ensure_ascii=False,indent=2)
        stream.write('\n')


def _s1_register(loop, content, specs):
    # Unit method setup with independently authored obligations on a real root.
    from tests.support.publication_runtime import declare_review_original,native_operation_request
    from data_agent.tools.data_io import _record_trust_workflow
    # Persist only the previously explicit component read scope before reset.
    if loop.context.workspace_scope and loop.context.workspace_scope.phase=='execution':
        for name in loop.context.workspace.list_datasets():loop.context.workspace.persist_dataset(loop.session_id,name)
        loop.context.workspace.save_meta(loop.session_id)
    root=native_operation_request(loop,content,[])
    state=loop.context.analysis_state
    datasets=sorted({n for s in specs for n in s.get("scope",{}).get("datasets",[])})
    purposes=list(dict.fromkeys(s['kind'] for s in specs if s['kind'] in {'knowledge','interpretation','limitation','conditional_action'}))
    root['purposes']=purposes
    ids=[root['id']]
    declare_review_original(loop,original=content,proposals=specs)
    from tests.support.publication_inputs import read_original_frame
    for dataset in datasets:
        _record_trust_workflow(session_id=loop.session_id,state=state,dataset=dataset,df=read_original_frame(loop,dataset),applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path="")
    from tests.support.plan_inputs import declare_goal_deliveries
    declarations=declare_goal_deliveries(loop,[(ids[0],spec['kind'],spec.get('scope',{})) for spec in specs
        if spec['kind'] not in {'knowledge','interpretation','limitation','conditional_action'}])
    loop.context.turn_requirement_ids=ids
    loop._auto_save()
    return {'requirement_ids':ids,'deliveries':declarations,'original_text':content}


def _operation_spec(tool,args,datasets=()):
    return {"kind":"operation","scope":{"datasets":list(datasets),"operation":{"action":tool,"arguments":args}}} if datasets else {"kind":"operation","scope":{"operation":{"action":tool,"arguments":args}}}


def card_method_part(method_text):
    """Authored method constants use the existing illustration contract."""
    daily='日均付费金额=支付额/最大与最小支付日期相差天数加1（含首尾）'
    bands='金额区间分布=按[0,20)、[20,40)统计支付记录数'
    prefix,found,remainder=method_text.partition(daily)
    middle,found_bands,suffix=remainder.partition(bands)
    assert found==daily and found_bands==bands
    return {'purpose':'knowledge','runs':[
        {'text':prefix},
        {'example':{'label':'日均付费金额=','constants':{'inclusive':1},'runs':[
            {'text':'日均付费金额=支付额/最大与最小支付日期相差天数加'},
            {'constant':'inclusive'},{'text':'（含首尾）'}]}},
        {'text':middle},
        {'example':{'label':'金额区间分布=','constants':{'lower':0,'middle':20,'upper':40},'runs':[
            {'text':'金额区间分布=按['},{'constant':'lower'},{'text':','},{'constant':'middle'},
            {'text':')、['},{'constant':'middle'},{'text':','},{'constant':'upper'},{'text':')统计支付记录数'}]}},
        {'text':suffix}]}


def declared_product_ids(host, kind='claim'):
    """Exact products of independently authored duties, without host promotion."""
    selected = {ref for requirement in host['requirements']
                for origin in requirement.get('obligation_origins', ()) for ref in origin.get('products', ())}
    key = {'claim':'claims','artifact':'artifacts','effect':'effects'}[kind]
    return selected.intersection(product['id'] for product in host[key])


def declared_delivery_gaps(loop):
    """Inspect each original declaration's real gap before semantic review."""
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.publication.deliveries import project_deliveries
    state = loop.context.analysis_state
    claims, artifacts, gaps, _, effects = collect_products(state, loop.session_id)
    _, projection = project_deliveries(state.answer_requirements, claims, artifacts,
        effects=effects, product_gaps=gaps, state=state)
    declarations = [origin['delivery'] for requirement in state.answer_requirements
                    if requirement.get('request_root') and requirement.get('lifecycle_status') == 'active'
                    for origin in requirement.get('request_obligations', ())]
    assert declarations, 'The test must predeclare its independent original duty.'
    return [projection[delivery['id']]['gap'] for delivery in declarations if projection[delivery['id']]['gap']]
