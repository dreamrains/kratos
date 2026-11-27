"""Current SDK replacement for the unavailable diag18 archive; native source ownership."""
from copy import deepcopy
import hashlib
import io
import json
from types import SimpleNamespace

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_shared_contract_normal_chains import engine as http_engine
from tests.support.execution_authorization import is_authorization_request, authorization_response


def declared_diag18_calls():
    from data_agent.llm.client import ToolCall
    proposals = [('describe_dataset', {'name': name, 'record_count': True, 'sum_columns': ['amount']})
        for name in ('M04-hyp-v1', 'M04-hyp-v1__raw')]
    proposals += [('tool_search', {'keyword': name}) for name in ('compare_periods','read_file','create_chart','hypothesis')]
    return [ToolCall('diag18_declared_' + str(i), name, arguments) for i,(name,arguments) in enumerate(proposals)]


def declared_diag18_sdk_response():
    """Current SDK witness for six declared proposals; no historical wire claim."""
    from data_agent.llm.client import LLMClient, Response
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.tools.registry import registry
    from jsonschema import Draft7Validator
    from tests.test_unknown_first_answer_review import _sdk_transport
    class DeclaredAuthor:
        def chat(self, messages, system='', tools=None):return Response(tool_calls=declared_diag18_calls())
    schemas = {name:registry.get(name).argument_schema() for name in ('describe_dataset','tool_search')}
    tools = [registry.get(name).to_llm_schema() for name in schemas]
    client = LLMClient(model_id='private/diag18-current-replacement', max_tokens=65536,
        transport=_sdk_transport(DeclaredAuthor()), request_policy=ONE_SHOT)
    response = list(client.stream_chat_structured(messages=[
        {'role':'user','content':'验证已声明六个提议的现行SDK编解码。'}],
        system='固定本地协议见证；不签历史原回包或自然语义。', tools=tools))[-1].response
    for call in response.tool_calls:Draft7Validator(schemas[call.name]).validate(call.arguments)
    return response


def test_declared_diag18_six_proposals_cross_actual_current_sdk_and_schema(engine):
    response = declared_diag18_sdk_response()
    assert [c.name for c in response.tool_calls] == ['describe_dataset'] * 2 + ['tool_search'] * 4
    assert [c.arguments for c in response.tool_calls[:2]] == [
        {'name': 'M04-hyp-v1', 'record_count': True, 'sum_columns': ['amount']},
        {'name': 'M04-hyp-v1__raw', 'record_count': True, 'sum_columns': ['amount']}]
    assert [c.arguments['keyword'] for c in response.tool_calls[2:]] == [
        'compare_periods', 'read_file', 'create_chart', 'hypothesis']



def _assert_review_wire_matches_answer(answer, audit):
    claims={c['id']:c for c in audit['claims']}
    originals={c['id']:c for c in answer['source_snapshot']['claims']}
    paired={}
    for slot,claim in claims.items():
        assert {'id','label','value','unit','dataset','source_versions'}<=set(claim)
        assert set(claim)<={'id','label','value','unit','limitations','dataset','range','source_versions'}
        def same_range(original):
            if 'range' not in claim:
                return original['target'].get('tool')!='compare_periods'
            raw=original.get('scope',{}).get('time_scope')
            if isinstance(raw,str):
                try:raw=json.loads(raw)
                except ValueError:pass
            return claim['range']==raw
        candidates=[c for c in originals.values() if c['label']==claim['label']
            and c['value']==claim['value'] and c.get('unit')==claim.get('unit')
            and c.get('scope',{}).get('dataset')==claim.get('dataset') and same_range(c)]
        assert len(candidates)==1,(claim,candidates)
        original,=candidates
        paired[slot]=original
        assert claim.get('limitations')==original.get('limitations')
        versions={version for basis in original['basis_refs']
            for identity in basis.get('data_identities',{}).values()
            for version in [identity['version_id']]}
        assert versions and claim['source_versions']==sorted(versions)
    for part in audit['parts'].values():
        if part.get('kind')!='hypothesis':continue
        assert set(part['sources'])<=set(claims)

