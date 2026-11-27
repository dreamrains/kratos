"""Explicit offline permission oracles; not natural semantic acceptance."""
import json


def is_authorization_request(tools):
    names={(tool.get('function') or tool)['name'] for tool in tools or []}
    return names=={'submit_authorization'}


def authorization_response(request, *, permitted, budget_profile=None, answer_id=None, answer_refs=None, source_refs=None, source_limits=None, history_business_id=None, business_scope=None, sql_connections=(), files=()):
    """Return the actual typed channel; never create a root or grant locally.

    ``all`` is an explicit maximum-permission fixture for other owners' normal
    producer/receipt tests. Consultation/adversarial tests supply ``none`` or
    exact names independently of their intentionally bad main proposal.
    """
    from data_agent.llm.client import Response,ToolCall
    if permitted=='all':
        allowed={row['name'] for row in request['tool_catalog'].values()}
    elif permitted=='none':
        allowed=set()
    elif isinstance(permitted,(tuple,list,set,frozenset)) and all(isinstance(x,str) for x in permitted):
        allowed=set(permitted)
    else:
        raise ValueError('An explicit fixed permission oracle is required')
    operations=sorted({row['execution_domain'] for row in request['tool_catalog'].values() if row['name'] in allowed})
    payload={'business_scope':business_scope if business_scope is not None else {'decision':'allow' if operations else 'deny',
        'businesses':sorted({row['business_id'] for row in request.get('prior_business', ())}) if operations else [],
        'sources':[{'source_ref':source,'operations':operations,'fields':None,'row_scope':None,'allow_derived':True}
                   for source in sorted(set(request['source_identities']) | {
                       row['dataset'] for row in request.get('current_uploads',{}).get('uploads',[])})] if operations else [],
        'operations':operations,
        'parameter_limits':[],
        'method_limits':[] if permitted=='all' else [{'operation':domain,'methods':sorted(row['name'] for row in request['tool_catalog'].values() if row['name'] in allowed and row['execution_domain']==domain)} for domain in operations],
        'files':[{'path':'upload:'+row['upload_id'],'sha256':row['sha256'] if row['sha256'].startswith('sha256:') else 'sha256:'+row['sha256']} for row in request.get('current_uploads',{}).get('uploads',[])] if operations else [],
        'answer_refs':[],
        'output_limits':[]},'reason':'current_request'}
    if answer_id is not None:
        assert business_scope is None, 'Author exact answer_refs in one independent scope'
        payload['business_scope']['decision']='allow'
        payload['business_scope']['answer_refs']=[{'answer_ref':answer_id,'product_refs':None}]
    if answer_refs is not None:
        assert business_scope is None and answer_id is None, 'Author one exact answer scope'
        from copy import deepcopy
        payload['business_scope']['answer_refs']=deepcopy(answer_refs)
        if answer_refs: payload['business_scope']['decision']='allow'
    if sql_connections:
        assert all(isinstance(value,str) and value for value in sql_connections)
        assert business_scope is None, 'Author one explicit scope, without merging competing scope oracles'
        payload['business_scope']['parameter_limits'].append({'tool':'load_sql',
            'parameter':'connection_string','values':list(sql_connections)})
        payload['business_scope']['sources'].extend({'source_ref':ref,'operations':operations,
            'fields':None,'row_scope':None,'allow_derived':True}
            for ref,source in request.get('sql_sources',{}).items()
            if source['connection_string'] in sql_connections)
    if files:
        assert business_scope is None, 'Use the explicitly authored file scope without merging other scope oracles'
        payload['business_scope']['files'].extend(files)
        if operations:
            payload['business_scope']['sources'].extend({'source_ref':file['path'],'operations':operations,
                'fields':None,'row_scope':None,'allow_derived':True} for file in files)
    if source_refs is not None:
        assert business_scope is None, 'Author one explicit source scope'
        selected=set(source_refs)
        payload['business_scope']['sources']=[row for row in payload['business_scope']['sources'] if row['source_ref'] in selected]
    if source_limits is not None:
        assert business_scope is None, 'Author one explicit source scope'
        from copy import deepcopy
        for row in payload['business_scope']['sources']:
            limits=source_limits.get(row['source_ref'],{})
            assert not set(limits)-{'fields','row_scope','allow_derived','operations'}
            row.update(deepcopy(limits))
    if history_business_id is not None:
        payload['history_business_id'] = history_business_id
    if budget_profile is not None:
        if budget_profile not in {'interactive','analysis','deep'}:
            raise ValueError('An explicit original budget profile is required')
        payload['budget_profile']=budget_profile
    return Response(tool_calls=[ToolCall('fixed_authorization','submit_authorization',payload,
        raw_arguments=json.dumps(payload,ensure_ascii=False,indent=2))])



