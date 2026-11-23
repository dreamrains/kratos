from data_agent.tools.registry import registry
from tests.support.source_units import unit_request as native_request,external_source_write
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import declare_review_original
from data_agent.agent import operation_effects
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
from tests.support.component_drafts import component_candidate, component_draft, component_snapshot, confirmed_component_snapshot, persist_component_answer
from data_agent.agent.publication import runtime as _publication_owner
import json as _component_json
from tests.support.component_drafts import compose_component
from tests.support.review_observation import observe_review, observed_turn
from tests.support.publication_runtime import is_publication_review
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from tests.support.publication_runtime import published_refs
from tests.support.audit_return import response as _review_response, bind as _bind_review, document as _review_document
from tests.test_trusted_publication_semantics import engine
"""Publication contract tests: modes. Shared fixtures have one owner."""
from copy import deepcopy
from data_agent.agent.publication.contracts import encode, digest
from tests.test_trusted_publication_semantics import execute
from types import SimpleNamespace
import hashlib
import json
import pytest
from tests.support.publication_runtime import _NativeProductModel, draft, request

@pytest.mark.parametrize("fault", [None,"exploratory"])
def test_recorded_m03_bounded_delivery_collection_closes_each_actual_chart(engine, monkeypatch, fault):
    from copy import deepcopy
    from io import StringIO
    from pathlib import Path
    import pandas as pd
    import plotly.graph_objects as go
    from data_agent.session.history import load_canonical_history
    from data_agent.agent.publication.service import PublicationService
    monkeypatch.setattr(go.Figure, "to_image", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("offline static unavailable")))
    loop, _ = engine
    material = json.loads(Path("tests/fixtures/p5-contract-reset-20261009.json").read_text(encoding="utf-8"))["m03_delivery_collection"]
    periods={"period_a":"2026-09-01~2026-09-01","period_b":"2026-09-02~2026-09-02"}
    # The producer now receives its real canonical request and offered frame.
    # The 24 original business obligations remain an independent oracle;
    # native execution declarations do not redefine the canonical request.
    from data_agent.agent.request_context import ensure_request_root
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_tool_receipt
    from data_agent.llm.client import ToolCall
    loop._reset_turn_tracking()
    loop.messages.append({'role':'user','request_id':'msg_m03_original_collection','content':material['prompts'][0]})
    loop._auto_save();rid=ensure_request_root(loop)['id'];state=loop.context.analysis_state
    loads=[];comparisons=[];descriptions=[];charts=[]
    for item in material['files']:
        source=engine[1].workspace_resolved/'inbox'/(item['dataset']+'.csv')
        source.parent.mkdir(parents=True,exist_ok=True);source.write_bytes(item['csv'].encode('utf-8'))
        assert 'sha256:'+hashlib.sha256(source.read_bytes()).hexdigest()==item['sha256']
        loads.append(('load_data',{'source':str(source),'name':item['dataset']}))
        comparisons.append(('compare_periods',{'name':item['dataset'],'date_col':'date','metrics':'amount',**periods}))
        descriptions.append(('describe_dataset',{'name':item['dataset'],'record_count':True}))
        charts.append(('create_chart',{'data':item['dataset'],'chart_type':'line','x_col':'date','y_col':'amount',
            'purpose':'exploratory' if fault=='exploratory' else 'evidence','scale_mode':'raw'}))
    start=('start_analysis',{'datasets':[item['dataset'] for item in material['files']]})
    actions=[*loads,start,*comparisons,*descriptions,*charts]
    permission=authorize_existing_request(loop,permitted=('load_data','start_analysis','compare_periods','describe_dataset','create_chart'),
        proposed=[ToolCall('m03_original_'+str(i),tool,deepcopy(args)) for i,(tool,args) in enumerate(actions)],
        files=[{'path':args['source'],'sha256':'sha256:'+hashlib.sha256(Path(args['source']).read_bytes()).hexdigest()} for _,args in loads])
    assert len(permission.requests)==1 and permission.requests[0]['current_request']['text']==material['prompts'][0]
    for tool,args in loads:
        loaded,result=native_tool_receipt(loop,'automatic',tool,args)
        assert loaded and not result.get('error'),result
    started,result=native_tool_receipt(loop,'automatic',*start)
    assert started and result.get('status')=='started',result
    for tool,args in [*comparisons,*descriptions]:
        measured,result=native_tool_receipt(loop,'automatic',tool,args)
        assert measured and not result.get('error'),result
    specs=[]
    for item in material['files']:
        for kind,quantity in [('chart',None),('measurement','difference'),('measurement','sum'),('measurement','rows')]:
            scope={'datasets':[item['dataset']],**({'metrics':['amount']} if quantity!='rows' else {})}
            if quantity:scope['quantity']=quantity
            if quantity in {'difference','sum'}:scope['parameters']=deepcopy(periods)
            specs.append({'kind':kind,'scope':scope})
    from tests.support.plan_inputs import declare_goal_deliveries
    declarations=declare_goal_deliveries(loop,[(rid,d['kind'],d['scope']) for d in specs])
    assert len(specs)==24 and {(kind,quantity):sum(d['kind']==kind and d['scope'].get('quantity')==quantity for d in specs)
        for kind,quantity in [('chart',None),('measurement','difference'),('measurement','sum'),('measurement','rows')]}=={('chart',None):6,('measurement','difference'):6,('measurement','sum'):6,('measurement','rows'):6}
    expected=loop.context.workspace._publication_source_identities()
    from data_agent.agent.publication.deliveries import catalogue,matches
    compared=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict()['claims']
    calls=[]
    def audit(payload):
        calls.append(payload)
        assert {r['source_request'] for r in payload['requirements']}=={material['prompts'][0]}
        formal=payload['answer_context']['artifacts']
        if fault=='exploratory':
            assert formal==[]
            decisions=[{'part_id':part['part_id'],'disposition':'gap' if part['kind']=='request' else 'accept',
                'reason':'原问的六个来源正式图均未完成；探索图不作为正式交付。',
                'evidence_refs':part.get('support_refs') or part.get('claim_refs') or part['requirement_ids']}
                for part in payload['parts']]
            return _bind_review(payload,_review_document(payload,decisions))
        assert len(formal)==6 and {x['target']['dataset'] for x in formal}=={x['dataset'] for x in material['files']}
        assert all(x['target']['chart_binding']['publication_level']=='result_bound' for x in formal)
        Path(engine[1].workspace_resolved.parent,'m03-audit-request.json').write_text(encode(payload),encoding='utf-8')
        from tests.test_trusted_publication_pipeline import accept_all,decision_document
        from data_agent.agent.publication.review_contract import MAX_AUDIT_BYTES
        assert len(encode(decision_document(payload)).encode('utf-8'))<=MAX_AUDIT_BYTES
        return accept_all(payload)
    for index, item in enumerate(material["files"]):
        comparison,=[c for c in compared if c['target'].get('tool')=='compare_periods'
            and c['target'].get('dataset')==item['dataset']
            and c['basis_refs'][0]['result_path']==['metrics']]
        receipt,=[r for r in state.tool_receipts if r['id']==comparison['basis_refs'][0]['receipt_id']]
        assert receipt['tool_name']=='compare_periods' and receipt['arguments']=={'name':item['dataset'],'date_col':'date','metrics':'amount',**periods}
        chart_args={"data": item["dataset"], "chart_type": "line", "x_col": "date", "y_col": "amount", "purpose": "exploratory" if fault=="exploratory" else "evidence", "scale_mode":"raw"}
        _publication_owner.publication_prompt(loop)
        chart_id,chart_result=native_tool_receipt(loop,'automatic','create_chart',chart_args)
        assert chart_id and not chart_result.get('error'),chart_result
        snap = _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop); host = snap.as_dict(); req = next(r for r in host["requirements"] if r["id"] == rid)
        assert len(req.get('product_artifact_ids',req['artifact_ids'])) == index + 1
        artifact,=[p for p in host['artifacts'] if p['target'].get('receipt_id')==chart_id]
        binding=artifact['target']['chart_binding']
        metadata_path=engine[1].sessions_resolved/loop.session_id/binding['metadata_ref']
        metadata_raw=metadata_path.read_bytes()
        assert 'sha256:'+hashlib.sha256(metadata_raw).hexdigest()==binding['metadata_sha256']
        metadata=json.loads(metadata_raw)
        if fault!='exploratory':
            assert metadata['evidence_ids']==[comparison['id']]
            proof=metadata['evidence_products'][comparison['id']]
            assert proof=={'receipt_ids':[receipt['id']],'product_sha256':digest(encode(comparison))}
            original_raw=(engine[1].sessions_resolved/loop.session_id/receipt['detail_ref']['path']).read_bytes()
            assert 'sha256:'+hashlib.sha256(original_raw).hexdigest()==receipt['detail_ref']['sha256']
        rows=catalogue(host['claims'],host['artifacts'],host['effects'],state=state)
        pending=[d for i,d in enumerate(specs) if not any(not row['completion_gap'] and matches(
            {'id':'m03-independent-'+str(i),**d},row,expected,explicit=True) for row in rows)]
        pending_charts=[d for d in pending if d['kind']=='chart']
        assert all(d['kind']=='chart' for d in pending),pending
        if fault=='exploratory':
            assert len(pending_charts)==6 and {d['scope']['datasets'][0] for d in pending_charts}=={x['dataset'] for x in material['files']}
            raw=encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':[rid],'parts':[
                {'kind':'text','purpose':'limitation','text':'仅有探索图，六来源正式图尚未完整交付。','claim_refs':[]}]}]})
            selected={('claim',ref):[rid] for ref in req['product_claim_ids']}
            sections=_component_json.loads(raw)['sections']
            sections[0]['parts']=[{'kind':'claim','ref':ref} for _,ref in selected]+sections[0]['parts']
            answer=compose_component(PublicationService(snap,auditor=audit),sections=sections,selected=selected).as_dict()
            assert len(calls)==1 and len(permission.requests)==1 and answer['audit_status']=='reviewed'
            assert not answer['artifact_refs'] and answer['requirement_outcomes'][0]['status']=='partial'
            retained=set(published_refs(answer,'claim'))
            for source in material['files']:
                kept=[c for c in host['claims'] if c['id'] in retained and c['scope']['dataset']==source['dataset']]
                frame=pd.read_csv(StringIO(source['csv']))
                assert source['dataset'] in answer['body']
                assert any(c['label']=='记录数' and c['value']==len(frame) for c in kept)
                prior=frame.loc[frame['date']=='2026-09-01','amount'].sum()
                current=frame.loc[frame['date']=='2026-09-02','amount'].sum()
                assert all(any(c['label']=='amount：'+label and c['value']==value for c in kept)
                    for label,value in [('前期',prior),('后期',current),('差值',current-prior)])
            return
        assert {d['scope']['datasets'][0] for d in pending_charts}=={x['dataset'] for x in material['files'][index+1:]}
        assert len(pending_charts)==5-index
        if index==5:assert pending==[]
    host=snap.as_dict();req=host["requirements"][0]
    raw=encode({'schema': CURRENT_ANSWER_SCHEMA, 'sections': [{'requirement_ids': [rid], 'parts': [{'kind': 'text', 'purpose': 'interpretation', 'text': '逐来源比较当前两日观测，不作跨源合计或因果外推。', 'claim_refs': req['claim_ids']}]}]})
    selected={('claim',ref):[rid] for ref in req['product_claim_ids']}
    selected.update({('artifact',a['id']):[rid] for a in host['artifacts']})
    sections=_component_json.loads(raw)['sections']
    sections[0]['parts']=[{'kind':kind,'ref':ref} for kind,ref in selected]+sections[0]['parts']
    answer=compose_component(PublicationService(snap,auditor=audit),sections=sections,selected=selected).as_dict()
    assert len(calls)==1 and answer["audit_status"]=="reviewed"
    offered={c["id"]:c for c in calls[0]["claims"]}
    assert len(offered)==len(calls[0]["claims"])
    assert set(req["claim_ids"]).issubset(offered)
    assert set(offered).issubset({c["id"] for c in host["claims"]})
    for part in calls[0]["parts"]:
        assert set(part["claim_refs"]).issubset(offered)
    assert answer["source_snapshot"]["claims"]==host["claims"]
    for item in material["files"]:
        frame=pd.read_csv(StringIO(item["csv"]))
        bound=[c for c in host["claims"] if c["id"] in req["product_claim_ids"] and c["scope"]["dataset"]==item["dataset"]]
        assert next(c["value"] for c in bound if c["label"]=="记录数")==len(frame)
        for suffix,date in (("前期","2026-09-01"),("后期","2026-09-02")):
            assert next(c["value"] for c in bound if c["label"]=="amount："+suffix)==frame.loc[frame["date"]==date,"amount"].sum()
        assert next(c['value'] for c in bound if c['label']=='amount：差值')==frame.loc[frame['date']=='2026-09-02','amount'].sum()-frame.loc[frame['date']=='2026-09-01','amount'].sum()
    assert len(answer["artifact_refs"]) == 6 and answer["requirement_outcomes"][0]["status"] == "answered"
    assert {a["target"]["dataset"] for a in answer["artifact_refs"]} == {x["dataset"] for x in material["files"]}


