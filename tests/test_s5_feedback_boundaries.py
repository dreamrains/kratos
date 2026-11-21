"""Real S5 feedback: request cost and transport configuration contracts."""
from tests.support.publication_runtime import declare_review_original
from copy import deepcopy
import json

from jsonschema import Draft7Validator
import pytest
from tests.test_trusted_publication_semantics import engine


def _plan(delivery):
    return {"contract_version": "stage3c0b.v2", "requirement_revision": 0,
            "goal": "Original requested delivery", "method_plan": [{
                "goal": "Measure the original scope", "expected_output": "Owned result",
                "dataset_inputs": ["orders"], "evidence_requirements": ["receipt"],
                "required_deliveries": [delivery]}]}




def test_executable_parameters_use_one_native_contract_before_and_after_registration(engine):
    from tests.test_s5_request_tool_contract import _original_plan
    from data_agent.tools.registry import registry
    from tests.test_s5_method_parameters import _actual_frame
    from pathlib import Path
    loop,_=engine
    original=json.loads(Path('scripts/testing/p08_real_matrix_contract.json').read_text('utf-8'))['scenario_inputs']['M05']['prompts'][0]
    loop._reset_turn_tracking()
    loop.messages.append({'role':'user','content':original,'request_id':'schema_before_native_registration'})
    loop._prepare_analysis_turn(original)
    _actual_frame(loop)  # Explicit independent permission, no business/tool execution.
    initial={d['name']:d for d in loop._tools_for_current_round()}
    _original_plan(loop)
    current={d['name']:d for d in loop._tools_for_current_round()}
    assert 'record_analysis_plan' not in initial and 'record_analysis_plan' not in current
    base=registry.get('describe_dataset').to_llm_schema()
    assert initial['describe_dataset']==base
    scoped=deepcopy(current['describe_dataset'])
    units=scoped['parameters']['properties']['source_unit_columns']
    assert units['additionalProperties'].pop('enum')==['channel','order_id']
    assert units['description']==('只有明确知道实际文本列承载所选指标的单位时才填写。'
        '不能把数值列或普通维度当单位，未声明单位就省略本项。')
    units['description']=base['parameters']['properties']['source_unit_columns']['description']
    assert scoped==base
    assert 'turn_proposal' not in current['submit_answer']['parameters']['properties']


def test_exposed_plan_preserves_host_acceptance_and_rejection_boundaries():
    from data_agent.agent.analysis_plan_contracts import analysis_plan_schema, analysis_plan_tool_schema, DELIVERY_KINDS
    host = Draft7Validator(analysis_plan_schema())
    # These are the ORIGINAL internal plan forms. Their factored validator is
    # still tested, but no longer mislabeled as the current public main tool.
    exposed = Draft7Validator(analysis_plan_tool_schema())
    samples = []
    for kind in sorted(DELIVERY_KINDS):
        base = {"requirement_id": "rq_original", "kind": kind, "label": "Original",
                "scope": {"datasets": ["orders"], "metrics": ["amount"], "quantity": "mean"}}
        if kind == "operation":
            base["scope"] = {"operation": {"action": "transform_data", "arguments": {"name": "orders"}}}
        samples.append(_plan(base))
        for mutation in ("unknown_parameter", "bad_cv", "missing_scope", "metadata_scope", "file_scope", "unknown_scope"):
            item = deepcopy(base)
            if mutation == "missing_scope":
                item.pop("scope")
            elif mutation == "unknown_scope":
                item["scope"]["not_a_business_field"] = True
            else:
                item["scope"]["parameters"] = {
                    "unknown_parameter": {"invented_parameter": "unverified"},
                    "bad_cv": {"cv_folds": 1},
                    "metadata_scope": {"catalog_scope": "current_visible", "catalog_output": "datasets"},
                    "file_scope": {"file_scope": "current_readable", "file_output": "content", "file_path": "a.txt", "file_offset": 0},
                }[mutation]
            samples.append(_plan(item))
    samples += [_plan({"id": "delivery_existing"}), _plan({"id": "delivery_existing", "scope": {}})]
    accepted = rejected = 0
    for plan in samples:
        expected = host.is_valid(plan)
        assert exposed.is_valid(plan) == expected, plan
        accepted += expected
        rejected += not expected
    assert accepted > 10 and rejected > 30


