import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
import json
from tests.test_trusted_publication_semantics import engine

from data_agent.agent.analysis_state import AnalysisSessionState
from data_agent.agent.trust_view import build_trust_view
from data_agent.web.app import create_app


def _verified_state(engine,count=1):
    """Declare one/eight actual observations before execution;keep the whole host snapshot."""
    from tests.test_trusted_publication_runtime import request,draft
    from tests.test_trusted_publication_semantics import execute
    loop,_=engine
    quantities=['rows','missing_count','missing_pct','unique_values','sum','mean','std','min'][:count]
    specs=[{'kind':'measurement','scope':dict(datasets=['orders'],quantity=q,**({'metrics':['amount']} if q!='rows' else {}))} for q in quantities]
    request(loop,"当前观测事实",specs)
    execute(loop,"describe_dataset",{"name":"orders"})
    snapshot=component_snapshot(loop)
    assert len(snapshot.as_dict()["requirements"][0]["claim_ids"])==count
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []));assert error is None
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    return loop.context.analysis_state


def test_workbench_exposes_only_current_verified_conclusions(engine):
    state=_verified_state(engine)
    workbench=build_trust_view(state)["workbench"]
    assert {"verified_conclusions","verified_total","pending_findings"} <= set(workbench)
    assert workbench["verified_total"]==1 and workbench["verified_conclusions"][0]["claim"]=="记录数"
    assert workbench["verified_conclusions"][0]["confidence"]=="host_verified"


def test_stale_verification_never_projects_a_conclusion(engine):
    import pandas as pd
    from tests.support.source_units import external_source_write
    from tests.support.publication_inputs import read_original_frame
    state=_verified_state(engine)
    loop,_=engine
    before=loop.context.workspace._publication_data_identity('orders')
    external_source_write(loop,'orders',pd.DataFrame({'amount':[99]}))
    assert read_original_frame(loop,'orders')['amount'].tolist()==[99]
    assert not loop.context.workspace._receipt_identity_matches('orders',before)
    workbench=build_trust_view(state)["workbench"]
    assert workbench["verified_conclusions"]==[] and workbench["verified_total"]==0
    assert workbench["pending_findings"][0]["status"]=="stale"
    from contextvars import Context
    from data_agent.agent.analysis_state import load_analysis_state
    cold=Context().run(lambda:build_trust_view(load_analysis_state(loop.session_id)))['workbench']
    assert cold['verified_conclusions']==[] and cold['pending_findings'][0]['status']=='stale'


def test_current_panel_has_no_removed_workbench_surfaces_and_keeps_output_export():
    client = create_app().test_client()
    html = client.get("/").get_data(as_text=True)
    js = client.get("/static/js/app.js").get_data(as_text=True)

    assert 'data-testid="workbench-verified-conclusions"' in html
    for removed in ("action-board", "workbench-scope", "workbench-full-answer", "workbench-breakdown", "multifile-data-understanding", "multifile-relationships"):
        assert removed not in html
    assert "exportConversation('html')" in html
    assert "exportConversation('markdown')" in html
    assert "sessionArtifacts" in html
    assert "verifiedConclusions()" in js
    for removed in (
        "actionBoard", "fullAnswer", "workbenchScope", "workbenchConfirmation",
        "multifileWorkbench", "multifileDataUnderstanding", "multifileRelationships",
    ):
        assert removed not in js


def test_workbench_scope_label_uses_exact_session_id_without_summary_or_project_substitution():
    client = create_app().test_client()
    html = client.get("/").get_data(as_text=True)

    assert "会话：" in html
    assert "('会话：' + currentSessionId)" in html
    assert "('会话：' + (sessionTitle || currentSessionId))" not in html
    assert "activeProjectName ? ('项目：'" not in html


# ── P6 (D04): progressive workbench projection (U01–U04) ──


def _multi_verified_state(engine,count=8):
    return _verified_state(engine,count)


