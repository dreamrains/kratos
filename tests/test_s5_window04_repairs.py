"""Window04 failures at their existing interfaces; all transport is offline."""
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest
from tests.test_trusted_publication_semantics import engine, history, source_ref, change


def test_soft_compaction_does_not_treat_utf8_upper_bound_as_tokens(engine, monkeypatch):
    import data_agent.agent.loop as module
    import data_agent.llm.request_policy as policy
    loop, cfg = engine
    for key, value in dict(model_context_tokens=1_000_000, model_max_input_tokens=1_000_000,
                           model_max_output_tokens=65536, max_tokens=65536).items():
        monkeypatch.setattr(cfg, key, value)
    monkeypatch.setattr(policy, "_local_encoder", lambda *_a: (None, "utf8_conservative_estimate"))
    loop.token_threshold = 200_000
    monkeypatch.setattr(loop, "_provider_messages", lambda: [{"role":"user", "content":"中" * 80_000}])
    monkeypatch.setattr(loop, "_get_system_prompt", lambda: "offline")
    monkeypatch.setattr(loop, "_tools_for_current_round", lambda: [])
    monkeypatch.setattr(loop, "_repair_broken_tool_sequence", lambda: None)
    monkeypatch.setattr(module, "compact_history", lambda *_a, **_k: pytest.fail("soft byte bound paid for compaction"))
    assert loop._prepare_provider_request() is not None
    assert loop._request_budget_estimate["tokens"] > loop.token_threshold
    assert loop._request_budget_estimate["soft_tokens"] is None
    monkeypatch.setattr(cfg, "model_max_input_tokens", 100_000)
    monkeypatch.setattr(module, "compact_history", lambda *_a, **_k: list(loop.messages))
    with pytest.raises(policy.RequestCapacityError, match="request_context_capacity"):
        loop._prepare_provider_request()


def test_same_archived_early_range_is_not_summarized_again(tmp_path, monkeypatch):
    from data_agent.agent import compact
    from data_agent.session import history as session_history
    root = tmp_path / "sessions"
    monkeypatch.setattr(session_history, "_sessions_dir", lambda: root)
    def transcripts(sid):
        p = root / sid / "transcripts"; p.mkdir(parents=True, exist_ok=True); return p
    monkeypatch.setattr(compact, "_session_transcripts_dir", transcripts)
    calls = []
    client = SimpleNamespace(chat=lambda **_kw: (calls.append(1) or SimpleNamespace(text="Earlier request context.")))
    messages = [{"role":"user","content":"old"}] + [{"role":"assistant","content":"detail"}] * 11
    messages += [{"role":"user","content":"current"}] + [{"role":"assistant","content":"recent"}] * 10
    first = compact.compact_history("reuse", client, messages, compact.CompactState())
    second = compact.compact_history("reuse", client, first, compact.CompactState())
    assert len(calls) == 1 and second == first
    assert len(list(transcripts("reuse").glob("*.jsonl"))) == 1
    original = transcripts("reuse") / first[0]["canonical_transcript"]["filename"]
    original.write_bytes(original.read_bytes() + b"\n")
    with pytest.raises(ValueError,match="digest mismatch"):
        compact.compact_history("reuse",client,first,compact.CompactState())
    assert len(calls) == 1


