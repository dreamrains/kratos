
from data_agent.session.history import committed_answer_refs
from tests.support.publication_inputs import persist_original_data
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer
from data_agent.agent.publication import runtime as _publication_owner
import hashlib
from tests.support.source_units import changed_original_data
import json

import pytest
from tests.test_trusted_publication_semantics import engine

from data_agent.agent.analysis_state import AnalysisSessionState, load_analysis_state
from data_agent.agent.loop import AgentLoop
from data_agent.session.public_messages import assistant_replies, public_messages




def test_ac02_digest_changes_for_value_limit_version_and_verification(engine):
    import pandas as pd
    from tests.test_trusted_publication_semantics import execute
    from tests.test_trusted_publication_runtime import request
    loop,_=engine
    request(loop,"计算当前记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop,"describe_dataset",{"name":"orders"})
    before=component_snapshot(loop)
    # Diagnostic annotations are not another publication authority.
    loop.context.analysis_state.verification_reports=[{"overall_status":"pass","confidence":1}]
    assert component_snapshot(loop).digest==before.digest
    loop.context.analysis_state.verification_reports=[{"overall_status":"fail","confidence":0}]
    assert component_snapshot(loop).digest==before.digest
    with changed_original_data(loop,"orders",pd.DataFrame({"amount":[10,20,30]})) as reopened:
        stale=component_snapshot(reopened)
        assert stale.digest!=before.digest and stale.as_dict()["claims"]==[]
        request(reopened,"计算新版本 orders 的当前记录数",{'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}})
        execute(reopened,"describe_dataset",{"name":"orders"})
        current=component_snapshot(reopened)
        assert current.digest not in {before.digest,stale.digest}
        assert next(c["value"] for c in current.as_dict()["claims"] if c["label"]=="记录数")==3


def test_ac03_packet_keeps_current_data_identity_without_cross_session_lookup(engine):
    from tests.test_trusted_publication_semantics import execute
    from tests.test_trusted_publication_runtime import request
    from data_agent.agent.publication.facts import load_receipt_result
    loop,_=engine
    request(loop,"计算当前记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    rid,_=execute(loop,"describe_dataset",{"name":"orders"})
    current=component_snapshot(loop).as_dict()
    identity=loop.context.workspace.get_data_identity("orders")
    assert current["session_id"]==loop.session_id and current["data_identities"]["orders"]==identity
    with pytest.raises(ValueError): load_receipt_result(session_id="other",receipt_id=rid)
    assert all(p["session_id"]==loop.session_id and p["data_identities"]["orders"]==identity for c in current["claims"] for p in c["basis_refs"])


def test_ac04_reply_projection_keeps_exact_publication_binding(engine):
    from tests.test_trusted_publication_runtime import request,draft
    from tests.test_trusted_publication_semantics import execute
    loop,_=engine
    bodies=[]
    for _ in range(2):
        request(loop,"计算当前记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
        execute(loop,"describe_dataset",{"name":"orders"})
        body,error=component_candidate(loop,snapshot=component_snapshot(loop),sections=_component_json.loads(draft(component_snapshot(loop))).get('sections', []));assert error is None
        assert persist_component_answer(loop,{"role":"assistant"},body) is None
        bodies.append(body)
    replies=assistant_replies(loop.messages,loop.session_id)
    refs=committed_answer_refs(loop.session_id)
    assert len(replies)==2 and len(refs)==2 and refs[0]["answer_id"]!=refs[1]["answer_id"]
    assert [r["content"] for r in replies]==bodies
    assert [r["answer_ref"] for r in replies]==refs
    assert all(r["answer_sha256"]=="sha256:"+hashlib.sha256(r["content"].encode()).hexdigest() for r in replies)


def test_ac04_same_snapshot_answer_is_idempotent_and_revision_gets_new_binding(engine):
    from tests.test_trusted_publication_runtime import request,draft
    from tests.test_trusted_publication_semantics import execute
    loop,_=engine
    request(loop,"计算当前记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop,"describe_dataset",{"name":"orders"})
    raw=draft(component_snapshot(loop));first,error=component_candidate(loop,snapshot=component_snapshot(loop),sections=_component_json.loads(raw).get('sections', []));assert error is None
    identity=loop._accepted_answer["answer_id"]
    assert component_candidate(loop,snapshot=component_snapshot(loop),sections=_component_json.loads(raw).get('sections', []))==(first,None) and loop._accepted_answer["answer_id"]==identity
    assert persist_component_answer(loop,{"role":"assistant"},first) is None
    assert persist_component_answer(loop,{"role":"assistant"},first) is None
    assert len(committed_answer_refs(loop.session_id))==1
    request(loop,"计算当前记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    revised,error=component_candidate(loop,snapshot=component_snapshot(loop),sections=_component_json.loads(draft(component_snapshot(loop))).get('sections', []));assert error is None
    assert loop._accepted_answer["answer_id"]!=identity
    assert persist_component_answer(loop,{"role":"assistant"},revised) is None
    assert len(committed_answer_refs(loop.session_id))==2


def test_ac05_artifact_write_failure_does_not_commit_packet(engine,monkeypatch):
    from tests.test_trusted_publication_runtime import request,draft
    from tests.test_trusted_publication_semantics import execute
    from data_agent.session.history import load_canonical_history
    import data_agent.session.history as history
    loop,_=engine
    request(loop,"计算当前记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop,"describe_dataset",{"name":"orders"})
    body,error=component_candidate(loop,snapshot=component_snapshot(loop),sections=_component_json.loads(draft(component_snapshot(loop))).get('sections', []));assert error is None
    before=load_canonical_history(loop.session_id)
    def fail(*a,**k): raise OSError("disk full")
    monkeypatch.setattr(history,"_write_json_atomic",fail)
    with pytest.raises(OSError,match='disk full'):
        persist_component_answer(loop,{"role":"assistant"},body)
    assert load_canonical_history(loop.session_id)==before and not committed_answer_refs(loop.session_id)


def test_ac05_session_save_failure_rolls_back_public_reply_and_packet(engine,monkeypatch):
    from tests.test_trusted_publication_runtime import request,draft
    from tests.test_trusted_publication_semantics import execute
    from data_agent.session.history import load_canonical_history
    import data_agent.session.history as history
    loop,_=engine
    request(loop,"计算当前记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop,"describe_dataset",{"name":"orders"})
    body,error=component_candidate(loop,snapshot=component_snapshot(loop),sections=_component_json.loads(draft(component_snapshot(loop))).get('sections', []));assert error is None
    before=load_canonical_history(loop.session_id)
    monkeypatch.setattr(history,"save_session",lambda *a,**k:(_ for _ in ()).throw(OSError("save failed")))
    with pytest.raises(OSError,match='save failed'):
        persist_component_answer(loop,{"role":"assistant"},body)
    assert load_canonical_history(loop.session_id)==before and not committed_answer_refs(loop.session_id)
    assert not [m for m in loop.messages if m.get("answer_ref")]


def test_ac06_rejected_candidate_never_enters_public_projection():
    messages = [
        {"role": "user", "content": "question"},
        {"role": "assistant", "content": "bad candidate", "publication_rejected": True},
        {"role": "assistant", "content": "accepted"},
    ]
    projected = public_messages(messages, "session")
    assert [item.get("content") for item in projected] == ["question", "accepted"]


def test_ac10_fact_groups_remain_whole_and_naturally_ordered(engine):
    from tests.test_trusted_publication_semantics import execute
    from tests.test_trusted_publication_runtime import request
    loop,_=engine
    _group_data(loop,12)
    request(loop,"逐一列出全部分组",{'kind': 'table', 'scope': {'datasets': ['orders']}})
    execute(loop,"run_python",{"code":"result = {'groups': get_dataset('orders').to_dict('records')}",'inputs':['orders'],'outputs':[{'key':'groups','kind':'table'}]})
    current=component_snapshot(loop)
    groups=next(c["value"] for c in current.as_dict()["claims"] if c["target"]["tool"]=="run_python")
    assert groups==[{"name":f"segment_{i}","count":i*10,"revenue":i*100} for i in range(12)]
    assert next(c['target']['completion_gap'] for c in current.as_dict()['claims'] if c['target']['tool']=='run_python')['status']=='evidence_insufficient'


def test_ac12_scan_limit_is_disclosed_and_detail_ref_closes_omission(engine):
    from tests.test_trusted_publication_semantics import execute
    from tests.test_trusted_publication_runtime import request
    from data_agent.agent.publication.facts import load_receipt_result
    loop,_=engine
    _group_data(loop,150)
    request(loop,"保留全部一百五十分组",{'kind': 'table', 'scope': {'datasets': ['orders']}})
    rid,_=execute(loop,"run_python",{"code":"result = {'groups': get_dataset('orders').to_dict('records')}",'inputs':['orders'],'outputs':[{'key':'groups','kind':'table'}]})
    current=component_snapshot(loop)
    value=next(c["value"] for c in current.as_dict()["claims"] if c["target"]["tool"]=="run_python")
    _,_,original,binding=load_receipt_result(session_id=loop.session_id,receipt_id=rid)
    assert len(value)==150 and value[-1]=={"name":"segment_149","count":1490,"revenue":14900}
    assert value==original["result_data"]["groups"] and binding["receipt_id"]==rid
    # The retired 100-group scan does not silently omit the last 50 groups.


def test_ac13_detail_reader_checks_session_path_hash_and_missing_file(engine):
    from copy import deepcopy
    from tests.test_trusted_publication_semantics import execute
    from data_agent.agent.publication.facts import load_receipt_result
    loop,_=engine
    rid,_=execute(loop,"describe_dataset",{"name":"orders"})
    state=loop.context.analysis_state;receipt=state.tool_receipts[-1];original=deepcopy(receipt["detail_ref"])
    assert load_receipt_result(session_id=loop.session_id,receipt_id=rid)[2]["shape"]["rows"]==12
    faults=[dict(original,sha256="sha256:bad"),dict(original,path="tool_outputs/missing.json"),dict(original,path="../other/tool_outputs/detail.json")]
    for detail in faults:
        receipt["detail_ref"]=detail
        with pytest.raises((ValueError,OSError)): load_receipt_result(session_id=loop.session_id,receipt_id=rid)
    receipt["detail_ref"]=original
    assert load_receipt_result(session_id=loop.session_id,receipt_id=rid)[2]["shape"]["rows"]==12


def test_ac14_compaction_appendix_preserves_publication_and_detail_refs(engine):
    from types import SimpleNamespace
    from data_agent.agent.compact import CompactState, compact_history
    from data_agent.agent.request_context import canonical_request_message

    loop, _ = engine
    reference={"answer_id":"ans_123","path":"analyses/answer_123.json","sha256":"sha256:original","snapshot_digest":"sha256:snapshot","content_sha256":"sha256:body"}
    original = {"role": "user", "content": "必须回答收入与复购率", "request_id": "msg_original"}
    messages = [original,
        {"role": "assistant", "content": "", "tool_calls": [{"id": "calc", "type": "function",
            "function": {"name": "describe_dataset", "arguments": "{}"}}]},
        {"role": "tool", "name": "describe_dataset", "tool_call_id": "calc",
         "content": "[detail: tool_outputs/result_detail.json]" + "原执行明细。" * 200},
        {"role": "assistant", "content": "answer", "answer_id": "ans_123", "answer_ref": reference},
        {"role": "user", "content": "继续。", "request_id": "msg_current"}]
    client = SimpleNamespace(chat=lambda **_: SimpleNamespace(text='describe_dataset 原件已归档。'))
    compacted = compact_history(loop.session_id, client, messages, CompactState())
    assert len(compacted) < len(messages)
    assert canonical_request_message(loop.session_id, compacted, 'msg_original') == original
    appendix = compacted[0]['content']
    assert "accepted_answer="+json.dumps(reference,ensure_ascii=False,sort_keys=True) in appendix
    assert "detail_ref=tool_outputs/result_detail.json" in appendix


def test_ac36_new_requirement_fields_round_trip_without_rewriting_legacy(tmp_path):
    from data_agent.config import get_config

    cfg = get_config()
    old = cfg.sessions_dir
    cfg.sessions_dir = tmp_path / "sessions"
    try:
        state = AnalysisSessionState("roundtrip")
        state.answer_requirements = [{"id": "rq1", "label": "收入", "lifecycle_status": "active"}]
        state.requirement_revision = 3
        state.save()
        restored = load_analysis_state("roundtrip")
        assert restored.answer_requirements == state.answer_requirements
        assert restored.requirement_revision == 3
        legacy = AnalysisSessionState.from_dict({"schema_version": "legacy"}, "old")
        assert legacy.answer_requirements == [] and legacy.requirement_revision == 0
    finally:
        cfg.sessions_dir = old


def test_ac38_small_medium_large_fixtures_stay_bounded_without_provider_calls(engine):
    from pathlib import Path
    from tests.test_trusted_publication_semantics import execute
    from tests.test_trusted_publication_runtime import request
    loop,_=engine
    manifest=json.loads((Path(__file__).parent/"fixtures/answer_content/manifest.json").read_text(encoding="utf-8"))
    for case in manifest["cases"]:
        with changed_original_data(loop,"orders",_group_frame(case["group_count"])) as loop:
            code="result = {'groups': get_dataset('orders').to_dict('records')}"
            request(loop,"保留完整分组 "+case["id"],{'kind': 'table', 'scope': {'datasets': ['orders']}})
            execute(loop,"run_python",{"code":code,'inputs':['orders'],'outputs':[{'key':'groups','kind':'table'}]})
            from tests.support.publication_runtime import kernel_request_frame
            kernel_request_frame(loop,[])
            current=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop)
            groups=next(c["value"] for c in current.as_dict()["claims"] if c["target"]["tool"]=="run_python")
            assert len(groups)==case["group_count"] and groups[-1]["count"]==(case["group_count"]-1)*10
            assert len(_publication_owner.publication_prompt(loop))<=manifest["prompt_max_chars"]
    assert manifest["provider_calls"]==0


def _group_frame(count):
    import pandas as pd
    return pd.DataFrame({"name":[f"segment_{i}" for i in range(count)],"count":[i*10 for i in range(count)],"revenue":[i*100 for i in range(count)]})


def _group_data(loop,count):
    persist_original_data(loop,"orders",_group_frame(count))


def test_a_completely_empty_draft_cannot_complete_on_review_accept_alone(engine):
    """Q25: review accept decides rightness, never content.

    The review counterexample: the main model returned nothing, the fixed
    reviewer accepted, and the answer was saved with body="" and
    status="answered". An empty draft has nothing for review to accept.
    """
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.request_context import ensure_request_root
    from data_agent.agent.publication import runtime as publication_runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.llm.client import Response
    from tests.support.publication_runtime import request
    from tests.test_trusted_publication_semantics import execute
    loop, _ = engine
    request(loop, "计算当前记录数",
            {"kind": "measurement", "scope": {"datasets": ["orders"], "quantity": "rows"}})
    execute(loop, "describe_dataset", {"name": "orders"})
    before = len(committed_answer_refs(loop.session_id))

    # An entirely empty terminal never becomes a saved answer.
    for empty in ("", "   ", chr(10) * 2 + chr(9) + " "):
        ensure_request_root(loop)
        publication_runtime.publication_prompt(loop)
        frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
        loop._active_request_frame = frame
        response = Response(text=empty)
        response.request_frame = frame
        try:
            prepared = prepare_terminal_draft(loop, response)
        except ContractError:
            continue
        # Admission may accept the call, but the draft it produced still has
        # no content for review to accept, so it cannot settle as answered.
        body = getattr(prepared, "body", "") or ""
        assert not body.strip(), empty
    assert len(committed_answer_refs(loop.session_id)) == before, \
        "an empty draft must not add an accepted answer"


def test_accepting_a_request_cannot_publish_a_withheld_only_answer(engine):
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.llm.client import Response
    from tests.support.publication_runtime import request
    from tests.test_trusted_publication_semantics import execute

    loop, _ = engine
    original = '计算当前记录数'
    root = request(loop, original, {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    rid, data = execute(loop, 'describe_dataset', {'name': 'orders', 'record_count': True})
    assert data['shape']['rows'] == 12
    wrong = '当前共有 999999 条。'
    reviews = []

    class Reviewer:
        def chat_once(self, messages, **kwargs):
            view = json.loads(messages[-1]['content'])
            reviews.append(view)
            decisions = {}
            for key, part in view['parts'].items():
                if part['kind'] == 'text':
                    assert part['text'] == wrong
                    decisions[key] = {'disposition': 'gap', 'reason': '此句不符合十二条的实际回执。'}
                else:
                    assert part['kind'] == 'request' and part['text'] == original
                    decisions[key] = {'disposition': 'accept', 'reason': '故意给出与交付冲突的整问通过票。'}
            return Response(text=json.dumps({'command': 'submit_review', 'decisions': decisions}))

    loop.auxiliary_llm_client = Reviewer()
    runtime.publication_prompt(loop)
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    response = Response(text=wrong)
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and body.strip() and wrong not in body
    assert runtime.commit(loop, {'role': 'assistant', 'content': body}, body) is None
    answer = read_answer(loop.session_id, committed_answer_refs(loop.session_id)[-1])
    review, = reviews
    assert wrong in review['rendered_candidate'] and {p['kind'] for p in review['parts'].values()} == {'text', 'request'}
    assert answer['body'] == body and answer['audit_status'] == 'incomplete'
    assert [issue['code'] for issue in answer['issues']] == ['audit_unit_composition']
    outcome, = [r for r in answer['requirement_outcomes'] if r['requirement_id'] == root['id']]
    assert outcome['status'] != 'answered' and outcome['reason']
    assert any(row['kind'] == 'gap' and row['disposition'] == 'accepted' for row in answer['render_trace'])
    assert not any(row['kind'] in {'claim', 'text'} and row['disposition'] == 'accepted' for row in answer['render_trace'])
    assert any(c['value'] == 12 and c['basis_refs'][0]['receipt_id'] == rid for c in answer['source_snapshot']['claims'])


def test_a_draft_with_a_real_selected_product_still_completes(engine):
    """Q25: a legal path with an explicit product choice is not refused."""
    from tests.support.component_drafts import (
        component_candidate, component_snapshot, persist_component_answer)
    import json as _json
    from tests.test_trusted_publication_runtime import draft, request
    from tests.test_trusted_publication_semantics import execute
    loop, _ = engine
    request(loop, "计算当前记录数",
            {"kind": "measurement", "scope": {"datasets": ["orders"], "quantity": "rows"}})
    execute(loop, "describe_dataset", {"name": "orders"})
    snapshot = component_snapshot(loop)
    body, error = component_candidate(loop, snapshot=snapshot,
                                      sections=_json.loads(draft(snapshot)).get("sections", []))
    assert error is None, error
    assert body.strip(), "a product-backed draft must have content"
    assert persist_component_answer(loop, {"role": "assistant"}, body) is None
    assert committed_answer_refs(loop.session_id), "the legal path still saves"