def _hypothesis_state(engine):
    """Three original requests through the native business and once-review chain."""
    from tests.test_native_business_contracts import PublicModel,seed,register_current_hypotheses
    from tests.support.review_observation import observed_turn
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine;seed(loop)
    source=cfg.sessions_resolved/loop.session_id/'data'/'orders.pkl'
    source_bytes=source.read_bytes()
    assert loop.context.workspace.get('orders')['amount'].tolist()==[10]*6+[20]*6
    originals=['当前描述假设','需要区分订单量因果影响','保留当前 amount 趋势原测量']
    class Model(PublicModel):
        def __init__(self,actions):
            super().__init__(actions, root_kind='result', batch_actions=True)
            self.coalesce_tools = {'continue_analysis', 'analyze_time_series'}
            from data_agent.tools.registry import registry
            for name,arguments in self.actions:assert not registry.get(name).argument_errors(arguments)
            self.hypothesis_relations={'amount changes':'supported','orders cause amount changes':'unresolved'}
            self.product_filters=[{'kind':'claim','tool':'analyze_time_series','dataset':'orders','parameters':{'time_series_output':'trend'}}]
        def observe_host_review(self,request):
            super().observe_host_review(request)
            for part in (p for p in request['parts'] if p['kind']=='hypothesis'):
                refs=[c['id'] for c in request['claims'] if c['id'] in part['claim_refs']
                    and c.get('target',{}).get('business_product',{}).get('parameters',{}).get('time_series_output')=='trend']
                assert refs
            assert any(r['text']==self.current_content for r in request['requirements'])
        def review_live(self,view):
            response=super().review_live(view)
            document=json.loads(response.text)
            for slot,part in view['parts'].items():
                if part['kind']=='request' and part['text']==originals[1]:
                    document['decisions'][slot].update(disposition='gap',reason='候选解释：orders cause amount changes 仍未决；描述性趋势不能证明订单量因果影响。')
            from data_agent.llm.client import Response
            return Response(text=json.dumps(document,ensure_ascii=False))
    register_current_hypotheses(loop,[
        {'statement':'amount changes','claim_type':'descriptive','target_metrics':['amount'],'decision_rule':{'predicate':'changed'}},
        {'statement':'orders cause amount changes','claim_type':'causal','target_metrics':['amount'],'decision_rule':{'predicate':'changed'}}])
    trend=('analyze_time_series',{'name':'orders','date_col':'day','value_col':'amount'})
    for content,actions in zip(originals,[[('continue_analysis',{}),trend],[('continue_analysis',{}),trend],[('continue_analysis',{})]]):
        model=Model(actions);model.current_content=content;loop.client=loop.auxiliary_llm_client=model
        before=len(loop.context.analysis_state.accepted_answers)
        observed_turn(loop,content)
        assert len(loop.context.analysis_state.accepted_answers)==before+1 and len(model.audit_requests)==1
        answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
        current=next(r for r in answer['source_snapshot']['requirements'] if r['text']==content)
        status=next(o['status'] for o in answer['requirement_outcomes'] if o['requirement_id']==current['id'])
        assert status==('partial' if content==originals[1] else 'answered')
    assert source.read_bytes()==source_bytes
    return loop.context.analysis_state


def test_u01_eight_verified_conclusions_show_total_with_expansion_data(engine):
    workbench=build_trust_view(_multi_verified_state(engine,8))["workbench"]
    assert workbench["verified_total"]==8 and len(workbench["verified_conclusions"])==8
    assert len({c["id"] for c in workbench["verified_conclusions"]})==8
    # 默认呈现与展开由前端完成；投影必须携带完整集合与真实总数


def test_u02_pending_findings_are_separate_from_verified(engine):
    workbench=build_trust_view(_hypothesis_state(engine))["workbench"]
    assert workbench["verified_conclusions"] and workbench["pending_findings"]
    assert not ({c["id"] for c in workbench["verified_conclusions"]}&{c["id"] for c in workbench["pending_findings"]})
    causal=next(p for p in workbench['pending_findings'] if p['claim']=='orders cause amount changes')
    assert causal['status']=='evidence_insufficient' and causal['relation']=='unresolved'
    goal=next(p for p in workbench['pending_findings'] if p['claim']=='需要区分订单量因果影响')
    assert goal['status']=='partial'
    # All original U03 assertions share this identical, read-only projection.
    pending=workbench["pending_findings"]
    causal=next(p for p in pending if p["claim"]=="需要区分订单量因果影响")
    assert causal["status_label"]=="部分完成" and "候选解释：orders cause amount changes" in causal["gap"] and "未决" in causal["gap"]
    assert causal["basis"] and causal["next_step"]
    assert "artifact_path" not in causal and "plan_id" not in causal
    assert any(c["claim"]=="amount changes" for c in workbench["verified_conclusions"])
    assert all(p["claim"]!="当前描述假设" for p in workbench["pending_findings"])