def test_consultation_and_mixed_request_keep_their_actual_public_native_authority(engine):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.test_native_business_contracts import run,seed
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=engine
    model=_NativeProductModel('先定义有效记录和度量列；均值是有效观测值之和除以有效数量。',None,None,None,[],
        authorization_permissions='none')
    loop.client=loop.auxiliary_llm_client=model
    declare_review_original(loop,original='Explain the method and required columns')
    first=loop.run_turn_structured('Explain the method and required columns')
    original=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert '有效观测值之和' in first.content
    assert not loop.context.analysis_state.tool_receipts and not loop.context.analysis_state.analysis_plan
    seed(loop)
    model=_NativeProductModel('',None,'distribution_analysis',{'name':'orders','columns':'amount'},[],
        terminal_content=[{'purpose':'interpretation','text':'当前amount均值保留其有效观测数与方法限制。'}],
        authorization_permissions=('start_analysis','tool_search','distribution_analysis'))
    loop.client=loop.auxiliary_llm_client=model
    declare_review_original(loop,original='Explain and calculate the original amount mean')
    second=loop.run_turn_structured('Explain and calculate the original amount mean')
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert any(c['value']==15 and c.get('target',{}).get('statistic')=='mean' for c in answer['source_snapshot']['claims'])
    assert '当前amount均值' in second.content
    assert read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[0])==original
    assert not any(r['tool_name']=='record_analysis_plan' for r in loop.context.analysis_state.tool_receipts)


def test_configured_timeout_is_inherited_by_primary_and_auxiliary(monkeypatch):
    import data_agent.llm.client as client
    from data_agent.config import AgentConfig
    cfg = AgentConfig(_env_file=None, MODEL_ID="offline/frozen", LLM_TIMEOUT_SECONDS=600)
    monkeypatch.setattr(client, "get_config", lambda: cfg)
    primary = client.LLMClient()
    assert primary.timeout == primary.for_purpose(max_tokens=2048).timeout == 600
    assert primary.for_purpose(timeout=17).timeout == 17


@pytest.mark.parametrize("value", [0, -1, float("inf"), float("nan")])
def test_request_deadline_cannot_be_disabled_by_invalid_configuration(value):
    from data_agent.config import AgentConfig
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        AgentConfig(_env_file=None, LLM_TIMEOUT_SECONDS=value)


def test_closed_sdk_timeout_can_continue_once_without_transport_retry(tmp_path, monkeypatch):
    import litellm
    from tests.test_p08_real_matrix_launcher import _launcher_module, _http_driver_module
    launcher, driver = _launcher_module(), _http_driver_module()
    ledger = launcher.ProviderLedger(tmp_path / "calls.jsonl", 3, allow_closed_failures=True)
    calls = []
    def transport(**kw):
        calls.append(kw)
        if len(calls) == 1:
            raise litellm.Timeout(message="closed SDK request", model="frozen", llm_provider="openai")
        return {"result": "different independent session"}
    send = ledger.wrap(transport)
    with pytest.raises(litellm.Timeout):
        send()
    class Reply:
        def raise_for_status(self): pass
        @property
        def text(self): return ledger.path.read_text("utf-8")
    monkeypatch.setattr(driver.requests, "get", lambda *a, **kw: Reply())
    state = driver._ledger_state("http://offline", 3)
    assert state["closed_failure_calls"] == [1]
    assert state["failed"] == state["started"] == 1
    assert send() == {"result": "different independent session"}
    assert len(calls) == ledger.count == 2


def test_second_consecutive_closed_timeout_is_a_batch_fault(tmp_path):
    import litellm
    from tests.test_p08_real_matrix_launcher import _launcher_module
    ledger = _launcher_module().ProviderLedger(tmp_path / "calls.jsonl", 4, allow_closed_failures=True)
    def closed(**kw):
        raise litellm.Timeout(message="closed", model="frozen", llm_provider="openai")
    send = ledger.wrap(closed)
    for _ in range(2):
        with pytest.raises(litellm.Timeout): send()
    with pytest.raises(RuntimeError, match="provider_failure_latched"): send()
    failed = [json.loads(x) for x in ledger.path.read_text().splitlines() if json.loads(x)["event"] == "failed"]
    assert [e["recoverable"] for e in failed] == [True, False]
    assert ledger.count == 2


