"""Critical transport and confirmation integrity for the existing P08 HTTP route."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from tests.test_trusted_publication_semantics import engine


def _driver():
    path = Path(__file__).parents[1] / "scripts" / "testing" / "run_p08_http_matrix.py"
    spec = importlib.util.spec_from_file_location("p08_http_driver", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('status,raw', [(500,b'original failure\r\n\xff'),(200,b'not JSON\r\n')])
def test_http_status_and_json_failure_keep_original_entity_bytes(tmp_path, monkeypatch, status, raw):
    import hashlib
    import json
    import requests
    driver = _driver()
    response = requests.Response()
    response.status_code=status;response._content=raw
    response.url='http://127.0.0.1:1/api/compact?unrecorded=query'
    monkeypatch.setattr(driver.requests, 'request', lambda *args, **kwargs:response)
    monkeypatch.setattr(driver, '_HTTP_ORIGINALS_ROOT', tmp_path)
    with pytest.raises((requests.HTTPError,requests.exceptions.JSONDecodeError)):
        driver._json('POST',response.url)
    rows=[json.loads(line) for line in (tmp_path/'http-matrix.jsonl').read_text('utf-8').splitlines()]
    assert len(rows)==1 and rows[0]['status_code']==status and rows[0]['path']=='/api/compact'
    assert (tmp_path/rows[0]['original']).read_bytes()==raw
    assert rows[0]['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()
    assert 'query' not in json.dumps(rows)


def test_combined_route_refuses_closed_visual_input_before_upload_or_chat(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    driver = _driver()
    monkeypatch.setattr(driver, '_preflight', lambda *args: {'operator_protocol':{'control_route':'combined_http_api_browser'}})
    monkeypatch.setattr(driver, '_upload', lambda *args: pytest.fail('upload before PTY admission'))
    monkeypatch.setattr(driver, '_chat', lambda *args: pytest.fail('chat before PTY admission'))
    monkeypatch.setattr(sys, 'stdin', SimpleNamespace(isatty=lambda:False))
    monkeypatch.setattr(sys, 'argv', ['driver','--base-url','http://local','--run-dir',str(tmp_path)])
    with pytest.raises(RuntimeError, match='PTY stdin'):driver.main()


class _SSE:
    headers = {"X-Data-Agent-Session-Id": "session_one"}

    def __init__(self, events):
        self.events = events

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def raise_for_status(self):
        return None

    def iter_lines(self, *, decode_unicode, chunk_size=512):
        assert decode_unicode
        return iter(self.events)


def test_sse_requires_one_terminal_matching_persisted_state(monkeypatch):
    driver = _driver()
    events = ["event: turn_start", 'data: {"session_id":"session_one","turn_id":"t_one"}', "", "event: turn_end",
              'data: {"session_id":"session_one","turn_id":"t_one","status":"completed"}', ""]
    monkeypatch.setattr(driver.requests, "post", lambda *_args, **_kwargs: _SSE(events))
    monkeypatch.setattr(driver, "_json", lambda *_args, **_kwargs: {"status": "completed", "turn_id":"t_one"})
    assert driver._chat("http://127.0.0.1:1", "/api/chat", {"message": "x"})["terminal"] == "completed"

    duplicate = events + ["event: turn_end", 'data: {"session_id":"session_one","turn_id":"t_one","status":"completed"}', ""]
    monkeypatch.setattr(driver.requests, "post", lambda *_args, **_kwargs: _SSE(duplicate))
    with pytest.raises(RuntimeError, match="terminal integrity"):
        driver._chat("http://127.0.0.1:1", "/api/chat", {"message": "x"})

    monkeypatch.setattr(driver.requests, "post", lambda *_args, **_kwargs: _SSE(events))
    monkeypatch.setattr(driver, "_json", lambda *_args, **_kwargs: {"status": "failed", "turn_id":"t_one"})
    with pytest.raises(RuntimeError, match="durable status"):
        driver._chat("http://127.0.0.1:1", "/api/chat", {"message": "x"})


def test_frozen_option_choice_uses_stable_value_not_mutable_prose():
    driver = _driver()
    good = {"options": [
        {"label": "A. 仅代金券成本", "value": "coupon"},
        {"label": "B. 同时扣代金券 + 渠道成本", "value": "both"},
    ]}
    frozen = "select_value both"
    assert driver._choice(good, frozen) == "both"
    renamed = {"options": [
        {"label": "仅券", "value": "coupon"},
        {"label": "券与渠道", "value": "both"},
    ]}
    assert driver._choice(renamed, frozen) == "both"
    assert driver._choice({"options": good["options"] * 2}, frozen) is None
    assert driver._choice({"options": good["options"][:1]}, frozen) is None
    assert driver._choice(good, "select_value other") is None


def test_product_observation_is_available_before_stream_terminal(tmp_path, monkeypatch, capsys):
    import hashlib

    driver = _driver()
    monkeypatch.setattr(driver, '_HTTP_ORIGINALS_ROOT', tmp_path)
    class Live(_SSE):
        def iter_lines(self, *, decode_unicode, chunk_size):
            assert decode_unicode and chunk_size == 1
            assert 'session_started' in capsys.readouterr().out
            yield 'event: turn_start'
            yield 'data: {"session_id":"session_one","turn_id":"live"}'
            yield ''
            yield 'event: llm_call_start'
            yield 'data: {"round":1,"purpose":"main"}'
            yield ''
            yield 'event: products_changed'
            yield 'data: {"session_id":"session_one","turn_id":"live"}'
            yield ''
            # This runs before the terminal bytes exist at the consumer.
            assert 'products_changed' in capsys.readouterr().out
            yield 'event: turn_end'
            yield 'data: {"session_id":"session_one","turn_id":"live","status":"completed"}'
    monkeypatch.setattr(driver.requests, 'post', lambda *a, **kw: Live([]))
    body = 'A visible result'
    def get_projection(method, url):
        if url.endswith('/analysis'):
            return {'inflight_reply': {'turn_id': 'live', 'content': body}}
        return {'status': 'completed', 'turn_id': 'live'}

    monkeypatch.setattr(driver, '_json', get_projection)
    result = driver._chat('http://127.0.0.1:1', '/api/chat', {'message': 'original'})
    start, call, changed, visible, terminal = result['client_observations']
    assert [r['event'] for r in (start, call, changed, visible, terminal)] == [
        'turn_start', 'llm_call_start', 'products_changed', 'verified_result_visible', 'turn_end',
    ]
    assert 0 <= changed['observed_ms'] <= visible['observed_ms'] <= result['terminal_elapsed_ms']
    assert terminal['observed_ms'] == result['terminal_elapsed_ms']
    assert (tmp_path / visible['original']).read_bytes() == body.encode()
    assert visible['content_sha256'] == 'sha256:' + hashlib.sha256(body.encode()).hexdigest()


def test_provider_ledger_must_close_each_physical_call(monkeypatch):
    driver = _driver()

    class Reply:
        def __init__(self, text):
            self.text = text

        def raise_for_status(self):
            return None

    events = ('{"event":"started","call_number":1}\n'
              '{"event":"dispatched","call_number":1}\n'
              '{"event":"stream_exhausted","call_number":1}\n')
    monkeypatch.setattr(driver.requests, "get", lambda *_args, **_kwargs: Reply(events))
    assert driver._ledger_state("http://127.0.0.1:1", 1) == {
        "started": 1, "dispatched": 1, "completed": 1, "failed": 0, "denied": 0,
    }

    unfinished = ('{"event":"started","call_number":1}\n'
                  '{"event":"dispatched","call_number":1}\n')
    monkeypatch.setattr(driver.requests, "get", lambda *_args, **_kwargs: Reply(unfinished))
    with pytest.raises(RuntimeError, match="Provider ledger"):
        driver._ledger_state("http://127.0.0.1:1", 1)

    orphan = '{"event":"started","call_number":1}\n'
    monkeypatch.setattr(driver.requests, "get", lambda *_args, **_kwargs: Reply(orphan))
    with pytest.raises(RuntimeError, match="Provider ledger"):
        driver._ledger_state("http://127.0.0.1:1", 1)


def test_typed_confirmation_requires_exact_native_formula_and_scope():
    import json
    driver = _driver()
    frozen = {"kind":"metric_scope_formula","datasets":["m06_promo"],
        "effect_column":"incremental_revenue","cost_columns":["coupon_cost","channel_cost"]}
    formula = {"schema_version":"metric_scope_formula.v1","dataset":"m06_promo",
        "effect_column":"incremental_revenue","cost_columns":["coupon_cost","channel_cost"]}
    value=json.dumps(formula)
    good={"confirmation_type":"metric_definition","options":[{"label":"arbitrary prose","value":value}]}
    assert driver._choice(good,frozen)==value
    reversed_value=json.dumps({**formula,"cost_columns":list(reversed(formula["cost_columns"]))})
    assert driver._choice({**good,"options":[{"value":reversed_value}]},frozen)==reversed_value
    for key, bad in (("dataset","other"),("effect_column","order_amount"),("cost_columns",["coupon_cost"]),("schema_version","v2"),("extra",True)):
        changed={**formula,key:bad}
        assert driver._choice({**good,"options":[{"value":json.dumps(changed)}]},frozen) is None
    assert driver._choice({**good,"options":good["options"]*2},frozen) is None
    assert driver._choice({**good,"confirmation_type":"method_choice"},frozen) is None


def test_frozen_business_response_uses_only_existing_free_text_permission():
    driver=_driver()
    frozen={"kind":"free_text","types":["metric_definition"],"response":"同时扣除代金券成本和渠道成本"}
    suspension={"allow_free_text":True,"confirmation_type":"metric_definition"}
    assert driver._choice(suspension,frozen)==frozen["response"]
    assert driver._choice({**suspension,"allow_free_text":False},frozen) is None
    assert driver._choice({**suspension,"confirmation_type":"method_choice"},frozen) is None


def test_ep07_binds_the_suspended_original_before_sending_the_cost_selection(engine, tmp_path, monkeypatch):
    import copy
    import json
    import threading
    from types import SimpleNamespace
    from werkzeug.serving import make_server
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    from scripts.testing.run_p08_real_matrix import _frozen_matrix_contract, _write_fixtures
    from tests.support.n2_browser_author import M06MatrixAuthor
    from tests.test_unknown_first_answer_review import _sdk_transport

    driver = _driver()
    _, cfg = engine
    run = cfg.sessions_resolved.parent
    monkeypatch.setattr(driver, "_HTTP_ORIGINALS_ROOT", run)
    fixtures = tmp_path / "original-inputs"
    fixtures.mkdir()
    _write_fixtures(fixtures)
    trace = SimpleNamespace(append=lambda *args, **kw: None)
    sdk = LLMClient(model_id='private/m06-offline', max_tokens=4096, request_policy=ONE_SHOT,
                    transport=_sdk_transport(M06MatrixAuthor(trace)))
    app = create_app()
    app.config['agent_manager'] = AgentManager(client_factory=lambda **kw: sdk, auxiliary_client_factory=sdk.for_purpose)
    server = make_server('127.0.0.1', 0, app, threaded=True)
    worker = threading.Thread(target=server.serve_forever)
    base = f'http://127.0.0.1:{server.server_port}'
    original = _frozen_matrix_contract(Path(__file__).resolve().parents[1], server.server_port,
                                       turn_selection={'M06': [3]})['scenario_inputs']['M06']
    action = original['confirmations']['3']
    worker.start()
    try:
        request = driver._dispatch_request(original, 3, original['prompts'][0], None,
            lambda name: driver._upload(base, fixtures / name, driver._sha(fixtures / name)))
        result = driver._chat(base, '/api/chat', request)
        assert result['terminal'] == 'suspended'
        sid, card = result['session_id'], result['suspended']
        snapshot = driver._snapshot(base, run, sid)
        select = driver._original_cost_choice
        value = select(result, snapshot, action, request)
        assert json.loads(value)['cost_columns'] == ['coupon_cost', 'channel_cost']
        for key, wrong in [('version', card['version'] + 1), ('data_version', 'replaced'),
                           ('confirmation_id', 'other-card'), ('session_id', 'other-session')]:
            changed = {**snapshot, 'active_card_binding': {**snapshot['active_card_binding'], key: wrong}}
            assert select(result, changed, action, request) is None
        changed = copy.deepcopy(snapshot)
        changed['active_card_binding']['resolution_params']['measurement_mapping']['source_message_ref'] = 'another-question'
        assert select(result, changed, action, request) is None
        assert select(result, snapshot, action, {**request, 'uploads': []}) is None
        assert select(result, {**snapshot, 'source_identity_checks': []}, action, request) is None
        resolved = driver._chat(base, '/api/chat/resume', {'session_id': sid, 'confirmation_id': card['confirmation_id'],
            'expected_version': card['version'], 'idempotency_key': 'original-ep07', 'user_response': value})
        after = driver._snapshot(base, run, sid)
        judgement = driver._check_turn_publication(resolved, after, scenario='M06', turn=3,
            contract={'scenario_inputs': {'M06': original}}, confirmation_id=card['confirmation_id'],
            before_resume=snapshot, uploads=request['uploads'])
        assert judgement['status'] == 'passed', judgement
    finally:
        server.shutdown()
        worker.join()
        server.server_close()


def test_publication_snapshot_reads_normal_persisted_binding_and_rejects_tamper(tmp_path, monkeypatch):
    import hashlib, json
    driver=_driver()
    sid="session_one"
    directory=tmp_path/"sessions"/sid
    (directory/"analyses").mkdir(parents=True)
    body="current original body"
    sha="sha256:"+hashlib.sha256(body.encode()).hexdigest()
    from data_agent.agent.publication.contracts import SCHEMA
    answer={"schema":SCHEMA,"session_id":sid,"answer_id":"a1","body":body,
            "content_sha256":sha,"snapshot_digest":"snap","artifact_refs":[],"source_snapshot":{"data_identities":{}}}
    path=directory/"analyses/answer.json"
    path.write_text(json.dumps(answer))
    ref={"path":"analyses/answer.json","answer_id":"a1","sha256":driver._sha(path),"content_sha256":sha,"snapshot_digest":"snap"}
    session={"messages":[{"answer_id":"a1","content":body,"answer_sha256":sha}]}
    state={"session_id":sid,"accepted_answers":[ref]}
    state_path=directory/'analysis_state.json';state_path.write_text(json.dumps(state),encoding='utf-8')
    analysis={"summary":{"evidence_records":0}}
    monkeypatch.setattr(driver,"_json",lambda m,u:analysis if u.endswith("/analysis") else session)
    snapshot=driver._snapshot("http://local",tmp_path,sid)
    assert snapshot["accepted_answers"]=={"a1":answer}
    assert snapshot['analysis']==analysis and snapshot['analysis_state']==state
    assert snapshot['analysis_state_sha256']==driver._sha(state_path)
    assert (tmp_path/snapshot['analysis_state_original']).read_bytes()==state_path.read_bytes()
    session["messages"].append(dict(session["messages"][0]))
    with pytest.raises(driver.ScenarioFailure,match="public projection"):
        driver._snapshot("http://local",tmp_path,sid)
    records=[json.loads(line) for line in (tmp_path/"http-matrix.jsonl").read_text().splitlines()]
    public_originals=[row for row in records if row['action']=='raw_publication_response']
    assert len(public_originals[-1]['session']['messages'])==2
    assert all('state' not in row['analysis'] for row in public_originals)
    private_originals=[row for row in records if row['action']=='private_analysis_original']
    assert private_originals and all(driver._sha(tmp_path/row['original'])==row['sha256'] for row in private_originals)
    path.write_text("tampered")
    with pytest.raises(RuntimeError,match="file identity") as failure:
        driver._snapshot("http://local",tmp_path,sid)
    assert not isinstance(failure.value,driver.ScenarioFailure)


def test_multiple_frozen_confirmations_keep_distinct_resume_identities(tmp_path, monkeypatch):
    import sys, json
    driver=_driver()
    action={"kind":"free_text","types":["metric_definition"],"response":"frozen business"}
    freeze={"matrix":["M06"],"call_cap":3,"fixtures":{},"scenario_inputs":{"M06":{
        "prompts":["one","two","three"],"fixtures":[],"actions":[],
        "confirmations":{str(i):action for i in (1,2,3)}}}}
    monkeypatch.setattr(driver,"_preflight",lambda *args:freeze)
    bodies=[]
    def chat(base,route,body):
        bodies.append((route,body))
        return {"session_id":"s1","terminal":"completed" if route.endswith("resume") else "suspended",
                "suspended":{"allow_free_text":True,"confirmation_type":"metric_definition","confirmation_id":"c"+str(len(bodies)),"version":1}}
    monkeypatch.setattr(driver,"_chat",chat)
    monkeypatch.setattr(driver,"_snapshot",lambda *args:{})
    monkeypatch.setattr(driver,"_check_turn_publication",lambda *args,**kwargs:None)
    monkeypatch.setattr(driver,"_json",lambda *args,**kw:{"messages":[],"run_state":{"status":"completed"}})
    monkeypatch.setattr(driver,"_ledger_state",lambda *args, **kwargs:{"started":0})
    monkeypatch.setattr(sys,"argv",["driver","--base-url","http://127.0.0.1:1","--run-dir",str(tmp_path)])
    driver.main()
    keys=[body["idempotency_key"] for route,body in bodies if route.endswith("resume")]
    assert len(keys)==len(set(keys))==3
    assert keys==[f"p08-M06-s1-{i}" for i in (1,2,3)]
    records=[json.loads(s) for s in (tmp_path/"http-matrix.jsonl").read_text(encoding="utf-8").splitlines()]
    assert all(not item["errors"] for item in records if item.get("action")=="persisted_reload")


def test_accounting_stop_marks_remaining_cases_without_sending_them(tmp_path, monkeypatch):
    import sys, json
    driver=_driver()
    freeze={"matrix":["M01","M02"],"call_cap":3,"fixtures":{},"scenario_inputs":{
        name:{"prompts":[name],"fixtures":[],"actions":[]} for name in ("M01","M02")}}
    monkeypatch.setattr(driver,"_preflight",lambda *args:freeze)
    calls=[]
    def chat(base,route,body):
        calls.append(body)
        return {"session_id":"s1","terminal":"completed"}
    monkeypatch.setattr(driver,"_chat",chat)
    monkeypatch.setattr(driver,"_snapshot",lambda *args:{})
    monkeypatch.setattr(driver,"_check_turn_publication",lambda *args,**kwargs:None)
    monkeypatch.setattr(driver,"_json",lambda *args:{"messages":[]})
    def failed(*args, **kwargs): raise RuntimeError("Provider ledger failed")
    monkeypatch.setattr(driver,"_ledger_state",failed)
    monkeypatch.setattr(sys,"argv",["driver","--base-url","http://127.0.0.1:1","--run-dir",str(tmp_path)])
    with pytest.raises(RuntimeError,match="Provider ledger failed"): driver.main()
    assert calls==[{"message":"M01"}]
    records=[json.loads(s) for s in (tmp_path/"http-matrix.jsonl").read_text().splitlines()]
    assert records[-1]["scenario"]=="M02" and records[-1]["classification"]=="blocked_not_started"




@pytest.mark.parametrize("failure", ["projection", "tool", "host_failure", "confirmation", "sha", "sse", "cross_session", "unknown", "budget"])
def test_owned_scenario_failure_continues_but_uncertain_batch_stops(tmp_path, monkeypatch, failure):
    import sys, json
    driver=_driver()
    freeze={"matrix":["M01","M02"],"call_cap":5,"fixtures":{},"scenario_inputs":{
        name:{"prompts":[name+" first",name+" dependent"],"fixtures":[],"actions":[]} for name in ("M01","M02")}}
    if failure == 'tool':
        first = freeze['scenario_inputs']['M01']
        first['dependencies'] = {'2': [{'kind': 'accepted_answer', 'turn': 1, 'current_sources': False}]}
        first['prompts'].append('M01 independent')
    monkeypatch.setattr(driver,"_preflight",lambda *args:freeze)
    calls=[]
    def chat(base,route,body):
        calls.append(body)
        sid="s1" if body["message"].startswith("M01") else "s2"
        return {"session_id":sid,"terminal":"failed" if failure=="tool" and body['message']=="M01 first" else "suspended" if failure=="confirmation" and sid=="s1" else "completed","terminal_payload":{"reply_id":sid+"reply","reply_content":sid+"body"}}
    monkeypatch.setattr(driver,"_chat",chat)
    def snap(base,run,sid):
        if sid=="s1" and failure=="projection":raise driver.ScenarioFailure("scenario_integrity_failure","owned projection")
        if sid=="s1" and failure in {"sha","sse","cross_session"}:raise RuntimeError(failure)
        if sid=="s1" and failure=="unknown":raise KeyError("unexpected")
        return {"session":{"messages":[{"reply_id":sid+"reply","answer_id":"a"}]},"accepted_answers":{"a":{"body":sid+"body","requirement_outcomes":[{'requirement_id':'r','status':'failed' if failure=='host_failure' and sid=='s1' else 'answered'}],"source_snapshot":{"requirements":[{"id":"r","withdrawn":False,"gap":{"status":"failed"} if failure=="host_failure" and sid=="s1" else None}]}}}}
    monkeypatch.setattr(driver,"_snapshot",snap)
    if failure == "budget":
        caps = {"M01": 3, "M02": 8}
        freeze.update(call_cap=sum(caps.values()), scenario_call_caps=caps)

        def select_scenario(method, url, **kwargs):
            if method == "POST" and url.endswith("/p08-scenario"):
                scenario = kwargs["json"]["scenario"]
                return {"scenario": scenario, "cap": caps[scenario]}
            return {"messages": []}

        def read_ledger(*args, scenario_caps):
            assert scenario_caps == caps
            return {"started": 3, "completed": 3, "scenario_cap_reached": ["M01"]}

        monkeypatch.setattr(driver, "_json", select_scenario)
        monkeypatch.setattr(driver, "_ledger_state", read_ledger)
    else:
        monkeypatch.setattr(driver, "_json", lambda *args, **kw: {"messages": []})
        monkeypatch.setattr(driver, "_ledger_state", lambda *args, **kw: {"started": 0, "completed": 0})
    monkeypatch.setattr(sys,"argv",["driver","--base-url","http://local","--run-dir",str(tmp_path)])
    local=failure in {"projection","tool","host_failure","confirmation","budget"}
    if local:driver.main()
    else:
        with pytest.raises((RuntimeError,KeyError)):driver.main()
    expected = ["M01 first","M01 dependent","M02 first","M02 dependent"] if failure=='host_failure' else ["M01 first","M02 first","M02 dependent"] if local else ["M01 first"]
    if failure == 'tool':
        expected.insert(1, 'M01 independent')
    assert [row["message"] for row in calls]==expected
    rows=[json.loads(line) for line in (tmp_path/"http-matrix.jsonl").read_text(encoding="utf-8").splitlines()]
    if failure == 'host_failure':
        assert not any(row.get('classification') in {'scenario_failure','global_stop'} for row in rows)
        assert any(row.get('action')=='turn_publication_assessment' and row['status']=='failed' for row in rows)
    elif failure == 'tool':
        assert not any(row.get('classification') in {'scenario_failure', 'global_stop'} for row in rows)
        assert any(row.get('classification') == 'turn_failure' and row['turn'] == 1 for row in rows)
        assert any(row.get('classification') == 'blocked_dependent_path' and row['turn'] == 2 for row in rows)
    else:
        assert any(row.get("classification")==("scenario_failure" if local else "global_stop") for row in rows)
    assert any(row.get("classification")=="blocked_not_started" for row in rows)==(not local)
    if failure == "budget":
        capped, = [row for row in rows if row.get("code") == "scenario_call_limit"]
        assert capped["scenario"] == "M01" and "冻结的3次" in capped["error"]


def test_visual_checkpoint_binds_readonly_receipt_and_keeps_same_closed_ledger(tmp_path, monkeypatch):
    import json
    driver=_driver()
    receipt=tmp_path/"visual.json"
    receipt.write_text(json.dumps({'scenario':'M01','session_id':'s1','checkpoint':'scenario_end','status':'unassessed','reason':'readonly browser bridge unavailable'}))
    freeze={"call_cap":5,"operator_protocol":{"control_route":"combined_http_api_browser","visual_checkpoint":"closed_ledger_stdin_v2"}}
    monkeypatch.setattr(driver,"_ledger_state",lambda *args, **kwargs:{"started":2,"completed":2})
    monkeypatch.setattr("builtins.input",lambda:json.dumps({"scenario":"M01","session_id":"s1","checkpoint":"scenario_end","visual_status":"unassessed",
        "evidence_path":"visual.json","evidence_sha256":driver._sha(receipt)}))
    driver._visual_checkpoint("http://local",freeze,tmp_path/"http-matrix.jsonl","M01","s1")
    records=[json.loads(line) for line in (tmp_path/"http-matrix.jsonl").read_text().splitlines()]
    assert [row["action"] for row in records]==["visual_checkpoint_ready","visual_checkpoint_result"]
    assert records[0]["provider_calls"]=={"started":2,"completed":2}


def test_owned_projection_failure_still_executes_next_actual_app_scenario(engine, monkeypatch):
    """Same driver batch: an owned UI defect cannot erase independent engine evidence."""
    import copy, io, json, sys
    from urllib.parse import urlsplit
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from tests.support.m05_transport import M05Transport, _original_prompts
    from types import SimpleNamespace as NS
    driver=_driver();_,cfg=engine
    run=cfg.sessions_resolved.parent
    (run/"fixtures").mkdir()
    data=("order_id,date,amount\n"+"".join(f"O{i:02},2026-09-{i:02},10\n" for i in range(1,13))).encode()
    (run/"fixtures/M01-sales.csv").write_bytes(data)
    contract=json.loads(Path("scripts/testing/p08_real_matrix_contract.json").read_text("utf-8"))
    freeze={"matrix":["M01","M05"],"call_cap":1,"fixtures":{"M01-sales.csv":driver._sha(run/"fixtures/M01-sales.csv")},
        "scenario_inputs":{name:{**copy.deepcopy(contract["scenario_inputs"][name]),"prompts":[contract["scenario_inputs"][name]["prompts"][0]],"actions":[]}
                           for name in ("M01","M05")}}
    freeze["scenario_inputs"]["M01"].update(fixtures=[],upload_stages=[])
    replay=M05Transport(original_calculation=_original_prompts()[0])
    from tests.support.n2_browser_author import N2BrowserAuthor
    from tests.test_unknown_first_answer_review import _sdk_transport
    consultation = _sdk_transport(N2BrowserAuthor(NS(append=lambda *args, **kwargs: None)))
    def transport(**kw):
        # The first real consultation is corrupted only after its answer is durable.
        original = freeze['scenario_inputs']['M01']['prompts'][0]
        messages = kw['messages']
        if any(m['role'] == 'user' and m['content'] == original for m in messages):
            return consultation(**kw)
        if kw.get('response_format'):
            review = json.loads(messages[-1]['content'])
            if any(p.get('text') == original for p in review.get('parts', {}).values()):
                return consultation(**kw)
        return replay(**kw)
    client=LLMClient(model_id='private/m05-offline',max_tokens=4096,transport=transport,request_policy=ONE_SHOT)
    manager=AgentManager(client_factory=lambda **kw:client,auxiliary_client_factory=lambda:client.for_purpose())
    app=create_app();app.config["agent_manager"]=manager
    http=app.test_client()
    import threading
    from werkzeug.serving import make_server
    server = make_server('127.0.0.1', 0, app, threaded=True)
    base = 'http://127.0.0.1:' + str(server.server_port)
    monkeypatch.setattr(driver,"_preflight",lambda *args:freeze)
    original_json=driver._json
    first_sid=[]
    def projection(method,url,**kwargs):
        value=original_json(method,url,**kwargs)
        if method=="GET" and urlsplit(url).path.startswith("/api/sessions/") and "/analysis" not in url and "/run-state" not in url:
            sid=urlsplit(url).path.rsplit("/",1)[-1]
            if not first_sid:first_sid.append(sid)
            if sid==first_sid[0]:
                value=copy.deepcopy(value)
                value["messages"].append(copy.deepcopy(next(m for m in value["messages"] if m.get("answer_id"))))
        return value
    monkeypatch.setattr(driver,"_json",projection)
    monkeypatch.setattr(driver,"_ledger_state",lambda *args, **kwargs:{"started":0,"completed":0})
    monkeypatch.setattr(sys,"argv",["driver","--base-url",base,"--run-dir",str(run)])
    worker = threading.Thread(target=server.serve_forever)
    worker.start()
    try:
        driver.main()
    finally:
        server.shutdown()
        worker.join()
        server.server_close()
    rows=[json.loads(line) for line in (run/"http-matrix.jsonl").read_text("utf-8").splitlines()]
    assert any(r.get("scenario")=="M01" and r.get("code")=="scenario_integrity_failure" for r in rows)
    second=next(r for r in rows if r.get("scenario")=="M05" and r.get("terminal")=="completed")
    assert second["session_id"]!=first_sid[0]
    assert 'state' not in http.get('/api/sessions/'+second['session_id']+'/analysis').get_json()
    state=json.loads((run/'sessions'/second['session_id']/'analysis_state.json').read_text(encoding='utf-8'))
    assert any(r['tool_name']=='describe_dataset' for r in state['tool_receipts'])
    assert not any(r.get('classification')=='global_stop' for r in rows)


@pytest.mark.parametrize("terminal", [
    {"session_id":"other","turn_id":"t_one","status":"completed"},
    {"session_id":"session_one","turn_id":"stale","status":"completed"},
    {"session_id":"session_one","status":"completed"},
])
def test_sse_rejects_cross_session_stale_or_missing_turn_identity(monkeypatch, terminal):
    import json
    driver=_driver()
    events=["event: turn_start",'data: {"session_id":"session_one","turn_id":"t_one"}',"",
            "event: turn_end","data: "+json.dumps(terminal),""]
    monkeypatch.setattr(driver.requests,"post",lambda *args,**kw:_SSE(events))
    with pytest.raises(RuntimeError,match="identity mismatch"):
        driver._chat("http://local","/api/chat",{"message":"frozen"})




@pytest.mark.parametrize("host_gap", [None,{"status":"failed"},{"status":"evidence_insufficient"}])
def test_completed_turn_preserves_reply_identity_and_scores_business_failure(host_gap):
    driver=_driver()
    result={"terminal":"completed","turn_id":"sse-turn","terminal_payload":{"reply_id":"reply1","reply_content":"original"}}
    answer={"body":"original","turn_id":"publication-turn","source_snapshot":{"requirements":[{"id":"r","withdrawn":False,"gap":host_gap}]},"requirement_outcomes":[{'requirement_id':'r',"status":"failed"}]}
    snapshot={"session":{"messages":[{"reply_id":"reply1","role":"assistant","tool_calls":[{"id":"tool1"}]},{"reply_id":"reply1","answer_id":"a1"}]},"accepted_answers":{"a1":answer}}
    score=driver._check_turn_publication(result,snapshot)
    assert score['status']=='failed' and score['unfinished']==['r']
    assert score['host_execution_failures']==(['r'] if host_gap and host_gap['status']=='failed' else [])


@pytest.mark.parametrize('fault', [None, 'false-completion', 'wrong-dataset', 'second-action', 'invented-result'])
def test_m06_missing_table_scores_the_original_next_action_without_completing_analysis(fault):
    driver = _driver()
    expected = 'missing_orders'
    dataset = 'other_orders' if fault == 'wrong-dataset' else expected
    body = f'当前会话缺少 {dataset}。下一步：请上传 {dataset}。'
    if fault == 'second-action':
        body += '下一步：请上传备用表。'
    answer = {'body': body, 'source_snapshot': {
        'requirements': [{'id': 'r', 'withdrawn': False, 'request_root': True,
                          'gap_context': {'code': 'dataset_missing', 'datasets': [dataset],
                                          'next_step': 'upload_dataset'}}],
        'claims': [{'value': 120}] if fault == 'invented-result' else [],
    }, 'requirement_outcomes': [{'requirement_id': 'r',
                                 'status': 'answered' if fault == 'false-completion' else 'partial'}]}
    snapshot = {'session': {'messages': [{'reply_id': 'reply1', 'answer_id': 'a1'}]},
                'accepted_answers': {'a1': answer}}
    result = {'terminal': 'completed', 'terminal_payload': {'reply_id': 'reply1', 'reply_content': body}}
    score = driver._check_turn_publication(result, snapshot, expected)
    assert score['status'] == ('failed' if fault else 'pending_independent')
    assert score['expected_gap'] == ('not_verified' if fault else 'verified')
    assert score['unfinished'] == ([] if fault == 'false-completion' else ['r'])