def test_u04_stale_fingerprint_hides_verified_and_upgrades_nowhere(engine):
    import pandas as pd
    state=_hypothesis_state(engine)
    loop,_=engine
    from data_agent.agent.context import use_agent_context
    with use_agent_context(loop.context):
        from tests.support.source_units import external_source_write
        from tests.support.publication_inputs import read_original_frame
        before=loop.context.workspace._publication_data_identity('orders')
        external_source_write(loop,'orders',pd.DataFrame({'amount':[99]}))
        assert read_original_frame(loop,'orders')['amount'].tolist()==[99]
        assert not loop.context.workspace._receipt_identity_matches('orders',before)
    workbench=build_trust_view(state)["workbench"]
    assert workbench["verified_conclusions"]==[] and workbench["verified_total"]==0
    assert all(p['status']=='stale' for p in workbench['pending_findings'] if p['claim'] in {'amount changes','orders cause amount changes'})
    assert not any(p.get('relation') in {'supported','refuted'} and p['status']!='stale' for p in workbench['pending_findings'])
    assert any(p["status"]=="stale" and p["claim"]=="amount changes" for p in workbench["pending_findings"])


def test_u02_stale_hypothesis_shows_as_expired_history_not_verified(engine):
    from pathlib import Path
    state=_hypothesis_state(engine)
    Path(state.hypothesis_sets[0]["artifact_path"]).write_text("{}",encoding="utf-8")
    workbench=build_trust_view(state)["workbench"]
    assert workbench["verified_conclusions"] # Independent source measurements remain.
    stale=next(p for p in workbench["pending_findings"] if p["claim"]=="amount changes")
    assert stale["status"]=="stale" and "失效" in stale["status_label"]