def original_m04_model(trace):
    """Declared six-call SDK prefix, then current public decisions; no host-state reads."""
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    class OriginalPrefix(ScriptedClient):
        prefix_used = False
        def _audit_response(self, request):
            self.original_audit_requests=getattr(self,'original_audit_requests',[])+[deepcopy(request)]
            return super()._audit_response(request)
        def chat(self,messages,tools=None,system=None):
            if is_authorization_request(tools):
                request=json.loads(messages[-1]['content'])
                assert request['current_request']['text'] in self._s2_inputs()['M04']['prompts']
                self.original_authorization_requests=getattr(self,'original_authorization_requests',[])+[deepcopy(request)]
                permitted=('load_data','tool_search','describe_dataset','preview_data','start_analysis','continue_analysis','ask_user_question','replace_current_analysis_source','propose_hypotheses','compare_periods')
                self.trace.append('scripted_execution_authorization',request_id=request['binding']['request_id'],
                    permitted=list(permitted),provider_calls=0)
                return authorization_response(request,permitted=permitted,
                    source_refs=('M04-hyp-v1','M04-hyp-v2'))
            if '</accepted_answer_contract>\n' in (system or ''):
                self.trace.append('diag18_replacement_main_call',provider_calls=0)
                if not self.prefix_used:
                    from data_agent.llm.client import Response
                    self.prefix_used=True
                    self.trace.append('diag18_declared_sdk_prefix',proposals=6,historical_wire='unavailable',provider_calls=0)
                    return Response(tool_calls=declared_diag18_calls())
                return list(super().stream_chat_structured(messages,tools=tools,system=system))[-1].response
            return super().chat(messages,tools=tools,system=system)


        # Legality does not grant a read. The ordinary source/permission
        # owners reject unbound reads before the corrected native path.
    return OriginalPrefix(trace)


