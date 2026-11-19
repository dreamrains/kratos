"""Shared setup for native publication plans, operation effects, and receipt observations."""

import json

from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA


def _save_native_case_observation(tmp_path,loop,name,**observations):
    # Test-local raw observations, not a production cache or completion ledger.
    folder=tmp_path/'native_publication_observations';folder.mkdir(exist_ok=True)
    with (folder/(name+'.json')).open('x',encoding='utf-8') as stream:
        json.dump({'session_id':loop.session_id,**observations},stream,ensure_ascii=False,indent=2)
        stream.write('\n')


def _s1_register(loop, content, specs, *, dependencies=False):
    # Unit plan/algorithm setup, not a model/public-entry acceptance fixture.
    from data_agent.session.history import save_session,load_canonical_history
    from tests.support.publication_inputs import requirement_fixture, install_requirement_fixtures
    from data_agent.tools.data_io import _record_trust_workflow
    from data_agent.tools.registry import registry
    state=loop.context.analysis_state
    request_id='s1_original_'+str(len(loop.messages))
    loop.messages.append({"role":"user","content":content,"request_id":request_id})
    save_session(loop.messages,loop.session_id,extra_meta={"publication_schema":CURRENT_ANSWER_SCHEMA},merge_protect=False)
    loop._last_jsonl_idx=len(loop.messages)
    datasets=sorted({n for s in specs for n in s.get("scope",{}).get("datasets",[])})
    purposes=list(dict.fromkeys(s['kind'] for s in specs if s['kind'] in {'knowledge','interpretation','limitation','conditional_action'}))
    ids=install_requirement_fixtures(state,[requirement_fixture(loop.session_id,load_canonical_history(loop.session_id),request_id,content,
        semantic_kind='result',business_scope={'datasets':datasets} if datasets else {},attributes={'purposes':purposes} if purposes else {})])
    for dataset in datasets:
        _record_trust_workflow(session_id=loop.session_id,state=state,dataset=dataset,df=loop.context.workspace.get(dataset),applied=[],needs_confirm=[],quality={},interpretation_data={},detail_path="")
    declarations=[dict(s,requirement_id=ids[0],label="Required product "+str(i)) for i,s in enumerate(specs) if s["kind"] not in {"knowledge","interpretation","limitation","conditional_action"}]
    groups=[declarations[:-1],declarations[-1:]] if dependencies else [declarations]
    steps=[{"step_id":"s1_"+str(i),"goal":"Produce declared result","expected_output":"Declared business product","evidence_requirements":["native_receipt"],"dataset_inputs":sorted({n for d in group for n in d.get("scope",{}).get("datasets",[])}),"required_deliveries":group,**({"required_evidence_step_ids":["s1_0"]} if i else {})} for i,group in enumerate(groups)]
    # Algorithm/proof fixture already owns canonical requirements and records;
    # use their original internal plan owner. The new public main proposal is
    # exercised separately through actual SDK/App tests, not a revived v2 API.
    from data_agent.tools.analysis_flow import commit_analysis_plan
    result=commit_analysis_plan({"contract_version":"stage3c0b.v2","requirement_revision":state.requirement_revision,"goal":content,"method_plan":steps,"visualization_strategy":[]})
    assert result['plan']['id'] and result['workflow']['task_ids'],result
    loop.context.turn_requirement_ids=ids
    loop._auto_save()  # Real persisted input identity before receipt sealing and dependent-step reconciliation.
    return result['plan']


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