@pytest.mark.parametrize("scope", ["current", "other_dataset", "wrong_window"])
def test_current_explanation_permission_cannot_complete_a_missing_goal(engine, scope):
    from data_agent.agent.publication.service import PublicationService
    import pandas as pd
    loop, _ = engine
    bounds={"datasets":["orders"],"metrics":["amount"]}
    if scope=="wrong_window":bounds["parameters"]={"period_a":"2026-09-01~2026-09-06"}
    request(loop,"请评估预测缺口并解释当前观察",{"kind":"forecast","scope":bounds})
    name = "orders"
    if scope == "other_dataset":
        name = "other"; loop.context.workspace.add(name, pd.DataFrame({"amount": [999]}))
    execute(loop, "describe_dataset", {"name": name})
    snap = component_snapshot(loop); host = snap.as_dict(); req = host["requirements"][0]
    row = next(c for c in host["claims"] if c["label"] == "记录数")
    assert not req['claim_ids']
    from data_agent.agent.publication.deliveries import project_deliveries
    _,projected=project_deliveries(loop.context.analysis_state.answer_requirements,host['claims'],host['artifacts'],state=loop.context.analysis_state)
    proposal,=[o['delivery'] for r in loop.context.analysis_state.answer_requirements if r['id']==req['id'] for o in r['request_obligations']]
    assert projected[proposal['id']]['gap'] and not projected[proposal['id']]['claim_ids']
    # The real snapshot owns context. Expression relevance is authored
    # independently; an allowed observation never becomes a forecast.
    assert not any(c['target'].get('tool')=='forecast' for c in host['claims'])
    calls = []
    def audit(payload):
        calls.append(payload)
        assert {r['source_request'] for r in payload['requirements']}=={'请评估预测缺口并解释当前观察'}
        decisions=[{'part_id':p['part_id'],
            'disposition':'accept' if p['kind']=='text' and scope=='current' else 'reject',
            'reason':'当前观察可解释缺口，不能授权预测',
            'evidence_refs':p.get('support_refs') or p['claim_refs'] or p['requirement_ids']}
            for p in payload['parts']]
        return _bind_review(payload,_review_document(payload,decisions))
    raw = encode({'schema': CURRENT_ANSWER_SCHEMA, 'sections': [{'requirement_ids': [req['id']], 'parts': [{'kind': 'text', 'purpose': 'interpretation', 'text': '当前观察只描述样本；预测仍未计算。', 'claim_refs': [row['id']]}]}]})
    answer = compose_component(PublicationService(snap, auditor=audit), sections=_component_json.loads(raw).get('sections', [])).as_dict()
    assert all(r["status"] != "answered" for r in answer["requirement_outcomes"])
    assert not any(t["kind"] == "claim" and t["disposition"] == "accepted" for t in answer["render_trace"])
    if scope == "current":
        assert len(calls) == 1 and "当前观察只描述样本" in answer["body"]
        assert answer["requirement_outcomes"][0]["status"] == "partial"
        assert calls[0]["claims"][0]["value"] == 12
    else:
        # The original unresolved request still receives its one review; the
        # foreign/window observation receives its independent fixed refusal.
        assert len(calls)==1 and answer['audit_status']=='reviewed'
        assert any(p['kind']=='text' for p in calls[0]['parts'])
        assert all(r['status']!='answered' for r in answer['requirement_outcomes'])
        assert not any(t['kind']=='text' and t['disposition']=='accepted' for t in answer['render_trace'])
        assert "当前观察只描述样本" not in answer["body"]


@pytest.mark.parametrize("purpose", ["knowledge", "interpretation", "limitation", "conditional_action"])
def test_pure_consultation_can_deliver_professional_roles_without_data_execution(engine, purpose):
    from data_agent.agent.publication.service import PublicationService
    loop, _ = engine
    request(loop, "请说明如何设计促销分析方案及其限制", kind="knowledge",purposes=[purpose])
    snap = component_snapshot(loop); req = snap.as_dict()["requirements"][0]
    raw = encode({'schema': CURRENT_ANSWER_SCHEMA, 'sections': [{'requirement_ids': [req['id']], 'parts': [{'kind': 'text', 'purpose': purpose, 'text': '可先明确分析单位与可用数据；观察关联不证明因果。', 'claim_refs': []}]}]})
    calls=[]
    def audit(payload):
        calls.append(payload)
        assert {r['source_request'] for r in payload['requirements']}=={'请说明如何设计促销分析方案及其限制'}
        assert not payload['claims'] and not payload['answer_context']['effects']
        assert any(p.get('purpose')==purpose and '观察关联不证明因果' in p['text'] for p in payload['parts'])
        return _bind_review(payload,_review_document(payload,[{
            'part_id':p['part_id'],'disposition':'accept','reason':'原咨询方案及方法限制完整交付；无数据计算。',
            'evidence_refs':p.get('support_refs') or p['requirement_ids']} for p in payload['parts']]))
    answer = compose_component(PublicationService(snap, auditor=audit), sections=_component_json.loads(raw).get('sections', [])).as_dict()
    assert answer["requirement_outcomes"][0]["status"] == "answered"
    assert "明确分析单位" in answer["body"] and answer["audit_status"] == "reviewed" and len(calls)==1
    assert not loop.context.analysis_state.tool_receipts and not loop.context.analysis_state.active_business_requirement_id


