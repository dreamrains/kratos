from tests.support.rendered_text import span_text
from data_agent.agent import operation_effects
from data_agent.agent.publication.snapshots import freeze_host_snapshot
import json as _component_json
from tests.support.component_drafts import compose_component
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from tests.support.audit_return import response as _review_response, bind as _bind_review
"""Expected publication behavior through canonical requests and actual tools."""
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
import hashlib
import json

import pandas as pd
import pytest
from tests.support.publication_inputs import persist_original_data, input_original_result
from tests.support.source_units import external_source_write

from data_agent.agent.analysis_state import AnalysisSessionState
from data_agent.session.history import CanonicalHistorySnapshot, _history_sha256


def history(*contents):
    messages=[{"role":"user","content":c,"request_id":source_ref(c)} for c in contents]
    return CanonicalHistorySnapshot(messages,4,_history_sha256(messages),len(messages))


def source_ref(content):
    return "msg_"+hashlib.sha256(content.encode("utf-8")).hexdigest()[:12]


def change(content,span,kind="result",op="add",**extra):
    start=content.index(span)
    if op=='replace':extra.setdefault('change_axis','presentation' if kind=='presentation' else 'goal')
    return dict(op=op,start=start,end=start+len(span),kind=kind,**extra)


def test_nine_component_requirements_are_not_truncated():
    from data_agent.agent.publication.requirements import project_requirements
    from tests.support.publication_inputs import requirement_fixture, install_requirement_fixtures
    content="；".join("指标"+str(i) for i in range(9))
    state=AnalysisSessionState("s1")
    records=[requirement_fixture('s1',history(content),source_ref(content),'指标'+str(i),
        source_start=content.index('指标'+str(i)),semantic_kind='result',business_scope={}) for i in range(9)]
    ids=install_requirement_fixtures(state,records)
    assert len(ids)==9 and state.requirement_revision==1
    assert state.requirement_revision==1
    bindings={rid:{"claim_ids":["c"+str(i)]} for i,rid in enumerate(ids[:8])}
    projected=project_requirements(state,history(content),bindings)
    assert len(projected)==9 and projected[-1]["gap"]["status"]=="not_computed"
    assert all(r["source_turn"]==source_ref(content) for r in projected)


@pytest.fixture
def engine(tmp_path,monkeypatch):
    from data_agent.config import get_config
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.loop import AgentLoop
    from data_agent.tools import discover_tools
    discover_tools()
    cfg=get_config()
    monkeypatch.setattr(cfg,"sessions_dir",tmp_path/"sessions")
    monkeypatch.setattr(cfg,"workspace_dir",tmp_path/"workspace")
    from tests.support.publication_runtime import _NativeProductModel
    # These component tests choose maximum permission as independent input.
    # Scope/adversarial tests replace it explicitly; the dispatch helper never
    # derives grants from the actual proposed action.
    loop=AgentLoop(client=object(),session_id="native_contract",
        auxiliary_llm_client=_NativeProductModel('',None,None,{},[]))
    from data_agent.session.workspace import Workspace
    store = Workspace()
    store.add("orders",pd.DataFrame({"day":pd.date_range("2026-09-01",periods=12),"amount":[10]*6+[20]*6}))
    store.persist_dataset(loop.session_id, 'orders')
    store.save_meta(loop.session_id)
    loop.context.workspace = store
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    # Explicit component input, cleared by every normal request's reset.
    loop._AgentLoop__context_operation('bind_dispatch', WorkspaceScopeSnapshot(
        phase='execution', session_id=loop.session_id, allowed_datasets=frozenset({'orders'})))
    with use_agent_context(loop.context):
        yield loop,cfg


def execute(loop,tool,args,*,allow_error=False):
    # Component method tests still enter the real native admission, scope and
    # immutable receipt owners. Their business oracles are authored separately.
    from tests.support.publication_runtime import native_tool_receipt
    rid,result=native_tool_receipt(loop,'registry',tool,args)
    assert rid or allow_error,result
    return rid,result


