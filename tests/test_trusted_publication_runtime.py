from tests.support.source_units import external_source_write
from tests.support.rendered_text import span_text
from tests.support.publication_runtime import declare_review_original
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
import json as _component_json
from tests.support.component_drafts import component_candidate, component_draft, component_snapshot, persist_component_answer
from data_agent.agent.publication import runtime as _publication_owner
from data_agent.agent.publication import accepted_answers as accepted_answer_owner
from tests.support.publication_runtime import is_publication_review
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from tests.support.rendered_text import has_numeric_literal
from tests.support.publication_inputs import persist_original_data
from tests.support.source_units import changed_original_data
from tests.test_trusted_publication_semantics import engine
"""Publication contract tests: runtime. Shared fixtures have one owner."""
from data_agent.agent.publication.contracts import encode
from pathlib import Path
from tests.test_trusted_publication_semantics import execute
from types import SimpleNamespace
import json
import pytest
from tests.support.publication_runtime import AppClient, _NativeProductModel, draft, request

"""Application publication contract against actual session/history facilities."""


def test_registered_tool_through_snapshot_publish_cas_and_reload(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    loop,_=engine
    request(loop,"计算当前记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop,"describe_dataset",{"name":"orders"})
    snapshot=component_snapshot(loop)
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []))
    assert error is None and "12" in body
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=load_session(loop.session_id)
    message=saved["messages"][-1]
    accepted=read_answer(loop.session_id,message["answer_ref"])
    assert accepted["body"]==message["content"]==body
    assert accepted["requirement_outcomes"][0]["status"]=="answered"
    assert loop.context.analysis_state.accepted_answers==[message["answer_ref"]]


@pytest.mark.parametrize("fault",["history_revision","requirement_revision","data_version","dispatch_identity","save_failure"])
def test_commit_failure_exposes_no_success_and_preserves_prior_history(engine,monkeypatch,fault):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.review_observation import observed_turn,observe_commit
    from data_agent.session.history import push_messages
    from tests.test_native_business_contracts import seed
    loop,cfg=engine
    seed(loop)
    original='计算当前记录数'
    model=_NativeProductModel(original,'orders','describe_dataset',{'name':'orders','record_count':True},[
        {'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}}],
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'rows'}])
    def change_before_commit(loop,message,body):
        assert '12' in body and loop._accepted_answer['requirement_outcomes'][0]['status']=='answered'
        if fault=='history_revision':push_messages(loop.session_id,[{'role':'user','content':'新需求','request_id':'new'}])
        elif fault=='requirement_revision':loop.context.analysis_state.requirement_revision+=1
        elif fault=='dispatch_identity':
            receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset')
            receipt['execution_binding_ref']['sha256']='sha256:'+'0'*64
        elif fault=='data_version':
            import pandas as pd
            paths=list((cfg.sessions_resolved/loop.session_id/'data').glob('orders.*'))
            assert len(paths)==1
            path,=paths;previous=path.read_bytes()
            changed=pd.DataFrame({'amount':[99]})
            if path.suffix=='.parquet':changed.to_parquet(path,index=False)
            else:changed.to_pickle(path)
            assert path.read_bytes()!=previous
        else:
            import data_agent.session.history as store
            actual=store.save_session
            def fail_once(*a,**kw):
                monkeypatch.setattr(store,'save_session',actual)
                raise OSError('injected save failure')
            monkeypatch.setattr(store,'save_session',fail_once)
    loop.client=loop.auxiliary_llm_client=model
    with observe_commit(change_before_commit) as records:
        observed_turn(loop,original)
    assert len(records)==1,records
    record,=records
    assert record['error'],record
    assert record['before'].messages==record['after'].messages
    assert not loop.context.analysis_state.accepted_answers



def test_pure_knowledge_remains_empty_facts_with_loaded_data(engine):
    loop,_=engine
    execute(loop,"describe_dataset",{"name":"orders"})
    request(loop,"什么是回归分析？",kind="knowledge")
    loop.auxiliary_llm_client=_NativeProductModel('什么是回归分析？',None,None,[],[])
    loop.auxiliary_llm_client.review_originals.add('什么是回归分析？')
    loop.auxiliary_llm_client.review_texts.add('回归描述变量间的条件关系，不证明因果。')
    snapshot=component_snapshot(loop)
    assert snapshot.as_dict()["claims"]==[]
    rid=snapshot.as_dict()["requirements"][0]["id"]
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(encode({"schema":CURRENT_ANSWER_SCHEMA,"sections":[{"requirement_ids":[rid],"parts":[{"kind":"text","purpose":"knowledge","text":"回归描述变量间的条件关系，不证明因果。","claim_refs":[]}]}]})).get('sections', []))
    assert error is None and "回归" in body and loop._accepted_answer["audit_status"]=="reviewed"


