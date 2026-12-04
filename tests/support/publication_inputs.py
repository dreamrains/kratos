
from data_agent.session.history import committed_answer_refs
from data_agent.llm.client import ToolCall
"""Explicit inputs for publication component tests, never a request interpreter.

These records confer no request root, business, confirmation or execution right.
Normal chains create their records through the production request lifecycle.
"""
from copy import deepcopy
import hashlib

from data_agent.agent.publication.contracts import encode
from data_agent.agent.request_context import ORIGIN


def requirement_fixture(session_id, history, source_ref, original_text, semantic_kind, business_scope, source_start=0, attributes=None):
    end = source_start + len(original_text)
    identity = [session_id, source_ref, source_start, end, semantic_kind]
    return dict(id='rq_' + hashlib.sha256(encode(identity).encode()).hexdigest()[:20],
        original_text=original_text, semantic_kind=semantic_kind, lifecycle_status='active',
        origin=ORIGIN, business_scope=deepcopy(business_scope), source_message_ref=source_ref,
        source_start=source_start, source_end=end, source_history_revision=history.revision,
        source_history_digest=history.sha256, **deepcopy(attributes or {}))


def install_requirement_fixtures(state, records):
    state.answer_requirements.extend(deepcopy(records))
    state.requirement_revision += 1
    return [record['id'] for record in records]
def persist_original_data(loop,name,frame):
    """Install the test author's independent input before native request admission."""
    from tests.support.source_units import external_source_write
    from data_agent.session.workspace import Workspace
    from data_agent.config import get_config
    existing=loop.context.workspace._publication_data_identity(name)
    if existing:
        # A cold restore is intentionally forbidden from replacing live data.
        # Before the first request the test author can construct the owned
        # input namespace; later version changes must enter a new real request.
        assert not loop.messages and not loop.context.analysis_state.tool_receipts and not committed_answer_refs(loop.session_id), 'Use changed_original_data for a subsequent source version'
    external_source_write(loop, name, frame)
    if existing or not loop.messages:
        loop._reset_turn_tracking()
        store=Workspace()
        directory=get_config().sessions_resolved/loop.session_id
        from data_agent.session.workspace_metadata import workspace_metadata_datasets
        import json
        names=workspace_metadata_datasets(json.loads((directory/'workspace_meta.json').read_bytes()))
        for source in names:assert store.restore_persisted_snapshot(loop.session_id,source)
        assert store.restore_persisted_namespace_metadata(loop.session_id)
        loop.context.workspace=store
    else:
        assert loop.context.workspace._restore_persisted_snapshot(name)
        assert loop.context.workspace._restore_persisted_namespace_metadata()
    actual = loop.context.workspace._publication_data_identity(name)
    from data_agent.session.workspace import Workspace
    assert actual['fingerprint'] == Workspace._frame_fingerprint(frame)
    return 'Test original persisted without granting model access.'


def read_original_frame(loop,name):
    """Independent owned disk input for test oracles, never a model read grant."""
    from data_agent.session.workspace import _read_persisted_snapshot
    snapshot=_read_persisted_snapshot(loop.session_id,name)
    assert snapshot is not None,name
    return snapshot[1]