@pytest.mark.parametrize("envelope", ["bare", "fence", "crlf", "oversize", "prose", "two_fences", "duplicate", "wrong_digest"])
def test_audit_accepts_only_one_whole_json_envelope(envelope):
    from data_agent.agent.publication.audit import AUDIT_REQUEST_SCHEMA, review_frame
    from tests.support.audit_return import review_parts, admit_review
    from data_agent.agent.publication.historical_documents import read_review_document
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.llm.client import Response,bind_request_frame,bind_request_purpose
    from tests.support.audit_return import document
    request = {"schema":AUDIT_REQUEST_SCHEMA,"snapshot_digest":"snapshot", "draft_digest":"draft", "claims":[],
        "requirements":[{"id":"rq","claim_ids":[]}], "parts":[{
        "part_id":"p", "kind":"text", "text":"Bound explanation", "requirement_ids":["rq"], "claim_refs":[]} ]}
    row={"part_id":"p", "disposition":"accept", "reason":"Bound explanation", "evidence_refs":["rq"]}
    body = json.dumps({"schema":"publication_audit.v2", "snapshot_digest":"snapshot",
        "draft_digest":"wrong" if envelope == "wrong_digest" else "draft", "decisions":[row]})
    if envelope == "duplicate": body = body.replace('"schema":', '"schema":"other","schema":')
    raw = body if envelope == "bare" else "```json\n" + body + "\n```"
    if envelope == "prose": raw = "Here is the answer\n" + raw
    if envelope == "two_fences": raw += "\n" + raw
    if envelope == "crlf": raw = raw.replace("\n","\r\n")
    if envelope == "oversize": raw = " " * 64_001 + raw
    # Original historical envelopes retain their reader-only contract. Wrong
    # echoed digests remain data here; they cannot authorize a current review.
    if envelope in {'bare','fence','crlf','wrong_digest'}:
        historical=read_review_document(raw)
        assert historical['decisions']==[row]
        assert historical['draft_digest']==('wrong' if envelope=='wrong_digest' else 'draft')
    else:
        with pytest.raises(ContractError):read_review_document(raw)
    from data_agent.agent.publication.live_review import scoped_request
    request = scoped_request(request)
    payload=document(request,[row])
    args=json.dumps(payload,ensure_ascii=False,indent=2)
    if envelope=='crlf':args=args.replace('\n','\r\n')
    if envelope=='fence':args='```json\n'+args+'\n```'
    if envelope=='prose':args='Here is the answer\n'+args
    if envelope=='two_fences':args='```json\n'+args+'\n```\n```json\n'+args+'\n```'
    if envelope=='oversize':args=' '*64_001+args
    if envelope=='duplicate':args=args.replace('"decisions":','"decisions":{},"decisions":',1)
    actual_request=deepcopy(request)
    if envelope=='wrong_digest':actual_request['draft_digest']='different_current_draft'
    calls=[]
    frame=review_frame(request)
    with bind_request_purpose('publication_review'),bind_request_frame(frame):
        returned=Response(text=args)
    def audit(_request):
        calls.append(_request)
        return admit_review(request,returned,expected_frame=frame)
    decisions,status=review_parts(actual_request,audit)
    assert len(calls)==1
    assert (decisions['p']['disposition'],status)==(('accept','reviewed') if envelope in {'bare','crlf'} else ('unassessed','unavailable'))
    if envelope=='wrong_digest':assert decisions['p']['issue']['code']=='audit_identity'
    if envelope=='duplicate':assert decisions['p']['issue']['code']=='duplicate_json_key'