def test_unknown_timeout_outcome_still_latches_with_closed_failure_policy(tmp_path):
    from tests.test_p08_real_matrix_launcher import _launcher_module
    ledger = _launcher_module().ProviderLedger(tmp_path / "calls.jsonl", 4, allow_closed_failures=True)
    def unknown(**kw): raise TimeoutError("no proof the worker ended")
    send = ledger.wrap(unknown)
    with pytest.raises(TimeoutError): send()
    with pytest.raises(RuntimeError, match="provider_failure_latched"): send()
    assert ledger.count == 1


def test_driver_collects_closed_failure_then_runs_other_scenario(tmp_path, monkeypatch):
    import sys
    from tests.test_p08_real_matrix_launcher import _http_driver_module
    driver = _http_driver_module()
    freeze = {"matrix": ["M01", "M02"], "call_cap": 40, "fixtures": {}, "scenario_inputs": {
        "M01": {"prompts": ["first", "must not send after failure"], "fixtures": [], "actions": []},
        "M02": {"prompts": ["independent"], "fixtures": [], "actions": []}}}
    monkeypatch.setattr(driver, "_preflight", lambda *a: freeze)
    sent = []
    def chat(base, route, body):
        sent.append(body["message"])
        return {"session_id": "first" if body["message"] == "first" else "other", "terminal": "completed"}
    monkeypatch.setattr(driver, "_chat", chat)
    monkeypatch.setattr(driver, "_snapshot", lambda *a: {})
    monkeypatch.setattr(driver, "_check_turn_publication", lambda *a: None)
    monkeypatch.setattr(driver, "_json", lambda *a: {"messages": [], "run_state": {"status": "completed"}})
    monkeypatch.setattr(driver, "_ledger_state", lambda *a, **kw: {"closed_failure_calls": [1], "failed": 1})
    monkeypatch.setattr(sys, "argv", ["driver", "--base-url", "http://offline", "--run-dir", str(tmp_path)])
    driver.main()
    assert sent == ["first", "independent"]
    records = [json.loads(x) for x in (tmp_path / "http-matrix.jsonl").read_text("utf-8").splitlines()]
    assert [e["scenario"] for e in records if e.get("action") == "ledger_reconciled"] == ["M01", "M02"]
    failures = [e for e in records if e.get("classification") == "scenario_failure"]
    assert len(failures) == 1 and failures[0]["code"] == "closed_provider_failure"


def test_auditor_uses_frozen_deadline_without_reinterpreting_old_runs(tmp_path):
    from scripts.testing.p08_scenario_audit import audit_run_dir
    (tmp_path / "freeze.json").write_text(json.dumps({"agent_config": {"llm_timeout_seconds": 600}}))
    events = [{"event": "started", "call_number": 1, "at": 1},
              {"event": "dispatched", "call_number": 1, "at": 1},
              {"event": "completed", "call_number": 1, "at": 501}]
    (tmp_path / "provider-calls.jsonl").write_text("\n".join(json.dumps(x) for x in events))
    check = lambda: next(c for c in audit_run_dir(tmp_path)["run_checks"] if c["check"] == "ledger_max_duration")
    assert check()["passed"]
    (tmp_path / "freeze.json").write_text("{}")
    assert not check()["passed"]


def test_diagnostic_prefix_keeps_original_prompts_and_unexecuted_denominator():
    from pathlib import Path
    from tests.test_p08_real_matrix_launcher import _launcher_module
    launcher = _launcher_module()
    root = Path(__file__).parents[1]
    original = launcher._frozen_matrix_contract(root, 8908)
    diag = launcher._frozen_matrix_contract(root, 8908, {"M01": 2})
    assert diag["scenario_inputs"]["M01"]["prompts"] == original["scenario_inputs"]["M01"]["prompts"][:2]
    assert diag["scenario_inputs"]["M01"]["upload_stages"] == []
    assert len(diag["diagnostic_unexecuted_turns"]) == 18
    assert diag["diagnostic_unexecuted_turns"][0] == {"scenario": "M01", "turn": 3}
    with pytest.raises(SystemExit, match="non-empty original prefix"):
        launcher._frozen_matrix_contract(root, 8908, {"M01": 5})