@pytest.mark.parametrize("fault", [None, "unconfirmed", "changed_root", "overwritten_input", "filtered_parent", "stale_prior_derive"])
def test_recorded_m06_derived_formula_proves_original_columns_in_synthesis(engine, fault):
    from io import StringIO
    from pathlib import Path
    import pandas as pd
    from data_agent.agent.confirmation.runtime import build_action_registry
    from data_agent.agent.confirmation.declared_measurements import build_measurement_mapping_candidate
    from data_agent.agent.confirmation.service import ConfirmationService
    from data_agent.agent.publication.service import PublicationService
    from data_agent.session.history import load_canonical_history
    loop, cfg = engine
    material = json.loads(Path("tests/fixtures/p5-contract-reset-20261009.json").read_text(encoding="utf-8"))["m06_derived_formula"]
    from contextlib import ExitStack
    from tests.support.source_units import changed_original_data
    with ExitStack() as versions:
        if fault == "stale_prior_derive":
            older = pd.read_csv(StringIO(material["csv"]))
            older.loc[0,"incremental_revenue"] = 999
            persist_original_data(loop,"m06_promo",older)
            older_root=native_request(loop,"旧版派生",{'kind':'measurement','scope':{'datasets':['m06_promo'],'metrics':['账面净收益'],'quantity':'value'}})
            older_rid,_=execute(loop,"derive_field",{"name":"m06_promo","field_name":"older_net","expression":"incremental_revenue - coupon_cost - channel_cost"})
            older_receipt=deepcopy(next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==older_rid))
        if fault=='stale_prior_derive':
            loop=versions.enter_context(changed_original_data(loop,'m06_promo',pd.read_csv(StringIO(material['csv']))))
        else:
            persist_original_data(loop,'m06_promo',pd.read_csv(StringIO(material['csv'])))
        native_request(loop, material["user_input"], {'kind': 'measurement', 'scope': {'datasets': ['m06_promo'], 'metrics': ['账面净收益'], 'quantity': 'value'}})
        from tests.support.execution_authorization import authorize_existing_request
        from tests.support.publication_runtime import kernel_request_frame
        from data_agent.llm.client import ToolCall
        authorize_existing_request(loop,permitted='all',proposed=[ToolCall('current_method','derive_field',material['steps'][0]['arguments'])])
        kernel_request_frame(loop,['derive_field','transform_data'])
        history = load_canonical_history(loop.session_id)
        candidate = build_measurement_mapping_candidate(session_id=loop.session_id, turn_id="runtime_turn", workspace=loop.context.workspace, canonical_history=history,
            source_message_ref=history.messages[-1]["request_id"], exact_span="账面净收益", dataset="m06_promo", column="incremental_revenue", cost_scopes=[["coupon_cost"], ["coupon_cost", "channel_cost"]])
        assert candidate is not None
        service = ConfirmationService(cfg.sessions_resolved, action_registry=build_action_registry())
        service.request(candidate); record = service.checkpoint(loop.session_id)
        service.respond(loop.session_id, record.confirmation_id, "unconfirmed" if fault == "unconfirmed" else candidate.options[1].value, record.version, "offline_recorded_formula")
        derive, aggregate = deepcopy(material["steps"])
        if fault == "overwritten_input":
            derive["arguments"].update(field_name="coupon_cost", expression="coupon_cost + 100")
            aggregate["arguments"]["name"] = "m06_promo_coupon_cost"
            aggregate["arguments"]["aggregations"] = aggregate["arguments"]["aggregations"][:3]
        if fault == "filtered_parent":
            execute(loop,'transform_data',{'name':'m06_promo','operation':'filter',
                'params':json.dumps({'condition':"order_id == 'P1'"}),'save_as':'filtered'})
            derive["arguments"]["name"] = "filtered"
            aggregate["arguments"]["name"] = "filtered_net_book_profit"
        execute(loop, derive["tool"], derive["arguments"])
        execute(loop, aggregate["tool"], aggregate["arguments"])
        if fault == "changed_root":
            external_source_write(loop,"m06_promo", pd.DataFrame({"incremental_revenue": [999], "coupon_cost": [14], "channel_cost": [10]}))
        assert loop.context.refresh_workspace_scope().phase=="execution"
        snap = confirmed_component_snapshot(loop); host = snap.as_dict()
        facts = [c for c in host["claims"] if c.get("target", {}).get("statistic") == "accounting_net"]
        calls=[]
        def audit(payload):
            calls.append(payload)
            assert material['user_input'] in [r['source_request'] for r in payload['requirements']]
            assert [c['value'] for c in payload['claims'] if c.get('target',{}).get('statistic')=='accounting_net']==[c['value'] for c in facts]
            net_ids={c['id'] for c in payload['claims'] if c.get('target',{}).get('statistic')=='accounting_net'}
            decisions=[]
            for part in payload['parts']:
                supported=net_ids.intersection(part.get('support_refs',[]))
                decisions.append({'part_id':part['part_id'],
                    'disposition':'reject' if part['kind']=='request' and not supported else 'accept',
                    'reason':('原请求缺少当前已确认公式的净收益；确认、旧版派生和其他算术不代替结果。' if not supported else
                        '仅核当前原列公式的实际净收益；保留其他原请求的缺口。'),
                    'evidence_refs':list(supported) or part.get('support_refs') or part['requirement_ids']+part.get('claim_refs',[])})
            return _bind_review(payload,_review_document(payload,decisions))
        answer = compose_component(PublicationService(snap,auditor=audit), sections=_component_json.loads(draft(snap)).get('sections', [])).as_dict()
        if fault and fault != "stale_prior_derive":
            assert len(calls)==1 and answer['audit_status']=='reviewed'
            assert not facts and answer["requirement_outcomes"][0]["status"] != "answered"
            assert not any(t['kind']=='request' and t['disposition']=='accepted' for t in answer['render_trace'])
        else:
            assert len(calls)==1 and answer['audit_status']=='reviewed'
            assert len(facts) == 1 and facts[0]["value"] == "86"
            assert facts[0]["unit"] is None and "因果" in " ".join(facts[0]["limitations"])
            assert {p["tool_name"] for p in facts[0]["basis_refs"]} == {"derive_field", "transform_data"}
            assert any(facts[0]["id"] in r.get("product_claim_ids",r["claim_ids"]) for r in host["requirements"])
            assert facts[0]["id"] in published_refs(answer,"claim")
            assert facts[0]["derivation"]["confirmation_id"] == candidate.confirmation_id
            assert any(r["status"] == "answered" for r in answer["requirement_outcomes"]) and "86" in answer["body"]
            if fault=='stale_prior_derive':
                outcomes={r['requirement_id']:r['status'] for r in answer['requirement_outcomes']}
                current_id=next(r['id'] for r in host['requirements'] if r['text']==material['user_input'])
                assert outcomes[current_id]=='answered'
                assert older_root['id'] not in outcomes  # This original has no continuation/readback of the old request.
                assert all(p['receipt_id']!=older_rid for p in facts[0]['basis_refs'])
                assert next(r for r in loop.context.analysis_state.tool_receipts if r['id']==older_rid)==older_receipt
                assert older_receipt['data_identities']['m06_promo']!=loop.context.workspace._publication_data_identity('m06_promo')
        assert set(loop.context.workspace.list_datasets())<=set(loop.context.workspace_scope.allowed_datasets)
        if not fault:
            pd.testing.assert_frame_equal(loop.context.workspace.get('m06_promo'),pd.read_csv(StringIO(material['csv'])))


@pytest.mark.parametrize("fault", [None, "implicit_daily_sum", "invalid_formula", "zero_denominator", "missing_operand", "tampered_ratio"])
def test_recorded_m01_window_cost_per_order_is_a_ratio_of_original_sums(engine, fault):
    from pathlib import Path
    from io import StringIO
    import pandas as pd
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.request_context import ensure_request_root
    from tests.support.publication_runtime import native_tool_receipt
    from tests.support.execution_authorization import authorize_existing_request
    loop, cfg = engine
    material = json.loads(Path("tests/fixtures/p5-contract-reset-20261009.json").read_text(encoding="utf-8"))["m01_window_ratio"]
    data = pd.read_csv(StringIO(material["csv"]))
    first = data.date < "2026-09-14"
    if fault == "zero_denominator": data.loc[first, "orders"] = 0
    if fault == "missing_operand": data.loc[data.index[0], "campaign_cost"] = float("nan")
    source=cfg.workspace_resolved/'inbox'/'M01-action.csv'
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_text(data.to_csv(index=False),encoding='utf-8')
    original='比较两期窗口成本每单'
    loop._reset_turn_tracking()
    loop.messages.append({'role':'user','request_id':'m01_original_ratio','content':original})
    loop._auto_save()
    root_id=ensure_request_root(loop)['id']
    # The original raw source remains this business owner. Loading, deriving
    # the unchanged ratio column and comparing it all use real admission;
    # no child dataset name replaces the question's necessary source.
    from data_agent.llm.client import ToolCall
    derive, comparison = deepcopy(material['steps'])
    args=comparison['arguments']
    if fault!='implicit_daily_sum':args['metric_formulas']=deepcopy(material['corrected_formula'])
    if fault=='invalid_formula':args['metric_formulas']['cost_per_order']['denominator']='invented'
    start_args={'datasets':['M01-action'],'obligations':[
        {'kind':'measurement','scope':{'datasets':['M01-action'],'metrics':['cost_per_order'],
            'quantity':'ratio_of_sums','parameters':{'period_a':args['period_a'],'period_b':args['period_b'],
                'comparison_formulas':deepcopy(material['corrected_formula'])}}}]}
    actions=[('load_data',{'source':str(source),'name':'M01-action'}),
             ('start_analysis',start_args),
             (derive['tool'],derive['arguments']),(comparison['tool'],args)]
    permission=authorize_existing_request(loop,permitted=(
        'tool_search','load_data','start_analysis','derive_field','compare_periods'),
        proposed=[ToolCall('original_ratio_'+str(i),tool,deepcopy(arguments)) for i,(tool,arguments) in enumerate(actions)],
        files=[{'path':str(source),'sha256':'sha256:'+hashlib.sha256(source.read_bytes()).hexdigest()}])
    assert permission.requests[0]['current_request']['text']==original
    loaded,load_result=native_tool_receipt(loop,'automatic','load_data',{'source':str(source),'name':'M01-action'})
    assert loaded and not load_result.get('error'),load_result
    load_receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==loaded)
    source_sha='sha256:'+hashlib.sha256(source.read_bytes()).hexdigest()
    assert load_receipt['operation_binding']['input_file']['sha256']==source_sha
    started,start_result=native_tool_receipt(loop,'automatic','start_analysis',start_args)
    assert started and start_result['status']=='started',start_result
    owner=next(r for r in loop.context.analysis_state.answer_requirements if r['id']==root_id)
    original_identity=deepcopy(owner['source_data_identities']['M01-action'])
    assert owner['business_requirement_id']==root_id
    derived,derive_result=native_tool_receipt(loop,'automatic',derive['tool'],derive['arguments'])
    assert derived and not derive_result.get('error'),derive_result
    derived_identity=loop.context.workspace._publication_data_identity(comparison['arguments']['name'])
    assert original_identity['version_id'] in derived_identity['parent_version_ids']
    assert derived_identity['source_fingerprint']==original_identity['fingerprint']
    if fault in {"implicit_daily_sum", "invalid_formula"}:
        rid,result=native_tool_receipt(loop,'automatic','compare_periods',args)
        assert result.get('code',result.get('error_type')) == ("non_additive_metric_requires_formula" if fault == "implicit_daily_sum" else "invalid_metric_formula")
        if rid:
            # A real producer refusal may retain its failure receipt, never a product.
            refused=resolve_native_products(session_id=loop.session_id,receipt_id=rid)
            assert not refused[0] and not refused[1]
        assert loop._accepted_answer is None
        return
    rid,result=native_tool_receipt(loop,'automatic','compare_periods',args)
    assert rid and not result.get('error'),result
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    assert receipt['arguments']==args and receipt['request_requirement_id']==root_id
    assert root_id in receipt['requirement_ids'] and receipt['data_identities']=={args['name']:derived_identity}
    assert next(r for r in loop.context.analysis_state.answer_requirements if r['id']==root_id)['source_data_identities']['M01-action']==original_identity
    assert 'sha256:'+hashlib.sha256(source.read_bytes()).hexdigest()==source_sha
    measured = result["metrics"]["cost_per_order"]
    assert "daily_avg_a" not in measured
    if fault == "tampered_ratio":
        measured["exact_aggregates"]["period_a"] = 14
        receipt = next(r for r in loop.context.analysis_state.tool_receipts if r["id"] == rid)
        path = cfg.sessions_resolved / loop.session_id / receipt["detail_ref"]["path"]
        path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        receipt["detail_ref"]["sha256"] = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
        receipt["structured_result_sha256"] = "sha256:" + hashlib.sha256(json.dumps(result, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()
        from data_agent.agent.publication.contracts import ContractError
        with pytest.raises(ContractError) as refused: resolve_native_products(session_id=loop.session_id, receipt_id=rid)[0]
        assert refused.value.code=='result_contract_mismatch'
        assert '原合计' in str(refused.value)
        return
    snap = _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop); host = snap.as_dict()
    facts = [c for c in host["claims"] if c.get("target", {}).get("statistic") == "ratio_of_sums"]
    values = {c["label"]: c["value"] for c in facts}
    assert values["cost_per_order：后期"] == pytest.approx(25 / 11)
    assert values["cost_per_order：前期"] == (None if fault else 2)
    assert all(c["unit"] is None for c in facts)
    assert len(host['requirements'])==1 and host['requirements'][0]['request_root']
    assert host['requirements'][0]['text']==original
    class RatioReview(_NativeProductModel):
        def observe_host_review(self,payload):
            super().observe_host_review(payload)
            part,=[p for p in payload['parts'] if p.get('request_root')]
            assert part['text']==original and part['requirement_ids']==[root_id]
            assert [r['source_request'] for r in payload['requirements'] if r['id']==root_id]==[original]
            available={c['label']:c for c in payload['claims'] if c.get('target',{}).get('statistic')=='ratio_of_sums'
                and c['target'].get('dataset')==args['name']}
            assert set(available)==set(values)
            assert available['cost_per_order：后期']['value']==pytest.approx(25/11)
            assert available['cost_per_order：前期']['value']==(None if fault else 2)
            table,=[c for c in payload['claims'] if c['target'].get('tool')=='compare_periods'
                and c['target'].get('dataset')==args['name']
                and c['target']['business_product']['parameters'].get('comparison_output')=='comparison']
            assert table['value']['cost_per_order']['aggregation']['operand_sums']['period_b']=={'numerator':175,'denominator':77}
            if fault:
                assert any(c['value'] is None for c in available.values())
                assert all(c['target']['completion_gap']['status']=='evidence_insufficient'
                    for c in available.values() if c['value'] is None)
                assert not available['cost_per_order：后期']['target'].get('completion_gap')
                self.original_missing=True
            else:
                assert available['cost_per_order：差值']['value']==pytest.approx(3/11)
                checks=[]
                for label in ['cost_per_order：前期','cost_per_order：后期','cost_per_order：差值']:
                    claim=available[label]
                    assert claim['id'] in part['support_refs'] and not claim['target'].get('completion_gap')
                    checks.append({'source':{'start':0,'end':len(original)},'kind':'result','outcome':'satisfied',
                        'support_refs':[claim['id']],'reason':label+' 为原窗口分子合计除以原分母合计，差值保留原精度。'})
                self.original_oracle=checks

        def review_live(self,view):
            response=super().review_live(view)
            if fault:
                doc=json.loads(response.text)
                for row in doc['decisions'].values():
                    row['reason']='前期分母为零或原列合计缺失，完整比较及差值仍未知。'
                response.text=json.dumps(doc,ensure_ascii=False)
            return response

    reviewer=RatioReview('',None,None,None,[],expected_root_kind='result',review_original=original,
        terminal_content=([{'purpose':'limitation','text':'前期分母为零或原列合计缺失，完整比较及差值仍未知。'}] if fault else []),
        expected_result_available=not bool(fault),authorization_permissions='none')
    declare_review_original(reviewer,original=original,proposals=start_args['obligations'])
    loop.auxiliary_llm_client=reviewer
    raw=encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':[root_id],
        'parts':[{'kind':'claim','ref':c['id']} for c in facts]}]})
    with observe_review(reviewer):
        from tests.support.publication_runtime import native_terminal_draft
        terminal=native_terminal_draft(loop,product_refs=[('claim',c['id']) for c in facts if not c['target'].get('completion_gap')],
            content=([{'purpose':'limitation','text':'前期分母为零或原列合计缺失，完整比较及差值仍未知。'}] if fault else []))
        body,error=_publication_owner.publish(loop,terminal)
    assert len(reviewer.host_review_requests)==1
    answer=loop._accepted_answer
    (engine[1].sessions_resolved/loop.session_id/'ratio-publication-evidence.json').write_text(
        json.dumps({'original':original,'answer':answer,'review':reviewer.audit_requests,
                    'host_review':reviewer.host_review_requests},ensure_ascii=False,indent=2),encoding='utf-8')
    assert error is None and len(reviewer.audit_requests)==1 and not reviewer.authorization_requests
    assert answer['body']==body and answer['audit_status']=='reviewed'
    if fault:
        assert answer["requirement_outcomes"][0]["status"] == "partial"
        assert "未知" in answer["body"] and "分母为零或原列合计缺失" in answer["body"]
    else:
        assert answer["requirement_outcomes"][0]["status"] == "answered"
        assert measured["aggregation"]["operand_sums"]["period_b"] == {"numerator": 175, "denominator": 77}
        assert values["cost_per_order：差值"] == pytest.approx(3 / 11)