def test_requirement_original_source_survives_actual_compaction_and_tamper_is_local(engine):
    from data_agent.agent.compact import compact_history,CompactState
    from data_agent.session.history import save_session,load_canonical_history
    from data_agent.agent.publication.requirements import project_requirements
    loop,cfg=engine
    request(loop,"计算当前记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    for i in range(12):
        loop.messages.extend([{"role":"assistant","content":"已说明方法及其适用限制。"*80},{"role":"user","content":"后续咨询"+str(i),"request_id":"later_"+str(i)}])
    fake=SimpleNamespace(chat=lambda *a,**kw:SimpleNamespace(text="已讨论方法，无新结论。"))
    compacted=compact_history(loop.session_id,fake,loop.messages,CompactState())
    save_session(compacted,loop.session_id,merge_protect=False)
    projected=component_snapshot(loop,_save=False).as_dict()["requirements"]
    from data_agent.agent.publication.deliveries import project_deliveries
    from data_agent.agent.request_requirements import business_delivery_proposals
    original=loop.context.analysis_state.answer_requirements[0]
    delivery,=business_delivery_proposals(original)
    projection=project_deliveries(loop.context.analysis_state.answer_requirements,[],state=loop.context.analysis_state)[1]
    assert projection[delivery['id']]['gap']['status']=='not_computed'
    assert not projected[0]['claim_ids']
    assert compacted[0].get('context_kind')=='compaction_summary'
    reference=compacted[0]["canonical_transcript"]
    archive=cfg.sessions_resolved/loop.session_id/"transcripts"/reference["filename"]
    archive.write_text("tampered",encoding="utf-8")
    projected=component_snapshot(loop,_save=False).as_dict()["requirements"]
    assert projected[0]["gap"]["status"]=="evidence_insufficient"


@pytest.mark.parametrize("streaming",[False,True])
@pytest.mark.parametrize("kind",["knowledge","result"])
def test_actual_sync_stream_terminal_owns_same_saved_answer_and_export(engine,monkeypatch,streaming,kind):
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.agent.workbench_view import build_workbench_view
    from data_agent.session.public_messages import assistant_replies
    loop,cfg=engine
    content="什么是回归分析？" if kind=="knowledge" else "计算当前记录数"
    scope=None if kind=="knowledge" else {"datasets":["orders"],"quantity":"rows"}
    loop.client=AppClient(loop,None if kind=="knowledge" else "describe_dataset",{"name":"orders"},authorization_permissions="none" if kind=="knowledge" else "all")
    if streaming:
        declare_review_original(loop,original=content)
        events=list(loop.stream_turn(content))
        assert not [e for e in events if e["type"] in {"error","suspended"}],events
        body="".join(e["text"] for e in events if e["type"]=="text_delta")
    else:
        declare_review_original(loop,original=content)
        body=loop.run_turn_structured(content).content
    stored=load_session(loop.session_id)
    terminal=stored["messages"][-1]
    assert terminal["content"]==body
    assert "answer_ref" in terminal,body
    accepted=read_answer(loop.session_id,terminal["answer_ref"])
    assert accepted["body"]==body and accepted["requirement_outcomes"][0]["status"]=="answered"
    expected_audits=1
    expected_authorizations=int(kind=="result")
    assert len(loop.client.native.audit_requests)==expected_audits
    assert len(loop.client.native.authorization_requests)==expected_authorizations
    assert loop.client.called==len(loop.client.native.calls)+1+expected_audits+len(loop.client.native.authorization_requests)
    assert accepted["audit_status"]=="reviewed"
    replies=assistant_replies(stored["messages"],loop.session_id)
    result=export_assistant_reply(loop.session_id,body,reply_id=replies[-1]["reply_id"])
    assert result["status"]=="exported",result
    path=cfg.sessions_resolved/loop.session_id/"reports"/result["artifact_path"].split("/")[-1]
    assert accepted["answer_id"] in path.read_text(encoding="utf-8") and body in path.read_text(encoding="utf-8")
    view=build_workbench_view(loop.context.analysis_state)
    assert {c["id"] for c in view["verified_conclusions"]}=={t["ref"] for t in accepted["render_trace"] if t["kind"]=="claim" and t["disposition"]=="accepted"}


def test_old_session_is_readonly_at_api_manager_and_direct_loop(engine):
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import save_session,load_canonical_history
    from data_agent.agent.publication.runtime import ReadOnlySessionError
    loop,_=engine
    save_session([{"role":"user","content":"原问题"},{"role":"assistant","content":"原回答"}],loop.session_id,merge_protect=False)
    before=load_canonical_history(loop.session_id)
    manager=AgentManager(client_factory=lambda **kw: (_ for _ in ()).throw(AssertionError("No client created for old session")))
    with pytest.raises(ReadOnlySessionError): manager.get_or_create(loop.session_id)
    with pytest.raises(ReadOnlySessionError):
        declare_review_original(loop,original="继续")
        loop.run_turn_structured("继续")
    app=create_app();app.config["agent_manager"]=manager
    with app.test_client() as client:
        response=client.get("/api/sessions/"+loop.session_id)
        assert response.status_code==200 and response.json["read_only"]
        response=client.post("/api/chat",json={"session_id":loop.session_id,"message":"继续"})
        assert response.status_code==409 and response.json["error_type"]=="legacy_session_readonly"
    assert load_canonical_history(loop.session_id)==before


def test_repeated_commit_is_one_terminal_one_reference(engine):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.review_observation import observed_turn,observe_commit
    from data_agent.agent.publication import runtime
    from data_agent.session.history import load_canonical_history
    from tests.test_native_business_contracts import seed
    loop,_=engine
    seed(loop)
    original='计算当前记录数'
    model=_NativeProductModel(original,'orders','describe_dataset',{'name':'orders','record_count':True},[
        {'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}}],
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'rows'}])
    loop.client=loop.auxiliary_llm_client=model
    result=observed_turn(loop,original)
    first=load_canonical_history(loop.session_id)
    assert len(loop.context.analysis_state.accepted_answers)==1 and '12' in result.content
    for _ in range(2):assert runtime.commit(loop,{'role':'assistant'},result.content) is None
    assert load_canonical_history(loop.session_id)==first and len(loop.context.analysis_state.accepted_answers)==1



def test_group_comparison_preserves_all_groups_including_new_group(engine):
    import pandas as pd
    from data_agent.agent.publication.native import resolve_native_products
    loop,_=engine
    persist_original_data(loop,"orders",pd.DataFrame({"day":pd.to_datetime(["2026-09-01"]*4+["2026-09-07"]*5),"group":["A","B","C","D","A","B","C","D","NEW"],"amount":[1,2,3,999,2,4,6,1998,8]}))
    from tests.support.publication_inputs import persist_original_data
    assert loop.context.workspace.persist_dataset(loop.session_id,'orders')
    loop.context.workspace.save_meta(loop.session_id)
    rid,result=execute(loop,"compare_periods",{"name":"orders","date_col":"day","metrics":"amount","dimensions":"group","period_a":"2026-09-01~2026-09-06","period_b":"2026-09-07~2026-09-12"})
    facts=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    assert len(result["comparisons"])==5 and len([c for c in facts if c.get("target",{}).get("metric")=="amount"])==20
    assert next(row for row in result["comparisons"] if row["dimension"]=="NEW")["amount"]["exact_aggregates"]=={"a":None,"b":8,"diff":None}


def _current_curve_mapping(loop):
    from data_agent.agent.confirmation import runtime as confirmation_runtime
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_tool_receipt
    arguments={'question':'确认留存序列的原数据尺度', 'measurement_mapping':{
        'exact_span':'留存序列','dataset':'orders','column':'retention',
        'x_column':'day','x_start':1,'x_end':7}}
    authorize_existing_request(loop,permitted=('ask_user_question','curve_fitting'),
        proposed=[ToolCall('original_curve_mapping','ask_user_question',arguments)])
    receipt,result=native_tool_receipt(loop,'automatic','ask_user_question',arguments,
        call_id='original_curve_mapping')
    assert not receipt and result.get('status')=='suspended',result
    service=confirmation_runtime.confirmation_service(loop)
    candidate=service.checkpoint(loop.session_id)
    assert candidate.source=='host_measurement_mapping.v1'
    return service,candidate


@pytest.mark.parametrize("response,unit,shown",[("fraction","proportion","10%"),("percentage_points","percent","0.1%"),("skipped",None,"单位未知")])
def test_actual_curve_points_use_only_current_durable_scale(engine,response,unit,shown):
    from data_agent.agent.confirmation.runtime import build_action_registry
    from data_agent.agent.confirmation.declared_measurements import build_measurement_mapping_candidate
    from data_agent.agent.confirmation.service import ConfirmationService
    from data_agent.session.history import load_canonical_history
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.publication.renderer import claim_text
    import pandas as pd
    loop,cfg=engine
    persist_original_data(loop,"orders",pd.DataFrame({"day":range(1,8),"retention":[.55,.42,.31,.24,.18,.13,.1]}))
    request(loop,"解释留存序列",{'kind': 'series', 'scope': {'datasets': ['orders'], 'metrics': ['retention']}})
    service,candidate=_current_curve_mapping(loop)
    version=candidate.version
    if response=="skipped": service.skip(loop.session_id,candidate.confirmation_id,version,"scale_skip")
    else: service.respond(loop.session_id,candidate.confirmation_id,response,version,"scale_answer")
    rid,_=execute(loop,"curve_fitting",{"name":"orders","x_col":"day","y_col":"retention"})
    claims=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    point=next(c for c in claims if c["basis_refs"][0]["result_path"]==["points",6,"y"])
    assert point["value"]==.1 and point["unit"]==unit and shown in claim_text(point)
    with changed_original_data(loop,"orders",pd.DataFrame({"day":range(1,8),"retention":[.5]*7})):
        with pytest.raises(ValueError): resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]


