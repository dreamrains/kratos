from tests.support.audit_return import submitted_text_part
"""Source-backed fixtures shared by publication synthesis and native curve tests."""
from data_agent.agent.publication.snapshots import freeze_host_snapshot

import json
from tests.support.publication_inputs import persist_original_data

from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA, encode

from tests.support.plan_inputs import comparison_goal_deliveries
from data_agent.agent.publication.service import PublicationService
from tests.support.component_drafts import compose_component
from tests.test_trusted_publication_runtime import draft as _v2_draft, request as _v2_request
from tests.test_trusted_publication_semantics import execute as _v2_execute


def _v2_compare_args():
    return {"name":"orders","date_col":"day","metrics":"amount","period_a":"2026-09-01~2026-09-06","period_b":"2026-09-07~2026-09-12"}


def _host_answer(host,payload=None,*,auditor=None,delivery_projection=None):
    document=payload if payload is not None else json.loads(_v2_draft(host))
    return compose_component(PublicationService(host,auditor=auditor,delivery_projection=delivery_projection),sections=document['sections']).as_dict()


def _claim_override(loop,host,**fields):
    """Attempt the original forbidden value/unit write at today's author entry."""
    from copy import deepcopy
    import pytest
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.llm.client import Response,ToolCall
    before=deepcopy(loop.context.analysis_state.tool_receipts)
    original=host.as_dict()
    runtime.publication_prompt(loop)
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    proposal={'content':[],'products':[],**fields}
    response=Response(tool_calls=[ToolCall('forbidden_fact_override','submit_answer',proposal)]);response.request_frame=frame
    with pytest.raises(ContractError) as rejected:prepare_terminal_draft(loop,response)
    assert rejected.value.code=='typed_terminal_schema' and rejected.value.path==[next(iter(fields))]
    assert response.tool_calls[0].arguments==proposal
    assert host.as_dict()==original and loop.context.analysis_state.tool_receipts==before
    return rejected.value


def _python_result(engine,data,*,content='解释原计算范围',code=None,dataset='original'):
    import pandas as pd
    loop,cfg=engine
    nested=any(isinstance(value,(dict,list)) for value in data.values())
    cells={}
    def source_expression(value):
        if isinstance(value,dict):return '{'+','.join(repr(k)+':'+source_expression(v) for k,v in value.items())+'}'
        if isinstance(value,list):return '['+','.join(source_expression(v) for v in value)+']'
        key='cell_'+str(len(cells));cells[key]=[value]
        return 'df['+repr(key)+'].iloc[0]'
    expression=source_expression(data) if nested else None
    frame=pd.DataFrame(cells) if nested else pd.DataFrame({key:[value] for key,value in data.items()})
    persist_original_data(loop,dataset,frame)
    purpose='original business output'
    _v2_request(loop,content,{'kind': 'table', 'scope': {'datasets': [dataset]}})
    original_code=code or (f"df=get_dataset({dataset!r}); result="+expression if nested else f"df=get_dataset({dataset!r}); result=df.to_dict('records')[0]")
    # Fixed external review inputs are authored from the independent original,
    # before execution. No expected value is copied from a tool response.
    loop.auxiliary_llm_client.review_execution_data.update((encode(data),encode({'published':data})))
    # One explicitly typed whole table retains the original values, including
    # strings/unknown cells. It grants execution proof, not method completion.
    _v2_execute(loop,'run_python',{'code':original_code+"\nresult={'published':result}",
        'inputs':[dataset],'outputs':[{'key':'published','kind':'table'}],'purpose':purpose})

    return loop,cfg