@pytest.mark.parametrize("decision", ["accept", "reject", "unassessed"])
@pytest.mark.parametrize('support_case',['same_request','rejected_action','foreign_request'])
def test_constraint_and_explicit_action_use_one_whole_answer_review(decision,support_case):
    from data_agent.agent.analysis_state import AnalysisSessionState
    from tests.support.publication_runtime import bind_pre_root_requirements as bind_requirements
    from data_agent.agent.publication.requirements import project_requirements
    from tests.support.publication_runtime import update_requirements
    from data_agent.agent.publication.contracts import HostSnapshot, encode
    from tests.support.publication_runtime import PublicationService
    content = "说明缺口；只给一个补证动作；不要编造已完成结果"
    state = AnalysisSessionState("offline")
    ids = update_requirements(state, history(content), source_ref(content), [
        change(content,"说明缺口","gap"), change(content,"只给一个补证动作","conditional_action"),
        change(content,"不要编造已完成结果","presentation",presentation_role="constraint")], expected_revision=0)
    rows = project_requirements(state, history(content), bind_requirements(state, []))
    assert rows[2]["answer_constraint"] is True and not rows[2]["open_purposes"] and rows[2]["gap"] is None
    if support_case=='foreign_request':
        rows[1]['source_turn']='other_original_request'
        rows[1]['source_request']='另一次原请求：只给一个补证动作'
    snap = HostSnapshot.freeze(session_id="offline",turn_id="t",history_revision=4,requirement_revision=1,
        mode="analysis",requirements=rows,claims=[],artifacts=[],data_identities={})
    draft = encode({"schema":CURRENT_ANSWER_SCHEMA,"sections":[
        {"requirement_ids":[ids[0]],"parts":[{"kind":"text","purpose":"limitation","text":"当前缺少原始文件。","claim_refs":[]}]},
        {"requirement_ids":[ids[1]],"parts":[{"kind":"text","purpose":"conditional_action","text":"请上传该原始文件后再计算。","claim_refs":[]}]}]})
    calls = []
    def audit(req):
        calls.append(deepcopy(req))
        from tests.support.audit_return import bind,document
        rows=[{"part_id":p["part_id"],"disposition":decision if p.get("kind")=="constraint" else "accept",
                "reason":"Whole answer checked", "evidence_refs":p.get('support_refs') or p["requirement_ids"]} for p in req["parts"]]
        for part,row in zip(req['parts'],rows):
            if support_case=='rejected_action' and part.get('purpose')=='conditional_action':
                row['disposition']='reject'
            if support_case=='foreign_request' and part.get('kind')=='constraint':
                row['evidence_refs']=['s1p0']
            if part.get('request_root'):
                row['obligation_checks']=[{'source':{'start':0,'end':len(part['text'])},'kind':'explanation',
                    'outcome':'satisfied','support_refs':part.get('support_refs') or part['requirement_ids'],'reason':'The original request asks for an explained gap and an unexecuted next step.'}]
        wire = document(req,rows)
        from data_agent.agent.publication.audit import decision_slots
        slots = decision_slots(req)
        constraint_slot, = [key for key, p in slots.items() if p['kind']=='constraint']
        if support_case == 'rejected_action':
            # Keep the truthful limitation visible. It cannot stand in for
            # the missing action when the whole-answer constraint is settled.
            limitation_slot, = [key for key, p in slots.items() if p.get('purpose')=='limitation']
            wire['decisions'][limitation_slot] = {'disposition':'gap', 'fixed_text': '当前缺少原始文件。'}
        if support_case == 'foreign_request':
            # Explicit current-wire fault: retired model source selection
            # must be rejected, never silently discarded by the test author.
            wire['decisions'][constraint_slot]['evidence_refs'] = ['s1p0']
        elif decision == 'unassessed':
            wire['decisions'].pop(constraint_slot)
        return bind(req,wire)
    service = PublicationService(snap, auditor=audit)
    answer = service.publish(draft).as_dict(); service.publish(draft)
    assert len(calls) == 1 and content in [r['source_request'] for r in calls[0]['requirements']]
    assert ("请上传该原始文件后再计算" in answer["body"])==(support_case!='rejected_action')
    assert not any(line.startswith("不要编造已完成结果：") for line in answer["body"].splitlines())
    outcomes = {r["requirement_id"]:r for r in answer["requirement_outcomes"]}
    original_gap = next(r['gap'] for r in answer['source_snapshot']['requirements'] if r['id'] == ids[0])
    assert original_gap['status'] == "evidence_insufficient"
    assert "当前缺少原始文件。" in answer["body"]
    assert outcomes[ids[0]]["status"] == "partial"
    assert not answer['source_snapshot']['claims']
    assert outcomes[ids[1]]["status"] == ('answered' if support_case!='rejected_action' else 'failed')
    assert outcomes[ids[2]]["status"] == ("answered" if decision == "accept" and support_case=='same_request' else "failed")
    constraint=next(p for p in calls[0]['parts'] if p['kind']=='constraint')
    assert ('s1p0' in constraint['support_refs'])==(support_case!='foreign_request')


@pytest.mark.parametrize("fault", [None,"no_close","close_error","auth","unknown","sha","owner"])
def test_stream_failure_continues_only_with_original_close_and_owner_proofs(engine, tmp_path, monkeypatch, fault):
    import litellm
    from tests.test_p08_real_matrix_launcher import _launcher_module, _http_driver_module
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.loop import AgentLoop
    loop, _ = engine
    launcher, driver = _launcher_module(), _http_driver_module()
    ledger = launcher.ProviderLedger(tmp_path / "calls.jsonl", 3, allow_closed_failures=True,
                                     allow_closed_stream_failures=True)
    class Broken:
        def __iter__(self): return self
        def __next__(self):
            if not getattr(self,"sent",False): self.sent=True; return {"delta":"partial"}
            if fault == "unknown": raise ValueError("unclassified")
            error = litellm.APIConnectionError(message="closed stream",model="frozen",llm_provider="openai")
            if fault == "auth": error.status_code = 401
            raise error
        def close(self):
            if fault == "close_error": raise OSError("close failed")
            return fault != "no_close"
    stream = ledger.wrap(lambda **_kw: Broken())(stream=True)
    with pytest.raises(ValueError if fault == "unknown" else litellm.APIConnectionError): list(stream)
    rows = [json.loads(x) for x in ledger.path.read_text().splitlines()]
    assert rows[-1]["event"] == "stream_failed" and rows[-1]["response_complete"] is False
    if fault == "sha": (tmp_path / rows[-1]["response_path"]).write_text("[]")
    if fault == "owner": rows[-1]["session_id"] = "wrong"
    class Reply:
        def raise_for_status(self): pass
        text = "\n".join(json.dumps(x) for x in rows)
    monkeypatch.setattr(driver.requests,"get",lambda *_a,**_k: Reply())
    if fault is None:
        result = driver._ledger_state("http://offline",3,tmp_path)
        assert result["closed_failure_calls"] == [1]
        assert result["closed_stream_sessions"] == {1:loop.session_id}
        other = AgentLoop(client=object(),session_id="independent_stream")
        with use_agent_context(other.context):
            assert ledger.wrap(lambda **_kw: {"new":"session"})() == {"new":"session"}
        assert ledger.count == 2
    else:
        with pytest.raises(RuntimeError): driver._ledger_state("http://offline",3,tmp_path)