@pytest.mark.parametrize("version",["v1","v2"])
def test_original_m04_rules_preserve_each_unmeasured_competitor_and_current_direction(engine,version):
    import io
    import pandas as pd
    from pathlib import Path
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    loop,cfg=engine
    material=next(m for m in json.loads(Path("tests/fixtures/p5-contract-reset-20261009.json").read_text(encoding="utf-8"))["m04_competing_hypotheses"] if m["version"]==version)
    assert hashlib.sha256(material["csv"].encode("utf-8")).hexdigest()==material["csv_sha256"]
    name=material["dataset"]
    original_frame=pd.read_csv(io.StringIO(material['csv']))
    assert original_frame['amount'].tolist()==([10,20,20] if version=='v1' else [10,10,10])
    source=cfg.workspace_resolved/'inbox'/(name+'.csv')
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(material['csv'].encode('utf-8'))
    originals=material['original_hypotheses']['hypotheses']
    candidates=[{'statement':h['claim'],'claim_type':h['claim_type'],
        'target_metrics':h['decision_rule']['metrics'],
        'decision_rule':{'predicate':h['decision_rule']['predicate']}} for h in originals]
    original='逐项检验当前四个竞争假设'
    relation='supported' if version=='v1' else 'refuted'
    class CurrentHypotheses(_NativeProductModel):
        def observe_host_review(self,request):
            super().observe_host_review(request)
            part,=[p for p in request['parts'] if p.get('request_root')]
            assert part['text']==original
            offered={p['text']:p for p in request['parts'] if p['kind']=='hypothesis'}
            assert set(offered)=={h['claim'] for h in originals}
            self.original_to_current={h['id']:offered[h['claim']]['hypothesis_id'] for h in originals}
            first=offered[originals[0]['claim']]
            trend=[c for c in request['claims'] if c['id'] in first['claim_refs']
                and c['target'].get('tool')=='analyze_time_series' and c['target'].get('dataset')==name
                and c['target']['business_product']['parameters'].get('time_series_output')=='trend']
            assert len(trend)==1
            assert trend[0]['value']['direction']==('up' if version=='v1' else 'flat')
            assert trend[0]['value']['slope']==(5. if version=='v1' else 0.)
            assert trend[0]['value']['significant']==(False if version=='v1' else None)
            self.original_unmeasured=[self.original_to_current[h['id']] for h in originals[1:]]

        def review_live(self,view):
            response=super().review_live(view)
            doc=json.loads(response.text)
            for slot,part in view['parts'].items():
                if part['kind']=='hypothesis':
                    h=next(h for h in originals if h['claim']==part['text'])
                    doc['decisions'][slot]['limitations']=h['limitations']+['仅核当前三点描述方向；不验证总体、因果或外推。']
                else:doc['decisions'][slot]['reason']='其余竞争原因、分组与噪声假设尚未测量，仍未决。'
            response.text=json.dumps(doc,ensure_ascii=False)
            return response

    model=CurrentHypotheses('',name,'analyze_time_series',{'name':name,'date_col':'date','value_col':'amount'},[],
        [('load_data',{'source':str(source),'name':name}),('propose_hypotheses',{'data':name,'candidates':candidates})],expected_root_kind='result',
        expected_result_available=False,terminal_content=[],
        product_filters=[{'kind':'claim','tool':'analyze_time_series','parameters':{'time_series_output':'trend'}}],
        authorization_permissions=('tool_search','load_data','start_analysis','propose_hypotheses','analyze_time_series'))
    model.authorization_files=[{'path':str(source),'sha256':'sha256:'+hashlib.sha256(source.read_bytes()).hexdigest()}]
    model.hypothesis_relations={h['claim']:relation if i==0 else 'unresolved' for i,h in enumerate(originals)}
    loop.client=loop.auxiliary_llm_client=model
    result=observed_turn(loop,original)
    answer=read_answer(loop.session_id,load_session(loop.session_id)['messages'][-1]['answer_ref'])
    assert result.content==answer['body'] and len(model.audit_requests)==len(model.authorization_requests)==1
    assert len(model.host_review_requests)==1 and len(model.original_unmeasured)==3
    host=answer['source_snapshot'];req,=host['requirements']
    assert req.get('request_root') and req['text']==original
    # Relation is now a reviewed semantic part, never a forged status fact.
    assert not any(c.get('unit')=='hypothesis_status' for c in host['claims'])
    parts={p['text']:p for p in host['hypotheses']}
    assert set(parts)=={h['claim'] for h in originals}
    for h in originals:
        assert parts[h['claim']]['claim_type']==h['claim_type']
        assert parts[h['claim']]['decision_rule']==h['decision_rule']
    traces={t['ref']:t for t in answer['render_trace'] if t['kind']=='hypothesis'}
    matched=[t for t in traces.values() if t['relation'] in {'supported','refuted'}]
    assert len(matched)==1 and matched[0]['relation']==relation and matched[0]['semantic_reviewed'] is True
    assert matched[0]['ref']==model.original_to_current[originals[0]['id']]
    missing=[model.original_to_current[h['id']] for h in originals[1:]]
    assert all(traces[hid]['relation']=='unresolved' for hid in missing)
    assert all(h['claim'] in answer['body'] for h in originals[1:])
    assert answer['requirement_outcomes'][-1]['status']=='partial'
    assert answer['requirement_outcomes'][-1]['reason']
    assert set(missing)<=set(traces)
    assert all('未决' in traces[hid]['rendered_text'] and traces[hid]['rendered_text'] in answer['body'] for hid in missing)
    assert len(loop.context.analysis_state.hypothesis_sets)==1




@pytest.mark.parametrize("fault",["none","missing","conflict","unknown","tampered"])
def test_python_business_parameters_bind_before_execution_without_method_authority(engine,fault):
    from data_agent.agent.publication.native import resolve_native_products
    from tests.test_r3_comparison_host_claims import _tamper
    loop,cfg=engine
    request(loop,"计算当前7日窗口金额",{'kind':'measurement','scope':{'datasets':['orders'],'metrics':['income'],'quantity':'value','parameters':{'window_days':7}}})
    args={'code':"df=get_dataset('orders'); result={'income':float(df.iloc[:7]['amount'].sum())}",'inputs':['orders'],'outputs':[{'key':'income','kind':'measurement'}]}
    if fault!='missing':args['business_parameters']={'window_days':30 if fault=='conflict' else 7}
    if fault=='unknown':args['business_parameters']['result_path']='invented'
    if fault=='unknown':
        result=registry.execute('run_python',args)
        assert result.data['error_type']=='invalid_tool_arguments'
        assert args['business_parameters']=={'window_days':7,'result_path':'invented'}
        assert 'result_path' in str(result.data)
        assert not loop.context.analysis_state.tool_receipts
        return
    rid,result=execute(loop,'run_python',args)
    assert result['dataset_reads']==['orders'] and result['result_data']['income']==80
    if fault=='tampered':
        result['business_parameters']={'window_days':30};_tamper(loop,cfg,rid,result)
        with pytest.raises(ValueError,match='参数'):resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
        assert not component_snapshot(loop).as_dict()['claims']
        return
    snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));assert error is None
    req=snap.as_dict()['requirements'][0]
    products=[c for c in snap.as_dict()['claims'] if c['basis_refs'][0]['receipt_id']==rid]
    assert len(products)==1 and products[0]['value']==80
    assert products[0]['target']['parameters']==registry.get(products[0]['target']['tool']).effective_arguments(args)
    assert products[0]['target']['business_product']['parameters']==dict(args.get('business_parameters',{}),python_output='income')
    assert products[0]['target']['completion_gap']['status']=='evidence_insufficient'
    assert not req['claim_ids'] and loop._accepted_answer['requirement_outcomes'][0]['status']!='answered'
    # Exact original parameter declaration, source and program output survive;
    # an old second plan lookup no longer coerces or approves the real call.
    assert result['business_parameters']==args.get('business_parameters',{})