def _open_answer(host,text,disposition,*,claim_refs=None,runs=None,expect_error=None,requirement_id=None):
    # A fixed located response tests one-call dispatch and partial publication;
    # it makes no assertion that a natural auditor chooses this disposition.
    calls=[]
    requirements=host.as_dict()['requirements']
    request=next(r for r in requirements if r['id']==requirement_id) if requirement_id else requirements[0]
    for item in requirements:item['open_purposes']=['interpretation']
    from data_agent.agent.publication.contracts import HostSnapshot
    source=host.as_dict();source['requirements']=requirements
    source.pop('schema',None)
    scoped=freeze_host_snapshot(**source)
    refs=claim_refs if claim_refs is not None else request['claim_ids']
    raw={'schema':CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':[request['id']],'parts':[{'kind':'text','purpose':'interpretation','text':text,'claim_refs':refs}]}]}
    if runs is not None:
        from data_agent.agent.publication.answer_references import build_reference_catalog,compile_runs
        rendered=compile_runs(runs,build_reference_catalog(host.as_dict()['claims'],requirements=requirements))
        assert rendered['text']==text, 'Primary author must preserve the independent original prose.'
        part=raw['sections'][0]['parts'][0]
        part.pop('text');part['runs']=runs
    def audit(payload):
        calls.append(payload)
        from tests.support.audit_return import bind,document
        decisions=[{'part_id':p['part_id'],'disposition':disposition,'reason':'原独立语义案例的冻结局部裁决','evidence_refs':p.get('support_refs') or p['requirement_ids']} for p in payload['parts']]
        for part,row in zip(payload['parts'],decisions):
            if part.get('request_root'):
                row.update(disposition='reject',obligation_checks=[{'source':{'start':0,'end':len(part['text'])},
                    'kind':'result','outcome':'missing','support_refs':[],
                    'reason':'Exploratory execution alone does not validate the original business method.'}])
        return bind(payload,document(payload,decisions))
    answer=compose_component(PublicationService(scoped,auditor=audit),sections=raw['sections']).as_dict()
    assert answer['source_snapshot']['claims']==host.as_dict()['claims']
    assert len(calls)==1
    if expect_error=='unbound_text_quantity':
        assert not [part for part in calls[0]['parts'] if part['kind']=='text']
        assert text not in answer['body']
        assert any(issue['code']==expect_error and issue['part_id']=='s0p0' for issue in answer['issues']),answer['issues']
    else:
        assert submitted_text_part(calls[0])['claim_refs']==refs
    expected=[{k:c[k] for k in ('id','label','value','unit','scope','limitations','target','derivation') if k in c} for c in host.as_dict()['claims'] if c['id'] in set(refs) | {cid for req in requirements if not req['withdrawn'] for cid in req['claim_ids']+req.get('context_claim_ids',[])}]
    assert [{k:c[k] for k in ('id','label','value','unit','scope','limitations','target','derivation') if k in c} for c in calls[0]['claims']]==expected
    if expect_error=='unbound_text_quantity':
        pass  # The invalid draft text never becomes a semantic review slot.
    elif expect_error is None:
        assert answer['audit_status']=='reviewed', answer['issues']
    else:
        assert answer['audit_status']!='reviewed' and any(issue['code']==expect_error for issue in answer['issues'])
    return answer,calls


def _curve_input(days=7):
    import pandas as pd
    values=[round(.5*day**(-.4),4) for day in range(1,days+1)]
    return pd.DataFrame({'day':range(1,days+1),'retention':values})


def _curve_actual(engine,*,name='渠道 A',days=7,scenarios=True):
    loop,cfg=engine
    persist_original_data(loop,name,_curve_input(days))
    _v2_request(loop,'解释 '+name+' D1 至 D'+str(days)+' 的原观测及 D30 边界',[{'kind':k,'scope':{'datasets':[name],**({'quantity':'value'} if k=='measurement' else {})}} for k in ['series','fit','measurement']+(['scenario'] if scenarios else [])],purposes=['interpretation'])
    args={'name':name,'x_col':'day','y_col':'retention'}
    if scenarios:args['scenario_points']=[30]
    rid,result=_v2_execute(loop,'curve_fitting',args)
    assert rid,result
    return loop,cfg,rid,result


def _calendar_comparison(engine,dates):
    import pandas as pd
    loop,cfg=engine;a0,a1,b0,b1=dates
    persist_original_data(loop,'calendar',pd.DataFrame({'day':pd.to_datetime([a0,b0]),'revenue':[10,11]}))
    _v2_request(loop,'解释两期范围及10%变化',comparison_goal_deliveries('calendar',['revenue'],a0+'~'+a1,b0+'~'+b1),kind="result",purposes=["interpretation"])
    _v2_execute(loop,'compare_periods',{'name':'calendar','date_col':'day','metrics':'revenue','period_a':a0+'~'+a1,'period_b':b0+'~'+b1})
    return loop,cfg


def _period_percent_run(host,text):
    from data_agent.agent.publication.answer_references import build_reference_catalog
    from tests.support.primary_text import exact_ref,replace_spans
    claim,=[c for c in host.as_dict()['claims'] if c['target']['tool']=='compare_periods'
        and c['basis_refs'][0]['result_path']==['metrics','revenue','change_pct']]
    assert claim['value']==10 and claim['unit']=='percent'
    ref=exact_ref(build_reference_catalog(host.as_dict()['claims']),claim['id'],[])
    assert text.count('10%')==1;start=text.index('10%')
    return replace_spans(text,[(start,start+3,{'ref':ref,'display':{'style':'percent','decimals':0}})])