@pytest.mark.parametrize("streaming",[False,True])
@pytest.mark.parametrize("answer",["raw","skipped","cancelled"])
def test_actual_business_confirmation_resume_publishes_once_and_replay_does_not_execute(engine,monkeypatch,streaming,answer):
    from data_agent.agent.confirmation.runtime import build_action_registry
    from data_agent.agent.confirmation.declared_measurements import build_measurement_mapping_candidate
    from data_agent.agent.confirmation.service import ConfirmationService
    from data_agent.session.history import load_canonical_history,load_session
    loop,cfg=engine
    request(loop,"确认金额口径并计算记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    from data_agent.agent.request_context import ensure_request_root
    ensure_request_root(loop)  # The suspended app fixture retains its original canonical request.
    from tests.support.publication_runtime import kernel_request_frame
    from data_agent.llm.client import ToolCall
    kernel_request_frame(loop,['ask_user_question'],proposed=[ToolCall('original_mapping','ask_user_question',{'question':'确认金额口径'})])
    current=load_canonical_history(loop.session_id)
    candidate=build_measurement_mapping_candidate(session_id=loop.session_id,turn_id=loop._publication_turn_id,workspace=loop.context.workspace,canonical_history=current,source_message_ref=current.messages[-1]["request_id"],exact_span="金额口径",dataset="orders",column="amount")
    from data_agent.agent.confirmation import runtime as confirmation_runtime
    confirmation_runtime.request_confirmation(loop,candidate)
    service=confirmation_runtime.confirmation_service(loop);record=service.checkpoint(loop.session_id)
    loop.client=AppClient(loop,"describe_dataset",{"name":"orders"})

    declare_review_original(loop,original="确认金额口径并计算记录数")

    def resume(response=answer,key="business_answer"):
        if streaming:
            events=list(loop.resume_turn_streaming(record.confirmation_id,response,expected_version=record.version,idempotency_key=key))
            assert not [e for e in events if e["type"]=="error"],events
            return "".join(e["text"] for e in events if e["type"]=="text_delta")
        return loop.resume_turn(record.confirmation_id,response,expected_version=record.version,idempotency_key=key).content
    body=resume()
    message=load_session(loop.session_id)["messages"][-1]
    assert message["content"]==body and message.get("answer_ref"),body
    saved=load_canonical_history(loop.session_id)
    calls=loop.client.called
    assert resume()==body and loop.client.called==calls and load_canonical_history(loop.session_id)==saved
    # A different operation is validated by the same confirmation kernel, never cached as success.
    if not streaming:
        assert resume("unconfirmed","different_answer").startswith("Error:")
        assert loop.client.called==calls and load_canonical_history(loop.session_id)==saved



def _current_evidence_chart(loop):
    # Component setup: real producer, current public catalogue and typed frame.
    # This does not replace the separately exercised ordinary AgentLoop chain.
    from data_agent.agent.publication.turns import bind_turn_owner
    from tests.support.publication_runtime import kernel_request_frame
    (loop.auxiliary_llm_client or loop.client).review_titles.add('Chart')
    kernel_request_frame(loop,['create_chart'])
    execute(loop,'describe_dataset',{'name':'orders','record_count':True})
    claims=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict()['claims']
    row,=[c for c in claims if c['target'].get('tool')=='describe_dataset' and c['target'].get('statistic')=='rows']
    _publication_owner.publication_prompt(loop)
    frame=kernel_request_frame(loop,['create_chart'])
    with bind_turn_owner(loop,frame):
        return execute(loop,'create_chart',{'data':'orders','chart_type':'line',
            'x_col':'day','y_col':'amount','purpose':'evidence','evidence_ids':row['id']})

def test_actual_chart_receipt_binds_artifact_and_missing_file_fails_commit(engine,monkeypatch):
    from data_agent.session.history import load_canonical_history
    import plotly.graph_objects as go
    monkeypatch.setattr(go.Figure,"to_image",lambda *a,**kw: (_ for _ in ()).throw(RuntimeError("first static failure")))
    loop,cfg=engine
    request(loop,"画当前金额趋势",{'kind': 'chart', 'scope': {'datasets': ['orders']}},kind="result")
    rid,result=_current_evidence_chart(loop)
    assert rid,result
    snapshot=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop);host=snapshot.as_dict()
    assert len(host["artifacts"])==1 and host["requirements"][0]["artifact_ids"]==[host["artifacts"][0]["id"]]
    body,error=_publication_owner.publish(loop,component_draft(snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', [])));assert error is None and "charts/" in body
    before=load_canonical_history(loop.session_id)
    artifact=cfg.sessions_resolved/loop.session_id/host["artifacts"][0]["path"]
    artifact.unlink()
    assert _publication_owner.commit(loop,{"role":"assistant"},body)
    assert load_canonical_history(loop.session_id)==before and loop.context.analysis_state.accepted_answers==[]


def test_forecast_status_without_forecast_does_not_complete_requirement(engine):
    loop,_=engine
    request(loop,"预测未来三期金额",{'kind': 'forecast', 'scope': {'datasets': ['orders'], 'metrics': ['amount']}})
    execute(loop,"forecast",{"name":"orders","target_col":"amount","date_col":"day","periods":3})
    snapshot=component_snapshot(loop)
    from data_agent.agent.publication.deliveries import project_deliveries
    from data_agent.agent.request_requirements import business_delivery_proposals
    root=loop.context.analysis_state.answer_requirements[0]
    delivery,=business_delivery_proposals(root)
    host=snapshot.as_dict()
    projection=project_deliveries(loop.context.analysis_state.answer_requirements,host['claims'],state=loop.context.analysis_state)[1]
    assert not projection[delivery['id']]['claim_ids']
    assert not any(c['target'].get('business_product',{}).get('kind')=='forecast' for c in host['claims'])
    # The original limited receipt and missing result remain the oracle.
    # A disclosure paragraph is not an independently requested forecast.
    loop.client.expected_result_available=False
    sections=_component_json.loads(draft(snapshot))['sections']
    body,error=component_candidate(loop,snapshot=snapshot,sections=sections);assert error is None
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="evidence_insufficient"
    assert "实际预测序列" in body


def test_different_result_goals_cannot_share_one_identical_candidate_mapping(engine):
    from data_agent.agent.publication.deliveries import project_deliveries
    from data_agent.agent.publication.native import resolve_native_products
    loop,_=engine
    scope={'datasets':['orders'],'metrics':['amount'],'quantity':'mean'}
    root=request(loop,'金额均值和最大值',[
        {'kind':'measurement','scope':scope},
        {'kind':'measurement','scope':dict(scope,quantity='max')}])
    rid,_=execute(loop,'describe_dataset',{'name':'orders'})
    # Isolate a lost max product at the projector boundary. The independently
    # typed max need must not borrow the real mean's candidate or completion.
    facts=[c for c in resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        if c.get('target',{}).get('statistic')!='max']
    projection=project_deliveries(loop.context.analysis_state.answer_requirements,facts,
        state=loop.context.analysis_state)[1]
    from data_agent.agent.request_requirements import business_delivery_proposals
    mean,maximum=business_delivery_proposals(root)
    assert projection[mean['id']]['claim_ids'] and projection[mean['id']]['gap'] is None
    assert not projection[maximum['id']]['claim_ids']
    assert projection[maximum['id']]['gap']['status']=='not_computed'


def test_rewording_uses_exact_original_answer_and_its_current_receipts(engine, monkeypatch):
    from copy import deepcopy
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import Response, ToolCall
    from tests.support.execution_authorization import authorization_response, is_authorization_request
    from tests.support.publication_runtime import NativeRewriteModel, published_refs
    from tests.test_n2_current_evidence import DirectMain
    from tests.test_native_business_contracts import seed

    loop, cfg = engine
    seed(loop)
    for prompt, arguments in (
        ('原记录清单，报告 orders 的记录数。', {'name':'orders','record_count':True,'sum_columns':[]}),
        ('独立金额清单，报告 orders 的 amount 合计。', {'name':'orders','record_count':False,'sum_columns':['amount']}),
    ):
        loop.client = loop.auxiliary_llm_client = DirectMain('describe_dataset', arguments)
        declare_review_original(loop,original=prompt)
        loop.run_turn_structured(prompt)
    state = loop.context.analysis_state
    selected, other = deepcopy(state.accepted_answers)
    original = read_answer(loop.session_id, selected)
    other_answer = read_answer(loop.session_id, other)
    receipts = deepcopy(state.tool_receipts)

    class Rewrite(NativeRewriteModel):
        def __init__(self):
            super().__init__()
            self.material = []

        def chat(self, messages, system='', tools=None, **kwargs):
            if is_authorization_request(tools):
                return authorization_response(json.loads(messages[-1]['content']), permitted=(),
                                              answer_id=selected['answer_id'])
            if '</accepted_answer_contract>\n' not in system:
                return super().chat(messages, system=system, tools=tools, **kwargs)
            view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
            from tests.support.rewrite_author import supplied_material, rewrite_response
            slot, = [slot for slot, answer in view['answer_slots'].items() if answer == selected['answer_id']]
            self.material.append(supplied_material(view, messages, slot))
            return rewrite_response(view, source_answer=slot, audience='plain', scope='turn',
                                    content=[], call_id='exact_reword')

    model = Rewrite()
    loop.client = loop.auxiliary_llm_client = model
    declare_review_original(loop,original='请把原记录清单给业务同事简短解释。')
    loop.run_turn_structured('请把原记录清单给业务同事简短解释。')
    rewritten = read_answer(loop.session_id, state.accepted_answers[-1])
    assert published_refs(rewritten, 'claim') == published_refs(original, 'claim')
    assert set(published_refs(rewritten, 'claim')).isdisjoint(published_refs(other_answer, 'claim'))
    material, = model.material
    assert material['answer_id'] == original['answer_id'] and material['body'] == original['body']
    assert state.tool_receipts == receipts

    reference_path = cfg.sessions_resolved / loop.session_id / selected['path']
    before = deepcopy(state.accepted_answers)
    with monkeypatch.context() as fault:
        read_bytes = Path.read_bytes
        def selected_missing(path):
            if path == reference_path:
                raise FileNotFoundError(path)
            return read_bytes(path)
        fault.setattr(Path, 'read_bytes', selected_missing)
        declare_review_original(loop,original='请再次改写刚才所指的原记录清单。')
        loop.run_turn_structured('请再次改写刚才所指的原记录清单。')
        assert state.accepted_answers == before and state.tool_receipts == receipts
        assert model.material == [material]
        assert read_answer(loop.session_id, other) == other_answer
    assert read_answer(loop.session_id, selected) == original


def test_workbench_api_after_restart_reads_same_answer_and_original_saved_data(engine,monkeypatch):
    from data_agent.web.app import create_app
    loop,cfg=engine
    request(loop,"计算当前记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop,"describe_dataset",{"name":"orders"})
    snapshot=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []));assert error is None
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    app=create_app()
    # Request under another context is the same no-loop-on-server-restart path.
    from data_agent.agent.context import AgentContext,use_agent_context
    from data_agent.session.workspace import Workspace
    def inspect_cold():
        with use_agent_context(AgentContext(session_id="other",workspace=Workspace())):
            with app.test_client() as client:
                response=client.get("/api/sessions/"+loop.session_id+"/trust")
                assert response.status_code==200,response.json
                assert {c["id"] for c in response.json["workbench"]["verified_conclusions"]}=={t["ref"] for t in loop._accepted_answer["render_trace"] if t["kind"]=="claim" and t["disposition"]=="accepted"}
                data=cfg.sessions_resolved/loop.session_id/"data"/"orders.parquet"
                if not data.exists(): data=data.with_suffix(".pkl")
                data.unlink()
                response=client.get("/api/sessions/"+loop.session_id+"/trust")
                assert response.json["workbench"]["verified_total"]==0

    from contextvars import Context
    Context().run(inspect_cold)


def test_workbench_invalidates_only_claims_using_changed_source(engine):
    from data_agent.agent.workbench_view import build_workbench_view
    import pandas as pd
    loop,_=engine
    persist_original_data(loop,"independent",pd.DataFrame({"value":[1,2,3]}))
    request(loop,"计算两个来源各自的记录数",[{"kind":"measurement","scope":{"datasets":[n],"quantity":"rows"}} for n in ["orders","independent"]])
    execute(loop,"describe_dataset",{"name":"orders"})
    execute(loop,"describe_dataset",{"name":"independent"})
    snapshot=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []));assert error is None
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    initial=build_workbench_view(loop.context.analysis_state)
    independent={c["id"] for c in initial["verified_conclusions"] if c["dataset"]=="independent"}
    orders={c["id"] for c in initial["verified_conclusions"] if c["dataset"]=="orders"}
    assert independent and orders
    with changed_original_data(loop,"orders",pd.DataFrame({"amount":[99]})) as changed:
        view=build_workbench_view(changed.context.analysis_state)
    assert {c["id"] for c in view["verified_conclusions"]}==independent
    assert {r["id"] for r in view["pending_findings"] if r["status"]=="stale"}==orders


