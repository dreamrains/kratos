"""Observe host proof assertions separately from the actual SDK review view."""
import data_agent.agent.publication.review_contract as _owner_data_agent_agent_publication_review_contract
from contextlib import contextmanager
from unittest.mock import patch


@contextmanager
def observe_review(client):
    dynamic=callable(client) and not hasattr(client,'chat')
    if not dynamic and getattr(client,'observe_host_review',None) is None:
        yield
        return
    from data_agent.agent.publication.service import PublicationService
    from data_agent.agent.publication import audit
    evaluate=PublicationService._evaluate_review;failed=_owner_data_agent_agent_publication_review_contract._failed;seen=[]
    def current():
        active=client() if dynamic else client
        if active is not None and not any(active is prior for prior in seen):
            active.review_failures=[];seen.append(active)
        return active
    def observe(service,request):
        observer=getattr(current(),'observe_host_review',None)
        if observer is not None:
            try:observer(request)
            except Exception:
                import traceback
                traceback.print_exc()
                raise
        return evaluate(service,request)
    def failure(fallback,error,path):
        import traceback
        active=current()
        if active is not None:active.review_failures.append(''.join(traceback.format_exception(error)))
        return failed(fallback,error,path)
    with patch.object(PublicationService,'_evaluate_review',observe),patch.object(_owner_data_agent_agent_publication_review_contract,'_failed',failure):
        yield


def observed_turn(loop, *args, **kwargs):
    """Run the normal entry while observing its explicitly selected reviewer."""
    from tests.support.publication_runtime import declare_review_original
    declare_review_original(loop,original=args[0] if args else kwargs['user_input'])
    run=loop._run_sync_turn
    def traced(*items,**options):
        try:return run(*items,**options)
        except Exception:
            import traceback
            traceback.print_exc()
            raise
    with observe_review(loop.auxiliary_llm_client or loop.client), patch.object(loop,'_run_sync_turn',traced):
        return loop.run_turn_structured(*args, **kwargs)


@contextmanager
def observe_commit(before):
    """Observe the real normal-entry commit around a test-local late change."""
    from copy import deepcopy
    from data_agent.agent.publication import runtime
    from data_agent.session.history import load_canonical_history
    actual=runtime.commit
    records=[]
    def traced(loop,message,body):
        candidate=deepcopy(loop._accepted_answer)
        before(loop,message,body)
        previous=load_canonical_history(loop.session_id)
        error=actual(loop,message,body)
        records.append({'candidate':candidate,'error':error,'before':previous,
            'after':load_canonical_history(loop.session_id),'answer':deepcopy(loop._accepted_answer)})
        return error
    with patch.object(runtime,'commit',traced):
        yield records


def read_selected_answer(author, messages, view, slot, tools, page_batch=2, source_view=False, scope='turn', page_chars=2000):
    """Explicit fixed primary author: read one offered original through read_file.

    All bytes arrive in normal tool messages. No state, filesystem or private
    snapshot is visible to the primary author. Every page is SHA pinned.
    """
    import json
    from data_agent.llm.client import Response,ToolCall
    detail=view['answer_details'][slot]
    path,sha=detail['path'],detail['expected_sha256']
    if not hasattr(author,'read_original_pages'):author.read_original_pages={}
    mode = 'accepted_answer' if source_view else 'raw'
    source = view['request_source']
    pages = author.read_original_pages.setdefault((source['message_ref'], path, sha, mode, scope), {})
    messages = messages[source['text_in_history']:]
    readers={call['id'] for message in messages if message.get('role')=='assistant'
        for call in message.get('tool_calls',[]) if call.get('function',{}).get('name')=='read_file'}
    for message in messages:
        if message.get('role')!='tool' or not (message.get('name')=='read_file' or message.get('tool_call_id') in readers):continue
        try:page=json.JSONDecoder().raw_decode(message['content'])[0]
        except (ValueError,TypeError):continue
        expected_page = 'accepted_answer_source_page.v1' if source_view else 'file_page.v1'
        if page.get('schema_version')==expected_page and page.get('path')==path and page.get('sha256')==sha:
            if source_view and (page.get('scope') != scope or page.get('answer_id') != view['answer_slots'][slot]):continue
            assert page['end_offset']-page['offset']==len(page['content'])
            pages[page['offset']]=page
    text='';end=0
    for start,page in sorted(pages.items()):
        if start!=end:break
        text+=page['content'];end=page['end_offset']
    if pages and end==next(iter(pages.values()))['total_chars']:
        original=json.loads(text)
        assert original['answer_id']==view['answer_slots'][slot]
        return None,original
    offered={(tool.get('function') or tool)['name'] for tool in tools or []}
    if 'read_file' not in offered:
        if 'tool_search' not in offered:
            author.closed_source_unavailable = True
            from tests.support.markdown_emitter import markdown_from_typed
            return Response(text=markdown_from_typed(
                {'content':[{'purpose':'limitation','text':'原答尚未完整读取，本轮表达任务未完成。'}]})),None
        author.calls.append('tool_search')
        return Response(tool_calls=[ToolCall('discover_original_answer','tool_search',{'keyword':'read_file'})]),None
    total=next(iter(pages.values()))['total_chars'] if pages else page_chars
    # The producer still executes every bounded page, sequentially, with the
    # ordinary request/permission/physical budget. No hidden local read.
    assert type(page_batch) is int and 1 <= page_batch <= 48
    offsets=[offset for offset in range(end,total,page_chars) if offset not in pages][:page_batch]
    assert 0<len(offsets)<=48,'Original read exceeds the existing finite fixture budget.'
    calls=[]
    for offset in offsets:
        author.calls.append('read_file')
        calls.append(ToolCall('read_original_'+sha[:8]+'_'+mode+'_'+scope+'_'+str(offset),'read_file',
            {'path':path,'expected_sha256':sha,'offset':offset,'max_chars':page_chars,
             **({'view':mode,'source_answer':slot,'scope':scope} if source_view else {})}))
    return Response(tool_calls=calls),None


def observed_events(loop,method,*args,**kwargs):
    """Observe the selected reviewer through the normal public stream entry."""
    assert method in {'stream_turn','resume_turn_streaming'}
    if method=='stream_turn':
        from tests.support.publication_runtime import declare_review_original
        declare_review_original(loop,original=args[0] if args else kwargs['user_input'])
    with observe_review(loop.auxiliary_llm_client or loop.client):
        return list(getattr(loop,method)(*args,**kwargs))