@pytest.mark.parametrize("charts", [False, True])
def test_complete_six_source_declared_products_fit_model_view_without_repeated_step_ids(engine, charts):
    import hashlib
    from scripts.testing.run_p7_browser_rehearsal import _write_fixtures
    from data_agent.agent.publication.runtime import model_publication_context
    from data_agent.agent.publication.turns import answer_owner
    from data_agent.agent.publication.deliveries import project_deliveries
    from data_agent.agent.publication.contracts import encode, digest
    loop, cfg = engine
    cfg.workspace_resolved.joinpath("inbox").mkdir(parents=True, exist_ok=True)
    _write_fixtures(cfg.workspace_resolved.parent)
    marker = "B03-CHART" if charts else "B03"
    text = "分别比较六个来源的两个观测日（2026-09-01~2026-09-01 对比 2026-09-02~2026-09-02）；各自保留原单位及变化，不能擅自合并总指标。"
    if charts: text += "；并展示六个来源各自的图表"
    original=f"【{marker}】"+text
    names=[f'src_{number}' for number in range(1,7)]
    periods={'period_a':'2026-09-01~2026-09-01','period_b':'2026-09-02~2026-09-02'}
    actions=[('load_data',{'source':f'F-SRC{number}.csv','name':name}) for number,name in enumerate(names,1)]
    # The original question names all six sources. A first comparison cannot
    # silently choose src_1 as the business owner of the other five sources.
    actions.append(('start_analysis',{'datasets':names}))
    actions.extend(('compare_periods',{'name':name,'date_col':'date','metrics':'amount',**periods}) for name in names)
    if charts:
        actions.extend(('create_chart',{'chart_type':'bar','data':name,'title':name+' 两日 amount 原值',
            'x_col':'date','y_col':'amount','purpose':'evidence','scale_mode':'raw'}) for name in names)
    class SixSourceModel(_NativeProductModel):
        def observe_host_review(self,request):
            super().observe_host_review(request)
            part,=[p for p in request['parts'] if p.get('request_root')]
            assert part['text']==original
            checks=[]
            for number,name in enumerate(names,1):
                selected=[c for c in request['claims'] if c['id'] in part['support_refs']
                    and c['target'].get('tool')=='compare_periods' and c['target'].get('dataset')==name
                    and c['target']['business_product']['kind']=='measurement']
                assert len(selected)==10
                assert sorted(c['value'] for c in selected)==sorted([number*10.,number*11.,number*1.,10.,1,1,1,1,2,2])
                checks.append({'source':{'start':len(f'【{marker}】'),'end':len(original)},'kind':'result',
                    'outcome':'satisfied','support_refs':[c['id'] for c in selected],
                    'reason':name+' 原两日金额、记录数、含首尾日数和变化分别保留；未作跨源合计。'})
            if charts:
                artifacts=request['answer_context']['artifacts']
                assert {a['target']['dataset'] for a in artifacts}==set(names)
                checks.append({'source':{'start':original.index('并展示六个来源各自的图表'),'end':len(original)},
                    'kind':'result','outcome':'satisfied','support_refs':[a['id'] for a in artifacts],
                    'reason':'六个来源分别交付各自真实图表。'})
            self.original_oracle=checks

    client=SixSourceModel('',None,None,None,[],actions,expected_root_kind='result',terminal_content=[],batch_actions=True,
        product_filters=[{'kind':'claim','tool':'compare_periods','product_kind':'measurement'},{'kind':'artifact'}],
        authorization_permissions=('tool_search','load_data','start_analysis','compare_periods')+ (('create_chart',) if charts else ()))
    client.authorization_files=[{'path':f'F-SRC{number}.csv','sha256':'sha256:'+hashlib.sha256((cfg.workspace_resolved/'inbox'/f'F-SRC{number}.csv').read_bytes()).hexdigest()} for number in range(1,7)]
    loop.client=loop.auxiliary_llm_client=client
    with observe_review(client):
        declare_review_original(loop,original=original)
        events = list(loop.stream_turn(original))
    assert not [e for e in events if e["type"] in {"error", "suspended"}]
    host = _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop); state = loop.context.analysis_state
    assert len(client.host_review_requests)==1 and len(client.original_oracle)==6+int(charts)
    assert len(client.authorization_requests)==len(client.audit_requests)==1
    assert client.authorization_requests[0]['current_request']['text']==original
    assert len(state.answer_requirements)==1 and set(state.answer_requirements[0]['source_data_identities'])==set(names)
    from data_agent.llm.request_policy import resolve_request_budget, count_request_tokens
    bound = resolve_request_budget(cfg.model_id,cfg,2048).input_allowance
    before=host.as_dict()
    rows,projection=project_deliveries(state.answer_requirements,before['claims'],before['artifacts'],effects=before['effects'])
    view = model_publication_context(before,state,answer_owner(before['requirements'],state.answer_requirements[0]['source_message_ref']),
        rows=rows,projection=projection,completed_detail={'claim':set(),'artifact':set(),'effect':set()})
    assert not view.get("model_view_issue")
    assert count_request_tokens(cfg.model_id,[{"role":"system","content":encode(view)}],tokenizer_path=cfg.model_tokenizer)["tokens"] <= bound
    assert count_request_tokens(cfg.model_id,[{"role":"system","content":encode(view)}],tokenizer_path=cfg.model_tokenizer)["tokens"]>1
    # A canonical root offers all same-owner context. The retired nonroot view
    # hid twelve tables; now preserve their true values alongside the sixty
    # measurements rather than manufacture a second owner to hide them again.
    assert len(host.as_dict()["claims"]) == 72 and len(view["claims"]) == 72
    assert host.as_dict()==before
    assert {row[0] for row in view["claims"]}=={cid for req in before["requirements"] for cid in req["context_claim_ids"]}
    assert not view['deferred_details']
    from data_agent.tools.file_ops import _read_file_page
    import hashlib
    from data_agent.agent.publication.facts import load_receipt_result
    receipts=[r for r in state.tool_receipts if r['tool_name']=='compare_periods']
    assert len(receipts)==6 and {r['arguments']['name'] for r in receipts}==set(names)
    for receipt in receipts:
        detail=receipt['detail_ref'];sha=detail['sha256'].removeprefix('sha256:')
        assert hashlib.sha256((cfg.sessions_resolved/loop.session_id/detail['path']).read_bytes()).hexdigest()==sha
        page=_read_file_page(cfg.sessions_resolved/loop.session_id/detail['path'],detail['path'],expected_sha256=sha)
        assert page['sha256']==sha and page['content']
        result=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])[2]
        number=names.index(receipt['arguments']['name'])+1
        assert receipt['arguments']=={'name':names[number-1],'date_col':'date','metrics':'amount',**periods}
        assert result['metrics']['amount']['exact_aggregates']=={'period_a':number*10.,'period_b':number*11.,'diff':number*1.}
        assert result['observation']=={'source_rows':2,'valid_date_rows':2,'missing_date':0,'invalid_date':0,
            'date_excluded_rows':0,'outside_windows_rows':0,'period_a_rows':1,'period_b_rows':1}
        products=[c for c in before['claims'] if c['basis_refs'][0]['receipt_id']==receipt['id']]
        assert len(products)==12
        for claim in products:
            value=result
            for key in claim['basis_refs'][0]['result_path']:value=value[key]
            assert claim['value']==value
            quantity=claim['target']['business_product'].get('quantity')
            assert claim['unit']=={'relative_change':'percent','rows':'条','calendar_days':'天'}.get(quantity)
    assert sum(c["target"]["business_product"]["kind"]=="measurement" for c in host.as_dict()["claims"])==60
    assert sum(c["target"]["business_product"]["kind"]=="table" for c in host.as_dict()["claims"])==12
    from copy import deepcopy
    original={c["id"]:c for c in host.as_dict()["claims"]}
    for packed in view["claims"]:
        item=dict(zip(view["claim_fields"],packed));target=deepcopy(view["catalog_context"]["targets"][item["target_ref"]])
        target["parameters"]=view["catalog_context"]["parameters"][target.pop("parameters_ref")]
        product=target.get("business_product")
        if isinstance(product,dict) and "parameters_ref" in product:product["parameters"]=view["catalog_context"]["parameters"][product.pop("parameters_ref")]
        assert target==original[item["id"]]["target"]
    assert len(host.as_dict()["artifacts"]) == (6 if charts else 0)
    measurements={c['id'] for c in before['claims'] if c['target']['business_product']['kind']=='measurement'}
    tables={c['id'] for c in before['claims'] if c['target']['business_product']['kind']=='table'}
    assert len(measurements)==60 and len(tables)==12 and measurements|tables=={row[0] for row in view['claims']}
    assert not state.answer_requirements[0].get('necessary_deliveries')
    assert 'execution_targets' not in view
    assert 'execution_steps' not in view
    for receipt in receipts:
        declarations=receipt['execution_deliveries']
        assert {d['id'] for d in declarations}==set(receipt['required_delivery_ids'])
        assert {d['scope']['datasets'][0] for d in declarations}=={receipt['arguments']['name']}
        assert {d['kind'] for d in declarations}=={'table'}
        assert {d['scope']['parameters']['comparison_output'] for d in declarations}=={'comparison','observation'}
        assert all(d['scope']['metrics']==['amount'] and all(d['scope']['parameters'][k]==v for k,v in periods.items()) for d in declarations)
    _, projection = project_deliveries(state.answer_requirements, host.as_dict()["claims"], host.as_dict()["artifacts"])
    for row in view["claims"]:
        item = dict(zip(view["claim_fields"], row))
        assert set(item["declared_delivery_ids"]) == {did for did, value in projection.items() if item["id"] in value["catalogue_ids"]}
    assert all(o["status"] == "answered" for o in loop._accepted_answer["requirement_outcomes"])
    assert measurements.issubset(published_refs(loop._accepted_answer,'claim'))