@pytest.mark.parametrize("attempt", ["same_session","second_sdk_failure"])
def test_closed_stream_never_resumes_failed_session_or_overrides_global_streak(engine, tmp_path, attempt):
    import litellm
    from tests.test_p08_real_matrix_launcher import _launcher_module
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.loop import AgentLoop
    launcher = _launcher_module()
    ledger = launcher.ProviderLedger(tmp_path / "calls.jsonl",4,allow_closed_failures=True,allow_closed_stream_failures=True)
    class Broken:
        def __iter__(self): return self
        def __next__(self): raise litellm.APIConnectionError(message="closed",model="frozen",llm_provider="openai")
        def close(self): return True
    send = ledger.wrap(lambda **_kw: Broken())
    with pytest.raises(litellm.APIConnectionError): list(send(stream=True))
    if attempt == "same_session":
        with pytest.raises(RuntimeError,match="failed stream session reused"): send(stream=True)
        assert ledger.count == 1
    else:
        other = AgentLoop(client=object(),session_id="second_failed_stream")
        with use_agent_context(other.context):
            with pytest.raises(litellm.APIConnectionError): list(send(stream=True))
            with pytest.raises(RuntimeError,match="provider_failure_latched"): send(stream=True)
        assert ledger.count == 2


def test_actual_classifier_client_preserves_action_and_constraint_through_registration(engine, monkeypatch):
    import litellm
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.agent.llm_intent import read_historical_intent
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.plan_inputs import declare_original_requirements
    from data_agent.session.history import save_session
    loop,cfg = engine
    monkeypatch.setattr(cfg,"model_context_tokens",100_000)
    monkeypatch.setattr(cfg,"model_max_input_tokens",100_000)
    monkeypatch.setattr(cfg,"model_max_output_tokens",4096)
    content = "说明缺口；给出一个补证动作；不要编造结果"
    proposed = {"intent_type":"intent_negotiation","reason":"Missing input", "ambiguities":[],
        "requested_outputs":[{"exact_span":"说明缺口","kind":"gap"},
            {"exact_span":"给出一个补证动作","kind":"conditional_action"},
            {"exact_span":"不要编造结果","kind":"presentation","presentation_role":"constraint"}]}
    captured=[]
    def transport(**kwargs):
        captured.append(kwargs)
        return litellm.ModelResponse(choices=[{"message":{"role":"assistant","content":json.dumps(proposed,ensure_ascii=False)},"finish_reason":"stop"}])
    client=LLMClient(model_id="offline/contract",max_tokens=4096,transport=transport,request_policy=ONE_SHOT)
    response = client.chat([{"role":"user","content":content}], system="No current input")
    result=read_historical_intent(content,response.text)
    loop._reset_turn_tracking()
    loop.messages.append({"role":"user","content":content,"request_id":"msg_classifier_contract"})
    save_session(loop.messages,loop.session_id,extra_meta={"publication_schema":"answer_bindings.v2"},merge_protect=False)
    loop._last_jsonl_idx=len(loop.messages)
    loop.context.turn_intent=SimpleNamespace(**result)
    declare_original_requirements(loop,'msg_classifier_contract',[dict(op=item.get('op','add'),start=content.index(item['exact_span']),end=content.index(item['exact_span'])+len(item['exact_span']),kind=item['kind'],**{k:v for k,v in item.items() if k not in {'op','kind','exact_span'}}) for item in loop.context.turn_intent.requested_outputs])
    rows=snapshot_for_turn(loop).as_dict()["requirements"]
    assert len(captured)==1 and len(rows)==3
    assert rows[1]["open_purposes"]==["conditional_action"]
    assert rows[2]["answer_constraint"] is True and not rows[2]["open_purposes"]
    assert all(r["source_request"]==content for r in rows)
