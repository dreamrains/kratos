"""Exact cold storage and CLI identity programs; no old input replay."""
import json
from copy import deepcopy

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_inputs import persist_original_data,read_original_frame


@pytest.mark.parametrize('kind',['csv','excel','json','sql'])
def test_identityless_history_never_parses_a_file_or_promotes_a_backup(engine,tmp_path,monkeypatch,kind):
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    loop,cfg=engine;sid='historical_'+kind
    root=cfg.sessions_resolved/sid;(root/'data').mkdir(parents=True)
    source=tmp_path/'original.csv';source.write_bytes(b'amount\n7\n13\n22\n')
    (root/'workspace_meta.json').write_text(json.dumps({'saved':{
        'source_path':str(source),'source_fmt':kind,'rows':3,'columns':['amount']}}),encoding='utf-8')
    pd.DataFrame({'amount':[999]}).to_pickle(root/'data'/'saved.pkl')
    restored=AgentLoop(client=object(),session_id=sid)
    with use_agent_context(restored.context):scope=restored.context.refresh_workspace_scope()
    entered=[]
    def forbidden(*args,**kwargs):entered.append(args);raise AssertionError('Cold history cannot execute an input')
    for name in ('read_csv','read_excel','read_json','read_pickle','read_parquet','read_sql'):
        monkeypatch.setattr(pd,name,forbidden)
    before={str(p):p.read_bytes() for p in root.rglob('*') if p.is_file()}
    with use_agent_context(restored.context):
        restored._restore_workspace()
        assert not entered and restored.context.workspace_scope==scope
        assert restored.context.workspace._publication_source_identities()=={}
        assert restored.context.workspace.get('saved') is None
    assert before=={str(p):p.read_bytes() for p in root.rglob('*') if p.is_file()}
    assert source.read_bytes()==b'amount\n7\n13\n22\n'


def test_exact_snapshot_restores_without_source_replay_or_execution_permission(engine,tmp_path,monkeypatch):
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt,_NativeProductModel
    loop,cfg=engine
    persist_original_data(loop,'saved',pd.DataFrame({'amount':[7,13,22]}))
    identity=deepcopy(loop.context.workspace._publication_data_identity('saved'))
    restored=AgentLoop(client=object(),session_id=loop.session_id,
        auxiliary_llm_client=_NativeProductModel('',None,None,{},[],authorization_permissions=('describe_dataset',)))
    with use_agent_context(restored.context):scope=restored.context.refresh_workspace_scope()
    entered=[]
    def forbidden(*args,**kwargs):entered.append(args);raise AssertionError('Restore must not parse an input file')
    monkeypatch.setattr(pd,'read_csv',forbidden)
    with use_agent_context(restored.context):
        restored._restore_workspace()
        assert not entered and restored.context.workspace_scope==scope and scope.phase=='idle'
        assert restored.context.workspace._publication_data_identity('saved')==identity
        assert restored.context.workspace.get('saved') is None
        assert read_original_frame(restored,'saved')['amount'].tolist()==[7,13,22]
        native_operation_request(restored,'计算当前saved的amount合计，不读其他来源。',['describe_dataset'])
        rid,result=native_tool_receipt(restored,'registry','describe_dataset',
            {'name':'saved','record_count':False,'sum_columns':['amount']})
    assert rid and next(row for row in result['field_statistics'] if row['name']=='amount')['stats']['sum']==42
    assert len([r for r in restored.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset'])==1


def test_cli_resume_replaces_the_loop_context_and_never_changes_the_old_owner(engine,monkeypatch):
    import data_agent.agent.repl as repl
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context,current_session_id
    from data_agent.session.history import save_session
    loop,cfg=engine
    persist_original_data(loop,'saved',pd.DataFrame({'amount':[7,13,22]}))
    expected=deepcopy(loop.context.workspace._publication_data_identity('saved'))
    save_session([{'role':'user','content':'保留原会话记录'},{'role':'assistant','content':'原记录'}],loop.session_id)
    created=[]
    def construct(*args,**kwargs):
        kwargs.setdefault('client',object())
        active=AgentLoop(*args,**kwargs);created.append(active);return active
    commands=iter(['/resume '+loop.session_id,'/skill','exit'])
    monkeypatch.setattr(repl,'AgentLoop',construct)
    monkeypatch.setattr(repl,'list_sessions',lambda:[])
    monkeypatch.setattr(repl,'_repl_input',lambda *a,**k:next(commands))
    repl.run_repl()
    first,resumed=created
    assert first.session_id!=loop.session_id and first.context.session_id==first.session_id
    assert resumed.session_id==resumed.context.session_id==loop.session_id
    assert resumed.context.workspace._publication_data_identity('saved')==expected
    assert resumed.context.workspace.get('saved') is None
    assert not resumed.context.analysis_state.tool_receipts
    with use_agent_context(first.context):assert current_session_id()==first.session_id
    with use_agent_context(resumed.context):assert current_session_id()==loop.session_id


def test_cli_cold_history_displays_same_saved_answer_and_rejects_altered_identity(engine, monkeypatch):
    from io import StringIO
    from rich.console import Console
    import data_agent.agent.repl as repl
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import AppClient, declare_review_original
    loop, _ = engine
    question = '报告 orders 的真实记录数。'
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    author = AppClient(loop, 'describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': []}, authorization_permissions='all')
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop, original=question)
    loop.run_turn_structured(question)
    saved = load_session(loop.session_id)
    message = next((m for m in saved['messages'] if m.get('answer_ref')))
    answer = read_answer(loop.session_id, message['answer_ref'])
    output = StringIO()
    monkeypatch.setattr(repl, 'console', Console(file=output, width=240, force_terminal=False))
    repl._print_resumed_conversation(saved['messages'], loop.session_id)
    assert '12' in output.getvalue() and '暂不可核' not in output.getvalue()
    assert 'describe_dataset' in output.getvalue() and 'record_count=True' not in output.getvalue()
    assert 'sum_columns=[]' not in output.getvalue()
    assert any(('record_count' in call['function']['arguments'] for row in saved['messages'] for call in row.get('tool_calls', ()) if call['function']['name'] == 'describe_dataset'))
    for patch in ({'content': 'foreign value 999'}, {'answer_id': 'foreign-answer'}, {'answer_sha256': 'sha256:' + '0' * 64}):
        output.seek(0)
        output.truncate(0)
        invalid = deepcopy(saved['messages'])
        invalid[next((i for i, m in enumerate(invalid) if m.get('answer_ref')))].update(patch)
        repl._print_resumed_conversation(invalid, loop.session_id)
        assert '暂不可核' in output.getvalue() and 'foreign value 999' not in output.getvalue()
    assert load_session(loop.session_id) == saved
    assert read_answer(loop.session_id, message['answer_ref']) == answer