def test_curve_scale_original_confirmation_survives_compaction(engine):
    from data_agent.agent.confirmation.runtime import build_action_registry
    from data_agent.agent.confirmation.declared_measurements import build_measurement_mapping_candidate
    from data_agent.agent.confirmation.service import ConfirmationService
    from data_agent.agent.compact import compact_history,CompactState
    from data_agent.session.history import load_canonical_history,save_session
    from data_agent.agent.publication.native import resolve_native_products
    import pandas as pd
    loop,cfg=engine
    persist_original_data(loop,"orders",pd.DataFrame({"day":range(1,8),"retention":[.55,.42,.31,.24,.18,.13,.1]}))
    request(loop,"解释留存序列",{'kind': 'series', 'scope': {'datasets': ['orders'], 'metrics': ['retention']}})
    service,candidate=_current_curve_mapping(loop)
    service.respond(loop.session_id,candidate.confirmation_id,"fraction",service.checkpoint(loop.session_id).version,"scale_answer")
    for i in range(12): loop.messages.extend([{"role":"assistant","content":"已说明方法及其适用限制。"*80},{"role":"user","content":"后续咨询"+str(i),"request_id":"later_"+str(i)}])
    compacted=compact_history(loop.session_id,SimpleNamespace(chat=lambda *a,**kw:SimpleNamespace(text="只保留方法摘要。")),loop.messages,CompactState())
    save_session(compacted,loop.session_id,extra_meta={"publication_schema":"answer_bindings.v2"},merge_protect=False)
    loop.messages[:]=compacted;loop._last_jsonl_idx=len(compacted)
    rid,_=execute(loop,"curve_fitting",{"name":"orders","x_col":"day","y_col":"retention"})
    point=next(c for c in resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0] if c["basis_refs"][0]["result_path"]==["points",6,"y"])
    assert point["unit"]=="proportion" and point["value"]==.1
    archive=cfg.sessions_resolved/loop.session_id/"transcripts"/compacted[0]["canonical_transcript"]["filename"]
    archive.write_text("tampered",encoding="utf-8")
    point=next(c for c in resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0] if c["basis_refs"][0]["result_path"]==["points",6,"y"])
    assert point["unit"] is None and point["value"]==.1


