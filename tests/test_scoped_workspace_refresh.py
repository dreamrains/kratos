"""Guard failures stay closed and recover under the host session grant."""
from tests.support.scope_probe import require_session_scope
import json

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import kernel_request_frame,native_tool_receipt


def test_scope_guard_registry_failure_is_sanitized_and_recovers(engine,monkeypatch):
    from data_agent.llm.client import ToolCall
    from data_agent.tools.registry import registry
    loop,_=engine
    kernel_request_frame(loop,['preview_data'],'仅预览 orders 一行。')
    args={'name':'orders','n':1}
    args={'name':'orders','n':1}
    loop._grant_session_sources()
    require_session_scope(loop,'preview_data',args)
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