def test_actual_describe_and_compare_are_combined_without_builder_precedence(engine):
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.publication.contracts import HostSnapshot
    from data_agent.agent.publication.service import PublicationService
    loop,_=engine
    describe,_=execute(loop,"describe_dataset",{"name":"orders"})
    comparison,_=execute(loop,"compare_periods",{"name":"orders","date_col":"day","metrics":"amount",
        "period_a":"2026-09-01~2026-09-06","period_b":"2026-09-07~2026-09-12"})
    facts=resolve_native_products(session_id=loop.session_id,receipt_id=describe)[0]+resolve_native_products(session_id=loop.session_id,receipt_id=comparison)[0]
    values={c["label"]:c["value"] for c in facts}
    assert values["记录数"]==12 and values["观测日期含首尾日数"]==12
    assert values["amount：前期"]==60 and values["amount：后期"]==120 and values["amount：差值"]==60
    assert next(c for c in facts if c["label"]=="amount：差值")["unit"] is None
    req={"id":"r1","text":"当前概览与两期比较","source_turn":"user1","claim_ids":[c["id"] for c in facts],
        "open_purposes":[],"artifact_ids":[],"gap":None,"withdrawn":False}
    snap=freeze_host_snapshot(session_id=loop.session_id,turn_id="t1",history_revision=1,requirement_revision=1,mode="analysis",
        requirements=[req],claims=facts,artifacts=[],data_identities={"orders":loop.context.workspace.get_data_identity("orders")})
    answer=compose_component(PublicationService(snap), sections=_component_json.loads('{}').get('sections', [])).as_dict()
    assert answer["requirement_outcomes"][0]["status"]=="answered"
    assert {r["ref"] for r in answer["render_trace"] if r["kind"]=="claim"}=={c["id"] for c in facts}