@pytest.mark.parametrize('undo', [False, True])
def test_cli_rewind_and_undo_share_business_state_and_allow_a_new_original(engine, monkeypatch, undo):
    import data_agent.agent.repl as repl
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.request_context import current_request_root
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_necessary_scope import scope_request
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt, AppClient, declare_review_original
    loop, cfg, _, _, _ = scope_request(engine, content='计算orders的真实记录数。')
    owner = deepcopy(current_request_root(loop.context.analysis_state, loop.messages))
    removed = native_operation_request(loop, '继续原orders业务。', ['continue_analysis'])
    receipt, result = native_tool_receipt(loop, 'registry', 'continue_analysis', {})
    assert receipt and result['status'] == 'continued'
    original_rows = deepcopy(loop.context.analysis_state.answer_requirements)
    original_receipts = deepcopy(loop.context.analysis_state.tool_receipts)
    dispatch = cfg.sessions_resolved / loop.session_id / next((r for r in original_receipts if r['id'] == receipt))['execution_binding_ref']['path']
    original_dispatch = dispatch.read_bytes()
    text = '独立计算orders的amount合计。'
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    author = AppClient(loop, 'describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': ['amount']}, authorization_permissions='all')
    loop.client = loop.auxiliary_llm_client = author
    declare_review_original(loop, original=text)
    commands = ['/rewind', '2', 'y', ''] + (['/rewind undo'] if undo else []) + [text, 'exit']
    entered = []

    def command(*a, **kw):
        value = commands.pop(0)
        if value in {'/rewind undo', text}:
            state = load_analysis_state(loop.session_id)
            if value == '/rewind undo' or not undo:
                assert removed['id'] not in {r['id'] for r in state.answer_requirements}
                kept = next((r for r in state.answer_requirements if r['id'] == owner['id']))
                assert not kept.get('continuation_refs')
            else:
                assert state.answer_requirements == original_rows and state.tool_receipts == original_receipts
            assert loop._active_request_frame is None and loop.context.turn_state is None
            assert loop.context.workspace_scope.phase == 'idle'
            assert loop._last_jsonl_idx == len(loop.messages)
            entered.append(value)
        return value
    monkeypatch.setattr(repl, 'AgentLoop', lambda **kw: loop)
    monkeypatch.setattr(repl, 'list_sessions', lambda: [])
    monkeypatch.setattr(repl, '_repl_input', command)
    repl.run_repl()
    assert entered == (['/rewind undo'] if undo else []) + [text]
    state = load_analysis_state(loop.session_id)
    assert bool(any((r['id'] == removed['id'] for r in state.answer_requirements))) == undo
    assert sum((r['id'] == receipt for r in state.tool_receipts)) == int(undo)
    assert dispatch.read_bytes() == original_dispatch
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    assert answer['source_snapshot']['requirements'][0]['source_request'] == text
    assert any((c['value'] == 180 for c in answer['source_snapshot']['claims']))
    assert answer['requirement_outcomes'][0]['status'] == 'answered'