def test_original_m04_two_uploads_after_declared_sdk_prefix_preserve_source_ownership(http_engine, tmp_path):
    from scripts.testing.run_p7_browser_rehearsal import RunTrace
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.request_requirements import business_receipt_current

    response = declared_diag18_sdk_response()
    model = original_m04_model(RunTrace(tmp_path))
    app = create_app()
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from tests.test_unknown_first_answer_review import _sdk_transport
    client=LLMClient(model_id='private/diag18-current-app',max_tokens=65536,
        transport=_sdk_transport(model),request_policy=ONE_SHOT)
    app.config['agent_manager'] = AgentManager(client_factory=lambda **_: client,
        auxiliary_client_factory=client.for_purpose)
    spec = model._s2_inputs()['M04']
    sid = 'diag18_original_app'
    answers = []
    from scripts.testing.run_p08_real_matrix import _write_fixtures
    fixtures=tmp_path/'declared-original-inputs';fixtures.mkdir();_write_fixtures(fixtures)
    with app.test_client() as http:
        for number, (filename, prompt) in enumerate(zip(spec['fixtures'], spec['prompts']), 1):
            raw = (fixtures/filename).read_bytes()
            assert hashlib.sha256(raw).hexdigest()=={
                'M04-hyp-v1.csv':'f4e08a4807168b1c0adea09ed4caeaa31661571bc3baa6460a7ef7c4a87d29b4',
                'M04-hyp-v2.csv':'397e67926b263a70188e4730208575a1e6c4567f5e93a2cb084c8e9da17dfea0'}[filename]
            ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), filename)},
                content_type='multipart/form-data').get_json()
            assert ticket['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
            result = http.post('/api/chat', json={'session_id': sid, 'message': prompt, 'uploads': [ticket]})
            events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1]))
                for b in result.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
            if number==2:
                (tmp_path/'original-m04-source-choice.json').write_text(json.dumps(events,ensure_ascii=False,indent=2),'utf8')
                assert not [value for kind,value in events if kind=='suspended'],events
            (tmp_path / f'original-m04-turn-{number}.json').write_text(json.dumps(events, ensure_ascii=False, indent=2), 'utf-8')
            state = load_analysis_state(sid)
            tools = [m for m in http.get(f'/api/sessions/{sid}').get_json()['messages'] if m.get('role') == 'tool']
            if number == 1:
                assert not [r for r in state.tool_receipts if r["tool_name"]=="describe_dataset"]
                assert all(any(m.get("tool_call_id")==c.id for m in tools) for c in response.tool_calls)
                refusals={value['tool_call_id']:value['code'] for kind,value in events if kind=='tool_issue'}
                for call,code in zip(response.tool_calls[:2],('execution_not_authorized','execution_not_authorized'),strict=True):
                    assert refusals.get(call.id)==code,refusals
                starts=[r for r in state.tool_receipts if r['tool_name']=='start_analysis']
                assert len(starts)==1 and starts[0]['arguments']['datasets']==['M04-hyp-v1']
                assert [row['kind'] for row in starts[0]['arguments']['obligations']]==['interpretation','limitation']
                owner=next(r for r in state.answer_requirements if r['id']==state.active_business_requirement_id)
                assert set(owner['source_data_identities'])=={'M04-hyp-v1'}
                exploratory=[r for r in state.tool_receipts if r['tool_name']=='describe_dataset']
                assert not exploratory
            ends = [d for e, d in events if e == 'turn_end']
            durable = http.get(f'/api/sessions/{sid}/run-state').get_json()
            assert len(ends) == 1 and ends[0]['status'] == durable['status'] == 'completed', events[-4:]
            answers.append(read_answer(sid, state.accepted_answers[-1]))
            assert all(o['status'] in {'answered', 'withdrawn'} for o in answers[-1]['requirement_outcomes'])
            current_name='M04-hyp-v1' if number==1 else 'M04-hyp-v2'
            comparison_receipts={r['id'] for r in state.tool_receipts if r['tool_name']=='compare_periods'
                and r['arguments'].get('name')==current_name
                and r['arguments'].get('period_a')=='2026-09-01~2026-09-01'
                and r['arguments'].get('period_b')=='2026-09-03~2026-09-03'}
            assert len(comparison_receipts)==1
            compound=[c['value'] for c in answers[-1]['source_snapshot']['claims']
                if c['basis_refs'][0]['receipt_id'] in comparison_receipts and c['basis_refs'][0]['result_path']==['metrics']]
            assert len(compound)==1 and compound[0]['amount']['exact_aggregates']==(
                {'period_a':10.0,'period_b':20.0,'diff':10.0} if number==1 else {'period_a':10.0,'period_b':10.0,'diff':0.0})
        # Original measured direction and causal unknown now belong to the
        # retained once-review relation, never the retired status claim unit.
        relations=[[t for t in a['render_trace'] if t['kind']=='hypothesis'
            and t['disposition']=='accepted' and t.get('semantic_reviewed') is True] for a in answers]
        parts=[{p['hypothesis_id']:p for p in a['source_snapshot']['hypotheses']} for a in answers]
        assert [[t['relation'] for t in rows if parts[i][t['ref']]['text']=='当前观测amount发生变化。']
            for i,rows in enumerate(relations)]==[['supported'],['refuted']]
        assert all(parts[1][t['ref']]['dataset']=='M04-hyp-v2' for t in relations[1])
        assert all([t['relation'] for t in rows if parts[i][t['ref']]['text']=='渠道构成导致amount变化。']==['unresolved']
            for i,rows in enumerate(relations))
        expected_patterns={
            'amount逐日严格增长，每个相邻日都高于前一日。':['refuted','refuted'],
            'amount先升后稳，次日高于首日且末日与次日持平。':['supported','refuted'],
        }
        for statement, expected in expected_patterns.items():
            assert all(statement in answer['body'] for answer in answers)
            assert [[t['relation'] for t in rows if parts[i][t['ref']]['text']==statement]
                    for i,rows in enumerate(relations)]==[[relation] for relation in expected]
        forbidden={call.id for call in response.tool_calls[:2]}
        assert not any(r['tool_call_id'] in forbidden for r in state.tool_receipts)
        # The semantic view contains immutable values, not internal proof
        # graphs. Resolve its exact same-turn IDs back to that answer's real
        # snapshot; refused prefix calls have no receipt or support authority.
        assert len(model.original_audit_requests)==len(answers)==2
        for answer,audit in zip(answers,model.original_audit_requests,strict=True):
            _assert_review_wire_matches_answer(answer,audit)
        # An old registration notice is an audited v1 operation, not a current
        # v2 result. Replacing its measured relation must also retire that
        # operation's old source ownership; text-level dedup cannot do this.
        historical_effects={e['id']:e for e in answers[1]['source_snapshot']['effects']}
        published_effect_ids={t['ref'] for t in answers[1]['render_trace']
            if t['kind']=='effect' and t['disposition']=='accepted'}
        current_effect_ids={eid for req in answers[1]['source_snapshot']['requirements'] if not req['withdrawn']
            for key in ('effect_ids','product_effect_ids') for eid in req.get(key,[])
            if historical_effects[eid]['action'] in {'replace_current_analysis_source','propose_hypotheses'}}
        assert published_effect_ids==current_effect_ids
        assert {historical_effects[eid]['action'] for eid in published_effect_ids}=={
            'replace_current_analysis_source','propose_hypotheses'}
        registrations=[e for eid,e in historical_effects.items()
            if eid in published_effect_ids and e['action']=='propose_hypotheses']
        assert len(registrations)==1 and registrations[0]['arguments']['data']=='M04-hyp-v2'
        old_registration=next(e for e in answers[0]['source_snapshot']['effects'] if e['action']=='propose_hypotheses')
        assert old_registration['arguments']['data']=='M04-hyp-v1'
        assert historical_effects[old_registration['id']]==old_registration
        assert old_registration['id'] not in current_effect_ids
        assert old_registration['id'] not in published_effect_ids
        from data_agent.agent.publication.contracts import digest,encode
        changes=next(r['business_changes'] for r in state.answer_requirements if r.get('business_changes'))
        replacements=[r for r in state.tool_receipts if r['tool_name']=='replace_current_analysis_source']
        assert [r['arguments'] for r in replacements]==[{'data':'M04-hyp-v1','replacement':'M04-hyp-v2'}]
        assert [(c['data'],c['replacement']) for c in changes if c['operation']=='replace_source']==[('M04-hyp-v1','M04-hyp-v2')]
        owner=next(r for r in state.answer_requirements if r['id']==state.active_business_requirement_id)
        assert set(owner['source_data_identities'])=={'M04-hyp-v2'}
        for effect in answers[1]['source_snapshot']['effects']:
            if effect['action']!='replace_current_analysis_source':continue
            proof=next(c for c in changes if c['data']==effect['arguments']['data'] and c['replacement']==effect['arguments']['replacement'])
            assert effect['object']['identity']['change_sha256']==digest(encode(proof))
        assert read_answer(sid, state.accepted_answers[0]) == answers[0]
        first_ids={t['ref'] for t in answers[0]['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
        prior_receipts={b['receipt_id'] for c in answers[0]['source_snapshot']['claims'] if c['id'] in first_ids for b in c['basis_refs']}
        assert prior_receipts and all(not business_receipt_current(state,r) for r in state.tool_receipts if r['id'] in prior_receipts)
    assert sum(json.loads(line)['event'] == 'scripted_semantic_audit'
        for line in (tmp_path/'runtime.jsonl').read_text('utf-8').splitlines()) == 2
    assert len(model.original_authorization_requests)==2
    assert [r['current_request']['text'] for r in model.original_authorization_requests]==spec['prompts']
    trace=[json.loads(line) for line in (tmp_path/'runtime.jsonl').read_text('utf-8').splitlines()]
    counts={purpose:sum(row['event']==event for row in trace) for purpose,event in {
        'authorization':'scripted_execution_authorization','main':'diag18_replacement_main_call','review':'scripted_semantic_audit'}.items()}
    assert counts['authorization']==counts['review']==2
    (tmp_path/'original-m04-call-purposes.json').write_text(json.dumps({
        'calls_by_purpose':counts,'observed_physical_llm_calls':sum(counts.values()),
        'authorization_requests':model.original_authorization_requests,'provider_calls':0},ensure_ascii=False,indent=2),'utf-8')


@pytest.mark.parametrize('other', ['parent', 'derived', 'independent'])
def test_read_scope_changes_do_not_change_physical_request_source_snapshot(engine, other):
    from data_agent.agent.publication.turns import RequestFrame
    from data_agent.agent.request_context import ensure_request_root, request_source_view
    from data_agent.tools.data_io import _record_trust_workflow
    loop, _ = engine
    frame=loop.context.workspace.get('orders').copy(deep=True)
    loop._reset_turn_tracking()
    from contextvars import Context
    from data_agent.session.workspace import Workspace
    from data_agent.config import get_config
    import json
    def original_namespace():
        store=Workspace()
        from data_agent.session.workspace_metadata import workspace_metadata_datasets
        meta=json.loads((get_config().sessions_resolved/loop.session_id/'workspace_meta.json').read_bytes())
        for name in workspace_metadata_datasets(meta):assert store.restore_persisted_snapshot(loop.session_id,name)
        store.restore_persisted_namespace_metadata(loop.session_id)
        if other=='parent':
            assert not store.add('parent',frame).startswith('Error:')
            assert not store.derive('parent','orders_analysis',frame,'same upload, parsed analysis').startswith('Error:')
        elif other=='derived':
            assert not store.derive('orders','derived',frame.assign(amount=frame.amount*2),'amount*2').startswith('Error:')
        else:
            assert not store.add('independent',pd.DataFrame({'private_value':[901]})).startswith('Error:')
        for name in store.list_datasets():assert store.persist_dataset(loop.session_id,name)
        store.save_meta(loop.session_id)
        return store
    loop.context.workspace=Context().run(original_namespace)
    workspace=loop.context.workspace
    from tests.test_native_business_contracts import seed
    seed(loop,tuple(workspace._publication_source_identities()))
    primary='orders_analysis' if other=='parent' else 'orders'
    loop.messages = [{'role': 'user', 'content': f'计算{primary}记录数。', 'request_id': 'source_boundary'}]
    loop._reset_turn_tracking(); loop._auto_save(); ensure_request_root(loop)
    from tests.support.publication_runtime import native_tool_receipt
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.llm.client import ToolCall
    authorize_existing_request(loop,permitted=('start_analysis','describe_dataset'),source_refs=[primary],
        proposed=[ToolCall('selected_primary','start_analysis',{'datasets':[primary]})])
    _,started=native_tool_receipt(loop,'registry','start_analysis',{'datasets':[primary]})
    assert not started.get('error'),started
    loop._publication_request_source = request_source_view(loop)
    frozen = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frozen
    expected = json.loads(frozen.sources_json)
    events = loop._invoke_tool(SimpleNamespace(name='describe_dataset', id='scope_first',
        arguments={'name': primary, 'record_count': True}), 0, frozen)
    assert not any(e['type'] == 'error' for e in events), events
    frozen.validate_admission(loop)
    assert workspace._publication_source_identities() == expected
    # The exact primary-source grant leaves every listed peer unreadable;
    # a stable control-plane inventory grants no additional execution reads.
    assert workspace.get(other) is None


@pytest.mark.parametrize('change', ['version', 'removed', 'added'])
def test_actual_source_metadata_changes_still_stop_same_response(engine, monkeypatch, change):
    from data_agent.agent.request_context import ensure_request_root
    from data_agent.agent.publication.contracts import ContractError
    loop, _ = engine
    loop.messages = [{'role':'user','content':'计算orders记录数。','request_id':'version_owner'}]
    loop._reset_turn_tracking(); loop._auto_save(); ensure_request_root(loop)
    from tests.support.publication_runtime import kernel_request_frame
    frame = kernel_request_frame(loop, [])
    # Storage-owned identity change, independent of the model-facing read scope.
    cls = type(loop.context.workspace)
    original = cls._publication_source_identities
    def changed(workspace):
        identities = deepcopy(original(workspace))
        if change == 'version': identities['orders']['version_id'] = 'changed_version'
        if change == 'removed': identities.pop('orders')
        if change == 'added': identities['new_source'] = deepcopy(identities['orders'])
        return identities
    monkeypatch.setattr(cls, '_publication_source_identities', changed)
    with pytest.raises(ContractError, match='来源'):
        frame.validate_admission(loop)
    assert 'analysis_plan' not in loop.context.analysis_state.to_dict() and not loop.context.analysis_state.tool_receipts


@pytest.mark.parametrize('input_kind', ['file', 'sql'])
def test_all_loaded_object_contracts_share_original_ingestion_rollback(engine, monkeypatch, input_kind):
    import sqlite3
    import data_agent.tools.data_io as module
    from data_agent.tools.registry import registry
    from tests.test_native_business_contracts import seed
    loop, cfg = engine
    seed(loop)
    before = deepcopy(loop.context.analysis_state.__dict__)
    objects = deepcopy(loop.context.workspace._publication_source_identities())
    files = {p.relative_to(cfg.sessions_resolved).as_posix(): p.read_bytes()
        for p in cfg.sessions_resolved.rglob('*') if p.is_file()}
    if input_kind == 'file':
        source = cfg.workspace_resolved/'new-input.csv'
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text('amount\n10\n20\n', 'utf-8')
        tool, args = 'load_data', {'source':str(source), 'name':'new_input'}
    else:
        source = cfg.workspace_resolved/'new-input.sqlite'
        source.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(source) as db:
            db.execute('CREATE TABLE incoming(amount INTEGER)')
            db.executemany('INSERT INTO incoming VALUES (?)', [(10,), (20,)])
        tool, args = 'load_sql', {'connection_string':'sqlite:///'+str(source),
            'query':'SELECT amount FROM incoming', 'name':'new_input'}
    original = module._record_trust_workflow
    registered = []
    def fail_after_analysis_contract(**kwargs):
        if kwargs['dataset'] == 'new_input__raw':
            assert registered == ['new_input']
            raise OSError('original raw contract durability failure')
        result = original(**kwargs)
        registered.append(kwargs['dataset'])
        return result
    from data_agent.session.workspace import Workspace
    from tests.support.publication_inputs import input_original_result
    actual_commit=Workspace.commit_ingestion;rolled_back=[]
    def observe_commit(store,commit,state=None):
        namespace=deepcopy(store.list_datasets());state_before=deepcopy(state.to_dict())
        disk={p.relative_to(cfg.sessions_resolved).as_posix():p.read_bytes()
            for p in cfg.sessions_resolved.rglob('*') if p.is_file()}
        try:return actual_commit(store,commit,state)
        except module._FailedInputResult as failure:
            # The unchanged injected OSError is returned by the input producer
            # as its actual failed result. The transaction owns that result
            # through _FailedInputResult and must already have restored state.
            if input_kind=='file':
                assert 'original raw contract durability failure' in str(failure.result)
            else:
                assert str(failure.result)=='Error loading SQL data (OSError)：未完成查询载入及持久化核验。'
            assert store.list_datasets()==namespace and state.to_dict()==state_before
            assert {p.relative_to(cfg.sessions_resolved).as_posix():p.read_bytes()
                for p in cfg.sessions_resolved.rglob('*') if p.is_file()}==disk
            rolled_back.append(True)
            raise
    def at_dispatch():
        monkeypatch.setattr(module,'_record_trust_workflow',fail_after_analysis_contract)
        monkeypatch.setattr(Workspace,'commit_ingestion',observe_commit)
    result=input_original_result(loop,tool,args,before_execute=at_dispatch)
    assert result.is_error, result.summary
    assert registered == ['new_input'] and rolled_back==[True]
    assert loop.context.workspace._publication_source_identities() == objects