@pytest.mark.parametrize("fault",["wrong_diff","wrong_pct","wrong_days","old_version","wrong_dataset"])
def test_native_comparison_cannot_authorize_inconsistent_arithmetic_or_scope(engine,fault):
    from data_agent.agent.publication.native import resolve_native_products
    loop,cfg=engine
    rid,result=execute(loop,"compare_periods",{"name":"orders","date_col":"day","metrics":"amount",
        "period_a":"2026-09-01~2026-09-06","period_b":"2026-09-07~2026-09-12"})
    receipt=loop.context.analysis_state.tool_receipts[-1]
    if fault=="wrong_diff": result["metrics"]["amount"]["diff"]=999
    if fault=="wrong_pct": result["metrics"]["amount"]["change_pct"]=0.277
    if fault=="wrong_days": result["period_a"]["day_count"]=5
    if fault=="old_version":
        external_source_write(loop,'orders',pd.DataFrame({'amount':[9]}))
        assert not loop.context.workspace._receipt_identity_matches('orders',receipt['data_identities']['orders'])
    if fault=="wrong_dataset": receipt["arguments"]["name"]="other"
    if fault.startswith("wrong_") and fault!="wrong_dataset":
        path=cfg.sessions_resolved/loop.session_id/receipt["detail_ref"]["path"]
        path.write_text(json.dumps(result,ensure_ascii=False),encoding="utf-8")
        receipt["detail_ref"]["sha256"]="sha256:"+hashlib.sha256(path.read_bytes()).hexdigest()
        receipt["structured_result_sha256"]="sha256:"+hashlib.sha256(json.dumps(result,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()
    with pytest.raises(ValueError): resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]


@pytest.mark.parametrize("fault",[None,"flat","old_version","causal","fake_status","wrong_metric","unregistered","duplicate_receipt"])
def test_weak_predicate_and_saved_status_cannot_verify_the_complete_hypothesis(engine,fault):
    from data_agent.agent.publication.native import resolve_hypothesis_claims
    loop,_=engine
    if fault=="flat": persist_original_data(loop,"orders",pd.DataFrame({"day":pd.date_range("2026-09-01",periods=12),"amount":[20]*12}))
    from tests.test_trusted_publication_runtime import request
    request(loop,"核当前描述假设",{'kind':'hypothesis','scope':{'datasets':['orders'],'metrics':['amount']}})
    rid,result=execute(loop,"analyze_time_series",{"name":"orders","date_col":"day","value_col":"amount"})
    receipt=loop.context.analysis_state.tool_receipts[-1]
    state=loop.context.analysis_state
    owner=next(r for r in state.answer_requirements if business_delivery_proposals(r))
    owner['business_requirement_id']=owner['id']
    owner['source_data_identities']={'orders':receipt['data_identities']['orders']}
    business_id=owner['id']
    hypothesis_set={"id":"hs1","business_requirement_id":business_id,
        "source_data_identity":receipt['data_identities']['orders'],"dataset":"orders","hypotheses":[{
        "id":"h1","claim":"amount changes","claim_type":"descriptive","status":"supported",
        "verification_level":"verifiable","decision_rule":{"predicate":"changed","metrics":["amount"]}}]}
    record={"id":"ev1","business_requirement_id":business_id,"dataset":"orders","claim":"unrelated phrasing",
        "tool_receipt_ids":[rid],"result_bindings":[{"receipt_id":rid,"result_sha256":receipt["structured_result_sha256"],"data_identities":receipt["data_identities"]}]}
    if fault=="old_version":
        external_source_write(loop,'orders',pd.DataFrame({'amount':[20]*12}))
        assert not loop.context.workspace._receipt_identity_matches('orders',receipt['data_identities']['orders'])
    if fault=="causal": hypothesis_set["hypotheses"][0]["claim_type"]="causal"
    if fault=="fake_status": record["result_bindings"]=[]
    if fault=="wrong_metric": hypothesis_set["hypotheses"][0]["decision_rule"]["metrics"]=["cost"]
    from data_agent.agent.hypotheses import persist_hypothesis_set
    registered=persist_hypothesis_set(loop.session_id,hypothesis_set)
    if fault!="unregistered": loop.context.analysis_state.add_hypothesis_set_ref(registered)
    if fault=="duplicate_receipt": loop.context.analysis_state.tool_receipts.append(deepcopy(receipt))
    if fault=="unregistered":
        with pytest.raises(ValueError):
            resolve_hypothesis_claims(session_id=loop.session_id,hypothesis_set=hypothesis_set,evidence_records=[record])
        return
    claims,gaps=resolve_hypothesis_claims(session_id=loop.session_id,hypothesis_set=hypothesis_set,evidence_records=[record])
    # The original changed/trend check no longer proves a complete statement.
    # Keep original measurements and all receipt/source/registration negatives.
    assert claims==[] and gaps and gaps[0]['status']=='evidence_insufficient'
    assert result['data_points']==12
    if fault in (None,'flat'):
        assert loop.context.workspace.get('orders')['amount'].tolist()==([20]*12 if fault=='flat' else [10]*6+[20]*6)
    assert not loop.context.analysis_state.accepted_answers


def test_missing_historical_origin_limits_only_that_requirement():
    from data_agent.agent.publication.requirements import project_requirements
    from tests.support.publication_inputs import requirement_fixture, install_requirement_fixtures
    state=AnalysisSessionState("s1")
    old,new="计算旧窗口收入","计算当前记录数"
    old_id=install_requirement_fixtures(state,[requirement_fixture('s1',history(old),source_ref(old),'旧窗口收入',
        source_start=old.index('旧窗口收入'),semantic_kind='result',business_scope={})])[0]
    new_id=install_requirement_fixtures(state,[requirement_fixture('s1',history(old,new),source_ref(new),'当前记录数',
        source_start=new.index('当前记录数'),semantic_kind='result',business_scope={})])[0]
    rows=project_requirements(state,history(new),{old_id:{"claim_ids":["old-claim"]},new_id:{"claim_ids":["current-claim"]}})
    assert rows[0]["gap"]["status"]=="evidence_insufficient" and rows[0]["claim_ids"]==[]
    assert rows[0]["artifact_ids"]==[] and rows[0]["open_purposes"]==[]
    assert rows[1]["claim_ids"]==["current-claim"] and rows[1]["gap"] is None


def test_request_projection_reuses_verified_archive_and_rejects_duplicate_originals(monkeypatch):
    from data_agent.agent import request_context as requirements
    from data_agent.session import public_messages

    first, second, current = "原始范围", "后续窗口", "当前原问"
    live = history(current).messages
    messages = [{"role": "assistant", "canonical_transcript": {"path": "test archive"}}, *live]
    snapshot = CanonicalHistorySnapshot(messages, 4, _history_sha256(messages), len(messages))
    archived = history(first, second, second).messages + live
    reads = []

    def expand(messages, session_id, *, strict):
        reads.append((messages, session_id, strict))
        return archived

    monkeypatch.setattr(public_messages, "_expanded_public_history", expand)
    read = requirements._request_source_reader(snapshot, "canonical_request_test")
    assert read(source_ref(current)) == current
    assert reads == []
    assert read(source_ref(first)) == first
    with pytest.raises(requirements.ContractError, match="原用户消息身份重复"):
        read(source_ref(second))
    assert read(source_ref(first)) == first
    assert reads == [(messages, "canonical_request_test", True)]


@pytest.mark.parametrize("mode,fault", [(m,f) for m in ["file_new","file_reload","sql_new"] for f in ["raw","analysis","meta","trust","state","bundle","understanding","raw_readback","analysis_readback","meta_readback","state_readback"] if not (m=="sql_new" and f in {"bundle","understanding"})])
def test_ingestion_persistence_failure_restores_memory_disk_and_trust(engine, monkeypatch, tmp_path, mode, fault):
    from copy import deepcopy
    import sqlite3
    from pathlib import Path
    from data_agent.tools import data_io
    from data_agent.session.workspace import Workspace
    from data_agent.agent.analysis_state import AnalysisSessionState
    from data_agent.utils import atomic_files
    loop, cfg = engine
    ws = loop.context.workspace
    source = tmp_path / "current.csv"; source.write_text("amount\n10\n20\n", encoding="utf-8")
    if mode == "file_reload":
        assert not input_original_result(loop,"load_data", {"source":str(source),"name":"loaded"}).is_error
        source.write_text("amount\n100\n200\n",encoding="utf-8")
    if mode == "sql_new":
        db=tmp_path/"query.sqlite"
        with sqlite3.connect(db) as con:
            con.execute("CREATE TABLE observations(amount INTEGER)"); con.execute("INSERT INTO observations VALUES (7)")
        args={"name":"loaded","connection_string":"sqlite:///"+str(db.resolve()),"query":"SELECT * FROM observations"}
    else: args={"name":"loaded","source":str(source)}
    own=cfg.sessions_resolved/loop.session_id
    def files(): return {str(p.relative_to(own)):p.read_bytes() for p in own.rglob("*") if p.is_file()}
    observed=[]; frames={}
    if fault.endswith('_readback'):
        owner=atomic_files
        method='write_bytes_atomic' if fault in {'raw_readback','analysis_readback'} else 'write_text_atomic'
    else:
        owner,method=(Workspace,"persist_dataset") if fault in {"raw","analysis"} else (Workspace,"save_meta") if fault=="meta" else (AnalysisSessionState,"save") if fault=="state" else (data_io,{"trust":"_persist_trust_record","bundle":"_register_loaded_data_bundle","understanding":"_record_data_understanding_bundle"}[fault])
    original=getattr(owner,method);calls=[]
    def fail(*a,**kw):
        if fault=='state':
            import inspect
            if not any(row.function=='commit' and row.filename.endswith('data_io.py') for row in inspect.stack()):
                return original(*a,**kw)
        value=original(*a,**kw)
        if fault.endswith('_readback'):
            target=Path(a[0])
            if fault in {'raw_readback','analysis_readback'}:
                selected=target.parent.name=='data' and (target.stem.startswith('loaded__raw')
                    if fault=='raw_readback' else target.stem=='loaded')
            else:
                selected=target.name==('workspace_meta.json' if fault=='meta_readback' else 'analysis_state.json')
            if selected and not calls:
                calls.append(True)
                target.write_bytes(target.read_bytes()+b'changed-after-atomic-write')
            # The actual writer's readback must detect this; the fault injector
            # raises nothing and lets its caller make the failure observable.
            return value
        calls.append(True)
        if fault=="raw" and len(calls)!=1: return value
        if fault=="analysis" and len(calls)!=2: return value
        raise OSError("injected failure AFTER durable write")
    actual_commit=Workspace.commit_ingestion
    def observe_commit(store,commit,state=None):
        # Observe the ingestion owner after actual request/C14/admission.
        # Later request failure diagnostics are owned by the normal loop.
        before=deepcopy(store.list_datasets()); history=deepcopy(store.get_transform_log())
        trust=deepcopy(state.to_dict()); disk=files()
        frames.update({name:store.get(name).copy(deep=True) for name in before})
        try:
            return actual_commit(store,commit,state)
        except OSError:
            assert store.list_datasets()==before and store.get_transform_log()==history
            assert state.to_dict()==trust and files()==disk
            for name,frame in frames.items():pd.testing.assert_frame_equal(store.get(name),frame)
            observed.append(True)
            raise
    with monkeypatch.context() as patch:
        def at_dispatch():
            patch.setattr(owner,method,fail)
            patch.setattr(Workspace,'commit_ingestion',observe_commit)
        result=input_original_result(loop,"load_sql" if mode=="sql_new" else "reload_data" if mode=="file_reload" else "load_data",args,before_execute=at_dispatch)
    assert calls and observed and result.is_error,result.summary
    if mode=="file_reload":
        restored=Workspace(); assert restored.restore_persisted_snapshot(loop.session_id,"loaded")
        pd.testing.assert_frame_equal(restored.get("loaded"),frames["loaded"])
    else: assert not Workspace().restore_persisted_snapshot(loop.session_id,"loaded")


@pytest.mark.parametrize("phase", ["planning", "execution", "synthesis", "error"])
def test_ingestion_commit_does_not_bypass_scope(engine, phase):
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    loop,_=engine
    called=[]
    if phase in {'planning','synthesis'}:
        with pytest.raises(ValueError,match='Unsupported workspace scope phase'):
            WorkspaceScopeSnapshot(phase=phase)
    else:
        # Explicit component precondition owned by this actual loop. No tool,
        # model or arbitrary context setter receives an ingestion authority.
        loop._AgentLoop__context_operation('bind_dispatch',WorkspaceScopeSnapshot(phase=phase,session_id=loop.session_id))
        if phase=='execution':
            with pytest.raises(ValueError,match='ingestion_scope'):
                loop.context.workspace.commit_ingestion(lambda:called.append(True))
        else:
            assert loop.context.workspace.commit_ingestion(lambda:called.append(True)).startswith('Error:')
    assert called==[]


def test_ingestion_disk_rollback_failure_is_explicit_and_memory_restores(engine, monkeypatch, tmp_path):
    from data_agent.utils import atomic_files
    loop,cfg=engine;ws=loop.context.workspace
    source=tmp_path/"current.csv";source.write_text("amount\n10\n20\n",encoding="utf-8")
    assert not input_original_result(loop,"load_data",{"source":str(source),"name":"loaded"}).is_error
    before=ws._publication_data_identity("loaded"); original=atomic_files.replace_file
    source.write_text("amount\n100\n200\n",encoding="utf-8")
    calls=[]
    def fail(source,destination,**kw):
        if destination.name=="loaded.pkl" or destination.name=="loaded.parquet":
            calls.append(True)
            if len(calls)==1:
                original(source,destination,**kw)
                raise OSError("write committed, then device unavailable")
            raise OSError("rollback device unavailable")
        return original(source,destination,**kw)
    with monkeypatch.context() as patch:
        def at_dispatch():patch.setattr(atomic_files,"replace_file",fail)
        result=input_original_result(loop,"reload_data",{"source":str(source),"name":"loaded"},before_execute=at_dispatch)
    assert calls and result.is_error and "rollback incomplete" in result.summary
    assert ws._publication_data_identity("loaded")==before
    assert not ws._publication_dataset_exists("loaded__history")


@pytest.mark.parametrize("withdrawn",[False,True])
def test_one_native_curve_receipt_across_sections_has_one_complete_visible_product(engine,withdrawn):
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.publication.contracts import HostSnapshot
    from data_agent.agent.publication.service import PublicationService
    from tests.test_trusted_publication_pipeline import accept_all
    loop,_=engine
    persist_original_data(loop,"retention",pd.DataFrame({'day':range(1,8),'value':[.55,.42,.31,.24,.18,.13,.10]}))
    rid,_=execute(loop,"curve_fitting",{"name":"retention","x_col":"day","y_col":"value","scenario_points":[30]})
    facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    selected=[c for c in facts if c['basis_refs'][0]['result_path'] in [['points'],['fits'],['scenarios']]
              or len(c['basis_refs'][0]['result_path'])==3 and c['basis_refs'][0]['result_path'][0]=='points']
    r1={'id':'observed','text':'交付全部观测及拟合','source_turn':'user1','claim_ids':[c['id'] for c in selected if c['basis_refs'][0]['result_path']!=['scenarios']],
        'open_purposes':['interpretation'],'artifact_ids':[],'gap':None,'withdrawn':False}
    r2={**r1,'id':'scenario','text':'交付D30未验证情景','claim_ids':[c['id'] for c in selected if c['basis_refs'][0]['result_path']==['scenarios']],
        'open_purposes':[],'withdrawn':withdrawn}
    snap=freeze_host_snapshot(session_id=loop.session_id,turn_id='curve',history_revision=1,requirement_revision=1,mode='analysis',
        requirements=[r1,r2],claims=selected,artifacts=[],data_identities={'retention':loop.context.workspace.get_data_identity('retention')})
    sections=[{'requirement_ids':[r['id']],'parts':[{'kind':'claim','ref':cid} for cid in r['claim_ids']]+(
        [{'kind':'text','purpose':'interpretation','text':'仅说明当前观测；情景未验证。','claim_refs':r['claim_ids']}] if r['id']=='observed' else [])} for r in [r1,r2]]
    answer=compose_component(PublicationService(snap,auditor=accept_all), sections=_component_json.loads(json.dumps({'schema': CURRENT_ANSWER_SCHEMA, 'sections': sections})).get('sections', [])).as_dict()
    assert answer['body'].count(selected[0]['limitations'][0])==1
    assert answer['body'].split('\n\n').count('实际观测')==1 and answer['body'].split('\n\n').count('拟合模型与误差')==1
    assert ('| 30 |' in answer['body']) is not withdrawn
    active=set(r1['claim_ids']+([] if withdrawn else r2['claim_ids']))
    traces=[t for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted']
    assert {t['ref'] for t in traces}==active
    for t in traces:
        assert answer['body'][t['start']:t['end']]==span_text(answer, t)
    assert len({(t['start'],t['end']) for t in traces})==1


@pytest.mark.parametrize('fault',[None,'receipt','hash','version','parameters','unit','display','scope','metric','value'])
def test_curve_leaf_reuses_only_its_exact_original_product(fault):
    from tests.test_trusted_publication_pipeline import claim
    from data_agent.agent.publication.renderer import Renderer
    parent=claim('parent',[{'x':1,'y':120}]);parent['basis_refs'][0]['result_path']=['points']
    parent['target']={'tool':'curve_fitting','metric':'amount','parameters':{'x_col':'x','y_col':'amount'}}
    leaf=deepcopy(parent);leaf.update(id='leaf',label='leaf',value=120);leaf['basis_refs'][0]['result_path']=['points',0,'y']
    leaf['scope']['time_scope']=''
    if fault=='receipt':leaf['basis_refs'][0]['receipt_id']='other'
    if fault=='hash':leaf['basis_refs'][0]['result_sha256']='sha256:'+'b'*64
    if fault=='version':leaf['basis_refs'][0]['data_identities']['orders']['version_id']='v2'
    if fault=='parameters':leaf['target']['parameters']['zero_values']='exclude'
    if fault=='unit':leaf['unit']='USD'
    if fault=='display':leaf['target']['curve_display']={'basis':'plan_declaration','value_scale':'fraction'}
    if fault=='scope':leaf['scope']['time_scope']='another-window'
    if fault=='metric':leaf['target']['metric']='cost'
    if fault=='value':leaf['value']=999
    renderer=Renderer();renderer.bind_products([parent,leaf])
    for c in [parent,leaf]:renderer.add_claim(c,part_id=c['id'],ref=c['id'],requirement_ids=[c['id']])
    body=renderer.body
    assert len({(t['start'],t['end']) for t in renderer.trace if t['kind']=='claim'})==(1 if fault is None else 2)
    assert all(body[t['start']:t['end']]==t['rendered_text'] for t in renderer.trace)


@pytest.mark.parametrize('different_scope', [False, True])
def test_curve_metadata_only_display_composes_context_without_parent_tables(different_scope):
    from tests.test_trusted_publication_pipeline import claim
    from data_agent.agent.publication.renderer import Renderer
    products = []
    for label, value in [('status', 'fitted'), ('claim_ceiling', {'causal':False}),
                         ('zero_value_semantics', 'observed'), ('effective_n', 7)]:
        item = claim(label, value)
        item['basis_refs'][0]['tool_name'] = 'curve_fitting'
        item['basis_refs'][0]['result_path'] = [label]
        item['target'] = {'tool':'curve_fitting','metric':None,'parameters':{'zero_values':'keep'}}
        item['limitations'] += ['拟合情景未经外推验证。']
        products.append(item)
    if different_scope:
        products[-1]['scope']['population'] = 'different population'
    renderer = Renderer()
    renderer.bind_products(products)
    for item in products:
        renderer.add_claim(item, part_id=item['id'], ref=item['id'], requirement_ids=['r'])
    body = renderer.body
    assert body.count('来源与口径：') == 1
    assert ('different population' in body) is different_scope
    assert body.count('拟合情景未经外推验证。') == 1
    if different_scope:assert '共同限制（适用于：orders）' in body
    assert all(label in body.replace('\\_', '_') for label in ('status','claim_ceiling','zero_value_semantics','effective_n'))
    assert 'fitted' in body and 'false' in body and 'observed' in body and '7' in body
    assert {t['ref'] for t in renderer.trace} == {c['id'] for c in products}
    assert all(body[t['start']:t['end']] == t['rendered_text'] for t in renderer.trace)


def test_actual_curve_metadata_only_view_keeps_receipt_values_and_one_context(engine):
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.publication.renderer import Renderer
    loop, _ = engine
    persist_original_data(loop,'retention',pd.DataFrame({'day':range(1,8),
        'value':[.55,.42,.31,.24,.18,.13,.10]}))
    rid, _ = execute(loop,'curve_fitting',{'name':'retention','x_col':'day','y_col':'value',
                                         'scenario_points':[30]})
    products = resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    metadata = [c for c in products if c['basis_refs'][0]['result_path'][0]
                not in ('points','fits','scenarios')]
    assert {c['basis_refs'][0]['result_path'][0] for c in metadata} >= {
        'effective_n','parameters','zero_value_semantics','claim_ceiling','status'}
    original = deepcopy(metadata)
    renderer = Renderer()
    renderer.bind_products(metadata)
    for c in metadata:
        renderer.add_claim(c, context=products, part_id=c['id'], ref=c['id'])
    body = renderer.body
    assert metadata == original
    assert body.count('来源与口径：retention；') == 1
    assert all(body.count(note)==1 for note in metadata[0]['limitations'])
    assert {t['ref'] for t in renderer.trace} == {c['id'] for c in metadata}
    assert len({(t['start'],t['end']) for t in renderer.trace})==1
    for c in metadata:
        assert c['label'] in body.replace('\\_', '_')


def test_shared_curve_context_keeps_each_product_specific_prerequisite():
    from tests.test_trusted_publication_pipeline import claim
    from data_agent.agent.publication.renderer import Renderer
    products = [claim('first','fitted'), claim('second',7)]
    for c in products:
        c['target'] = {'tool':'curve_fitting','metric':None,'parameters':{}}
    products[0]['limitations'].append('此状态不代表样本量足够。')
    products[1]['limitations'].append('此计数未作业务实体去重。')
    renderer = Renderer()
    renderer.bind_products(products)
    for c in products:
        renderer.add_claim(c, part_id=c['id'], ref=c['id'])
    body = renderer.body
    assert body.count('来源与口径：')==1 and body.count('仅描述当前文件')==1
    assert 'first：此状态不代表样本量足够。' in body
    assert 'second：此计数未作业务实体去重。' in body


def test_one_limit_applicability_group_is_not_repeated_for_each_note():
    from tests.test_trusted_publication_pipeline import claim
    from data_agent.agent.publication.renderer import Renderer
    products=[claim('first',1),claim('second',2),claim('third',3)]
    for c in products:c['target']={'tool':'curve_fitting','metric':None,'parameters':{}}
    for c in products[:2]:c['limitations']+=['此组只描述已观测值。','此组没有外部验证。']
    renderer=Renderer();renderer.bind_products(products)
    for c in products:renderer.add_claim(c,part_id=c['id'],ref=c['id'])
    body=renderer.body
    assert body.count('first、second')==1
    assert body.count('此组只描述已观测值。')==1 and body.count('此组没有外部验证。')==1


@pytest.mark.parametrize('a,b', [(1e-06, 2e-06), (0.123456, 0.234567), (0, 20), (-10, -20)])
def test_native_comparison_uses_original_precision_not_display_rounding(engine,a,b):
    from data_agent.agent.publication.native import resolve_native_products
    loop,_=engine
    persist_original_data(loop,"orders",pd.DataFrame({"day":pd.date_range("2026-09-01",periods=12),"amount":[a]*6+[b]*6}))
    rid,result=execute(loop,"compare_periods",{"name":"orders","date_col":"day","metrics":"amount",
        "period_a":"2026-09-01~2026-09-06","period_b":"2026-09-07~2026-09-12"})
    facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    values={c["label"]:c["value"] for c in facts}
    assert values["amount：前期"]==pytest.approx(a*6,rel=1e-14,abs=0)
    assert values["amount：后期"]==pytest.approx(b*6,rel=1e-14,abs=0)
    assert values["amount：差值"]==pytest.approx((b-a)*6,rel=1e-14,abs=0)
    assert values["amount：相对变化"]==(None if a==0 else round((b-a)/abs(a)*100,2))
    if a==0.000001:
        assert result["metrics"]["amount"]["period_a"]==0
        assert values["amount：前期"]>0