@pytest.mark.parametrize("fault",[None,"save_failure"])
def test_actual_http_sse_terminal_agrees_with_accepted_body_and_durable_run(engine,monkeypatch,fault):
    from data_agent.web.app import create_app
    from data_agent.web.run_state import RunStates
    from data_agent.session.history import load_session
    loop,_=engine
    content="Compute current row count"
    class IntermediateClient(AppClient):
        def chat(self,*args,**kwargs):
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kwargs.get('tools')):
                return super().chat(*args,**kwargs)
            response=super().chat(*args,**kwargs)
            if response.has_tool_calls: response.text="Unaccepted intermediate assertion: 999 rows."
            return response
    actual_arguments={"name":"orders","record_count":True,"sum_columns":[]}
    loop.client=IntermediateClient(loop,"describe_dataset",actual_arguments)
    if fault:
        import data_agent.session.history as store
        original=store.commit_accepted_answer
        def fail(*a,**kw): raise OSError("injected durable commit failure")
        monkeypatch.setattr(store,"commit_accepted_answer",fail)
    runs=RunStates()
    manager=SimpleNamespace(get_or_create=lambda **kwargs:loop,runs=runs)
    app=create_app();app.config["agent_manager"]=manager
    with app.test_client() as client:
        response=client.post("/api/chat",json={"session_id":loop.session_id,"message":content})
        assert response.status_code==200
        events=[]
        for block in response.get_data(as_text=True).split("\n\n"):
            if block.startswith("event:"):
                event,data=block.split("\ndata: ",1)
                events.append((event[7:],json.loads(data)))
    terminals=[data for event,data in events if event=="turn_end"]
    assert len(terminals)==1 and runs.snapshot(loop.session_id)["turn_id"]==terminals[0]["turn_id"]
    body="".join(data["text"] for event,data in events if event=="text_delta")
    assert not has_numeric_literal(body, '999') and "answer_bindings.v2" not in body
    assert terminals[0]["status"]==runs.snapshot(loop.session_id)["status"]==("failed" if fault else "completed")
    saved=load_session(loop.session_id)["messages"]
    progress=[data for event,data in events if event=='tool_call']
    assert progress and all('arguments' not in data and data['name'] and data['tool_call_id'] for data in progress)
    actual=[call for message in saved for call in message.get('tool_calls',())
        if call['function']['name']=='describe_dataset']
    assert actual and json.loads(actual[0]['function']['arguments'])==actual_arguments
    if fault:
        assert body=="" and loop.context.analysis_state.accepted_answers==[]
        assert not [m for m in saved if m.get("answer_ref")]
    else:
        terminal=next(m for m in reversed(saved) if m.get("answer_ref"))
        assert terminal["content"]==body==terminals[0]["reply_content"]
        assert len(loop.context.analysis_state.accepted_answers)==1


def test_pure_consultation_after_accepted_analysis_keeps_old_answer_without_reopening_it(engine,monkeypatch):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    loop,_=engine
    first="Compute current row count"
    loop.client=AppClient(loop,"describe_dataset",{"name":"orders"})
    declare_review_original(loop,original=first)
    original=loop.run_turn_structured(first).content
    first_ref=load_session(loop.session_id)["messages"][-1]["answer_ref"]
    current="Explain regression as general knowledge"
    from copy import deepcopy

    class Capture(AppClient):
        main_messages = None

        def chat(self, messages, system='', **kwargs):
            if '</accepted_answer_contract>' in system:
                self.main_messages = deepcopy(messages)
            return super().chat(messages, system=system, **kwargs)

    loop.client = Capture(loop, authorization_permissions="none")
    declare_review_original(loop,original=current)
    response=loop.run_turn_structured(current).content
    ref=load_session(loop.session_id)["messages"][-1]["answer_ref"]
    accepted=read_answer(loop.session_id,ref)
    assert accepted["source_snapshot"]["claims"]==[] and len(accepted["requirement_outcomes"])==1
    assert accepted["requirement_outcomes"][0]["status"]=="answered"
    assert len(loop.client.native.authorization_requests)==0
    assert accepted["audit_status"]=="reviewed" and loop.client.called==2
    assert len(loop.client.native.audit_requests)==1 and loop.client.native.calls==[]
    assert [m['content'] for m in loop.client.main_messages if m['role'] == 'user'] == [first, current]
    assert any(m['role'] == 'assistant' and m['content'] == original for m in loop.client.main_messages)
    assert read_answer(loop.session_id,first_ref)["body"]==original
    assert first not in response and len(loop.context.analysis_state.answer_requirements)==2


def test_actual_requirement_withdrawal_publishes_one_terminal_without_reviving_old_values(engine,monkeypatch):
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import published_refs
    from tests.test_native_business_contracts import PublicModel
    loop,_=engine
    first='Compute current row count'
    loop.client=AppClient(loop,'describe_dataset',{'name':'orders'})
    declare_review_original(loop,original=first)
    loop.run_turn_structured(first)
    state=loop.context.analysis_state;rid=state.answer_requirements[0]['id']
    previous=read_answer(loop.session_id,state.accepted_answers[0])
    current='Withdraw row count requirement'
    model=PublicModel([('withdraw_current_analysis',{})],root_kind='operation')
    loop.client=loop.auxiliary_llm_client=model
    declare_review_original(loop,original=current)
    events=list(loop.stream_turn(current))
    assert not [e for e in events if e['type']=='error'],events
    terminal=load_session(loop.session_id)['messages'][-1]
    accepted=read_answer(loop.session_id,terminal['answer_ref'])
    assert accepted['body'] and accepted['body']==''.join(e['text'] for e in events if e['type']=='text_delta')
    assert not published_refs(accepted,'claim')
    assert all(not row['claim_ids'] and not row.get('context_claim_ids')
        for row in accepted['source_snapshot']['requirements'])
    statuses={o['requirement_id']:o['status'] for o in accepted['requirement_outcomes']}
    current_goal=next(r for r in accepted['source_snapshot']['requirements'] if r.get('request_root') and r.get('source_request')==current)
    assert statuses[rid]=='withdrawn' and statuses[current_goal['id']]=='answered'
    assert next(r for r in state.answer_requirements if r['id']==rid)['lifecycle_status']=='withdrawn'
    effect,=[e for e in accepted['source_snapshot']['effects'] if e['action']=='withdraw_current_analysis']
    assert effect['arguments']=={'scope':None} and 'withdraw_current_analysis' in model.calls
    assert len(state.accepted_answers)==2 and read_answer(loop.session_id,state.accepted_answers[0])==previous

@pytest.mark.parametrize("statistic,expected",[("mean",15.0),("max",20),("profit",None)])
def test_describe_statistics_keep_exact_field_identity_and_do_not_invent_other_statistics(engine,statistic,expected):
    loop,_=engine
    if expected is None:
        with pytest.raises(ValueError):request(loop,"请求 amount 的 "+statistic,{"kind":"measurement","scope":{"datasets":["orders"],"metrics":["amount"],"quantity":statistic}})
        assert not loop.context.analysis_state.answer_requirements
        return
    request(loop,"请求 amount 的 "+statistic,{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': statistic}})
    _,original=execute(loop,"describe_dataset",{"name":"orders"})
    snap=component_snapshot(loop);host=snap.as_dict()
    req=host["requirements"][0]
    owned=[c for c in host["claims"] if c["id"] in req["claim_ids"]]
    body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []))
    assert error is None
    if expected is None:
        assert not owned and loop._accepted_answer["requirement_outcomes"][0]["status"]!="answered"
    else:
        assert len(owned)==1 and owned[0]["value"]==expected
        assert owned[0]["basis_refs"][0]["result_path"]==["field_statistics",1,"stats",statistic]
        assert original["field_statistics"][1]["stats"][statistic]==expected
        assert owned[0]["unit"] is None