@pytest.mark.parametrize("scenario,turns,expected", [
    ("M01", 2, []),
    ("M02", 1, ["M02-retention.csv"]),
    ("M03", 2, [f"M03-source-{n}.csv" for n in [1,4,3,2,5,6]]),
    ("M04", 2, ["M04-hyp-v1.csv", "M04-hyp-v2.csv"]),
    ("M05", 6, ["M01-sales.csv"]),
])
def test_diagnostic_driver_preserves_original_upload_timing(tmp_path, monkeypatch, scenario, turns, expected):
    import sys
    from pathlib import Path
    from tests.test_p08_real_matrix_launcher import _launcher_module, _http_driver_module
    launcher, driver = _launcher_module(), _http_driver_module()
    freeze = launcher._frozen_matrix_contract(Path(__file__).parents[1], 8908, {scenario: turns})
    freeze.update(execution_scope=[scenario], call_cap=40, fixtures={name:"frozen" for name in expected})
    freeze["scenario_inputs"][scenario]["actions"] = []
    freeze["scenario_inputs"][scenario]["reply_exports"] = []
    monkeypatch.setattr(driver, "_preflight", lambda *a: freeze)
    uploaded, submitted = [], []
    def upload(base, path, sha):
        uploaded.append(path.name)
        return {"filename":path.name, "sha256":sha}
    def chat(base, route, body):
        submitted.append({"message":body["message"], "uploaded_so_far":list(uploaded)})
        return {"session_id":"diagnostic", "terminal":"completed"}
    monkeypatch.setattr(driver, "_upload", upload)
    monkeypatch.setattr(driver, "_chat", chat)
    # Fixed state supplies this timing test's prerequisites; the actual
    # dependency guard still runs. Its missing/foreign/partial/changed-source
    # cases are independently covered in test_shared_responsibility_driver.
    prerequisites=[d for deps in freeze['scenario_inputs'][scenario].get('dependencies',{}).values() for d in deps]
    sources=sorted({name for d in prerequisites for name in d.get('sources',[])})
    owner={'id':'timing_business','request_root':True,'lifecycle_status':'active',
        'business_requirement_id':'timing_business','business_scope':{'datasets':sources},'source_data_identities':{}}
    def snapshot(*args):
        answer={'source_snapshot':{'data_identities':{},'requirements':[{'id':'timing_business','withdrawn':False}]},
                'artifact_refs':[{'id':'timing_chart_'+str(i),'type':'chart'} for i in range(6)]}
        return {'analysis':{'state':{'answer_requirements':[deepcopy(owner)],'hypothesis_sets':[
            {'business_requirement_id':'timing_business','dataset':name} for name in sources]}},
            'accepted_answers':{'timing_answer_'+str(i):deepcopy(answer) for i in range(1,len(submitted)+1)}}
    monkeypatch.setattr(driver, "_snapshot", snapshot)
    monkeypatch.setattr(driver, "_check_turn_publication", lambda *a: {'status':'passed','answer_id':'timing_answer_'+str(len(submitted))})
    monkeypatch.setattr(driver, "_visual_checkpoint", lambda *a: None)
    # This isolated driver test retains the PTY gate and supplies its own
    # terminal; it signs neither an actual browser nor Provider acceptance.
    monkeypatch.setattr(driver.sys, 'stdin', type('RetainedTTY',(),{'isatty':lambda self:True})())
    monkeypatch.setattr(driver, "_json", lambda *a: {"messages":[], "run_state":{"status":"completed"}})
    monkeypatch.setattr(driver, "_ledger_state", lambda *a, **kw: {"started":0})
    monkeypatch.setattr(sys, "argv", ["driver", "--base-url", "http://offline", "--run-dir", str(tmp_path)])
    driver.main()
    assert uploaded == expected
    assert len(submitted) == turns
    if scenario == "M01": assert all(not item["uploaded_so_far"] for item in submitted)
    if scenario == "M04":
        assert submitted[0]["uploaded_so_far"] == expected[:1]
        assert submitted[1]["uploaded_so_far"] == expected


