"""Guard failures stay closed and recover under the same actual C14 scope."""
import json

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import kernel_request_frame,native_tool_receipt
from tests.support.execution_authorization import FixedAuthorizationClient


def test_scope_guard_registry_failure_is_sanitized_and_recovers(engine,monkeypatch):
    from data_agent.agent.execution_authorization import authorize_once,require_tool_permission
    from data_agent.llm.client import ToolCall
    from data_agent.tools.registry import registry
    loop,_=engine
    kernel_request_frame(loop,['preview_data'],'仅预览 orders 一行。')
    permission={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':['inspection'],'fields':None,'row_scope':None,'allow_derived':False} for _source_name in ['orders']],
        'operations':['inspection'],
        'parameter_limits':[{'tool':'preview_data','parameter':'n','maximum':1}],
        'files':[],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]}
    author=FixedAuthorizationClient(permitted='all',business_scope=permission)
    loop.auxiliary_llm_client=author
    args={'name':'orders','n':1}
    authorize_once(loop,proposed=[ToolCall('first','preview_data',args)])
    require_tool_permission(loop,'preview_data',args)
    get=registry.get
    lookups=[]
    def failed(name):
        lookups.append(name)
        raise RuntimeError('sensitive registry detail 9876')
    monkeypatch.setattr(registry,'get',failed)
    error=json.loads(loop._current_execution_scope_guard('preview_data',args))
    assert lookups and not loop.context.analysis_state.tool_receipts
    assert error=={'error':'Workspace scope guard failed.','error_type':'workspace_scope_guard_error'}
    assert '9876' not in json.dumps(error)
    monkeypatch.setattr(registry,'get',get)
    assert loop._current_execution_scope_guard('preview_data',args)==''
    rid,result=native_tool_receipt(loop,'automatic','preview_data',args)
    assert rid and len(result['data'])==1 and result['observation']['source_rows']==12,result
    assert loop.context.workspace_scope.phase=='execution'
    assert len(author.requests)==1