@pytest.mark.parametrize("status",["supported","inconclusive","causal","old_version","precommit_artifact","postcommit_artifact"])
def test_requested_hypothesis_state_and_gap_are_public_and_cannot_be_replaced_by_slope(engine,status):
    import pandas as pd
    from pathlib import Path
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.workbench_view import build_workbench_view
    from tests.test_native_business_contracts import PublicModel,seed,register_current_hypotheses
    from tests.support.review_observation import observed_turn
    loop,_=engine;seed(loop)
    positive=status in {'supported','precommit_artifact','postcommit_artifact'}
    candidate={'statement':'amount changes','claim_type':'causal' if status=='causal' else 'descriptive',
        'target_metrics':['amount'],'decision_rule':{'predicate':'changed'}}
    register_current_hypotheses(loop,[candidate])
    previous_count=len(loop.context.analysis_state.accepted_answers)
    class Model(PublicModel):
        def __init__(self):
            super().__init__([('continue_analysis',{}),
                ('analyze_time_series',{'name':'orders','date_col':'day','value_col':'amount'})],root_kind='result')
            self.review_originals.add('登记这些竞争假设；本轮仅登记候选，不验证成立。')
            self.hypothesis_relations={'amount changes':'supported' if positive else 'unresolved'}
            self.expected_result_available=positive;self.product_filters=[];self.fired=False
            from data_agent.tools.registry import registry
            for name,arguments in self.actions:assert not registry.get(name).argument_errors(arguments)
        def observe_host_review(self,request):
            super().observe_host_review(request)
            part,=[p for p in request['parts'] if p['kind']=='hypothesis']
            # The original measured trend is the explicit fixture proof, not
            # every optional auxiliary result emitted by the same producer.
            refs=[c['id'] for c in request['claims'] if c['id'] in part['claim_refs']
                and c.get('target',{}).get('tool')=='analyze_time_series'
                and c['target'].get('business_product',{}).get('parameters',{}).get('time_series_output')=='trend']
            assert refs
        def chat(self,messages,system='',tools=None,**kw):
            response=super().chat(messages,system,tools,**kw)
            # Fault injection never supplies semantic decisions from host state.
            terminal=any(c.name=='submit_answer' for c in response.tool_calls)
            if not self.fired and status=='old_version' and terminal:
                external_source_write(loop,'orders',pd.DataFrame({'amount':[1,1]}),restore=True);self.fired=True
            if not self.fired and status=='inconclusive' and terminal:
                loop.context.analysis_state.evidence_records=[];self.fired=True
            if not self.fired and status=='precommit_artifact' and is_publication_review(system):
                Path(loop.context.analysis_state.hypothesis_sets[0]['artifact_path']).write_text('{}',encoding='utf-8');self.fired=True
            return response
    model=Model();loop.client=loop.auxiliary_llm_client=model
    result=observed_turn(loop,'检验当前假设 h1')
    state=loop.context.analysis_state
    receipt=next(r for r in state.tool_receipts if r['tool_name']=='analyze_time_series')
    from data_agent.agent.publication.facts import load_receipt_result
    if status!='old_version':
        original=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])[2]
        assert original['data_points']==12
        assert loop.context.workspace.get('orders')['amount'].tolist()==[10]*6+[20]*6
    artifact=Path(state.hypothesis_sets[0]['artifact_path'])
    if status in {'old_version','precommit_artifact'}:
        assert model.fired and len(state.accepted_answers)==previous_count,result
        assert len([m for m in loop.messages if m.get('answer_ref')])==previous_count
        return
    assert len(model.audit_requests)==1 and len(state.accepted_answers)==previous_count+1,result
    ref=state.accepted_answers[-1]
    original_path=engine[1].sessions_resolved/loop.session_id/ref['path'];original_bytes=original_path.read_bytes()
    answer=read_answer(loop.session_id,ref)
    part,=answer['source_snapshot']['hypotheses'];hid=part['hypothesis_id']
    assert part['text']=='amount changes' and part['decision_rule']=={'predicate':'changed','metrics':['amount']}
    assert not any(c.get('unit')=='hypothesis_status' for c in answer['source_snapshot']['claims'])
    trace=next(t for t in answer['render_trace'] if t.get('kind')=='hypothesis' and t['ref']==hid)
    assert trace['semantic_reviewed'] is True and trace['relation']==('supported' if positive else 'unresolved')
    assert ('支持' if positive else '未决') in span_text(answer, trace)
    current=next(r for r in answer['source_snapshot']['requirements'] if r['text']=='检验当前假设 h1')
    assert (next(o for o in answer['requirement_outcomes'] if o['requirement_id']==current['id'])['status']=='answered')==positive
    if status=='postcommit_artifact':artifact.write_text('{}',encoding='utf-8')
    view=build_workbench_view(state);verified={c['id']:c for c in view['verified_conclusions']}
    if status=='supported':assert verified[hid]['relation']=='supported'
    else:
        assert hid not in verified
        pending=next(p for p in view['pending_findings'] if p['id']==hid)
        assert pending['status']==('stale' if status=='postcommit_artifact' else 'evidence_insufficient')
        if status!='postcommit_artifact':assert pending['relation']=='unresolved' and pending['gap']==span_text(answer, trace)
    assert read_answer(loop.session_id,ref)['body']==answer['body']
    assert original_path.read_bytes()==original_bytes

def _s3_distribution_id_save(name,value):
 import hashlib,os
 from data_agent.config import get_config
 root=Path(os.environ.get('DATA_AGENT_S3_DISTRIBUTION_ID_EVIDENCE',str(get_config().sessions_resolved/'distribution_id_evidence')))
 # A delegated original function and its own collected node may both write
 # the same semantic capture name. Keep each actual pytest node's originals
 # separate, while a duplicate within one node still fails open('x').
 current=os.environ.get('PYTEST_CURRENT_TEST','').rsplit(' (',1)[0]
 if current:root=root/('node_'+hashlib.sha256(current.encode('utf-8')).hexdigest())
 root.mkdir(parents=True,exist_ok=True)
 with (root/(name+'.json')).open('x',encoding='utf-8') as f:json.dump(value,f,ensure_ascii=False,indent=2,default=str)


def test_distribution_capture_keeps_delegate_and_original_nodes_separate_without_overwrite(engine,tmp_path,monkeypatch):
 import hashlib,os
 root=tmp_path/'captures'
 monkeypatch.setenv('DATA_AGENT_S3_DISTRIBUTION_ID_EVIDENCE',str(root))
 # Use the current node IDs for the delegate and the original TopN case.
 # Both reached the same capture before the split in fullg3f01.
 owners=[
  'tests/test_publication_runtime_chart_axes.py::test_s3_business_tables_existing_real_app_boundaries[top_n-descending]',
  'tests/test_publication_runtime_grouped_analysis.py::test_normal_app_topn_original_precision_exact_range_and_real_effect_sse_save_refresh_export[descending]',
 ]
 payloads=[{'owner':owner,'value':.423456789012345} for owner in owners]
 for owner,value in zip(owners,payloads):
  monkeypatch.setenv('PYTEST_CURRENT_TEST',owner+' (call)')
  _s3_distribution_id_save('normal_topn_descending',value)
 captured=sorted(root.rglob('normal_topn_descending.json'))
 assert len(captured)==2 and len({path.parent for path in captured})==2
 assert all(path.resolve().is_relative_to(root.resolve()) for path in captured)
 assert sorted(json.loads(path.read_text(encoding='utf-8'))['owner'] for path in captured)==sorted(owners)
 originals={path:path.read_bytes() for path in captured}
 for owner,value in zip(owners,payloads):
  path=next(path for path in captured if json.loads(originals[path])['owner']==owner)
  assert json.loads(originals[path])==value
  monkeypatch.setenv('PYTEST_CURRENT_TEST',owner+' (teardown)')
  with pytest.raises(FileExistsError):_s3_distribution_id_save('normal_topn_descending',{'overwritten':True})
 assert {path:path.read_bytes() for path in captured}==originals