def test_diagnostic_cap_and_snapshot_exclude_credentials(tmp_path, monkeypatch):
    from tests.test_p08_real_matrix_launcher import _launcher_module
    import zipfile
    launcher = _launcher_module()
    with pytest.raises(SystemExit, match="20 physical calls per selected scenario"):
        launcher._prepare(tmp_path, tmp_path / "tmp/new", 21, 8908, diagnostic_turns={"M01": 2})
    (tmp_path / "src").mkdir()
    (tmp_path / "src/main.py").write_text("print('current source')")
    (tmp_path / ".env").write_text("API_KEY=NEVER_SNAPSHOT_CREDENTIAL")
    (tmp_path / ".env.example").write_text("API_KEY=placeholder")
    run = tmp_path / "tmp/diag"
    run.mkdir(parents=True)
    monkeypatch.setattr(launcher.subprocess, "check_output", lambda *a, **kw: b"src/main.py\0.env\0.env.example\0")
    monkeypatch.setattr(launcher, "_source_inventory", lambda root: {"src/main.py": launcher._sha256(root / "src/main.py")})
    snapshot = launcher._diagnostic_source_snapshot(tmp_path, run)
    assert set(snapshot["files"]) == {"src/main.py", ".env.example"}
    with zipfile.ZipFile(tmp_path / snapshot["path"]) as archive:
        assert set(archive.namelist()) == {"src/main.py", ".env.example"}
        assert all(b"NEVER_SNAPSHOT_CREDENTIAL" not in archive.read(name) for name in archive.namelist())


def test_diagnostic_evidence_cannot_be_reported_as_formal_s5_pass(tmp_path):
    from scripts.testing.p08_scenario_audit import audit_run_dir
    (tmp_path / "freeze.json").write_text(json.dumps({"batch_kind": "diagnostic"}))
    report = audit_run_dir(tmp_path)
    assert report["s5_eligible"] is False and report["verdict"] != "passed"


@pytest.mark.parametrize("ending", ["closed_timeout", "late_success", "pending_denial"])
def test_actual_client_deadline_recovers_only_after_known_failed_transport_ends(tmp_path, monkeypatch, ending):
    import threading
    import litellm
    import data_agent.llm.client as client
    from tests.test_p08_real_matrix_launcher import _launcher_module, _http_driver_module
    launcher = _launcher_module()
    ledger = launcher.ProviderLedger(tmp_path / "calls.jsonl", 3, allow_closed_failures=True)
    cls = client.LLMClient
    monkeypatch.setattr(cls, "__init__", cls.__init__)
    monkeypatch.setattr(cls, "_request", cls._request)
    monkeypatch.setattr(cls, "_p08_one_shot_init_installed", False, raising=False)
    launcher._install_one_shot_request_policy(client, ledger)
    release, settled = threading.Event(), threading.Event()
    finish = ledger._finish
    def observed_finish(*a, **kw):
        finish(*a, **kw)
        settled.set()
    monkeypatch.setattr(ledger, "_finish", observed_finish)
    calls = []
    def transport(**kw):
        calls.append(kw)
        if len(calls) == 1:
            release.wait(2)
            if ending != "late_success":
                raise litellm.Timeout(message="SDK transport ended", model="frozen", llm_provider="openai")
        return litellm.ModelResponse(choices=[{"message": {"role": "assistant", "content": "independent result"}, "finish_reason": "stop"}])
    primary = cls(model_id="frozen", timeout=.02, transport=ledger.wrap(transport))
    try:
        with pytest.raises(client.HardRequestTimeout): primary.chat([{"role": "user", "content": "one"}])
        if ending == "pending_denial":
            with pytest.raises(RuntimeError, match="provider_failure_latched"):
                primary.for_purpose().chat([{"role": "user", "content": "not safe yet"}])
    finally:
        release.set()
    assert settled.wait(1)
    if ending == "closed_timeout":
        driver = _http_driver_module()
        class Reply:
            def raise_for_status(self): pass
            @property
            def text(self): return ledger.path.read_text("utf-8")
        monkeypatch.setattr(driver.requests, "get", lambda *a, **kw: Reply())
        assert driver._ledger_state("http://offline", 3)["closed_failure_calls"] == [1]
        independent = primary.for_purpose()
        # The 20ms deadline above tests an in-flight failure. A positive local
        # call also fsyncs its real ledger/request/response; don't require that
        # unrelated Windows I/O to finish in 20ms to prove safe admission.
        independent.timeout = 1
        assert independent.chat([{"role": "user", "content": "independent"}]).text == "independent result"
        assert len(calls) == 2
    else:
        with pytest.raises(RuntimeError, match="provider_failure_latched"):
            primary.for_purpose().chat([{"role": "user", "content": "blocked"}])
        assert len(calls) == 1
