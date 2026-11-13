"""Explicit offline permission oracles; not natural semantic acceptance."""
import json


def is_authorization_request(tools):
    names={(tool.get('function') or tool)['name'] for tool in tools or []}
    return names=={'submit_authorization'}


def authorization_response(request, *, permitted, budget_profile=None, history_answer_id=None, history_business_id=None):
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
    payload={'allowed_slots':[slot for slot,row in request['tool_catalog'].items() if row['name'] in allowed],
             'reason':('current_request' if 'reason_sources' in request else
                       'Frozen original-input permission oracle; natural authorization quality remains unassessed.')}
    if history_answer_id is not None:
        payload['history_answer_id'] = history_answer_id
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
    def __init__(self, *, permitted):
        self.permitted=permitted
        self.requests=[]

    def chat(self,messages,system='',tools=None,**_kwargs):
        from copy import deepcopy
        assert is_authorization_request(tools), 'Kernel oracle only authors independent action authorization'
        request=json.loads(messages[-1]['content'])
        assert request['schema']=='request_execution_authorization.v3'
        self.requests.append(deepcopy(request))
        return authorization_response(request,permitted=self.permitted)


def authorize_existing_request(loop, *, permitted, proposed=()):
    """Author the typed front for an already persisted original test request.

    Callers choose exact permissions independently of their tool proposal.
    This helper creates no message, request root, task, source or local grant;
    setup and any controlled producer fault must precede this one real owner call.
    """
    from data_agent.agent.execution_authorization import authorization_needed, authorize_once
    assert authorization_needed(loop), 'The original test request must need its first authorization'
    author = FixedAuthorizationClient(permitted=permitted)
    auxiliary = loop.auxiliary_llm_client
    try:
        loop.auxiliary_llm_client = author
        authorize_once(loop, proposed=proposed)
    finally:
        loop.auxiliary_llm_client = auxiliary
    assert len(author.requests) == 1
    return author