def verified_dispatch_original(loop,receipt):
    """Read the actual immutable dispatch and independently check its raw bytes."""
    import hashlib,json
    from data_agent.config import get_config
    from data_agent.agent.tool_execution import load_execution_binding
    binding=load_execution_binding(loop.context,receipt)
    reference=receipt['execution_binding_ref']
    path=get_config().sessions_resolved/loop.session_id/reference['path']
    raw=path.read_bytes()
    assert reference['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()
    assert json.loads(raw)==binding
    from data_agent.tools.registry import registry
    assert binding['method']==receipt['tool_name']
    assert binding['method_parameters']==registry.get(receipt['tool_name']).effective_arguments(receipt['arguments'])
    assert set(binding['input_data_identities'])<=set(receipt['data_identities'])
    assert all(receipt['data_identities'][n]==identity for n,identity in binding['input_data_identities'].items())
    return binding,{'reference':reference,'path':str(path),'bytes_hex':raw.hex()}


def observed_dispatch_original(context,method,arguments):
    """Observe the existing sealed dispatch before the real producer runs."""
    import hashlib,json
    from data_agent.config import get_config
    from data_agent.agent.request_context import current_request_root
    from data_agent.tools.registry import registry
    from data_agent.session.history import load_canonical_history
    root=current_request_root(context.analysis_state,load_canonical_history(context.session_id).messages)
    assert root is not None
    sources=context.workspace._publication_source_identities()
    candidates=[]
    for path in (get_config().sessions_resolved/context.session_id/'tool_outputs').glob('dispatch_*_detail.json'):
        raw=path.read_bytes();binding=json.loads(raw)
        if (binding.get('method')==method and registry.get(method).effective_arguments(binding.get('method_parameters',{}))==registry.get(method).effective_arguments(arguments)
                and binding.get('request_requirement_id')==root['id']
                and all(sources.get(n)==identity for n,identity in binding.get('input_data_identities',{}).items())):
            candidates.append({'path':str(path),'raw_hex':raw.hex(),'sha256':'sha256:'+hashlib.sha256(raw).hexdigest(),
                'binding':binding})
    assert len(candidates)==1,{'method':method,'arguments':arguments,'root_id':root['id'],'candidates':candidates}
    return candidates[0]


def original_file_grants(directory,names):
    """Exact caller-named fixture bytes; no inferred permission or dispatch."""
    from pathlib import Path
    folder=Path(directory).resolve()
    paths=[(folder/name).resolve() for name in names]
    assert all(path.is_relative_to(folder) and path.is_file() for path in paths)
    return [{'path':str(path),'sha256':'sha256:'+hashlib.sha256(path.read_bytes()).hexdigest()} for path in paths]


def load_original_input(loop,path,name, action='load_data',original=None,fmt='',context=''):
    """Explicit file fixture through the original request/C14/input transaction.

    The test author chooses the original file and alias, independently of a
    main response. This is not an SDK fallback or a new production permission.
    The request text names that exact file, which is the same host-named local
    source rule production ``/data`` uses; the model never widens it.
    """
    from pathlib import Path
    import hashlib
    from data_agent.llm.client import ToolCall
    from data_agent.agent.request_context import ensure_request_root, stage_local_sources
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    source=Path(path).resolve();raw=source.read_bytes()
    args={'source':str(source),'name':name}
    if fmt:args['fmt']=fmt
    if context:args['context']=context
    stage_local_sources(loop,[str(source)])
    native_operation_request(loop,original or f'载入原测试文件 {source.name}，保存为 {name}。',[action])
    ensure_request_root(loop)
    author = loop.auxiliary_llm_client or loop.client
    rid,result=native_tool_receipt(loop,'registry',action,args)
    assert source.read_bytes()==raw
    return rid,result


def load_original_text(loop,path,name='main',**options):
    """Current component load result; require its real successful receipt."""
    import json
    receipt,result=load_original_input(loop,path,name,**options)
    assert receipt,result
    return json.dumps(result,ensure_ascii=False)


def interpret_original_frames(loop, frames, target):
    """Explicit test-owned inputs and selected peers through the current owner.

    The author supplies the entire input set. This adapter reads no main
    state to choose expected relationships and grants no unlisted dataset.
    """
    from data_agent.tools.registry import registry
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    assert target in frames and frames
    for name,frame in frames.items():persist_original_data(loop,name,frame)
    native_operation_request(loop,'仅解释明确选定的 '+', '.join(frames)+'，核 '+target+' 的候选角色、粒度及真实共享列；线索不确认关联键或方法就绪。',['interpret_dataset'])
    domain=registry.get('interpret_dataset').execution_domain
    author = loop.auxiliary_llm_client or loop.client
    receipt,result=native_tool_receipt(loop,'registry','interpret_dataset',{'name':target},result_kind='tool')
    return result


def input_original_result(loop,tool,arguments, before_execute=None):
    """Original controlled input proposal through one C14 and actual dispatch.

    The request text names this exact file/database, which is the same
    host-named local source rule production ``/data`` uses. The model cannot
    widen it, and a path the request does not name is not granted here.
    """
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    import hashlib
    import json
    from pathlib import Path
    from data_agent.llm.client import ToolCall
    from data_agent.agent.request_context import ensure_request_root,stage_local_sources
    from data_agent.tools.registry import registry,ToolResult
    named=[]
    if tool=='load_sql':
        import sqlalchemy
        url=sqlalchemy.engine.make_url(str(arguments.get('connection_string','')))
        if url.get_backend_name()=='sqlite' and url.database not in (None,'',':memory:'):
            named=[url.database]
    elif isinstance(arguments.get('source'),str) and not arguments['source'].startswith('upload:'):
        path=Path(arguments['source']).resolve()
        if path.is_file():named=[str(path)]
    if named:stage_local_sources(loop,named)
    native_operation_request(loop,'按当前给定来源与参数执行'+tool+'，保留既有对象、原值及失败原子性。',[tool])
    ensure_request_root(loop)
    route='automatic' if registry.get(tool).argument_errors(arguments) else 'registry'
    _,result=native_tool_receipt(loop,route,tool,arguments,result_kind='tool',before_execute=before_execute)
    return result if isinstance(result,ToolResult) else ToolResult(summary=json.dumps(result,ensure_ascii=False),data=result)



def append_canonical_inputs(session_id, messages):
    """An independent writer uses the same revision/hash CAS as normal history."""
    from data_agent.session.history import load_canonical_history, save_session

    original = load_canonical_history(session_id)
    save_session([*original.messages, *messages], session_id,
                 expected_history_revision=original.revision, expected_history_sha256=original.sha256)
