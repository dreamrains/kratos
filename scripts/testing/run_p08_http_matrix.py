"""Control the frozen P08 real-Provider matrix through existing app HTTP APIs.

The launcher owns Provider admission and its ledger. This driver only uploads,
chats, checks SSE against durable state, and records nonvisual evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import urlsplit
import uuid
from typing import Any

import requests

try:
    from scripts.testing.run_p08_real_matrix import scenario_ledger, original_turns
except ModuleNotFoundError as exc:
    if exc.name != 'scripts':
        raise
    from run_p08_real_matrix import scenario_ledger, original_turns

_STREAM_READ_TIMEOUT_SECONDS = 190
_HTTP_ORIGINALS_ROOT: Path | None = None


class ScenarioFailure(RuntimeError):
    """Known, owned session failure; continuation still requires a closed ledger."""
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code


def _sha(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _json(method: str, url: str, **kwargs: Any) -> dict[str, Any]:
    started = time.monotonic()
    response = requests.request(method, url, timeout=kwargs.pop('timeout', 30), **kwargs)
    _http_original(response, method, url, elapsed_ms=(time.monotonic() - started) * 1000)
    response.raise_for_status()
    return response.json()


def _compact_context(base: str, session_id: str) -> dict[str, Any]:
    # The synchronous request waits for the same frozen model-operation window.
    return _json('POST', base + '/api/compact', json={'session_id': session_id},
                 timeout=(30, _STREAM_READ_TIMEOUT_SECONDS))


def _compaction_outcome(response, before, after):
    shortened = (response.get('saved', 0) > 0
                 and after['model_message_count'] < before['model_message_count'])
    preserved = (before['canonical_history_sha256'] == after['canonical_history_sha256']
                 and before['accepted_answers'] == after['accepted_answers'])
    return shortened, preserved


def _http_original(response, method, url, *, elapsed_ms=None):
    """Preserve observed entity bytes before status/JSON errors discard them."""
    if _HTTP_ORIGINALS_ROOT is None:return
    directory = _HTTP_ORIGINALS_ROOT / 'http-originals'
    directory.mkdir(exist_ok=True)
    path = directory / (uuid.uuid4().hex + '.bin')
    raw = response.content
    path.write_bytes(raw)
    _record(_HTTP_ORIGINALS_ROOT / 'http-matrix.jsonl', {
        'action':'raw_http_response','method':method,'path':urlsplit(url).path,
        'status_code':response.status_code,'bytes':len(raw),
        'elapsed_ms': round(elapsed_ms, 3) if elapsed_ms is not None else None,
        'original':path.relative_to(_HTTP_ORIGINALS_ROOT).as_posix(),
        'sha256':'sha256:'+hashlib.sha256(raw).hexdigest()})


def _record(path: Path, payload: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
        stream.flush()


def _upload(base: str, path: Path, digest: str) -> dict[str, Any]:
    if _sha(path) != digest:
        raise RuntimeError(f"frozen fixture changed: {path.name}")
    with path.open("rb") as stream:
        ticket = _json("POST", base + "/api/upload",
                       files={"file": (path.name, stream, "text/csv")})
    if ticket.get("filename") != path.name or ticket.get("sha256") != digest:
        raise RuntimeError(f"upload ticket mismatch: {path.name}")
    return ticket


def _chat(base: str, route: str, body: dict[str, Any]) -> dict[str, Any]:
    started = time.monotonic()
    started_at = time.time()
    observations = []
    last_projection_sha = None
    active_turn = None
    with requests.post(base + route, json=body, stream=True,
                       timeout=(15, _STREAM_READ_TIMEOUT_SECONDS)) as response:
        try:response.raise_for_status()
        except requests.HTTPError:
            _http_original(response, 'POST', base + route)
            raise
        session_id = response.headers.get("X-Data-Agent-Session-Id") or body.get("session_id")
        if not session_id:
            raise RuntimeError("chat response omitted session id")
        print(json.dumps({"observation": "session_started", "session_id": session_id,
                          "url": f"{base}/?session_id={session_id}"}), flush=True)
        names: list[str] = []
        payloads: list[tuple[str, dict[str, Any]]] = []
        event = ""
        for raw in response.iter_lines(decode_unicode=True, chunk_size=1):
            line = raw.decode("utf-8") if isinstance(raw, bytes) else raw
            if not line:
                event = ""
            elif line.startswith("event:"):
                event = line[6:].strip()
                names.append(event)
            elif line.startswith("data:"):
                value = json.loads(line[5:])
                if event in {"turn_start", "turn_end", "suspended", "error"}:
                    payloads.append((event, value))
                observed_ms = round((time.monotonic() - started) * 1000, 3)
                if event in {"turn_start", "llm_call_start", "tool_call", "tool_result", "products_changed",
                             "text_delta", "suspended", "error", "turn_end"}:
                    observation = {"event": event, "observed_ms": observed_ms}
                    if event == "llm_call_start":
                        observation.update(purpose=value.get("purpose"), round=value.get("round"))
                    if event in {"tool_call", "tool_result"}:
                        observation.update(tool_call_id=value.get("tool_call_id"), tool=value.get("name"),
                                           duration_ms=value.get("duration_ms"))
                    observations.append(observation)
                    if (event in {"llm_call_start", "tool_call"} and active_turn
                            and value.get("turn_id") == active_turn
                            and not any(row["event"] == "public_process_event" for row in observations)):
                        observations.append({"event": "public_process_event", "observed_ms": observed_ms,
                                             "turn_id": active_turn, "kind": event, "surface": "http_sse"})
                if event == "turn_start":
                    active_turn = value.get("turn_id")
                if event == "products_changed":
                    print(json.dumps({"observation": event, "session_id": session_id,
                                      "observed_ms": observations[-1]["observed_ms"]}), flush=True)
                    # Keep each distinct current projection. Its usefulness to
                    # the original question is assessed from the saved body;
                    # the first nonempty product may be an incidental statistic.
                    projected = _json("GET", base + f"/api/sessions/{session_id}/analysis")
                    reply = projected.get("inflight_reply", {})
                    visible_at = round((time.monotonic() - started) * 1000, 3)
                    if reply.get("turn_id") == active_turn and reply.get("content"):
                        content = reply["content"].encode("utf-8")
                        content_sha = "sha256:" + hashlib.sha256(content).hexdigest()
                        if content_sha != last_projection_sha:
                            original = None
                            if _HTTP_ORIGINALS_ROOT is not None:
                                directory = _HTTP_ORIGINALS_ROOT / "http-originals"
                                directory.mkdir(exist_ok=True)
                                original = directory / (uuid.uuid4().hex + ".bin")
                                original.write_bytes(content)
                            observation = {"event":"verified_result_visible", "kind":"verified_inflight",
                                "observed_ms":visible_at,
                                "content_sha256":content_sha,
                                **({"original": original.relative_to(_HTTP_ORIGINALS_ROOT).as_posix()}
                                   if original is not None else {})}
                            observations.append(observation)
                            last_projection_sha = content_sha
                            print(json.dumps({"session_id":session_id, **observation}), flush=True)
                if (event == "turn_end" and value.get("status") == "completed"
                        and value.get("turn_id") == active_turn and value.get("reply_content")):
                    observation = {"event":"verified_result_visible", "kind":"formal_reply",
                        "observed_ms":observed_ms,
                        "content_sha256":"sha256:"+hashlib.sha256(value["reply_content"].encode("utf-8")).hexdigest()}
                    observations.append(observation)
    terminals = [value for name, value in payloads if name == "turn_end"]
    if names.count("turn_start") != 1 or names.count("turn_end") != 1 or len(terminals) != 1:
        raise RuntimeError(f"SSE terminal integrity failure: {session_id}")
    starts = [value for name,value in payloads if name == "turn_start"]
    if (len(starts) != 1 or not starts[0].get("turn_id")
            or terminals[0].get("turn_id") != starts[0]["turn_id"]
            or starts[0].get("session_id") != session_id or terminals[0].get("session_id") != session_id):
        raise RuntimeError(f"SSE session/turn identity mismatch: {session_id}")
    durable = _json("GET", base + f"/api/sessions/{session_id}/run-state")
    if durable.get("status") != terminals[0].get("status") or durable.get("turn_id") != terminals[0]["turn_id"]:
        raise RuntimeError(f"SSE and durable status disagree: {session_id}")
    if durable.get("session_id",session_id)!=session_id:
        raise RuntimeError(f"durable session identity mismatch: {session_id}")
    if terminals[0].get("status") not in {"completed","suspended","failed","cancelled"}:
        raise RuntimeError(f"SSE terminal status is invalid: {session_id}")
    return {
        "session_id": session_id, "events": names, "client_observations": observations,
        "client_started_at": started_at,
        "terminal_elapsed_ms": next(row["observed_ms"] for row in observations if row["event"] == "turn_end"),
        "terminal": terminals[0].get("status"), "run_state": durable,
        "turn_id":terminals[0]["turn_id"],"terminal_payload":terminals[0],
        "suspended": next((value for name, value in payloads if name == "suspended"), None),
    }



def _snapshot(base: str, run_dir: Path, session_id: str) -> dict[str, Any]:
    """Keep app projections with their existing owned immutable answer files."""
    session = _json("GET", base + f"/api/sessions/{session_id}")
    _record(run_dir / "http-matrix.jsonl", {"action":"raw_session_response","session_id":session_id,"session":session})
    analysis = _json("GET", base + f"/api/sessions/{session_id}/analysis")
    _record(run_dir / "http-matrix.jsonl", {"action":"raw_publication_response", "session_id":session_id,
        "session":session, "analysis":analysis})
    directory = (run_dir / "sessions" / session_id).resolve()
    if (directory.parent != (run_dir / "sessions").resolve() or directory.name != session_id
            or (run_dir / "sessions" / session_id).is_symlink()):
        raise RuntimeError("session path escaped batch isolation")
    # Test-owned originals stay in the isolated evidence directory; the public
    # progress API must not disclose the entire host state to supply an oracle.
    state_path=directory/'analysis_state.json'
    if state_path.is_symlink() or state_path.resolve().parent!=directory:
        raise RuntimeError('analysis state escaped batch isolation')
    state_raw=state_path.read_bytes()
    originals=run_dir/'http-originals'
    if originals.is_symlink() or originals.resolve().parent!=run_dir.resolve():
        raise RuntimeError('analysis original escaped batch isolation')
    originals.mkdir(exist_ok=True)
    original=originals/(uuid.uuid4().hex+'.bin')
    original.write_bytes(state_raw)
    state_sha='sha256:'+hashlib.sha256(state_raw).hexdigest()
    _record(run_dir/'http-matrix.jsonl',{'action':'private_analysis_original','session_id':session_id,
        'original':original.relative_to(run_dir).as_posix(),'sha256':state_sha,'bytes':len(state_raw)})
    state=json.loads(state_raw)
    for payload in (session, state):
        if payload.get("session_id",session_id) != session_id:
            raise RuntimeError("API response belongs to another session")
    answers, files, projection_errors = {}, {}, []
    for ref in state.get("accepted_answers", []):
        path = (directory / ref["path"]).resolve()
        if not path.is_relative_to(directory) or _sha(path) != ref["sha256"]:
            raise RuntimeError("accepted answer file identity mismatch")
        answer = json.loads(path.read_text(encoding="utf-8"))
        body_sha = "sha256:" + hashlib.sha256(answer["body"].encode("utf-8")).hexdigest()
        from data_agent.agent.publication.contracts import SCHEMA
        if (answer.get("schema") != SCHEMA or answer.get("session_id") != session_id
                or answer["answer_id"] != ref["answer_id"] or body_sha != ref["content_sha256"]
                or answer["content_sha256"] != body_sha or answer["snapshot_digest"] != ref["snapshot_digest"]):
            raise RuntimeError("accepted answer binding mismatch")
        matching = [m for m in session.get("messages", []) if m.get("answer_id") == answer["answer_id"]]
        if any(m.get("answer_ref",ref)!=ref for m in matching):
            raise RuntimeError("public answer reference identity conflict")
        if len(matching) != 1 or matching[0].get("content") != answer["body"] or matching[0].get("answer_sha256") != body_sha:
            projection_errors.append(answer["answer_id"])
        answers[answer["answer_id"]] = answer
        files[ref["path"]] = ref["sha256"]
        for artifact in answer["artifact_refs"]:
            target = (directory / artifact["path"]).resolve()
            if not target.is_relative_to(directory) or _sha(target) != artifact["sha256"]:
                raise RuntimeError("answer artifact identity mismatch")
            files[artifact["path"]] = artifact["sha256"]
    from data_agent.agent.compact import model_context_messages
    from data_agent.session.history import load_canonical_history, load_model_context
    canonical = load_canonical_history(directory.name, sessions_root=directory.parent)
    canonical_count = canonical.message_count
    model_count = len(model_context_messages(canonical.messages,
        load_model_context(directory.name, sessions_root=directory.parent)))
    archives = [m["canonical_transcript"] for m in canonical.messages if m.get("canonical_transcript")]
    checked = set()
    while archives:
        ref = archives.pop()
        name = ref["filename"]
        path = (directory / "transcripts" / name).resolve()
        if Path(name).name != name or path.parent != directory / "transcripts" or _sha(path) != ref["sha256"]:
            raise RuntimeError("canonical archive identity mismatch")
        identity = (name,ref["sha256"])
        if identity in checked:continue
        if len(checked)>=32:raise RuntimeError("canonical archive budget exceeded")
        checked.add(identity)
        files["transcripts/"+name]=ref["sha256"]
        archives.extend(m["canonical_transcript"] for m in (json.loads(line) for line in path.read_text("utf-8").splitlines()) if m.get("canonical_transcript"))
    if any(m.get("answer_id") and m["answer_id"] not in answers for m in session.get("messages",[])):
        raise RuntimeError("public projection contains an unowned answer identity")
    if projection_errors:
        raise ScenarioFailure("scenario_integrity_failure", "public projection differs from accepted answer: " + ",".join(projection_errors))
    from data_agent.session.workspace import persisted_receipt_identity_matches
    source_checks = []
    sources = [answer['source_snapshot'].get('data_identities', {}) for answer in answers.values()]
    sources.extend(req.get('source_data_identities', {}) for req in state.get('answer_requirements', [])
                   if req.get('request_root') and req.get('lifecycle_status') == 'active')
    for identities in sources:
        for name, identity in identities.items():
            row = {'dataset':name,'identity':identity}
            if any(all(old.get(k)==v for k,v in row.items()) for old in source_checks):
                continue
            source_checks.append({**row, 'current':persisted_receipt_identity_matches(
                session_id, name, identity, sessions_root=run_dir/'sessions')})
    active_card = session.get('active_confirmation') or {}
    card_binding = None
    if active_card.get('confirmation_id'):
        from data_agent.agent.confirmation.store import ConfirmationStore
        store = ConfirmationStore(run_dir / 'sessions', session_id).read_only()
        if store.integrity_status != 'ok':
            raise RuntimeError('confirmation ledger integrity conflict')
        record = store.records.get(active_card['confirmation_id'])
        if record is not None:
            card_binding = {key: value for key, value in record.to_dict().items() if key in
                            ('confirmation_id', 'session_id', 'status', 'version', 'data_version', 'resolution_params')}
    formula_results = {}
    for receipt in state.get("tool_receipts", []):
        if receipt["tool_name"] != "transform_data" or receipt["arguments"].get("name") != "m06_promo":
            continue
        detail = receipt["detail_ref"]
        path = (directory / detail["path"]).resolve()
        if path.parent != directory / "tool_outputs" or receipt["session_id"] != session_id:
            raise RuntimeError("formula receipt outside the owning session")
        raw = path.read_bytes()
        if "sha256:" + hashlib.sha256(raw).hexdigest() != detail["sha256"] or detail["sha256"] != receipt["result_sha256"]:
            raise RuntimeError("formula receipt bytes changed")
        files[detail["path"]] = detail["sha256"]
        formula_results[receipt["id"]] = json.loads(raw).get("measurement_records", [])
    return {"session":session,"analysis":analysis,"analysis_state":state,
            "analysis_state_sha256":state_sha,"analysis_state_original":original.relative_to(run_dir).as_posix(),"accepted_answers":answers,'source_identity_checks':source_checks,
            "owned_file_digests":files,"canonical_message_count":canonical_count,
            "canonical_history_sha256":canonical.sha256,"model_message_count":model_count,"formula_results":formula_results,
            "active_card_binding":card_binding}


def _check_turn_publication(result: dict, snapshot: dict, missing_dataset: str | None = None, *,
                             scenario: str = "", turn: int = 0, contract: dict | None = None,
                             confirmation_id=None, uploads=(), before_resume=None, previous=None) -> dict | None:
    """Assess the owned current reply; SSE and publication turn IDs differ."""
    if result["terminal"] != "completed":
        return
    terminal = result["terminal_payload"]
    reply_id = terminal.get("reply_id")
    if not isinstance(reply_id, str) or not reply_id:
        raise RuntimeError("completed SSE lacks a current reply identity")
    # Tool-call assistant messages legitimately share their reply group ID.
    messages = [m for m in snapshot["session"].get("messages", []) if m.get("reply_id") == reply_id and m.get("answer_id")]
    if len(messages) != 1:
        raise RuntimeError("current reply ownership is uncertain")
    message = messages[0]
    answer = snapshot["accepted_answers"].get(message.get("answer_id"))
    if answer is None:
        raise RuntimeError("current reply has no owned accepted answer")
    if terminal.get("reply_content") != answer["body"]:
        raise ScenarioFailure("scenario_integrity_failure", "current SSE reply differs from its owned original")
    failed = [r["id"] for r in answer["source_snapshot"]["requirements"]
              if not r["withdrawn"] and (r.get("gap") or {}).get("status") == "failed"]
    outcomes = answer.get('requirement_outcomes')
    if not isinstance(outcomes,list) or {o['requirement_id'] for o in outcomes} != {
            r['id'] for r in answer['source_snapshot']['requirements']}:
        raise RuntimeError('current accepted answer lacks complete owned business outcomes')
    unfinished = [o['requirement_id'] for o in outcomes if o['status'] not in {'answered','withdrawn'}]
    # The host's own outcomes say whether its own duties closed. They cannot say
    # whether the answer is business-correct - that is the independent oracle's
    # job, from the contract's pre-frozen numbers.
    from scripts.testing.business_oracle import scenario_verdict
    independent = (scenario_verdict(scenario, turn, answer['body'], contract, answer=answer, previous=previous, snapshot=snapshot)
                   if contract is not None and scenario else {'status': 'unassessed', 'checks': []})
    if scenario == "M06" and turn == 3 and independent["status"] == "passed":
        from scripts.testing.business_oracle import check_formula_delivery
        check_formula_delivery(independent, answer, snapshot, result, uploads, confirmation_id, before_resume)
    if uploads and independent['status'] == 'passed':
        actual = {o.get('file_sha256') for row in snapshot.get('source_identity_checks', []) if row['current']
                  for o in row['identity'].get('source_origins', []) if o.get('session_id') == result.get('session_id')}
        missing = [ticket['filename'] for ticket in uploads if ticket['sha256'] not in actual]
        if missing:
            independent.update(status='failed', failed_checks=['missing current upload: '+name for name in missing])
    assessment = {'status': 'failed' if unfinished or failed else 'passed', 'unfinished': unfinished,
                  'host_execution_failures': failed, 'answer_id': message['answer_id'],
                  'reply_id': reply_id, 'body': answer['body'], 'technical_terminal': result['terminal'],
                  'durable_terminal_at': result.get('run_state', {}).get('updated_at'),
                  'independent_business': independent}
    # The host's own outcomes cannot award business correctness. A verdict that
    # says the delivered numbers are wrong overrides a host "passed", and an
    # unassessed turn never becomes a pass by default.
    if independent['status'] == 'failed':
        assessment.update(status='failed', failure='independent_business',
                          failed_checks=list(independent.get('failed_checks') or ()))
    elif independent['status'] != 'passed' and assessment['status'] == 'passed':
        assessment.update(status='pending_independent',
                          failure='independent_business_unassessed')
    if missing_dataset is None:
        return assessment
    # The frozen missing-table question requests a disclosure and one action.
    # The underlying analysis must remain partial even when its answer passes.
    host = answer['source_snapshot']
    active = [row for row in host['requirements'] if not row['withdrawn']]
    body = answer['body'].replace('\\_', '_')
    prescribed_gap = (
        len(active) == 1 and active[0].get('request_root') and not failed
        and [(row['requirement_id'], row['status']) for row in outcomes] == [(active[0]['id'], 'partial')]
        and active[0].get('gap_context') == {
            'code': 'dataset_missing', 'datasets': [missing_dataset], 'next_step': 'upload_dataset'}
        and not any(host.get(key) for key in ('claims', 'artifacts', 'effects'))
        and body.count('下一步：') == 1 and body.count('请上传') == 1
        and f'请上传 {missing_dataset}' in body
    )
    assessment.update(status='pending_independent' if prescribed_gap else 'failed',
                      expected_gap='verified' if prescribed_gap else 'not_verified')
    if independent['status'] == 'failed':
        assessment.update(status='failed', failure='independent_business',
                          failed_checks=list(independent.get('failed_checks') or ()))
    return assessment


def _dependency_problem(dependencies, snapshot, observed, *, selected=False):
    """Frozen object prerequisites, independent of prose and previous scores."""
    state = snapshot.get('analysis_state', snapshot.get('analysis', {}).get('state', {}))
    requirements = {r['id']: r for r in state.get('answer_requirements', [])}
    for dependency in dependencies:
        kind = dependency['kind']
        if kind in {'accepted_answer', 'confirmation'}:
            prior = observed.get(dependency['turn'], {})
            answer = snapshot.get('accepted_answers', {}).get(prior.get('answer_id'))
            if answer is None:
                return 'missing exact accepted baseline for turn ' + str(dependency['turn'])
            if dependency.get('current_sources', True):
                checks = snapshot.get('source_identity_checks')
                if checks is not None and any(not any(row['dataset']==name and row['identity']==identity and row['current']
                        for row in checks) for name,identity in answer['source_snapshot'].get('data_identities', {}).items()):
                    return 'baseline input or derived product version is no longer current'
                for req in answer['source_snapshot']['requirements']:
                    if req.get('withdrawn'):
                        continue
                    current = requirements.get(req['id'])
                    if current is None or current.get('lifecycle_status') != 'active':
                        return 'baseline original owner is unavailable or withdrawn'
                    if current.get('source_binding', {}).get('stale_source_dependencies'):
                        return 'baseline business still has stale derived dependencies'
                    if req.get('answer_style') or req.get('answer_constraint'):
                        continue
                    inputs = req.get('business_context', {}).get('source_data_identities',
                        answer['source_snapshot'].get('data_identities', {}))
                    if any(current.get('source_data_identities', {}).get(n) != identity for n,identity in inputs.items()):
                        return 'baseline source version no longer matches its original owner'
            if kind == 'confirmation':
                cid = prior.get('confirmation_id')
                if not cid or not any(r['confirmation_id'] == cid and r['status'] == 'resolved'
                                      for r in answer['source_snapshot'].get('confirmation_refs', [])):
                    return 'missing exact resolved confirmation prerequisite'
            count = dependency.get('charts', 0)
            if count and len([a for a in answer.get('artifact_refs', []) if a.get('type') == 'chart']) < count:
                return 'missing original chart identities for preservation action'
        elif kind == 'business':
            roots = [r for r in requirements.values() if r.get('request_root') and r.get('lifecycle_status') == 'active'
                     and r.get('business_requirement_id') == r['id']
                     and set(dependency['sources']).issubset(r.get('business_scope', {}).get('datasets', []))]
            if len(roots) != 1:
                return 'missing unique original business/source prerequisite'
            if selected:
                root = roots[0]
                for dataset in dependency['sources']:
                    identity = root.get('source_data_identities', {}).get(dataset, {})
                    upload = root.get('request_upload_sources', {}).get(dataset, {})
                    if (not upload.get('identity', {}).get('source_origins')
                            or upload['identity']['source_origins'] != identity.get('source_origins')
                            or not any(row['dataset'] == dataset and row['identity'] == identity and row['current']
                                       for row in snapshot.get('source_identity_checks', []))):
                        return 'original uploaded source missing or no longer current: ' + dataset
            if dependency.get('hypotheses') and not any(h.get('business_requirement_id') == roots[0]['id']
                    and h.get('dataset') in dependency['sources'] for h in state.get('hypothesis_sets', [])):
                return 'missing original candidate audit prerequisite'
        else:
            raise RuntimeError('unknown frozen dependency kind')
    return None




def _original_cost_choice(result, snapshot, frozen_action, request):
    """Bind the suspended public option to this original request before resuming it."""
    card = result.get('suspended') or {}
    public = snapshot['session'].get('active_confirmation') or {}
    record = snapshot.get('active_card_binding') or {}
    if (not card.get('confirmation_id') or public.get('status') != 'suspended'
            or record.get('status') != 'suspended' or record.get('session_id') != result['session_id']
            or any(card.get(k) != public.get(k) for k in ('confirmation_id','version','options','question'))
            or any(record.get(k) != card.get(k) for k in ('confirmation_id','version'))):
        return None
    choice = _choice(card, frozen_action)
    if choice is None:
        return None
    mapping = record.get('resolution_params', {}).get('measurement_mapping', {})
    dataset = json.loads(choice)['dataset']
    if _choice(card, {**frozen_action, 'cost_columns': ['coupon_cost']}) is None:
        return None
    messages = [m for m in snapshot['session']['messages'] if m.get('role') == 'user']
    if (not messages or messages[-1].get('content') != request['message']
            or not mapping.get('source_message_ref') or mapping['source_message_ref'] != messages[-1].get('request_id')
            or mapping.get('exact_span') != '账面净收益' or mapping.get('dataset') != dataset
            or mapping.get('column') != frozen_action['effect_column']):
        return None
    for row in snapshot.get('source_identity_checks', []):
        ident = row['identity']
        if (row['dataset'] == dataset and row['current'] and record.get('data_version') == ident.get('version_id')
                and any(origin.get('session_id') == result['session_id'] and origin.get('file_sha256') == ticket['sha256']
                        for origin in ident.get('source_origins', []) for ticket in request.get('uploads', [])
                        if ticket['filename'] == 'M06-promo.csv')):
            return choice
    return None


def _choice(suspension: dict[str, Any], frozen_action: str | dict) -> str | None:
    """Select one frozen stable option value, without parsing visible prose."""
    if isinstance(frozen_action, dict):
        if frozen_action.get("kind") == "free_text":
            return frozen_action["response"] if (suspension.get("allow_free_text") is True
                and suspension.get("confirmation_type") in frozen_action["types"]) else None
        if frozen_action.get("kind") != "metric_scope_formula" or suspension.get("confirmation_type") != "metric_definition":
            return None
        matches = []
        for option in suspension.get("options", []):
            value = option.get("value")
            try: formula = json.loads(value)
            except (ValueError, TypeError): continue
            if (isinstance(formula, dict) and set(formula) == {"schema_version", "dataset", "effect_column", "cost_columns"}
                    and formula.get("schema_version") == "metric_scope_formula.v1"
                    and formula.get("dataset") in frozen_action["datasets"]
                    and formula.get("effect_column") == frozen_action["effect_column"]
                    and isinstance(formula.get("cost_columns"), list)
                    and all(isinstance(c,str) for c in formula["cost_columns"])
                    and len(formula["cost_columns"]) == len(set(formula["cost_columns"]))
                    and sorted(formula["cost_columns"]) == sorted(frozen_action["cost_columns"])):
                matches.append(value)
        return matches[0] if len(matches) == 1 else None
    selected = re.fullmatch(r"select_value ([A-Za-z0-9_.:-]{1,80})", frozen_action)
    options = suspension.get("options")
    if selected is None or not isinstance(options, list) or len(options) < 2:
        return None
    labels = [item.get("label") for item in options if isinstance(item, dict)]
    if len(labels) != len(options) or len(labels) != len(set(labels)):
        return None
    values = [item.get("value") or item.get("label") for item in options]
    if len(values) != len(set(values)):
        return None
    matches = [item for item in options if item.get("value") == selected.group(1)]
    if len(matches) != 1:
        return None
    return selected.group(1)


def _closed_stream_proofs(events, run_dir):
    owners = {}
    starts = {r.get("call_number"):r for r in events if r.get("event") == "started"}
    for row in events:
        if row.get("event") != "stream_failed" or row.get("recoverable") is not True: continue
        number = row.get("call_number"); start = starts.get(number, {})
        if (run_dir is None or not row.get("session_id") or row.get("session_id") != start.get("session_id")
                or row.get("reader_unwound") is not True or row.get("stream_closed") is not True
                or row.get("transport_closed") is not True or row.get("response_complete") is not False
                or type(row.get("received_chunks")) is not int):
            raise RuntimeError("Closed stream isolation lacks owner/transport proof")
        root = Path(run_dir).resolve()
        for record, kind in ((start,"request"),(row,"response")):
            name = f"provider-requests/{number:04d}-{kind}.json"
            path = root / name
            if (record.get(kind+"_path") != name or path.is_symlink()
                    or not path.resolve().is_relative_to(root) or _sha(path) != record.get(kind+"_sha256")):
                raise RuntimeError("Closed stream original SHA/path mismatch")
        chunks = json.loads((root / row["response_path"]).read_text("utf-8"))
        if not isinstance(chunks,list) or len(chunks) != row["received_chunks"]:
            raise RuntimeError("Closed stream original chunks mismatch")
        owners[number] = row["session_id"]
    return owners


def _current_failure_owners(ledger, new_failures, session_id):
    owners = ledger.get("closed_stream_sessions", {})
    if any(number in owners and owners[number] != session_id for number in new_failures):
        raise RuntimeError("Closed stream failure belongs to another session")


def _ledger_state(base: str, cap: int, run_dir: Path | None = None, *, scenario_caps=None) -> dict[str, Any]:
    response = requests.get(base + "/p08-ledger", timeout=30)
    response.raise_for_status()
    events = [json.loads(line) for line in response.text.splitlines() if line.strip()]
    started = [item.get("call_number") for item in events if item.get("event") == "started"]
    dispatched = [item.get("call_number") for item in events if item.get("event") == "dispatched"]
    stream_owners = _closed_stream_proofs(events, run_dir)
    failed = [item.get("call_number") for item in events if item.get("event") in {"failed","stream_failed"}]
    closed = [item["call_number"] for item in events if item.get("event") == "failed"
              and item.get("transport_closed") is True and item.get("recoverable") is True] + list(stream_owners)
    resolved_deadlines = {item["call_number"] for item in events if item.get("event") == "failed"
                          and item.get("deadline_resolved") is True and item.get("call_number") in closed}
    settled = [item.get("call_number") for item in events
               if item.get("event") in {"completed", "stream_exhausted"}]
    interrupted = [item for item in events if item.get("event") in {"stream_failed", "stream_closed"} and item.get("call_number") not in stream_owners
        or item.get("event") == "gate_fault" and not (
            item.get("reason") == "host_deadline_exceeded" and item.get("call_numbers")
            and set(item["call_numbers"]).issubset(resolved_deadlines))]
    denied = [item for item in events if item.get("event") == "denied"]
    scenario_counts, reached = scenario_ledger(events, scenario_caps or {})
    if (len(started) > cap or started != list(range(1, len(started) + 1))
            or sorted(dispatched) != sorted(settled + list(stream_owners)) or sorted(settled + closed) != started
            or sorted(failed) != sorted(closed) or denied or interrupted):
        raise RuntimeError("Provider ledger has a missing, failed, denied or excess call")
    return {"started": len(started), "dispatched": len(dispatched),
            "completed": len(settled), "failed": len(failed), "denied": len(denied),
            **({'scenario_cap_reached': reached, 'scenario_counts': scenario_counts} if scenario_counts else {}),
            **({"closed_failure_calls": closed} if closed else {}),
            **({"closed_stream_sessions": stream_owners} if stream_owners else {})}


def _dispatch_request(spec, number, prompt, session_id, resolve_upload):
    stages = [row for row in spec.get("upload_stages", []) if row["before_prompt"] == number]
    if len(stages) > 1:
        raise RuntimeError("duplicate frozen upload stage")
    names = (stages[0]["fixtures"] if stages else
             spec["fixtures"] if number == 1 and "upload_stages" not in spec else [])
    body = {"message": prompt}
    if session_id:
        body["session_id"] = session_id
    if names:
        body["uploads"] = [resolve_upload(name) for name in names]
    return body


def dispatch_preview(freeze):
    """Construct the same requests as the HTTP loop up to ticket/session allocation."""
    rows = []
    for scenario in freeze["execution_scope"]:
        spec = freeze["scenario_inputs"][scenario]
        session = None
        for number, prompt in original_turns(spec):
            body = _dispatch_request(spec, number, prompt, session, lambda name: {
                "filename": name, "sha256": freeze["fixtures"][name]})
            rows.append({"scenario": scenario, "turn": number, "request": body,
                         "confirmation": spec.get("confirmations", {}).get(str(number)),
                         "dependencies": spec.get("dependencies", {}).get(str(number), [])})
            session = "same-session:" + scenario
    return {"requests": rows, "provider_starts": 0}


def _preflight(root: Path, run_dir: Path, base: str) -> dict[str, Any]:
    freeze = json.loads((run_dir / "freeze.json").read_text(encoding="utf-8"))
    if freeze.get("source_commit") != subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True).strip():
        raise RuntimeError("frozen HEAD changed")
    if freeze.get("http_driver_digest") != _sha(Path(__file__).resolve()):
        raise RuntimeError("frozen HTTP driver changed")
    if freeze.get("operator_protocol", {}).get("control_route") != "combined_http_api_browser":
        raise RuntimeError("wrong frozen control route")
    if (freeze["operator_protocol"]["control_route"]=="combined_http_api_browser"
            and freeze["operator_protocol"].get("visual_checkpoint")!="closed_ledger_stdin_v2"):
        raise RuntimeError("combined route lacks frozen visual checkpoint protocol")
    import importlib.util
    spec = importlib.util.spec_from_file_location("p08_frozen_launcher", Path(__file__).with_name("run_p08_real_matrix.py"))
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    diagnostic = freeze.get("batch_kind") == "diagnostic"
    if diagnostic:
        caps = freeze.get('scenario_call_caps')
        try:
            selection = freeze.get('turn_selection')
            if selection is None:
                expected_caps = launcher.diagnostic_call_caps(freeze.get('diagnostic_selection'), caps, freeze.get('call_cap'))
            else:
                _, expected_caps = launcher._selection_scope(None, selection, caps or None, freeze['call_cap'])
        except SystemExit as exc:
            raise RuntimeError('invalid frozen diagnostic physical budgets') from exc
        if caps != expected_caps or freeze.get('diagnostic_identity') != launcher._diagnostic_identity(root):
            raise RuntimeError("diagnostic candidate/budget changed")
        snapshot = freeze.get("source_snapshot", {})
        archive = (root / snapshot.get("path", "")).resolve()
        if not archive.is_relative_to(run_dir) or _sha(archive) != snapshot.get("sha256"):
            raise RuntimeError("diagnostic source snapshot changed")
        if any(not (root / name).is_file() or _sha(root / name) != sha for name, sha in snapshot.get("files", {}).items()):
            raise RuntimeError("diagnostic complete candidate changed")
    else:
        launcher._require_clean_source(root)
    if freeze.get("source_inventory") != launcher._source_inventory(root) or freeze.get("runtime_environment") != launcher._runtime_environment():
        raise RuntimeError("frozen source/runtime changed before HTTP controls")
    scope = freeze.get("execution_scope", freeze.get("matrix"))
    expected_scope = ([s for s in freeze["matrix"] if s in freeze.get("diagnostic_selection", {})] if diagnostic else freeze.get("matrix"))
    if freeze.get("turn_selection") is not None:
        expected_scope, _ = launcher._selection_scope(None, freeze["turn_selection"], None, freeze["call_cap"])
        expected = launcher._frozen_matrix_contract(root, freeze["operator_protocol"]["service_port"],
                                                   turn_selection=freeze["turn_selection"])
        if any(freeze.get(key) != value for key, value in expected.items()):
            raise RuntimeError("selected inputs differ from frozen original matrix")
    if (scope != expected_scope or not scope or not diagnostic and scope != ["M01","M02","M03","M04","M05","M06"]):
        raise RuntimeError("invalid frozen scenario scope")
    if not diagnostic and scope == ["M06"] and (freeze.get("supplement_of") or {}).get("scenario") != "M06":
        raise RuntimeError("M06-only scope lacks a bound supplement")
    if base != f"http://127.0.0.1:{freeze['operator_protocol']['service_port']}":
        raise RuntimeError("base URL differs from frozen port")
    if _json("GET", base + "/p08-freeze") != freeze:
        raise RuntimeError("served freeze differs from local freeze")
    if (run_dir / "provider-calls.jsonl").exists() or any((run_dir / "sessions").iterdir()):
        raise RuntimeError("Provider ledger or sessions already used")
    if (run_dir / "http-matrix.jsonl").exists():
        raise RuntimeError("HTTP batch evidence already exists")
    for name, digest in freeze["fixtures"].items():
        if _sha(run_dir / "fixtures" / name) != digest:
            raise RuntimeError(f"frozen fixture changed: {name}")
    return freeze


def _visual_checkpoint(base: str, freeze: dict, evidence: Path, scenario: str, session_id: str | None,
                       checkpoint: str = "scenario_end") -> dict | None:
    protocol=freeze.get("operator_protocol",{})
    if protocol.get("control_route") != "combined_http_api_browser":return
    if protocol.get("visual_checkpoint") != "closed_ledger_stdin_v2":
        raise RuntimeError("combined route lacks frozen visual checkpoint protocol")
    ledger = _ledger_state(base, freeze['call_cap'], evidence.parent, scenario_caps=freeze.get('scenario_call_caps'))
    _record(evidence,{"scenario":scenario,"session_id":session_id,"checkpoint":checkpoint,"action":"visual_checkpoint_ready","provider_calls":ledger})
    print(json.dumps({"visual_checkpoint":scenario,"session_id":session_id,"checkpoint":checkpoint,"url":f"{base}/?session_id={session_id}"}),flush=True)
    # Same process and ledger; no replay, restart or Provider dispatch occurs here.
    try:
        reply=json.loads(input())
    except EOFError as exc:
        raise RuntimeError('visual checkpoint requires a retained interactive stdin; start the driver in a PTY') from exc
    if (set(reply)!={"scenario","session_id","checkpoint","visual_status","evidence_path","evidence_sha256"}
            or reply["scenario"]!=scenario or reply["session_id"]!=session_id
            or reply["checkpoint"]!=checkpoint
            or reply["visual_status"] not in {"passed","failed","unassessed"}):
        raise RuntimeError("visual checkpoint identity is invalid")
    path=(evidence.parent / reply["evidence_path"]).resolve()
    if not path.is_relative_to(evidence.parent.resolve()) or _sha(path)!=reply["evidence_sha256"]:
        raise RuntimeError("visual checkpoint evidence identity mismatch")
    receipt=json.loads(path.read_text("utf-8"))
    if any(receipt.get(k)!=reply[k] for k in ("scenario","session_id","checkpoint")) or receipt.get("status")!=reply["visual_status"]:
        raise RuntimeError("visual receipt differs from its checkpoint identity")
    checks=receipt.get("checks",{})
    if not isinstance(checks,dict):
        raise RuntimeError("visual receipt checks must be an object")
    if receipt["status"]=="passed":
        from scripts.testing.p08_scenario_audit import verify_visual_evidence
        rows = [json.loads(line) for line in evidence.read_bytes().splitlines()]
        try:
            verify_visual_evidence(evidence.parent, receipt, protocol, rows)
        except (KeyError, TypeError, ValueError, OSError) as exc:
            raise RuntimeError(str(exc)) from exc
    _record(evidence,{"scenario":scenario,"session_id":session_id,"action":"visual_checkpoint_result",**reply})
    return receipt


def _offline_original_scenario(root, base, run_dir, scenario, candidate_path):
    """Current local matrix through the existing HTTP/SSE driver and SDK authors.

    The Provider launcher/ledger and natural acceptance route are unchanged.
    Each request retains its original prompt, upload and confirmation identity.
    """
    global _HTTP_ORIGINALS_ROOT
    destination = urlsplit(base)
    if (destination.scheme != 'http' or destination.hostname != '127.0.0.1'
            or destination.username or destination.password or destination.path
            or destination.query or destination.fragment or destination.port is None
            or not run_dir.is_relative_to(root/'tmp')):
        raise RuntimeError('offline original requires an owned tmp directory and loopback HTTP server')
    candidate = json.loads(candidate_path.read_bytes())
    official = "source_inventory" in candidate
    if official:
        from scripts.testing.run_p08_real_matrix import rehearsal_scenario
        spec = rehearsal_scenario(root, candidate, scenario)
        candidate_digest = _sha(candidate_path)
        files = candidate["source_inventory"]
        inputs = candidate["fixtures"]
    else:
        if candidate.get("turn_selection"):
            raise RuntimeError("selected originals require the official launcher freeze.json")
        files = {key: "sha256:" + value for key, value in candidate["files"].items()}
        inputs = {key: "sha256:" + value for key, value in candidate["original_inputs"].items()}
        spec = json.loads((root/"scripts/testing/p08_real_matrix_contract.json").read_bytes())["scenario_inputs"][scenario]
        if [hashlib.sha256(p.encode()).hexdigest() for p in spec["prompts"]] != candidate["prompts"][scenario]:
            raise RuntimeError("original prompts differ")
    def current_candidate():
        if official and _sha(candidate_path) != candidate_digest:
            raise RuntimeError("frozen local candidate changed")
        for name, expected in files.items():
            if _sha(root/name) != expected:
                raise RuntimeError('local candidate drift: '+name)
    current_candidate()
    health = _json('GET', base+'/__p7__/health')
    if (health.get('provider_enabled') is not False or health.get('matrix_scenario') != scenario
            or Path(health['run_dir']).resolve() != run_dir
            or Path(health['data_root']).resolve() != run_dir
            or Path(health['source']['agent_loop']).resolve() != root/'src/data_agent/agent/loop.py'):
        raise RuntimeError('local matrix server identity differs from candidate')
    if official and health.get("matrix_freeze") != {
            "sha256": candidate_digest, "original_turns": [number for number, _ in original_turns(spec)]}:
        raise RuntimeError("fixed browser and HTTP driver have different frozen originals")
    if (run_dir/'result.json').exists() or (run_dir/'qualification.jsonl').exists():
        raise RuntimeError('local matrix requires a fresh run identity')
    fixtures = run_dir/'original-inputs'
    if {p.name: _sha(p) for p in fixtures.glob('*.csv')} != inputs:
        raise RuntimeError('original thirteen CSV identities differ')
    _HTTP_ORIGINALS_ROOT = run_dir
    sid = None
    journal = run_dir/'qualification.jsonl'
    selected = candidate.get('turn_selection')
    scores, prior_files, completed = [], {}, {}
    for number, prompt in original_turns(spec):
        current_candidate()
        if selected:
            prior = {row['turn']: row for row in scores}
            issue = _dependency_problem(spec.get('dependencies', {}).get(str(number), []),
                                        completed.get(number - 1, {}), prior, selected=True)
            if issue:
                raise RuntimeError(f'original turn {number} blocked: {issue}')
        body = _dispatch_request(spec, number, prompt, sid, lambda name:
            _upload(base, fixtures/name, inputs[name]))
        result = _chat(base, '/api/chat', body)
        if sid is not None and sid != result['session_id']:
            raise RuntimeError('offline follow-up changed session')
        sid = result['session_id']
        snapshot = _snapshot(base, run_dir, sid)
        _record(journal, {'turn':number,'request':body,'result':result,'snapshot':snapshot})
        selection = spec.get('confirmations', {}).get(str(number))
        before_resume = snapshot if selection else None
        if selection:
            if result['terminal'] != 'suspended':raise RuntimeError('original confirmation missing')
            card = result['suspended']
            chosen = (_original_cost_choice(result, snapshot, selection, body)
                      if selected and scenario == 'M06' and number == 3 else _choice(card, selection))
            if chosen is None:raise RuntimeError('original confirmation choice unavailable')
            _json('GET', base+'/api/sessions/'+sid)
            resume = {'session_id':sid,'confirmation_id':card['confirmation_id'],
                      'expected_version':card['version'],'idempotency_key':sid+'-'+str(number),
                      'user_response':chosen}
            result = _chat(base, '/api/chat/resume', resume)
            snapshot = _snapshot(base, run_dir, sid)
            _record(journal, {'turn':number,'action':'http_confirmation_resume',
                              'request':resume,'result':result,'snapshot':snapshot})
        if result['terminal'] != 'completed':raise RuntimeError('original turn did not complete')
        score = _check_turn_publication(result, snapshot, 'missing_orders' if scenario=='M06' and number==1 else None,
                    scenario=scenario, turn=number,
                    contract={'scenario_inputs': {scenario: spec}}, uploads=body.get('uploads', []),
                    confirmation_id=card['confirmation_id'] if selection else None, before_resume=before_resume,
                    previous=completed.get(number - 1))
        answer = snapshot['accepted_answers'][score['answer_id']]
        if answer['audit_status'] != 'reviewed':raise RuntimeError('original one review not observed')
        if scenario=='M06' and number==2:
            if (score['status']!='failed' or len(score['unfinished'])!=1 or score['host_execution_failures']
                    or not all(text in answer['body'] for text in ('120（单位未知）','尚未计算','缺反事实证据'))
                    or any(c['target'].get('statistic')=='accounting_net' for c in answer['source_snapshot']['claims'])):
                raise RuntimeError('unconfirmed cost evidence boundary changed')
            score = {**score,'status':'prescribed_partial','original_response_obligations':'verified_cost_evidence_gap'}
        elif score['status']!='passed':
            raise RuntimeError('original publication incomplete: '+json.dumps(score,ensure_ascii=False))
        if any(snapshot['owned_file_digests'].get(path)!=expected for path,expected in prior_files.items()):
            raise RuntimeError('original immutable bytes changed')
        prior_files = snapshot['owned_file_digests']
        scores.append({'turn':number,**score})
        completed[number] = snapshot
        print(json.dumps({'scenario':scenario,'turn':number,'score':score},ensure_ascii=False),flush=True)
    if scenario=='M05':
        original = completed[1]['analysis_state']['tool_receipts']
        original_calculations = [r for r in original if r['tool_name'] != 'read_file']
        if any([r for r in s['analysis_state']['tool_receipts'] if r['tool_name'] != 'read_file']
               != original_calculations for s in completed.values()):
            raise RuntimeError('rewrite recalculated original results')
    if scenario=='M06':
        for number, expected in ((3,'86'),(4,'86'),(5,'96')):
            if number not in completed:
                continue
            current = completed[number]
            aa = current['accepted_answers'][current['analysis_state']['accepted_answers'][-1]['answer_id']]
            refs = {t['ref'] for t in aa['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
            values = {c['value'] for c in aa['source_snapshot']['claims'] if c['id'] in refs
                      and c['target'].get('statistic')=='accounting_net' and c['target'].get('dataset')=='m06_promo'}
            if values!={expected}:raise RuntimeError('original confirmed/versioned net result differs')
    if 'compact_context' in spec['actions']:
        before = _snapshot(base, run_dir, sid)
        compacted = _compact_context(base, sid)
        after = _snapshot(base, run_dir, sid)
        shortened, preserved = _compaction_outcome(compacted, before, after)
        _record(journal, {'action':'compact_context','session_id':sid,'response':compacted,
                          'before':before, 'after':after, 'model_history_shortened':shortened,
                          'public_originals_preserved':preserved})
        if not preserved or not shortened:
            raise RuntimeError('original compaction unassessed or answer bytes changed')
    from urllib.parse import quote
    downloads = []
    retained = {artifact['path']:artifact for saved in completed.values()
                for answer in saved['accepted_answers'].values() for artifact in answer['artifact_refs']}
    for path, artifact in retained.items():
        target = '/api/files/' + quote(f"sessions/{sid}/{path}", safe='/')
        response = requests.get(base + target, timeout=30)
        response.raise_for_status()
        sha = 'sha256:' + hashlib.sha256(response.content).hexdigest()
        if sha != artifact['sha256']:
            raise RuntimeError('retained artifact bytes differ')
        downloads.append({'path':path, 'url':target,'sha256':sha, 'bytes':len(response.content)})
    _record(journal,{'action':'actual_http_download','session_id':sid,'artifacts':downloads})
    current_candidate()
    (run_dir/'result.json').write_text(json.dumps({'status':'passed_local_http','scenario':scenario,
        'session_id':sid,'scores':scores,'downloads':downloads,'provider_calls':0,'browser_status':'unassessed',
        'candidate_sha256':hashlib.sha256(candidate_path.read_bytes()).hexdigest()},ensure_ascii=False,indent=2),encoding='utf-8')


def main() -> None:
    global _STREAM_READ_TIMEOUT_SECONDS, _HTTP_ORIGINALS_ROOT
    _HTTP_ORIGINALS_ROOT = None
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument('--offline-scenario', choices=('M01','M02','M03','M04','M05','M06'),
                        help='Provider-disabled local original; not natural acceptance')
    parser.add_argument('--candidate', type=Path, help='Exact local source/input manifest for --offline-scenario')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    run_dir = args.run_dir.resolve()
    base = args.base_url.rstrip("/")
    if args.offline_scenario:
        if args.candidate is None:raise RuntimeError('offline original requires a candidate manifest')
        _offline_original_scenario(root,base,run_dir,args.offline_scenario,args.candidate.resolve(strict=True))
        return
    if args.candidate is not None:raise RuntimeError('--candidate is only for the offline original route')
    freeze = _preflight(root, run_dir, base)
    if freeze.get('operator_protocol', {}).get('control_route') == 'combined_http_api_browser' and not sys.stdin.isatty():
        raise RuntimeError('combined visual route requires retained PTY stdin before any upload or Provider activity')
    _STREAM_READ_TIMEOUT_SECONDS = freeze.get("operator_protocol", {}).get("http_stream_read_timeout_seconds", 190)
    evidence = run_dir / "http-matrix.jsonl"
    _HTTP_ORIGINALS_ROOT = run_dir
    fixture_dir = run_dir / "fixtures"
    seen_sessions: set[str] = set()
    seen_closed_failures: set[int] = set()
    scenario_caps = freeze.get('scenario_call_caps', {})

    def reconcile_turn(scenario_id, session_id, turn):
        ledger = _ledger_state(base, freeze['call_cap'], run_dir, scenario_caps=scenario_caps)
        if scenario_id in ledger.get('scenario_cap_reached', []):
            limit = scenario_caps[scenario_id]
            raise ScenarioFailure('scenario_call_limit', f'本场景已达到冻结的{limit}次物理调用上限；不续调。')
        failures = set(ledger.get("closed_failure_calls", []))
        new = failures - seen_closed_failures
        _current_failure_owners(ledger, new, session_id)
        seen_closed_failures.update(failures)
        _record(evidence, {"scenario": scenario_id, "session_id": session_id,
                           "turn": turn, "action": "turn_ledger_reconciled", "provider_calls": ledger})
        if new:
            raise ScenarioFailure("closed_provider_failure", "closed Provider failure; dependent session stopped: " + str(sorted(new)))

    scope = freeze.get("execution_scope", freeze["matrix"])
    def stop(index, scenario_id, session_id, exc):
        _record(evidence,{"scenario":scenario_id,"session_id":session_id,"classification":"global_stop","code":getattr(exc,"code","untrusted_batch_state"),"error":str(exc)})
        for blocked in scope[index+1:]:
            _record(evidence,{"scenario":blocked,"classification":"blocked_not_started","reason":str(exc)})

    for index, scenario_id in enumerate(scope):
        spec = freeze["scenario_inputs"][scenario_id]
        if scenario_caps:
            selected = _json('POST', base + '/p08-scenario', json={'scenario': scenario_id})
            if selected != {'scenario': scenario_id, 'cap': scenario_caps[scenario_id]}:
                raise RuntimeError('scenario budget activation differs from freeze')
        session_id: str | None = None
        errors: list[str] = []
        observed = {}
        last_snapshot = {}
        previous = None
        def record_turn_failure(turn, code, reason):
            errors.append(f'turn {turn}: {reason}')
            _record(evidence, {'scenario': scenario_id, 'session_id': session_id, 'turn': turn,
                'classification': 'turn_failure', 'code': code, 'reason': reason})

        def score_turn(turn, result, snapshot, confirmation_id=None, before_resume=None):
            contract_view = {'scenario_inputs': {scenario_id: spec}}
            if scenario_id == 'M06' and turn == 1:
                score = _check_turn_publication(result, snapshot, 'missing_orders',
                    scenario=scenario_id, turn=turn, contract=contract_view)
            else:
                score = _check_turn_publication(result, snapshot,
                    scenario=scenario_id, turn=turn, contract=contract_view, confirmation_id=confirmation_id,
                    uploads=tickets, before_resume=before_resume, previous=previous)
            if score is not None:
                delivery_ms = result.get('terminal_elapsed_ms')
                if delivery_ms is not None and result.get('client_started_at') is not None and original_started_at is not None:
                    delivery_ms += round(1000 * (result['client_started_at'] - original_started_at), 3)
                publication = {'scenario': scenario_id, 'session_id': session_id, 'turn': turn,
                               'client_started_at': original_started_at, 'formal_delivery_ms': delivery_ms, **score}
                qualification = {'qualified_delivery_ms': None}
                if freeze.get('turn_selection'):
                    from scripts.testing.p08_scenario_audit import independent_publication, _consultation_needs_reading
                    _record(evidence, {**publication, 'action': 'current_publication_evidence'})
                    receipt = _visual_checkpoint(base, freeze, evidence, scenario_id, session_id, f'publication:{turn}')
                    qualification = independent_publication(run_dir, receipt or {}, freeze['operator_protocol'], publication)
                    if score['status'] != 'passed' and not _consultation_needs_reading(publication):
                        qualification.update(status=score['status'], qualified_delivery_ms=None)
                else:
                    qualification['qualified_delivery_ms'] = delivery_ms if score['status'] == 'passed' else None
                score = {**publication, **qualification}
                observed[turn] = {**score, 'confirmation_id': confirmation_id}
                _record(evidence, {**score, 'action': 'turn_publication_assessment'})
                if score.get('expected_gap') == 'not_verified':
                    errors.append('turn ' + str(turn) + ': missing original dataset disclosure or unique next action')
                elif score['status'] == 'pending_independent':
                    # Not a host failure: the independent business judgement has
                    # not been made, so this turn is recorded as unassessed and
                    # never counts as a pass.
                    errors.append('turn ' + str(turn) + ': independent business verdict not assessed')
                elif score['status'] != 'passed':
                    errors.append('turn ' + str(turn) + ': unfinished original business outcomes: ' + ','.join(score['unfinished']))
        def action_allowed(action):
            dependencies = spec.get('action_dependencies', {}).get(action, [])
            problem = _dependency_problem(dependencies, last_snapshot, observed)
            if problem:
                errors.append(action + ': blocked: ' + problem)
                _record(evidence, {'scenario': scenario_id, 'session_id': session_id,
                    'action': action, 'classification': 'blocked_dependent_path', 'reason': problem})
            return problem is None
        try:
            for number, prompt in original_turns(spec):
                dependencies = spec.get('dependencies', {}).get(str(number), [])
                problem = _dependency_problem(dependencies, last_snapshot, observed, selected=bool(freeze.get('turn_selection')))
                if scenario_id == "M05" and number == 2 and observed.get(1, {}).get("status") != "passed":
                    problem = "rewrite requires the independently verified original sales answer"
                _record(evidence, {'scenario': scenario_id, 'session_id': session_id, 'turn': number,
                    'action': 'dependency_check', 'dependencies': dependencies, 'status': 'blocked' if problem else 'ready', 'reason': problem})
                if problem:
                    errors.append('turn ' + str(number) + ': blocked: ' + problem)
                    _record(evidence, {'scenario': scenario_id, 'session_id': session_id, 'turn': number,
                        'classification': 'blocked_dependent_path', 'reason': problem})
                    continue
                body = _dispatch_request(spec, number, prompt, session_id,
                    lambda name: _upload(base, fixture_dir / name, freeze["fixtures"][name]))
                if freeze.get('turn_selection'):
                    owner = {'scenario': scenario_id, 'turn': number, 'session_id': session_id}
                    if _json('POST', base + '/p08-original', json=owner) != owner:
                        raise RuntimeError('original dispatch differs from admitted ledger owner')
                tickets = body.get("uploads", [])
                _record(evidence, {"scenario": scenario_id, "turn": number,
                                   "action": "chat_dispatch", "request": body})
                result = _chat(base, "/api/chat", body)
                original_started_at = result.get("client_started_at")
                if session_id and session_id != result["session_id"]:
                    raise RuntimeError("same-scenario session changed")
                if session_id is None and result["session_id"] in seen_sessions:
                    raise RuntimeError("cross-scenario session identity reused")
                session_id = result["session_id"]
                _record(evidence, {"scenario": scenario_id, "turn": number,
                                   "uploads": [{"filename": t["filename"], "sha256": t["sha256"]}
                                               for t in tickets], **result})
                snapshot = _snapshot(base, run_dir, session_id)
                _record(evidence, {"scenario": scenario_id, "turn": number, "action": "current_publication_snapshot", "session_id": session_id, **snapshot})
                previous, last_snapshot = last_snapshot, snapshot
                reconcile_turn(scenario_id, session_id, number)
                if result['terminal'] == 'failed':
                    record_turn_failure(number, 'session_execution_failure', '执行失败，已核实终态和调用闭合。')
                    continue
                if result['terminal'] == 'cancelled':
                    raise ScenarioFailure('session_cancelled', f'turn {number}: cancelled')
                frozen_confirmation = spec.get("confirmations", {}).get(str(number))
                if frozen_confirmation and result["terminal"] != "suspended":
                    record_turn_failure(number, 'missing_confirmation', '未取得冻结的必要业务确认。')
                    continue
                score_turn(number, result, snapshot)
                if result["terminal"] == "suspended" and frozen_confirmation is None:
                    raise ScenarioFailure("unfrozen_confirmation",f"turn {number}: unfrozen confirmation; dependent path stopped")
                if frozen_confirmation and result["terminal"] == "suspended":
                    suspended = result["suspended"]
                    if not suspended:
                        raise RuntimeError("suspended turn omitted confirmation")
                    selected_cost = bool(freeze.get('turn_selection')) and scenario_id == 'M06' and number == 3
                    answer = (_original_cost_choice(result, snapshot, frozen_confirmation, body)
                              if selected_cost else _choice(suspended, frozen_confirmation))
                    if answer is None:
                        raise ScenarioFailure("ambiguous_confirmation","frozen option identity absent or ambiguous; dependent path stopped")
                    else:
                        card_receipt = _visual_checkpoint(base,freeze,evidence,scenario_id,session_id,f"confirmation:{number}")
                        if selected_cost and (card_receipt or {}).get('status') != 'passed':
                            raise ScenarioFailure('unobserved_confirmation', 'original cost card not confirmed visible; resume withheld')
                        if selected_cost and _original_cost_choice(result, _snapshot(base, run_dir, session_id),
                                                                 frozen_confirmation, body) != answer:
                            raise ScenarioFailure('changed_confirmation', 'original cost card changed during observation; resume withheld')
                        resumed = _chat(base, "/api/chat/resume", {
                            "session_id": session_id,
                            "confirmation_id": suspended["confirmation_id"],
                            "expected_version": suspended["version"],
                            "idempotency_key": f"p08-{scenario_id}-{session_id}-{number}",
                            "user_response": answer,
                        })
                        if resumed["session_id"] != session_id:
                            raise RuntimeError("confirmation resumed a different session")
                        _record(evidence, {"scenario": scenario_id, "turn": "resume",
                                           "parent_turn":number,
                                           "frozen_action": frozen_confirmation,
                                           "selected_response": answer, **resumed})
                        resumed_snapshot = _snapshot(base, run_dir, session_id)
                        _record(evidence, {"scenario": scenario_id, "turn": f"{number}-resume", "action": "current_publication_snapshot", "session_id": session_id,
                            **resumed_snapshot})
                        last_snapshot = resumed_snapshot
                        reconcile_turn(scenario_id, session_id, f"{number}-resume")
                        if resumed['terminal'] == 'failed':
                            record_turn_failure(number, 'session_execution_failure', '确认恢复执行失败，已核实终态和调用闭合。')
                            continue
                        if resumed['terminal'] != 'completed':
                            raise ScenarioFailure('session_execution_failure', f"resume: {resumed['terminal']}")
                        score_turn(number, resumed, resumed_snapshot, suspended['confirmation_id'], snapshot)
            if session_id:
                if "compact_context" in spec["actions"] and action_allowed("compact_context"):
                    before = _snapshot(base, run_dir, session_id)
                    compacted = _compact_context(base, session_id)
                    after = _snapshot(base, run_dir, session_id)
                    shortened, preserved = _compaction_outcome(compacted, before, after)
                    if not shortened or not preserved:
                        errors.append("actual compaction/public original preservation oracle failed")
                    _record(evidence, {"scenario": scenario_id, "action": "compact_context", "session_id":session_id,
                                       "response": compacted,"before":before,"after":after,
                                       "model_history_shortened":shortened,"public_originals_preserved":preserved})
                state = _json("GET", base + f"/api/sessions/{session_id}")
                if 'refresh' in spec['actions']:
                    action_allowed('refresh')
                _record(evidence, {"scenario": scenario_id, "action": "persisted_reload",
                                   "session_id": session_id, "run_state": state.get("run_state"),
                                   "message_count": len(state.get("messages") or []), "errors": errors})
        except ScenarioFailure as exc:
            # No unknown action is retried. A unique durable terminal was
            # already checked by _chat; ledger closure below is mandatory.
            errors.append(str(exc))
            _record(evidence,{"scenario":scenario_id,"session_id":session_id,"classification":"scenario_failure",
                "code":exc.code,"error":str(exc),"stopped_at_turn":number,"remaining_actions":"not_dispatched"})
            for remaining, _ in original_turns(spec):
                if remaining <= number:
                    continue
                problem = _dependency_problem(spec.get('dependencies', {}).get(str(remaining), []), last_snapshot, observed,
                                              selected=bool(freeze.get('turn_selection')))
                _record(evidence, {'scenario': scenario_id, 'session_id': session_id, 'turn': remaining,
                    'classification': 'blocked_dependent_path' if problem else 'not_dispatched_after_stop',
                    'reason': problem or str(exc)})
        except Exception as exc:
            stop(index, scenario_id, session_id, exc)
            raise
        if session_id:
            seen_sessions.add(session_id)
        try:
            ledger = _ledger_state(base, freeze['call_cap'], run_dir, scenario_caps=scenario_caps)
            _current_failure_owners(ledger, set(ledger.get("closed_failure_calls", [])) - seen_closed_failures, session_id)
            seen_closed_failures.update(ledger.get("closed_failure_calls", []))
        except Exception as exc:
            stop(index, scenario_id, session_id, exc)
            raise
        _record(evidence, {"scenario": scenario_id, "action": "ledger_reconciled",
                           "provider_calls": ledger})
        try:
            _visual_checkpoint(base,freeze,evidence,scenario_id,session_id)
        except Exception as exc:
            stop(index,scenario_id,session_id,exc)
            raise
        print(json.dumps({"scenario": scenario_id, "session_id": session_id,
                          "ordinary_errors": errors}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