def test_saved_selected_chart_projection_cold_consumers_and_replay_do_not_grant_catalogue(engine, monkeypatch):
    """Real saved AA reader/GET/SSE/export component; no two-turn/model/browser sign-off."""
    from copy import deepcopy
    from contextvars import Context
    from html.parser import HTMLParser
    import hashlib
    import plotly.graph_objects as go
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    import data_agent.agent.publication.runtime as runtime
    from data_agent.session.history import load_session, list_artifacts, session_charts_dir
    from data_agent.session.public_messages import public_messages, assistant_replies, accepted_chart_artifacts
    import data_agent.session.public_messages as projection
    from data_agent.tools.visualization import _save_chart
    from data_agent.tools.report import export_assistant_reply, export_session_history, _conversation_source
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.blueprints.chat import _feed_events
    from data_agent.web.event_bus import EventQueue

    loop, cfg = engine
    sid = loop.session_id
    monkeypatch.setattr(go.Figure, 'to_image', lambda *a, **kw: (_ for _ in ()).throw(RuntimeError('controlled first static failure')))
    # Reuse the existing actual_chart_receipt setup, not a hand-built AcceptedAnswer.
    request(loop, '画当前金额趋势', {'kind':'chart', 'scope':{'datasets':['orders']}}, kind='result')
    rid,result=_current_evidence_chart(loop)
    assert rid,result
    snapshot = _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop)
    body, error = _publication_owner.publish(loop,component_draft(snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', [])))
    assert error is None and _publication_owner.commit(loop, {'role':'assistant'}, body) is None
    saved = load_session(sid)
    message = saved['messages'][-1]
    answer = read_answer(sid, message['answer_ref'])
    selected, = answer['artifact_refs']
    selected_path = cfg.sessions_resolved / sid / selected['path']
    public_path = 'sessions/' + sid + '/' + selected['path']
    expected = [{key:selected[key] for key in ('id','type','description','sha256')} | {'path':public_path}]
    assert answer['body'] == body == message['content']
    assert message['answer_sha256'] == answer['content_sha256']
    assert message['answer_ref']['sha256'] == 'sha256:' + hashlib.sha256((cfg.sessions_resolved/sid/message['answer_ref']['path']).read_bytes()).hexdigest()
    # Real owned, registered extra chart has no selected AA authority.
    _save_chart(go.Figure(go.Scatter(x=[1,2], y=[901,902])), 'Unselected catalogue chart',
                {'title':'Unselected catalogue chart','purpose':'exploratory','validation_status':'valid'})
    catalogue = list_artifacts(sid)
    unselected, = [r for r in catalogue if r['type']=='chart' and r['path'] != public_path]
    original_charts = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in session_charts_dir(sid).iterdir() if p.is_file()}
    original_receipts = deepcopy(loop.context.analysis_state.tool_receipts)
    _, source = _conversation_source(sid, True)
    reads = []
    helper_calls = []
    def observed_artifacts(item, owner_sid, **kwargs):
        helper_calls.append((owner_sid, deepcopy(item.get('answer_ref')), item.get('content')))
        return accepted_chart_artifacts(item, owner_sid, **kwargs)
    original_read = accepted_answer_owner.read_answer
    def observed_read(session_id, reference):
        reads.append((session_id, deepcopy(reference)))
        return original_read(session_id, reference)
    with monkeypatch.context() as local:
        local.setattr(accepted_answer_owner, 'read_answer', observed_read)
        local.setattr(projection, 'accepted_chart_artifacts', observed_artifacts)
        default_public = public_messages(saved['messages'], sid)
        grouped = assistant_replies(saved['messages'], sid)
        assert reads == [] and all('accepted_artifacts' not in row for row in default_public)
        assert all('accepted_artifacts' not in row for row in grouped)
        grouped_owner, = [row for row in grouped if row.get('answer_ref') == message['answer_ref']]
        # Shared execute records a real receipt but appends no tool history.
        # This actual saved AA therefore has no legacy Chart saved display path.
        assert grouped_owner['chart_paths'] == [] and helper_calls == []
        assert Context().run(accepted_chart_artifacts, message, sid) == expected
        assert reads == [(sid, message['answer_ref'])]
    assert _conversation_source(sid, True, source)[1] == source
    # Progress for an unselected chart must never enter the accepted reply's export.
    tool_progress = {'role':'tool','content':'Chart saved: ' + unselected['path']}
    grouped, = assistant_replies([{'role':'assistant','reply_id':message['reply_id'],'tool_calls':[{'id':'chart'}]},
                                  tool_progress, message], sid)
    assert grouped['answer_ref'] == message['answer_ref'] and grouped['chart_paths'] == []

    # Truly cold GET: empty manager and detached Context, not the live workspace.
    app = create_app()
    app.config['agent_manager'] = AgentManager(client_factory=lambda **kw: object())
    def cold_get():
        with app.test_client() as http:
            response = http.get('/api/sessions/' + sid)
            assert response.status_code == 200
            return response.get_json()
    helper_calls.clear()
    with monkeypatch.context() as local:
        local.setattr(projection, 'accepted_chart_artifacts', observed_artifacts)
        cold = Context().run(cold_get)
        assert helper_calls == [(sid, message['answer_ref'], body)]
    owner, = [m for m in cold['messages'] if m.get('answer_ref') == message['answer_ref']]
    assert owner['content'] == body and owner['accepted_artifacts'] == expected
    assert app.config['agent_manager'].get(sid) is None

    # Actual terminal feeder, replaying this persisted reply without a tool/model call.
    queue = EventQueue()
    helper_calls.clear()
    with monkeypatch.context() as local:
        local.setattr(projection, 'accepted_chart_artifacts', observed_artifacts)
        _feed_events(queue, loop, 'component-replay', iter([{'type':'text_delta','text':body,'reply_id':message['reply_id']}]))
        assert helper_calls == [(sid, message['answer_ref'], body)]
    packets = [(block.split('\n',1)[0][7:], json.loads(block.split('\ndata: ',1)[1])) for block in queue.iter() if block.startswith('event:')]
    terminal, = [data for event,data in packets if event=='turn_end']
    assert terminal['status']=='completed' and terminal['reply_id']==message['reply_id']
    assert terminal['reply_content']==body and terminal['reply_artifacts']==expected
    assert not any(event in {'tool_call','tool_result'} for event,_ in packets)
    assert loop.context.analysis_state.tool_receipts == original_receipts

    class Graphs(HTMLParser):
        def __init__(self):super().__init__();self.graphs=[]
        def handle_starttag(self, tag, attrs):
            attrs=dict(attrs)
            if 'plotly-graph-div' in attrs.get('class','').split():self.graphs.append(attrs['id'])
    def exported_text(result):
        assert result['status']=='exported', result
        return (cfg.sessions_resolved.parent/result['artifact_path']).read_text(encoding='utf-8')
    for format in ('html','markdown'):
        helper_calls.clear()
        with monkeypatch.context() as local:
            local.setattr(projection, 'accepted_chart_artifacts', observed_artifacts)
            reply = exported_text(Context().run(export_assistant_reply, sid, format=format, reply_id=message['reply_id']))
            assert helper_calls == [(sid, message['answer_ref'], body)]
            helper_calls.clear()
            whole = exported_text(Context().run(export_session_history, sid, format=format))
            assert helper_calls == []
        if format=='html':
            reply_graphs=Graphs();reply_graphs.feed(reply)
            whole_graphs=Graphs();whole_graphs.feed(whole)
            assert len(reply_graphs.graphs)==1 and reply_graphs.graphs[0] in whole_graphs.graphs
            assert 'Unselected catalogue chart' not in reply
            # Whole conversation export covers persisted public history.
            # A private catalogue file has no reviewed publication authority.
            assert len(whole_graphs.graphs)==1 and 'Unselected catalogue chart' not in whole
        else:
            assert body in reply and body in whole
            assert 'Unselected catalogue chart' not in reply and 'Unselected catalogue chart' not in whole
    helper_calls.clear()
    with monkeypatch.context() as local:
        local.setattr(projection, 'accepted_chart_artifacts', observed_artifacts)
        without_charts = exported_text(Context().run(export_assistant_reply, sid, format='html', reply_id=message['reply_id'], include_charts=False))
        assert helper_calls == []
        hidden_graphs=Graphs();hidden_graphs.feed(without_charts);assert hidden_graphs.graphs==[]
    assert read_answer(sid,message['answer_ref']) == answer
    assert original_charts == {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in session_charts_dir(sid).iterdir() if p.is_file()}

    # Incoming projection fields cannot mint chart identity; saved original owns it.
    injected = deepcopy(message);injected['accepted_artifacts']=[unselected]
    projected, = public_messages([injected], sid, include_accepted_artifacts=True)
    assert projected['accepted_artifacts']==expected and projected['content']==body
    wrong_body = dict(message,content=body+' foreign body')
    wrong_id = dict(message,answer_id='foreign-answer')
    wrong_body_sha = dict(message,answer_sha256='sha256:'+'0'*64)
    # Canonical prose is checked against the precise saved AA reference even
    # without charts. The normal projection still loads no full AA files.
    for invalid in (wrong_body, wrong_id, wrong_body_sha):
        for with_charts in (False, True):
            with pytest.raises(ValueError, match='Accepted answer body or identity mismatch'):
                Context().run(public_messages, [invalid], sid, include_accepted_artifacts=with_charts)
        with pytest.raises(ValueError, match='Accepted answer body or identity mismatch'):
            Context().run(assistant_replies, [invalid], sid)
        # Both cold HTTP display and exact-reply export consume that same
        # canonical projection; neither may expose the altered prose.
        import data_agent.session.history as history_owner
        import data_agent.web.blueprints.sessions as session_api
        invalid_saved = deepcopy(saved)
        invalid_saved['messages'][-1] = invalid
        def altered_history(owner_sid):
            return deepcopy(invalid_saved) if owner_sid == sid else load_session(owner_sid)
        with monkeypatch.context() as local:
            local.setattr(history_owner, 'load_session', altered_history)
            local.setattr(session_api, 'load_session', altered_history)
            with app.test_client() as http:
                refused = http.get('/api/sessions/' + sid)
                assert refused.status_code == 409 and 'messages' not in refused.get_json()
            refused_export = Context().run(export_assistant_reply, sid, reply_id=message['reply_id'])
            assert refused_export['error_type'] == 'unbound_reply' and 'artifact_path' not in refused_export
    assert 'accepted_artifacts' not in public_messages([injected], sid)[0]
    assert Context().run(accepted_chart_artifacts,wrong_body,sid)==[]
    assert Context().run(accepted_chart_artifacts,wrong_id,sid)==[]
    assert Context().run(accepted_chart_artifacts,wrong_body_sha,sid)==[]
    # Preserve actual AA bytes/refSHA under an isolated foreign owner directory:
    # it must reach the real saved session identity guard, not FileNotFound.
    foreign_sid='foreign-session'
    aa_raw=(cfg.sessions_resolved/sid/message['answer_ref']['path']).read_bytes()
    foreign_aa=cfg.sessions_resolved/foreign_sid/message['answer_ref']['path']
    foreign_aa.parent.mkdir(parents=True,exist_ok=True);foreign_aa.write_bytes(aa_raw)
    assert 'sha256:'+hashlib.sha256(foreign_aa.read_bytes()).hexdigest()==message['answer_ref']['sha256']
    foreign_refusals=[]
    def observed_foreign_read(owner_sid, reference):
        try:return original_read(owner_sid,reference)
        except Exception as exc:
            foreign_refusals.append((owner_sid,deepcopy(reference),getattr(exc,'code',None)))
            raise
    with monkeypatch.context() as local:
        local.setattr(accepted_answer_owner,'read_answer',observed_foreign_read)
        assert Context().run(accepted_chart_artifacts,message,foreign_sid)==[]
    assert foreign_refusals==[(foreign_sid,message['answer_ref'],'answer_identity')]
    assert foreign_aa.read_bytes()==aa_raw
    manifest_path=cfg.sessions_resolved/sid/'artifacts.json'
    manifest_raw=manifest_path.read_bytes()
    try:
        records=json.loads(manifest_raw)
        records=[r for r in records if r['path']!=public_path]
        manifest_path.write_text(json.dumps(records,ensure_ascii=False),encoding='utf-8')
        assert Context().run(accepted_chart_artifacts,message,sid)==[]
    finally:manifest_path.write_bytes(manifest_raw)
    assert manifest_path.read_bytes()==manifest_raw
    raw=selected_path.read_bytes()
    try:
        selected_path.write_bytes(raw+b' changed original')
        assert Context().run(accepted_chart_artifacts,message,sid)==[]
        invalid_owner, = [m for m in Context().run(cold_get)['messages'] if m.get('answer_ref')==message['answer_ref']]
        assert invalid_owner['content']==body and invalid_owner['accepted_artifacts']==[]
        invalid_queue=EventQueue()
        helper_calls.clear()
        with monkeypatch.context() as local:
            local.setattr(projection,'accepted_chart_artifacts',observed_artifacts)
            _feed_events(invalid_queue,loop,'component-stale-replay',iter([{'type':'text_delta','text':body,'reply_id':message['reply_id']}]))
            assert helper_calls==[(sid,message['answer_ref'],body)]
        invalid_packets=[(block.split('\n',1)[0][7:],json.loads(block.split('\ndata: ',1)[1])) for block in invalid_queue.iter() if block.startswith('event:')]
        invalid_terminal,=[data for event,data in invalid_packets if event=='turn_end']
        assert invalid_terminal['reply_content']==body and invalid_terminal['reply_artifacts']==[]
        assert not any(event in {'tool_call','tool_result'} for event,_ in invalid_packets)
        # This real saved AA has no tool-log chart paths, so rejected selected
        # metadata cannot obtain an embed from the unrelated catalogue chart.
        invalid_export=Context().run(export_assistant_reply,sid,format='html',reply_id=message['reply_id'])
        invalid_html=exported_text(invalid_export)
        parsed=Graphs();parsed.feed(invalid_html);assert parsed.graphs==[]
        selected_path.unlink()
        assert Context().run(accepted_chart_artifacts,message,sid)==[]
    finally:selected_path.write_bytes(raw)
    assert Context().run(accepted_chart_artifacts,message,sid)==expected
    assert read_answer(sid,message['answer_ref'])==answer
    assert _conversation_source(sid,True,source)[1]==source
    assert loop.context.analysis_state.tool_receipts==original_receipts
    # The actual successful negative-case HTML export legitimately registers
    # one new report. Every pre-existing manifest row stays exact and ordered.
    previous_records=json.loads(manifest_raw)
    current_records=json.loads(manifest_path.read_bytes())
    assert current_records[:len(previous_records)]==previous_records
    added_report,=current_records[len(previous_records):]
    report_path=cfg.sessions_resolved.parent/invalid_export['artifact_path']
    assert report_path.is_file() and report_path.resolve().parent==(cfg.sessions_resolved/sid/'reports').resolve()
    report_sha='sha256:'+hashlib.sha256(report_path.read_bytes()).hexdigest()
    assert added_report['path']==invalid_export['artifact_path'] and added_report['path'] not in {r['path'] for r in previous_records}
    assert added_report['type']=='conversation_html' and added_report['description']=='Assistant Reply'
    assert added_report['sha256']==report_sha and added_report['id']=='artifact_'+hashlib.sha256((added_report['path']+report_sha).encode()).hexdigest()[:24]
    assert set(added_report)=={'id','sha256','path','type','description','registered_at'} and isinstance(added_report['registered_at'],str) and added_report['registered_at']
    assert report_path.read_text(encoding='utf-8')==invalid_html