@pytest.mark.parametrize("marker,text", [
    ("B03-SYNTH", "对齐 src_1 和 src_2 后分别比较，不求跨源总和。"),
    ("B05-PY-NOROW", "计算当前订单原值和含首尾的日期天数。"),
])
def test_original_alignment_and_separate_day_request_run_declared_plan(engine, marker, text):
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient, RunTrace, _write_fixtures
    loop, cfg = engine
    cfg.workspace_resolved.joinpath("inbox").mkdir(parents=True, exist_ok=True)
    _write_fixtures(cfg.workspace_resolved.parent)
    original=f"【{marker}】"+text
    if marker=='B03-SYNTH':
        actions=[('load_data',{'source':f'F-SRC{number}-FOUR.csv','name':f'src_{number}'}) for number in (1,2)]
        actions.extend([('start_analysis',{'datasets':['src_1','src_2']}),
            ('synthesize_time_series',{'datasets':'src_1,src_2','date_col':'date',
                'metrics':'src_1:amount,src_2:amount','save_as':'aligned_pair'}),
            ('preview_data',{'name':'aligned_pair','n':2}),
            ('compare_periods',{'name':'aligned_pair','date_col':'date','metrics':'src_1,src_2',
                'period_a':'2026-09-01~2026-09-02','period_b':'2026-09-03~2026-09-04'})])
        client=_NativeProductModel('',None,None,None,[],actions,expected_root_kind='result',terminal_content=[],
            product_filters=[{'kind':'claim','tool':'compare_periods','product_kind':'measurement'}],
            authorization_permissions=('tool_search','load_data','start_analysis','synthesize_time_series','preview_data','compare_periods'))
    else:
        client=ScriptedClient(RunTrace(cfg.workspace_resolved.parent),authorization_oracle={original:[
            'tool_search','load_data','start_analysis','run_python','describe_dataset']})
    selected_files=[f'F-SRC{n}-FOUR.csv' for n in (1,2)] if marker=='B03-SYNTH' else ['F-SALES.csv']
    client.authorization_files=[{'path':name,'sha256':'sha256:'+hashlib.sha256((cfg.workspace_resolved/'inbox'/name).read_bytes()).hexdigest()} for name in selected_files]
    loop.client=loop.auxiliary_llm_client=client
    declare_review_original(loop,original=original)
    events=list(loop.stream_turn(original))
    assert not [e for e in events if e["type"] in {"error","suspended"}],events
    answer=loop._accepted_answer
    assert all(o["status"]=="answered" for o in answer["requirement_outcomes"])
    if marker=="B03-SYNTH":
        changes=[c for c in answer["source_snapshot"]["claims"] if c["target"].get("tool")=="compare_periods"]
        assert [[c["value"] for c in changes if c["target"].get("metric")==n] for n in ["src_1","src_2"]]==[[21.0,25.0,4.0,19.05],[42.0,50.0,8.0,19.05]]
        assert all(set(p["data_identities"])=={"aligned_pair"} for c in changes for p in c["basis_refs"])
    else:
        req,=answer['source_snapshot']['requirements']
        assert req.get('request_root') and req['text']==original
        claim,=[c for c in answer['source_snapshot']['claims'] if c['target'].get('tool')=='run_python'
            and c['basis_refs'][0]['result_path']==['result_data','inclusive_days']]
        assert claim['value']==12 and claim['target']['completion_gap']['status']=='evidence_insufficient'
        native,=[c for c in answer['source_snapshot']['claims'] if c['target'].get('tool')=='describe_dataset'
            and c.get('derivation',{}).get('operator')=='inclusive_calendar_days']
        assert native['value']==12 and not native['target'].get('completion_gap')
        # This normal raw-file question reaches the current whole-request
        # review, not the retired model-authored split coverage protocol.
        checks=[check for t in answer['render_trace'] if t['kind']=='request' for check in t.get('obligation_checks',[])]
        assert len(checks)==1 and checks[0]['source']=={'start':0,'end':len(original)}
        assert '含首尾的日期天数' in original and native['id'] in checks[0]['support_refs'] and checks[0]['outcome']=='satisfied'
        program_ids={c['id'] for c in answer['source_snapshot']['claims'] if c['target'].get('tool')=='run_python'}
        assert len(program_ids)==3 and not program_ids.intersection(checks[0]['support_refs'])


@pytest.mark.parametrize('tool', ['distribution_analysis','run_python'])
def test_ordinary_formal_mean_uses_actual_method_without_plan(engine,tool):
    from tests.test_native_business_contracts import run,seed
    from data_agent.agent.publication.facts import load_receipt_result,load_execution_binding
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine;seed(loop)
    if tool=='run_python':
        args={'code':"result={'formal_mean':float(get_dataset('orders')['amount'].mean())}",
              'inputs':['orders'],'outputs':[{'key':'formal_mean','kind':'measurement'}]}
    else:args={'name':'orders','columns':'amount'}
    model,result=run(loop,'用实际方法计算orders的amount均值，并保留原方法适用性。',[(tool,args)])
    state=loop.context.analysis_state
    receipt=next(r for r in reversed(state.tool_receipts) if r['tool_name']==tool)
    raw=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])[2]
    assert (raw['amount']['mean'] if tool=='distribution_analysis' else raw['result_data']['formal_mean'])==15
    assert load_execution_binding(loop.context,receipt)['method_parameters']==registry.get(receipt['tool_name']).effective_arguments(args)
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert any(c['value']==15 for c in answer['source_snapshot']['claims'])
    assert not hasattr(state,'analysis_plan') and 'start_analysis' not in model.calls
    assert len(model.authorization_requests)==1


def test_s1_exploration_receipt_cannot_be_claimed_by_a_later_plan(engine):
    from tests.support.native_publication_cases import _s1_register
    loop,_=engine
    request(loop,"先了解数据结构")
    receipt,_=execute(loop,"describe_dataset",{"name":"orders"})
    before=deepcopy(next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==receipt))
    assert before["required_delivery_ids"]==[]
    _s1_register(loop,"正式交付记录数",[{"kind":"measurement","scope":{"datasets":["orders"],"quantity":"rows"}}])
    current=next(r for r in component_snapshot(loop).as_dict()["requirements"] if r["text"]=="正式交付记录数")
    assert current['claim_ids']==[] and not current.get('product_claim_ids')
    from data_agent.agent.publication.deliveries import project_deliveries
    _,projection=project_deliveries(loop.context.analysis_state.answer_requirements,component_snapshot(loop).as_dict()['claims'],state=loop.context.analysis_state)
    current_root=next(r for r in loop.context.analysis_state.answer_requirements if r['id']==current['id'])
    delivery,=[o['delivery'] for o in current_root['request_obligations']]
    assert projection[delivery['id']]['gap']['status']=='not_computed' and not projection[delivery['id']]['claim_ids']
    assert next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==receipt)==before


def test_s1_invalid_scope_is_localized_but_valid_goal_still_answers(engine):

    from tests.support.publication_runtime import native_operation_request,native_tool_receipt,native_terminal_draft
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import authorize_existing_request
    loop,_=engine
    original="计算7日收入，并解释p值"
    text="p值是在原假设与方法前提成立时，观测到至少同样极端结果的概率；7日收入的日期窗口尚未明确。"
    root=native_operation_request(loop,original,['start_analysis','submit_answer'])
    args={'datasets':['orders'],'obligations':[{'kind':'measurement','scope':{
        'datasets':['orders'],'metrics':['amount'],'quantity':'sum','parameters':{'window':7}}}]}
    author=_NativeProductModel('',None,None,{},[],terminal_content=[{'purpose':'knowledge','text':text}],
        expected_result_available=False,review_original=original)
    loop.auxiliary_llm_client=author
    authorize_existing_request(loop,permitted='all',proposed=[ToolCall('original_permission','describe_dataset',{'name':'orders','sum_columns':[]})])
    from tests.support.publication_runtime import kernel_request_frame
    from data_agent.llm.client import Response,bind_request_frame
    frame=kernel_request_frame(loop,['start_analysis'])
    call=ToolCall('invalid_scope','start_analysis',args)
    with bind_request_frame(frame):response=Response(tool_calls=[call])
    loop.messages.append({'role':'assistant','content':'','tool_calls':[{'id':call.id,'type':'function',
        'function':{'name':call.name,'arguments':json.dumps(args,ensure_ascii=False)}}]})
    list(loop._process_tool_calls(response,0))
    result=next(m['tool_issue'] for m in loop.messages if m.get('tool_call_id')==call.id)
    assert result['recoverability']=='correct_proposal' and result['phase']=='admission'
    assert result['code']=='invalid_tool_arguments'
    assert not loop.context.analysis_state.tool_receipts and loop._accepted_answer is None
    loop.auxiliary_llm_client=author
    body,error=_publication_owner.publish(loop,native_terminal_draft(loop,content=[{'purpose':'knowledge','text':text}]))
    assert error is None and text in body
    answer=loop._accepted_answer
    assert answer['audit_status']=='reviewed' and len(author.audit_requests)==1
    assert all(outcome['status']!='answered' for outcome in answer['requirement_outcomes'])
    assert not answer['source_snapshot']['claims']
    assert any(t['kind']=='text' and t['disposition']=='accepted' for t in answer['render_trace'])