class FixedAuthorizationClient:
    """Explicit producer-kernel test oracle; never an automatic app fallback.

    Callers choose this separate author only to test other owner contracts.
    It cannot answer main or review calls, nor consume their golden replies.
    """
    def __init__(self, *, permitted, business_scope=None, sql_connections=(), files=(), answer_refs=None, source_refs=None, source_limits=None):
        self.permitted=permitted
        self.business_scope=business_scope
        self.answer_refs=answer_refs
        self.source_refs=source_refs
        self.source_limits=source_limits
        self.sql_connections=sql_connections
        self.files=files
        self.requests=[]

    def chat(self,messages,system='',tools=None,**_kwargs):
        from copy import deepcopy
        assert is_authorization_request(tools), 'Kernel oracle only authors independent action authorization'
        request=json.loads(messages[-1]['content'])
        assert request['schema']=='request_execution_authorization.v5'
        self.requests.append(deepcopy(request))
        return authorization_response(request,permitted=self.permitted,business_scope=self.business_scope,
            sql_connections=self.sql_connections,files=self.files,answer_refs=self.answer_refs,source_refs=self.source_refs,source_limits=self.source_limits)


def authorize_existing_request(loop, *, permitted, proposed=(), files=(), sql_connections=(),business_scope=None,answer_refs=None,source_refs=None,source_limits=None):
    """Author the typed front for an already persisted original test request.

    Callers choose exact permissions independently of their tool proposal.
    This helper creates no message, request root, task, source or local grant;
    setup and any controlled producer fault must precede this one real owner call.
    """
    from data_agent.agent.execution_authorization import authorization_needed, authorize_once
    assert authorization_needed(loop), 'The original test request must need its first authorization'
    author = FixedAuthorizationClient(permitted=permitted,files=files,sql_connections=sql_connections,business_scope=business_scope,answer_refs=answer_refs,source_refs=source_refs,source_limits=source_limits)
    auxiliary = loop.auxiliary_llm_client
    try:
        loop.auxiliary_llm_client = author
        authorize_once(loop, proposed=proposed)
    finally:
        loop.auxiliary_llm_client = auxiliary
    assert len(author.requests) == 1
    return author


def assert_typed_source_reads(loop, original, sources, allowed, *, input_allowed=None):
    """Independent scope fixture exercised by real normal-dispatch reads.

    The retained wording is offered verbatim to the sole C14. This is a host
    permission witness; the explicit expected set does not judge its meaning.
    """
    import pandas as pd
    from data_agent.tools.registry import registry
    from tests.support.publication_inputs import persist_original_data
    from tests.test_native_business_contracts import run
    for index,name in enumerate(sources):
        persist_original_data(loop,name,pd.DataFrame({'amount':[index+1,index+2]}))
    actions=[('describe_dataset',{'name':name,'record_count':True,'sum_columns':[]}) for name in sources]
    files=[]
    if input_allowed is not None:
        from data_agent.config import get_config
        path=get_config().project_resolved/'typed-source-input.csv'
        path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'amount\n17\n')
        actions.insert(0,('load_data',{'source':str(path),'name':'typed_new_input'}))
        if input_allowed:files=[path]
    invoked=[];hooks=registry._before_hooks
    registry._before_hooks=[*hooks,lambda name,args:invoked.append((name,args.copy()))]
    before=len(loop.context.analysis_state.tool_receipts)
    try:
        author,result=run(loop,original,actions,authorized_sources=[*allowed,*map(str,files)],authorized_files=files,
            authorization_permissions=('describe_dataset','load_data','tool_search'))
    finally:registry._before_hooks=hooks
    actual={args['name'] for name,args in invoked if name=='describe_dataset'}
    receipts=loop.context.analysis_state.tool_receipts[before:]
    assert actual==set(allowed),result
    if input_allowed is not None:assert sum(name=='load_data' for name,args in invoked)==int(input_allowed),result
    assert {r['arguments']['name'] for r in receipts if r['tool_name']=='describe_dataset'}==set(allowed)
    assert len(author.authorization_requests)==1 and author.authorization_requests[0]['current_request']['text']==original
    if set(sources)-set(allowed):
        assert any(m.get('tool_issue',{}).get('code')=='execution_not_authorized'
            for m in loop.messages if m['role']=='tool')
    return actual


def business_scope(*, datasets=('orders',), operations=('inspection','description'), limits=()):
    return {'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':list(operations),'fields':None,'row_scope':None,'allow_derived':False} for _source_name in list(datasets)],
        'operations':list(operations),
        'parameter_limits':list(limits),
        'files':[],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]}


def authorize_description_request(loop, business_scope):
    from data_agent.llm.client import ToolCall
    from data_agent.agent.execution_authorization import authorize_once
    from tests.support.publication_runtime import kernel_request_frame
    kernel_request_frame(loop,['preview_data','describe_dataset'],
                         '只读取 orders，预览最多十行，并计算真实记录数。')
    author=FixedAuthorizationClient(permitted=('preview_data','describe_dataset'),business_scope=business_scope)
    loop.auxiliary_llm_client=author
    authorize_once(loop,proposed=[ToolCall('first','preview_data',{'name':'orders','n':10})])
    return author
