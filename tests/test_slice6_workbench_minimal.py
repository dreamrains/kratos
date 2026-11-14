from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
import json
from tests.test_trusted_publication_semantics import engine

from data_agent.agent.analysis_state import AnalysisSessionState
from data_agent.agent.trust_view import build_trust_view
from data_agent.web.app import create_app


def _verified_state(engine,count=1):
    """Declare one/eight actual observations before execution;keep the whole host snapshot."""
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import publish, commit
    from tests.test_trusted_publication_runtime import request,draft
    from tests.test_trusted_publication_semantics import execute
    loop,_=engine
    quantities=['rows','missing_count','missing_pct','unique_values','sum','mean','std','min'][:count]
    specs=[{'kind':'measurement','scope':dict(datasets=['orders'],quantity=q,**({'metrics':['amount']} if q!='rows' else {}))} for q in quantities]
    request(loop,"当前观测事实",specs)
    execute(loop,"describe_dataset",{"name":"orders"})
    snapshot=snapshot_for_turn(loop)
    assert len(snapshot.as_dict()["requirements"][0]["claim_ids"])==count
    body,error=publish(loop,draft(snapshot));assert error is None
    assert commit(loop,{"role":"assistant"},body) is None
    return loop.context.analysis_state


def test_workbench_exposes_only_current_verified_conclusions(engine):
    state=_verified_state(engine)
    workbench=build_trust_view(state)["workbench"]
    assert {"verified_conclusions","verified_total","pending_findings"} <= set(workbench)
    assert workbench["verified_total"]==1 and workbench["verified_conclusions"][0]["claim"]=="记录数"
    assert workbench["verified_conclusions"][0]["confidence"]=="host_verified"