def test_cli_rewind_keeps_confirmation_controls_with_their_original_question(engine,monkeypatch):
    import data_agent.agent.repl as repl
    from data_agent.session.history import save_session,load_canonical_history,conversation_rounds
    loop,_=engine
    messages=[{'role':'user','request_id':'original_a','content':'原问题A'},
        {'role':'user','confirmation_request_id':'original_a','confirmation_display':{'question':'口径','answer':'全表'},'content':'内部控制回复'},
        {'role':'assistant','content':'A原答'},
        {'role':'user','request_id':'original_b','content':'原问题B'}]
    save_session(messages,loop.session_id,merge_protect=False)
    loop.messages=load_canonical_history(loop.session_id).messages
    rounds=conversation_rounds(loop.messages)
    assert len(rounds)==2 and '原问题A' in repl._format_round_for_rewind(1,rounds[0])
    assert '内部控制回复' not in repl._format_round_for_rewind(1,rounds[0])
    commands=iter(['/rewind','2','y','','exit'])
    monkeypatch.setattr(repl,'AgentLoop',lambda **kw:loop)
    monkeypatch.setattr(repl,'list_sessions',lambda:[])
    monkeypatch.setattr(repl,'_repl_input',lambda *a,**kw:next(commands))
    repl.run_repl()
    actual=load_canonical_history(loop.session_id).messages
    assert actual==rounds[0] and loop.messages==actual
    assert len(conversation_rounds(actual))==1



def test_cli_cold_resume_can_undo_the_exact_full_snapshot_without_replaying_tools(engine,monkeypatch):
    import data_agent.agent.repl as repl
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import rewind_session,load_canonical_history
    from tests.test_necessary_scope import scope_request
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    loop,cfg,_,_,_=scope_request(engine)
    native_operation_request(loop,'继续原orders业务。',['continue_analysis'])
    rid,result=native_tool_receipt(loop,'registry','continue_analysis',{})
    assert rid and result['status']=='continued'
    before=deepcopy(loop.context.analysis_state.to_dict())
    source=deepcopy(loop.context.workspace._publication_data_identity('orders'))
    originals={p:p.read_bytes() for p in (cfg.sessions_resolved/loop.session_id/'tool_outputs').glob('*') if p.is_file()}
    rewind_session(loop.session_id,2,loop)
    created=[]
    def create(**kw):
        kw.setdefault('client',object())
        actual=AgentLoop(**kw);created.append(actual);return actual
    commands=['/resume '+loop.session_id,'/rewind undo','exit']
    def read(*a,**kw):
        command=commands.pop(0)
        if command=='exit':
            actual=created[-1]
            state=load_analysis_state(loop.session_id)
            assert state.answer_requirements==before['answer_requirements']
            assert state.tool_receipts==before['tool_receipts']
            assert state.accepted_answers==before['accepted_answers']
            assert state.pending_confirmations==before['pending_confirmations']
            assert actual.context.workspace_scope.phase=='idle' and actual._active_request_frame is None
            assert actual.context.workspace.get('orders') is None
            assert actual.context.workspace._publication_data_identity('orders')==source
            assert actual.messages==load_canonical_history(loop.session_id).messages
            assert all(path.read_bytes()==raw for path,raw in originals.items())
        return command
    monkeypatch.setattr(repl,'AgentLoop',create)
    monkeypatch.setattr(repl,'list_sessions',lambda:[])
    monkeypatch.setattr(repl,'_repl_input',read)
    repl.run_repl()
    assert len(created)==2


@pytest.mark.parametrize('status',['running','cancelling','unknown'])
def test_cli_rewind_does_not_change_a_durable_inflight_owner(engine,monkeypatch,status):
    import data_agent.agent.repl as repl
    from data_agent.web.run_state import RunStates
    from data_agent.session.history import save_session
    loop,cfg=engine
    save_session([{'role':'user','request_id':'a','content':'保留A'}],loop.session_id,merge_protect=False)
    run=RunStates();run._write(loop.session_id,{'turn_id':'actual_owner','status':status})
    own=cfg.sessions_resolved/loop.session_id
    before={p:p.read_bytes() for p in own.rglob('*') if p.is_file()}
    commands=['/rewind','/rewind undo','exit']
    def read(*a,**kw):
        value=commands.pop(0)
        if value=='exit':assert {p:p.read_bytes() for p in own.rglob('*') if p.is_file()}==before
        return value
    monkeypatch.setattr(repl,'AgentLoop',lambda **kw:loop)
    monkeypatch.setattr(repl,'list_sessions',lambda:[])
    monkeypatch.setattr(repl,'_repl_input',read)
    repl.run_repl()
