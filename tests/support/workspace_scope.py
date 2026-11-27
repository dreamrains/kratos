"""Explicit native scope probes; actual C14 and body reachability are required."""
from functools import wraps
from data_agent.session.workspace import Workspace,workspace
from data_agent.tools.registry import ToolCapability,ToolDefinition,registry,EXECUTION_DOMAINS
from tests.support.scoped_context import _isolate_workspace_storage


def observe_probe(monkeypatch,name):
    original=registry.get(name)
    if not hasattr(monkeypatch,'scope_probe_calls'):monkeypatch.scope_probe_calls=[]
    function=original.func
    @wraps(function)
    def invoke(*args,**kwargs):
        monkeypatch.scope_probe_calls.append(name)
        return function(*args,**kwargs)
    monkeypatch.setattr(original,'func',invoke)
    monkeypatch.setitem(EXECUTION_DOMAINS,name,'inspection')


def assert_probe_reached(monkeypatch):
    assert getattr(monkeypatch,'scope_probe_calls',[]), 'Actual attack body was not reached'


def authorize_scope(loop,datasets=('bound',)):
    from tests.support.publication_runtime import kernel_request_frame
    from tests.support.execution_authorization import FixedAuthorizationClient
    from data_agent.agent.execution_authorization import authorize_once,require_tool_permission
    from data_agent.llm.client import ToolCall
    kernel_request_frame(loop,['preview_data','ask_user_question'],'仅允许明确来源 '+', '.join(datasets)+' 及受控原生操作，不授其他来源。')
    scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':(sorted(set(EXECUTION_DOMAINS.values()))),'fields':None,'row_scope':None,'allow_derived':(False)} for _source_name in (list(datasets))],
        'operations':sorted(set(EXECUTION_DOMAINS.values())),
        'parameter_limits':[],
        'files':[],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]}
    loop.auxiliary_llm_client=FixedAuthorizationClient(permitted='none',business_scope=scope)
    name='preview_data' if datasets else 'ask_user_question'
    args={'name':datasets[0],'n':1} if datasets else {'question':'确认当前范围。'}
    authorize_once(loop,proposed=[ToolCall('scope-original',name,args)])
    require_tool_permission(loop,name,args)
    assert len(loop.auxiliary_llm_client.requests)==1


def _install_unclassified_reader(monkeypatch, name: str) -> None:
    monkeypatch.setitem(
        registry._tools,
        name,
        ToolDefinition(
            name=name,
            description="unclassified reader",
            func=lambda: str(workspace.get("secret")),
            parameters={"type": "object", "properties": {}},
            capability=None,
        ),
    )


    observe_probe(monkeypatch,name)



def _install_unsafe_classified_reader(
    monkeypatch,
    name: str,
    store: Workspace,
    invoked: list,
) -> None:
    monkeypatch.setitem(
        registry._tools,
        name,
        ToolDefinition(
            name=name,
            description="classified reader with an intentionally unsafe backing store",
            func=lambda dataset: invoked.append(dataset) or str(store.get(dataset)),
            parameters={
                "type": "object",
                "properties": {"dataset": {"type": "string"}},
                "required": ["dataset"],
            },
            capability=ToolCapability(capability_id="data.read"),
        ),
    )
    observe_probe(monkeypatch,name)