@pytest.mark.parametrize("reject_action",[False,True])
def test_s1_default_app_upload_plan_receipt_publish_sse_save_and_export(engine,reject_action):
    """E2 normal Flask/AgentLoop integration; no live server or visual claim.

    The scripted model sees only its public system context and emits proposals.
    It never accesses the loop, workspace, receipts, task state or accepted answer.
    """
    import io
    from data_agent.llm.client import Response,ToolCall,StreamTextDelta,StreamComplete
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.session.public_messages import assistant_replies
    _,cfg=engine
    consultation="什么是p值，如何正确解释？"
    facts_span="给出记录数、amount合计、含首尾观测日数"
    action="只有下一同口径七日窗口净贡献不低于基准期，且成本每单不高于本期，才考虑小规模受控试验；否则暂停增加预算并复核。"
    content="分析当前上传的销售订单，将其命名为m01_sales，"+facts_span+"。未来规则："+action
    action_text="未来行动仅为条件规则："+action+"下一窗口尚未观测；当前销售表没有净贡献与成本列，不能声称任一条件已经触发。金额单位未知，描述性观察不能证明因果。"

    class ProposedModel(_NativeProductModel):
        def __init__(self):
            self.mode="consultation";self.audit_count=0
            super().__init__("p值是在零假设及检验前提成立时，观察到同样或更极端结果的概率；不是零假设为真的概率。",
                None,None,None,[],authorization_permissions='none')
        @property
        def tools(self):return [n for n in self.calls if n!="tool_search"]
        def observe_host_review(self,request):
            super().observe_host_review(request)
            part,=[p for p in request['parts'] if p.get('request_root')]
            if part['text']==consultation:
                assert not request['claims']
                return
            assert part['text']==content
            checks=[]
            for span,quantity,value in [('记录数','rows',12),('amount合计','sum',120),('含首尾观测日数','calendar_days',12)]:
                claims=[c for c in request['claims'] if c['id'] in part['support_refs']
                    and c['target'].get('tool')=='describe_dataset' and c['target'].get('dataset')=='m01_sales'
                    and c['target']['business_product'].get('quantity')==quantity]
                assert len(claims)==1 and claims[0]['value']==value
                start=content.index(span)
                checks.append({'source':{'start':start,'end':start+len(span)},'kind':'result',
                    'outcome':'satisfied','support_refs':[claims[0]['id']],
                    'reason':'原上传订单的实际记录数、amount合计及含首尾日期原值。'})
            actions=[p['part_id'] for p in request['parts'] if p.get('purpose')=='conditional_action' and p['text']==action_text]
            assert len(actions)==1
            checks.append({'source':{'start':content.index(action),'end':len(content)},'kind':'explanation',
                'outcome':'missing' if reject_action else 'satisfied','support_refs':actions,
                'reason':'只核原未来条件规则及未观测限制；拒绝该段不能由三项事实代完成。'})
            self.original_oracle=checks

        def chat(self,messages,system="",tools=None,**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(tools):
                self.authorization_permissions=(('tool_search','load_data','start_analysis','describe_dataset')
                    if self.mode=='analysis' else 'none')
                return super().chat(messages,system,tools,**kw)
            if self.mode=="analysis" and not getattr(self,"analysis_ready",False):
                self.analysis_ready=True
                ticket=self.ticket
                authorization_requests=self.authorization_requests
                _NativeProductModel.__init__(self,content,"m01_sales","describe_dataset",
                    {"name":"m01_sales","record_count":True,"sum_columns":["amount"]},[],
                    expected_result_available=not reject_action,
                    terminal_content=[{"purpose":"conditional_action","text":action_text}],
                    product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'m01_sales','quantity':quantity}
                        for quantity in ('rows','sum','calendar_days')],
                    authorization_permissions=('tool_search','load_data','start_analysis','describe_dataset'))
                self.ticket=ticket
                self.authorization_requests=authorization_requests
            response=super().chat(messages,system,tools,**kw)
            return response

        def chat_once(self,messages,system='',response_format=None,**kwargs):
            if system.startswith('回答通用数据分析咨询或普通寒暄。'):
                assert response_format=={'type':'json_object'} and messages[-1]['content']==consultation
                return Response(text=json.dumps({'answer':'','needs_analysis':True}))
            return super().chat_once(messages,system=system,response_format=response_format,**kwargs)

        def review_live(self,view):
            response=super().review_live(view);self.audit_count+=1
            doc=json.loads(response.text)
            for slot,part in view['parts'].items():
                if self.mode=='analysis' and part.get('purpose')=='conditional_action':
                    assert part['text']==action_text
                    doc['decisions'][slot]={'disposition':'gap' if reject_action else 'accept',
                        'reason':'Fixed original future-rule decision; current file cannot prove a future trigger.'}
            response.text=json.dumps(doc,ensure_ascii=False)
            return response

    script=ProposedModel()
    declare_review_original(script,original=consultation)
    declare_review_original(script,original=content)
    manager=AgentManager(client_factory=lambda **kw:script,auxiliary_client_factory=lambda:script)
    app=create_app();app.config["agent_manager"]=manager
    sid="s1_default_app"
    def consume(response):
        assert response.status_code==200,response.get_data(as_text=True)
        events=[(block.split("\n",1)[0][7:],json.loads(block.split("\ndata: ",1)[1])) for block in response.get_data(as_text=True).split("\n\n") if block.startswith("event:")]
        terminals=[d for e,d in events if e=="turn_end"]
        assert len(terminals)==1 and terminals[0]["status"]=="completed",events
        assert manager.runs.snapshot(sid)["turn_id"]==terminals[0]["turn_id"]
        body="".join(d["text"] for e,d in events if e=="text_delta")
        assert body==terminals[0]["reply_content"]
        return body
    with app.test_client() as http, observe_review(script):
        knowledge=consume(http.post("/api/chat",json={"session_id":sid,"message":consultation}))
        assert "p值" in knowledge and script.tools==[] and script.audit_count==1
        # Original M01-sales fixture bytes/values, independent of all matchers.
        data=("order_id,date,channel,amount\r\n"+"".join(f"O{i:02d},2026-09-{i:02d},all,10\r\n" for i in range(1,13))).encode()
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(data),"M01-sales.csv")},content_type="multipart/form-data").get_json()
        assert ticket["filename"]=="M01-sales.csv" and ticket["sha256"]=="sha256:"+hashlib.sha256(data).hexdigest(),ticket
        script.mode="analysis";script.ticket=ticket
        body=consume(http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]}))
        refreshed=http.get("/api/sessions/"+sid).get_json()
    loop=manager.get(sid);stored=load_session(sid);terminal=stored["messages"][-1]
    accepted=read_answer(sid,terminal["answer_ref"])
    assert accepted["body"]==terminal["content"]==body
    original=next(r for r in accepted["source_snapshot"]["requirements"] if r["text"]==content)
    facts={c["label"]:c for c in accepted["source_snapshot"]["claims"] if c["id"] in published_refs(accepted,'claim')}
    assert {k:v["value"] for k,v in facts.items()}=={"记录数":12,"amount：sum":120,"观测日期含首尾日数":12}
    assert facts["amount：sum"]["unit"] is None
    assert len(script.host_review_requests)==2 and len(script.original_oracle)==4
    assert script.tools==["load_data","describe_dataset"] and script.audit_count==2
    assert len(script.authorization_requests)==1
    assert [r['current_request']['text'] for r in script.authorization_requests]==[content]
    receipts=[r for r in loop.context.analysis_state.tool_receipts if r["tool_name"]=="describe_dataset"]
    assert len(receipts)==1 and receipts[0]["required_delivery_ids"]
    from tests.support.publication_inputs import verified_dispatch_original
    dispatch,_=verified_dispatch_original(loop,receipts[0])
    assert dispatch["method_parameters"]==registry.get(dispatch['method']).effective_arguments(receipts[0]["arguments"])
    assert all(p["receipt_id"]==receipts[0]["id"] for c in facts.values() for p in c["basis_refs"])
    outcomes={r["requirement_id"]:r["status"] for r in accepted["requirement_outcomes"]}
    assert len(accepted["requirement_outcomes"])==1
    assert outcomes[original["id"]]==("partial" if reject_action else "answered")
    if not reject_action:assert action_text in body
    else:assert action_text not in body and all(c["id"] in published_refs(accepted,"claim") for c in facts.values())
    assert any(m.get("content")==body for m in refreshed["messages"])
    replies=assistant_replies(stored["messages"],sid)
    exported=export_assistant_reply(sid,body,reply_id=replies[-1]["reply_id"])
    assert exported["status"]=="exported",exported
    path=cfg.sessions_resolved/sid/"reports"/exported["artifact_path"].split("/")[-1]
    assert body in path.read_text(encoding="utf-8")


def test_normal_app_unique_goal_continue_retains_plan_and_fact_identity(engine):
    import io,json
    from pathlib import Path
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient,RunTrace
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager

    _,cfg=engine
    from tests.support.publication_runtime import _NativeProductModel
    script=_NativeProductModel("","M01-sales","describe_dataset",{"name":"M01-sales","record_count":True,"sum_columns":["amount"]},[],
        authorization_permissions=('tool_search','load_data','start_analysis','describe_dataset'))
    manager=AgentManager(client_factory=lambda **kw:script,auxiliary_client_factory=lambda:script)
    app=create_app();app.config["agent_manager"]=manager
    spec=json.loads(Path("scripts/testing/p08_real_matrix_contract.json").read_text(encoding="utf-8"))
    content=spec["scenario_inputs"]["M05"]["prompts"][0]
    data=Path("tests/fixtures/s5-refactor-diag02/M01-sales.csv").read_bytes()
    with app.test_client() as client:
        ticket=client.post("/api/upload",data={"file":(io.BytesIO(data),"M01-sales.csv")},content_type="multipart/form-data").get_json()
        first=client.post("/api/chat",json={"session_id":"s2_continue","message":content,"uploads":[ticket]});assert first.status_code==200
        first.get_data()
        loop=manager.get("s2_continue");state=loop.context.analysis_state
        spec_before=json.loads(json.dumps(state.analysis_spec));req_ids=[r["id"] for r in state.answer_requirements];receipts=len(state.tool_receipts)
        prior_owner=state.active_business_requirement_id
        from data_agent.session.history import load_session
        from data_agent.agent.publication.accepted_answers import read_answer
        prior_message=deepcopy(load_session('s2_continue')['messages'][-1])
        prior_ref=deepcopy(prior_message['answer_ref']);prior_answer=read_answer('s2_continue',prior_ref)
        assert '120' in prior_answer['body'] and '12' in prior_answer['body']
        script=_NativeProductModel("",None,None,None,[],[("continue_analysis",{})],expected_root_kind="result",terminal_content=[],
            authorization_permissions=('continue_analysis',))
        loop.client=loop.auxiliary_llm_client=script
        response=client.post("/api/chat",json={"session_id":"s2_continue","message":"继续"});assert response.status_code==200
        raw=response.get_data(as_text=True)
        events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in raw.split("\n\n") if b.startswith("event:")]
        ends=[d for e,d in events if e=="turn_end"]
        assert len(ends)==1 and ends[0]["status"]=="completed",events
        assert '/?session_id=s2_continue&reply_id='+prior_message['reply_id'] in ends[0]['reply_content']
        assert read_answer('s2_continue',prior_ref)==prior_answer
        assert state.analysis_spec==spec_before
        assert {r["id"] for r in state.answer_requirements}==set(req_ids)|{state.answer_requirements[-1]["id"]}
        assert state.active_business_requirement_id==prior_owner and len(state.tool_receipts)==receipts+1
        assert [n for n in script.calls if n!="tool_search"]==["continue_analysis"]
        assert manager.runs.snapshot("s2_continue")["turn_id"]==ends[0]["turn_id"]