def test_named_version_replacement_hides_old_verified_and_marks_hypothesis_stale(engine):
    from tests.test_native_business_contracts import PublicModel
    state=_hypothesis_state(engine);loop,cfg=engine
    old_ids={c['id'] for c in build_trust_view(state)['workbench']['verified_conclusions']}
    originals={cfg.sessions_resolved/loop.session_id/ref['path']:(cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes()
        for ref in state.accepted_answers}
    source=cfg.project_resolved/'orders-new.csv';source.parent.mkdir(parents=True,exist_ok=True)
    source.write_text('amount\n99\n',encoding='utf-8')
    content='当前新版 amount 合计'
    class Model(PublicModel):
        def __init__(self):
            super().__init__([('reload_data',{'source':str(source),'name':'orders'}),
                ('replace_current_analysis_source',{'data':'orders','replacement':'orders'}),
                ('describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})],root_kind='result')
            from data_agent.tools.registry import registry
            for name,arguments in self.actions:assert not registry.get(name).argument_errors(arguments)
            self.product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','metric':'amount','statistic':'sum'},
                {'kind':'effect','action':'reload_data'},{'kind':'effect','action':'replace_current_analysis_source'}]
        def observe_host_review(self,request):
            super().observe_host_review(request)
            support=[c for c in request['claims'] if c.get('target',{}).get('tool')=='describe_dataset'
                and c['target'].get('metric')=='amount' and c['target'].get('statistic')=='sum']
            assert len(support)==1 and support[0]['value']==99
        def review_live(self,view):
            response=super().review_live(view)
            document=json.loads(response.text)
            for slot,part in view['parts'].items():
                if part['kind']=='request' and part['text']!=content:
                    document['decisions'][slot].update(disposition='gap',
                        reason='Original new sum is computed; old hypotheses have not been reverified on the new source.')
            from data_agent.llm.client import Response
            return Response(text=json.dumps(document,ensure_ascii=False))
    model=Model();loop.client=loop.auxiliary_llm_client=model
    from tests.support.review_observation import observed_turn
    before=len(state.accepted_answers);observed_turn(loop,content)
    assert len(state.accepted_answers)==before+1 and len(model.audit_requests)==1
    assert all(p.read_bytes()==raw for p,raw in originals.items())
    workbench=build_trust_view(state)['workbench']
    assert workbench['verified_conclusions'] and not old_ids&{c['id'] for c in workbench['verified_conclusions']}
    assert any('99' in c['summary'] for c in workbench['verified_conclusions'])
    assert any(p['status']=='stale' for p in workbench['pending_findings'])



import pytest

@pytest.mark.parametrize("entry", ["projection", "session_api"])
def test_s3_pending_basis_is_readable_evidence_instead_of_an_opaque_answer_id(engine, entry):
    import os
    from pathlib import Path
    state = _hypothesis_state(engine)
    if entry == "projection":
        view = build_trust_view(state)
    else:
        with create_app().test_client() as http:
            response = http.get("/api/sessions/" + state.session_id + "/trust")
            assert response.status_code == 200
            view = response.get_json()
    pending = next(p for p in view["workbench"]["pending_findings"] if p["claim"] == "需要区分订单量因果影响")
    opaque = {r["answer_id"] for r in state.accepted_answers}
    out = Path(os.environ.get("DATA_AGENT_S3_ASK_EVIDENCE", str(engine[1].sessions_resolved / "evidence")))
    out.mkdir(parents=True, exist_ok=True)
    (out / ("pending_basis_" + entry + ".json")).write_text(json.dumps({"view":view,"accepted_answer_ids":sorted(opaque),"provider_calls":0},ensure_ascii=False,indent=2),encoding="utf-8")
    assert pending["status_label"] == "部分完成"
    assert pending["basis"] not in opaque, "The displayed basis must explain evidence or its absence; an unlinked internal answer ID supplies neither."


@pytest.mark.parametrize("fault", ["none", "reject", "unassessed", "other_requirement", "changed_version", "receipt_tamper", "unrelated_version", "old_untyped", "answer_tamper"])
def test_s4_guidance_exact_source_owner_and_review_survives_save_without_prose_inference(engine, fault):
    from copy import deepcopy
    import hashlib
    import io
    import pandas as pd
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import Response
    from data_agent.session.history import load_session, save_session
    from data_agent.session.workspace import Workspace, persisted_receipt_identity_matches
    from data_agent.web.agent_manager import AgentManager
    from tests.test_n2_multiturn_context import ReturnAuthor, fixed_client, original_request_gap

    loop, cfg = engine
    sid = "workbench_guidance"
    folder = cfg.sessions_resolved / sid
    payment, window, arpu = "当前支付额", "另一个独立窗口判断", "当前完整用户ARPU"
    limitation = "同范围全体有效用户分母未提供，付费记录数不能替代该分母。"
    action = "补充同范围全体有效用户分母，确认口径后再重算ARPU。"
    guidance = [{"purpose": "limitation", "text": limitation},
                {"purpose": "conditional_action", "text": action}]
    author = None
    sdk = []

    class GuidanceAuthor(ReturnAuthor):
        def review_live(self, view):
            result = super().review_live(view)
            if self.original in {arpu, window}:
                result = original_request_gap(result, view, self.original, "原范围的分母或窗口尚未核定。")
            if self.original != arpu:
                return result
            if fault == "unassessed":
                return Response(text="{}")
            payload = json.loads(result.text)
            if fault == "reject":
                for slot, part in view["parts"].items():
                    if part["kind"] == "text":
                        payload["decisions"][slot] = {"disposition": "gap", "reason": "未取得同需求审核。"}
            return Response(text=json.dumps(payload, ensure_ascii=False))

    def client():
        return fixed_client(author, sdk)

    app = create_app()
    manager = AgentManager(client_factory=lambda **_: client(), auxiliary_client_factory=client)
    app.config["agent_manager"] = manager

    def turn(http, question, actions=(), parts=(), statistic=None, uploads=()):
        nonlocal author
        author = GuidanceAuthor(question, list(actions), tuple(name for name, _ in actions),
                                list(parts), statistic=statistic, select=None)
        existing = manager.get(sid)
        if existing:
            existing.client = existing.auxiliary_llm_client = client()
        offset = len(sdk)
        response = http.post("/api/chat", json={"session_id": sid, "message": question, "uploads": list(uploads)})
        assert response.status_code == 200
        stream = response.get_data(as_text=True)
        saved = load_session(sid)
        assert saved, stream
        replies = [m for m in saved["messages"] if m.get("answer_ref")
                    and any(r.get("source_request") == question for r in
                        read_answer(sid, m["answer_ref"])["source_snapshot"]["requirements"])]
        assert len(replies) == 1, stream
        message, = replies
        answer = read_answer(sid, message["answer_ref"])
        if question in {arpu, window}:
            assert len(author.audit_requests) == 1, [row["purpose"] for row in sdk[offset:]]
        return message, answer

    def upload(http, name, frame):
        raw = frame.to_csv(index=False).encode("utf-8")
        response = http.post("/api/upload", data={"file": (io.BytesIO(raw), name + ".csv")},
                             content_type="multipart/form-data")
        assert response.status_code == 200
        ticket = response.get_json()
        assert ticket["sha256"] == "sha256:" + hashlib.sha256(raw).hexdigest()
        _, prepared = turn(http, f"请计算本轮附件 {name}.csv 的记录数。",
            (("start_analysis", {"datasets": [name]}),
             ("describe_dataset", {"name": name, "record_count": True})),
            statistic="rows", uploads=[ticket])
        assert any(c["value"] == len(frame) for c in prepared["source_snapshot"]["claims"])

    measure = (("start_analysis", {"datasets": ["orders"]}),
               ("describe_dataset", {"name": "orders", "record_count": False, "sum_columns": ["amount"]}))
    with app.test_client() as http:
        upload(http, "orders", loop.context.workspace.get("orders"))
        if fault == "unrelated_version":
            upload(http, "other", pd.DataFrame({"amount": [3]}))
            turn(http, "独立其他来源合计", (
                ("start_analysis", {"datasets": ["other"]}),
                ("describe_dataset", {"name": "other", "record_count": False, "sum_columns": ["amount"]})),
                statistic="sum")
        turn(http, window, parts=guidance if fault == "other_requirement" else [
            {"purpose": "limitation", "text": "另一个窗口尚未指定。"}])
        _, payment_answer = turn(http, payment, measure, statistic="sum")
        assert any(row["value"] == 180 for row in payment_answer["source_snapshot"]["claims"])
        message, original = turn(http, arpu, measure, () if fault == "other_requirement" else guidance, "sum")
        target, = [r for r in original["source_snapshot"]["requirements"] if r["source_request"] == arpu]
        assert not any(c["target"].get("statistic") == "arpu" for c in original["source_snapshot"]["claims"])
        outcome, = [o for o in original["requirement_outcomes"] if o["requirement_id"] == target["id"]]
        assert outcome["status"] != "answered"
        ref = message["answer_ref"]
        path = folder / ref["path"]
        saved_bytes = path.read_bytes()
        state = manager.get(sid).context.analysis_state
        if fault in {"changed_version", "unrelated_version"}:
            dataset = "orders" if fault == "changed_version" else "other"
            identity = original["source_snapshot"]["data_identities"]["orders"]
            assert persisted_receipt_identity_matches(sid, "orders", identity)
            changed = Workspace()
            changed.add(dataset, pd.DataFrame({"amount": [999]}))
            assert changed.persist_dataset(sid, dataset)
            changed.save_meta(sid, [dataset])
            assert persisted_receipt_identity_matches(sid, "orders", identity) == (dataset != "orders")
        if fault == "receipt_tamper":
            receipt = next(r for r in reversed(state.tool_receipts) if r["tool_name"] == "describe_dataset")
            assert receipt["request_requirement_id"] == target["id"]
            (folder / receipt["detail_ref"]["path"]).write_bytes(b"{}")
        if fault == "answer_tamper":
            path.write_bytes(saved_bytes + b" ")
        if fault == "old_untyped":
            # Install a separate historical read fixture without changing the real answer bytes.
            historical = deepcopy(original)
            historical["schema"] = "answer_bindings.v3"
            for trace in historical["render_trace"]:
                for key in ("purpose", "claim_refs", "semantic_reviewed"):
                    trace.pop(key, None)
            old_path = path.with_name("historical_untyped.json")
            old_bytes = json.dumps(historical, ensure_ascii=False).encode("utf-8")
            old_path.write_bytes(old_bytes)
            old_ref = dict(ref, path=old_path.relative_to(folder).as_posix(),
                           sha256="sha256:" + hashlib.sha256(old_bytes).hexdigest())
            state.accepted_answers[-1] = old_ref
            state.save()
            saved = load_session(sid)
            for row in saved["messages"]:
                if row.get("answer_ref") == ref:
                    row["answer_ref"] = old_ref
            save_session(saved["messages"], sid, merge_protect=False)
            assert read_answer(sid, old_ref)["body"] == original["body"]
        app.config["agent_manager"] = AgentManager(client_factory=lambda **_: client(), auxiliary_client_factory=client)
        projection = http.get(f"/api/sessions/{sid}/trust")
        assert projection.status_code == 200
        pending = projection.get_json()["workbench"]["pending_findings"]
        if fault == "answer_tamper":
            assert not any(action in p["next_step"] for p in pending)
            assert any(p["id"] == ref["answer_id"] and p["status"] == "unassessed" for p in pending)
            return
        displayed, = [row for row in pending if row["id"] == target["id"]]
        if fault in {"none", "unrelated_version"}:
            assert displayed["gap_explanation"] == limitation and displayed["next_step"] == action
            assert displayed["next_step_status"] == "reviewed"
            refs = displayed["guidance_refs"]
            assert len(refs) == 2
            assert all(g["answer_id"] == ref["answer_id"] and g["requirement_id"] == target["id"] for g in refs)
            assert all(original["body"][g["start"]:g["end"]] == g["text"] for g in refs)
        else:
            assert action not in displayed["next_step"] and displayed["next_step_status"] == "unassessed"
            assert not displayed["gap_explanation"]
        assert path.read_bytes() == saved_bytes