def test_stale_verification_never_projects_a_conclusion(engine):
    import pandas as pd
    state=_verified_state(engine)
    engine[0].context.workspace.add("orders",pd.DataFrame({"amount":[99]}))
    workbench=build_trust_view(state)["workbench"]
    assert workbench["verified_conclusions"]==[] and workbench["verified_total"]==0
    assert workbench["pending_findings"][0]["status"]=="stale"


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
    from data_agent.agent.publication.runtime import read_answer
    loop,cfg=engine;seed(loop)
    source=cfg.sessions_resolved/loop.session_id/'data'/'orders.pkl'
    source_bytes=source.read_bytes()
    assert loop.context.workspace.get('orders')['amount'].tolist()==[10]*6+[20]*6
    originals=['当前描述假设','需要区分订单量因果影响','保留当前 amount 趋势原测量']
    class Model(PublicModel):
        def __init__(self,actions):
            super().__init__(actions,root_kind='result')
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
    loop.prepare_for_bound_upload()
    from data_agent.agent.context import use_agent_context
    with use_agent_context(loop.context):
        loop.context.workspace.add("orders",pd.DataFrame({"amount":[99]}))
        assert loop.context.workspace.get('orders')['amount'].tolist()==[99]
        assert loop.context.workspace.persist_dataset(loop.session_id,'orders')
        loop.context.workspace.save_meta(loop.session_id)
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
    from types import SimpleNamespace
    from data_agent.agent.publication.runtime import read_answer
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import publish, commit
    from data_agent.agent.publication.contracts import encode, AcceptedAnswer
    from data_agent.agent.workbench_view import build_workbench_view
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute
    from tests.test_trusted_publication_pipeline import accept_all
    from pathlib import Path
    loop, cfg = engine
    if fault == "unrelated_version":
        import pandas as pd
        loop.context.workspace.add("other", pd.DataFrame({"amount":[3]}))
        request(loop, "独立其他来源合计", {"kind":"measurement", "scope":{"datasets":["other"], "metrics":["amount"], "quantity":"sum"}})
        execute(loop, "describe_dataset", {"name":"other"})
    request(loop, "当前完整用户ARPU", {"kind":"measurement", "scope":{"datasets":["orders"], "metrics":["arpu"], "quantity":"value"}})
    request(loop, "另一个独立窗口判断", kind="gap")
    request(loop, "当前支付额", {"kind":"measurement", "scope":{"datasets":["orders"], "metrics":["amount"], "quantity":"sum"}})
    execute(loop, "describe_dataset", {"name":"orders"})
    snap = snapshot_for_turn(loop);host = snap.as_dict()
    target = next(q for q in host["requirements"] if q["text"] == "当前完整用户ARPU")
    other = next(q for q in host["requirements"] if q["text"] == "另一个独立窗口判断")
    assert target["gap"] and target["gap"]["status"] == "not_computed"
    total = next(q for q in host["requirements"] if q["text"] == "当前支付额")
    limitation = "同范围全体有效用户分母未提供，付费记录数不能替代该分母。"
    action = "补充同范围全体有效用户分母，确认口径后再重算ARPU。"
    sections = []
    for q in host["requirements"]:
        parts = [{"kind":"claim", "ref":cid} for cid in q["claim_ids"]]
        if q["id"] == (other["id"] if fault == "other_requirement" else target["id"]):
            parts += [{"kind":"text", "purpose":purpose, "text":text,
                       "claim_refs":total["claim_ids"] if q["id"] == target["id"] else []}
                for purpose,text in [("limitation",limitation),("conditional_action",action)]]
        sections.append({"requirement_ids":[q["id"]], "parts":parts})
    requests = []
    def review(messages, **kwargs):
        request_body = json.loads(messages[0]["content"]);requests.append(request_body)
        from tests.support.audit_return import document
        decisions=[]
        for part in request_body['parts']:
            row=dict(part_id=part['part_id'],disposition='accept',reason='Fixed original guidance/source oracle.',
                evidence_refs=part.get('support_refs') or part['requirement_ids']+part['claim_refs'])
            if part.get('request_root'):
                complete=part['text'] in {'当前支付额','独立其他来源合计'}
                row.update(disposition='accept' if complete else 'reject',obligation_checks=[{
                    'source':{'start':0,'end':len(part['text'])},'kind':'result',
                    'outcome':'satisfied' if complete else 'missing',
                    'support_refs':list(part['support_refs']) if complete else [],
                    'reason':'Original amount is computed; required ARPU denominator and the independent window are absent.'}])
            decisions.append(row)
        result = document(request_body,decisions)
        if fault in {"reject", "unassessed"}:
            for row in result["decisions"].values():row["disposition"] = fault
        from tests.support.audit_return import response
        return response(result)
    loop.client = SimpleNamespace(chat=review)
    raw = encode({"schema":CURRENT_ANSWER_SCHEMA, "sections":sections})
    body,error = publish(loop,raw);assert error is None and len(requests) == 1
    if fault == "old_untyped":
        historical = deepcopy(loop._accepted_answer);historical.pop("answer_id")
        for trace in historical["render_trace"]:
            for key in ("purpose", "claim_refs", "semantic_reviewed"):trace.pop(key,None)
        loop._accepted_answer = AcceptedAnswer.create(historical).as_dict()
    assert commit(loop, {"role":"assistant"}, body) is None
    state = loop.context.analysis_state;ref = state.accepted_answers[-1]
    saved_bytes = (cfg.sessions_resolved/loop.session_id/ref["path"]).read_bytes()
    if fault == "changed_version":
        import pandas as pd
        loop.context.workspace.add("orders", pd.DataFrame({"amount":[999]}))
    if fault == "unrelated_version":
        import pandas as pd
        loop.context.workspace.add("other", pd.DataFrame({"amount":[9]}))
    if fault == "receipt_tamper":
        detail = state.tool_receipts[-1]["detail_ref"]
        (cfg.sessions_resolved/loop.session_id/detail["path"]).write_text("{}",encoding="utf-8")
    if fault == "answer_tamper":
        (cfg.sessions_resolved/loop.session_id/ref["path"]).write_bytes(saved_bytes+b" ")
    workbench = build_workbench_view(state)
    if fault == "answer_tamper":
        assert not any(action in p["next_step"] for p in workbench["pending_findings"])
        assert any(p["status"] == "unassessed" for p in workbench["pending_findings"])
        return
    pending = next(p for p in workbench["pending_findings"] if p["id"] == target["id"])
    assert pending["status"] == "not_computed"
    if fault in {"none", "unrelated_version"}:
        assert pending["gap_explanation"] == limitation and pending["next_step"] == action
        assert pending["next_step_status"] == "reviewed"
        assert len(pending["guidance_refs"]) == 2
        assert all(g["answer_id"] == ref["answer_id"] and g["requirement_id"] == target["id"] for g in pending["guidance_refs"])
        original = read_answer(loop.session_id,ref)
        assert all(original["body"][g["start"]:g["end"]] == g["text"] for g in pending["guidance_refs"])
        with create_app().test_client() as http:
            projected = http.get('/api/sessions/'+loop.session_id+'/trust').get_json()["workbench"]
        assert next(p for p in projected["pending_findings"] if p["id"] == target["id"])["next_step"] == action
    else:
        assert action not in pending["next_step"] and pending["next_step_status"] == "unassessed"
        assert not pending["gap_explanation"]
    assert (cfg.sessions_resolved/loop.session_id/ref["path"]).read_bytes() == saved_bytes