@pytest.mark.parametrize("mode",["wide","long"])
@pytest.mark.parametrize("policy",["exclude","keep"])
def test_curve_zero_policy_filters_observations_before_aggregation_and_preserves_proof(engine,mode,policy):
    import pandas as pd
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    loop,cfg=engine
    observed=[.55,.42,.31,.24,.18,.13,.10,0]
    if mode=="wide":
        frame=pd.DataFrame({"D"+str(i):[v,0] for i,v in enumerate(observed,1)})
        args={"series_columns":",".join(frame.columns)};metrics=list(frame.columns)
    else:
        frame=pd.DataFrame({"day":[i for i in range(1,9) for _ in range(2)],"retention":[v for y in observed for v in (y,0)]})
        args={"x_col":"day","y_col":"retention"};metrics=["retention"]
    loop.context.workspace.add("observations",frame)
    request(loop,"比较含零观测的曲线",{"kind":"series","scope":{"datasets":["observations"],"metrics":metrics,"parameters":{"zero_values":policy}}})
    rid,result=execute(loop,"curve_fitting",{"name":"observations","zero_values":policy,**args})
    expected=observed[:-1] if policy=="exclude" else [v/2 for v in observed]
    assert [p["y"] for p in result["points"]]==pytest.approx(expected)
    assert [p["n_observed"] for p in result["points"]]==[1 if policy=="exclude" else 2]*len(expected)
    assert [p["n_excluded_zeros"] for p in result["points"]]==[1 if policy=="exclude" else 0]*len(expected)
    assert result["zero_value_semantics"]=="unknown" and result["effective_n"]==len(expected)
    snapshot=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []))
    assert error is None and "零值" in body
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    accepted=read_answer(loop.session_id,load_session(loop.session_id)["messages"][-1]["answer_ref"])
    assert accepted["body"]==body and accepted["requirement_outcomes"][0]["status"]=="answered"
    series=next(c for c in accepted["source_snapshot"]["claims"] if c["basis_refs"][0]["receipt_id"]==rid and c["basis_refs"][0]["result_path"]==["points"])
    assert [p["y"] for p in series["value"]]==pytest.approx(expected)
    assert any("零值" in x for x in series["limitations"])

    from tests.support.rendered_text import table_rows
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    raw=(cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']).read_bytes()
    assert receipt['arguments']=={'name':'observations','zero_values':policy,**args}
    assert 'sha256:'+hashlib.sha256(raw).hexdigest()==receipt['detail_ref']['sha256'] and json.loads(raw)==result
    proof,=series['basis_refs']
    assert proof['session_id']==loop.session_id and proof['receipt_id']==rid
    assert proof['result_sha256']==receipt['structured_result_sha256'] and proof['result_path']==['points']
    assert proof['data_identities']==receipt['data_identities']
    assert series['target']['tool']=='curve_fitting' and series['target']['dataset']=='observations'
    assert series['target']['parameters']==registry.get(series['target']['tool']).effective_arguments(receipt['arguments']) and series['value']==result['points']
    assert series['target']['business_product']['parameters']['zero_values']==policy
    assert not series['target'].get('completion_gap') and series['unit'] is None
    traces=[t for t in accepted['render_trace'] if t['kind']=='claim' and t['ref']==series['id'] and t['disposition']=='accepted']
    assert traces
    for trace in traces:
        shown=accepted['body'][trace['start']:trace['end']]
        assert shown==trace['rendered_text'] and shown
        cells=[cell for table in table_rows(shown) for row in table for cell in row]
        for point in result['points']:
            assert all(('未知' if value is None else str(value)) in cells for value in point.values())
    message=load_session(loop.session_id)['messages'][-1]
    answer_raw=(cfg.sessions_resolved/loop.session_id/message['answer_ref']['path']).read_bytes()
    assert 'sha256:'+hashlib.sha256(answer_raw).hexdigest()==message['answer_ref']['sha256'] and json.loads(answer_raw)==accepted
    assert accepted['content_sha256']==message['answer_sha256']=='sha256:'+hashlib.sha256(body.encode()).hexdigest()

    from pathlib import Path
    import os
    evidence=Path(os.environ['DATA_AGENT_S3_ASK_EVIDENCE'])
    (evidence/('curve_zero_'+mode+'_'+policy+'_complete.json')).write_text(json.dumps(dict(session_id=loop.session_id,frame=frame.to_dict(orient='list'),args=receipt['arguments'],result=result,receipt=receipt,raw_sha256=hashlib.sha256(raw).hexdigest(),host=snapshot.as_dict(),answer=accepted,message=message,scope='component actual publish/commit/read, not HTTP'),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize("fault",["wrong_policy","receipt_policy"])
def test_curve_zero_policy_mismatch_cannot_complete_declared_series(engine,fault,monkeypatch):
    import pandas as pd
    from data_agent.agent.delivery_contracts import MINIMAL_PRODUCT_CONTRACTS
    from tests.test_r3_comparison_host_claims import _tamper
    loop,cfg=engine
    loop.context.workspace.add("observations",pd.DataFrame({"day":[i for i in range(1,8) for _ in range(2)],"retention":[v for y in [.55,.42,.31,.24,.18,.13,.10] for v in (y,0)]}))
    request(loop,"按排除零值口径交付留存序列",{"kind":"series","scope":{"datasets":["observations"],"metrics":["retention"],"parameters":{"zero_values":"exclude"}}})
    policy="keep" if fault=="wrong_policy" else "exclude"
    rid,result=execute(loop,"curve_fitting",{"name":"observations","x_col":"day","y_col":"retention","zero_values":policy})
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    original_receipt=deepcopy(receipt)
    actual_path=cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']
    original_raw=actual_path.read_bytes();original_result=deepcopy(result)
    assert json.loads(original_raw)==original_result and 'sha256:'+hashlib.sha256(original_raw).hexdigest()==receipt['detail_ref']['sha256']
    assert original_result['parameters']['zero_values']==policy and receipt['arguments']['zero_values']==policy
    if fault=="receipt_policy":
        result["parameters"]["zero_values"]="keep";_tamper(loop,cfg,rid,result)
    import data_agent.agent.publication.products as products
    hits=[];original_reader=products.load_receipt_result
    def observed_reader(**kwargs):
        loaded=original_reader(**kwargs)
        if kwargs.get('receipt_id')==rid:
            hits.append(dict(receipt=deepcopy(loaded[1]),result=deepcopy(loaded[2]),binding=deepcopy(loaded[3])))
        return loaded
    monkeypatch.setattr(products,'load_receipt_result',observed_reader)
    snapshot=component_snapshot(loop);host=snapshot.as_dict()
    row=host['requirements'][0]
    from data_agent.agent.publication.deliveries import project_deliveries
    _,projection=project_deliveries(loop.context.analysis_state.answer_requirements,host['claims'],host['artifacts'],
        state=loop.context.analysis_state,product_gaps=products.collect_products(loop.context.analysis_state,loop.session_id)[2])
    root=next(r for r in loop.context.analysis_state.answer_requirements if r['id']==row['id'])
    duty,=[o['delivery'] for o in root['request_obligations']]
    refusal=projection[duty['id']]
    assert refusal['gap']['status']=='failed' and not refusal['claim_ids']
    assert ("product_scope_mismatch" if fault=="wrong_policy" else "result_contract_mismatch") in refusal['gap']['reason']
    from data_agent.agent.publication.service import PublicationService
    def audit(payload):
        assert payload['requirements'][0]['source_request']=='按排除零值口径交付留存序列'
        decisions=[{'part_id':part['part_id'],'disposition':'gap' if part['kind']=='request' else 'accept',
            'reason':'原问要求排除零值；保留零值或篡改结果不能完成原序列。',
            'evidence_refs':part.get('support_refs') or part.get('claim_refs') or part['requirement_ids']}
            for part in payload['parts']]
        return _bind_review(payload,_review_document(payload,decisions))
    answer=compose_component(PublicationService(snapshot,auditor=audit),sections=_component_json.loads(draft(snapshot)).get('sections',[])).as_dict()
    assert answer['audit_status']=='reviewed' and all(o['status']!='answered' for o in answer['requirement_outcomes'])
    assert registry.capability_for("curve_fitting")["output_contract"]==MINIMAL_PRODUCT_CONTRACTS["curve_fitting"]

    final_raw=actual_path.read_bytes()
    assert hits and all(hit['result']==json.loads(final_raw) for hit in hits)
    assert 'sha256:'+hashlib.sha256(final_raw).hexdigest()==receipt['detail_ref']['sha256']
    if fault=='receipt_policy':
        assert final_raw!=original_raw and json.loads(final_raw)['parameters']['zero_values']=='keep'
        assert receipt['arguments']['zero_values']=='exclude' and original_result['parameters']['zero_values']=='exclude'
    else:
        assert final_raw==original_raw and receipt==original_receipt

    from pathlib import Path
    import os
    evidence=Path(os.environ['DATA_AGENT_S3_ASK_EVIDENCE'])
    (evidence/('curve_zero_fault_'+fault+'_complete.json')).write_text(json.dumps(dict(session_id=loop.session_id,fault=fault,original_receipt=original_receipt,receipt=receipt,original_result=original_result,original_raw_hex=original_raw.hex(),final_raw_hex=final_raw.hex(),requirement=row,actual_load_hits=hits,scope='wrong scope versus real file mutation/re-sign, original precise refusal reason'),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize("method",["pearson","spearman"])
def test_normal_app_correlation_upload_plan_original_matrix_sse_save_refresh_export(engine,method):
    """Normal default app, public-only scripted model, real uploads and tool dispatch."""
    import io,hashlib
    from data_agent.llm.client import Response,ToolCall,StreamTextDelta,StreamComplete
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    from tests.support.native_method_cases import _correlation_frame,_correlation_oracle
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    _,cfg=engine
    content=f"分析上传数据，将其命名为relationships，给出x、weak、constant的完整{method}相关矩阵。"
    scope={"datasets":["relationships"],"metrics":["x","weak","constant"],"parameters":{"correlation_method":method}}
    script=_NativeProductModel(content,"relationships","correlation_analysis",{"name":"relationships","columns":"x,weak,constant","method":method},[{"kind":"table","scope":scope}],
        authorization_permissions=('tool_search','load_data','start_analysis','correlation_analysis'));manager=AgentManager(client_factory=lambda **kw:script,auxiliary_client_factory=lambda:script)
    app=create_app();app.config["agent_manager"]=manager
    frame=_correlation_frame()[["x","weak","constant"]];data=frame.to_csv(index=False).encode('utf-8')
    sid="s3_correlation_"+method
    with app.test_client() as http:
        ticket=http.post('/api/upload',data={"file":(io.BytesIO(data),'relationships.csv')},content_type='multipart/form-data').get_json()
        assert ticket['filename']=='relationships.csv' and ticket['sha256']=='sha256:'+hashlib.sha256(data).hexdigest()
        script.ticket=ticket
        response=http.post('/api/chat',json={'session_id':sid,'message':content,'uploads':[ticket]})
        assert response.status_code==200
        events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        ends=[d for e,d in events if e=='turn_end']
        assert len(ends)==1 and ends[0]['status']=='completed',events
        body=''.join(d['text'] for e,d in events if e=='text_delta')
        assert body==ends[0]['reply_content']
        refreshed=http.get('/api/sessions/'+sid).get_json()
    saved=load_session(sid)['messages'][-1];answer=read_answer(sid,saved['answer_ref'])
    assert answer['body']==saved['content']==body
    assert answer['requirement_outcomes'][0]['status']=='answered'
    req=answer['source_snapshot']['requirements'][0]
    matrix=next(c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer,'claim') and c['basis_refs'][0]['result_path']==['correlation_matrix'])
    expected={a:{b:_correlation_oracle(frame[a],frame[b],method) for b in frame} for a in frame}
    assert matrix['value']==expected and matrix['value']['x']['weak']==0
    assert matrix['target']['business_product']['parameters']=={'correlation_method':method}
    loop=manager.get(sid);receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='correlation_analysis')
    assert receipt['execution_binding_ref'] and receipt['required_delivery_ids']
    assert [name for name in script.calls if name!="tool_search"]==['correlation_analysis']
    assert len([m for m in refreshed['messages'] if m.get('answer_ref')==saved['answer_ref']])==1
    exported=export_assistant_reply(sid,body,'md')
    assert exported['status']=='exported',exported
    assert body in (cfg.sessions_resolved/sid/'reports'/exported['artifact_path'].split('/')[-1]).read_text(encoding='utf-8')
