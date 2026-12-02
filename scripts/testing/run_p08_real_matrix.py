"""Serve one isolated, auditable P08 real-Provider matrix batch.

The frozen HTTP driver drives M01-M06 through the normal app APIs.  This launcher only
creates fresh fixtures, freezes non-secret batch identity, and records each
physical Provider admission. Formal acceptance always runs the complete matrix;
bounded development diagnostics may select original scenario prefixes. Neither
mode retries or resumes a previous run.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import threading
import time
import zipfile
from typing import Any


DEFAULT_CALL_CAP = 800
DEFAULT_SCENARIO_CALL_CAP = 20
P08_OUTPUT_MAX_TOKENS = 65_536
MATRIX_IDS = ["M01", "M02", "M03", "M04", "M05", "M06"]
MATRIX_SCHEMA_VERSION = "p08.real_matrix.v3"
MATRIX_CONTRACT_PATH = Path("scripts/testing/p08_real_matrix_contract.json")
HTTP_DRIVER_PATH = Path("scripts/testing/run_p08_http_matrix.py")
PROVIDER_FAILURE_POLICY = {"version": "closed_transport_v2", "continue_closed_transport_failure": True,
                           "continue_proven_closed_stream_failure": True,
                           "consecutive_same_error_stop": 2, "unknown_inflight_stop": True}


def diagnostic_call_caps(selection, caps, total):
    if selection is None:
        if caps is not None:
            raise SystemExit('scenario call caps require an explicit diagnostic selection')
        return {}
    if not isinstance(selection, dict) or not selection or not set(selection) <= set(MATRIX_IDS):
        raise SystemExit('invalid diagnostic scenario selection')
    names = [name for name in MATRIX_IDS if name in selection]
    if caps is None:
        caps = dict.fromkeys(names, DEFAULT_SCENARIO_CALL_CAP)
    if (not isinstance(caps, dict) or set(caps) != set(names)
            or any(type(cap) is not int or not 0 < cap <= DEFAULT_CALL_CAP for cap in caps.values())):
        raise SystemExit('each selected diagnostic scenario needs its positive frozen physical call cap')
    if type(total) is not int or not 0 < total <= sum(caps.values()):
        limit = (f'{DEFAULT_SCENARIO_CALL_CAP} physical calls per selected scenario'
                 if set(caps.values()) == {DEFAULT_SCENARIO_CALL_CAP} else
                 f'{sum(caps.values())} physical calls across selected scenarios')
        raise SystemExit(f'diagnostic cap cannot exceed {limit}')
    return {name: caps[name] for name in names}


def scenario_ledger(events, caps):
    """Reconcile only partition events against the original freeze."""
    counts, sessions, reached = {}, {}, set()
    names = list(caps)
    active = None
    for row in events:
        event = row.get('event')
        name = row.get('scenario')
        if event == 'scenario_started':
            if (len(counts) >= len(names) or name != names[len(counts)]
                    or row.get('cap') != caps[name] or type(row.get('cap')) is not int):
                raise RuntimeError('invalid frozen scenario budget identity')
            active = name
            counts[name] = 0
        elif event == 'started' and (caps or name is not None):
            session = row.get('session_id')
            if (not active or name != active or not session or sessions.get(session, name) != name
                    or row.get('scenario_call_number') != counts[name] + 1 or counts[name] >= caps[name]):
                raise RuntimeError('Provider call has no sequential frozen scenario owner')
            counts[name] += 1
            sessions[session] = name
        elif event == 'scenario_cap_reached':
            if (not active or name != active or sessions.get(row.get('session_id')) != name
                    or row.get('cap') != caps[name] or row.get('physical_calls') != caps[name]
                    or counts[name] != caps[name]):
                raise RuntimeError('scenario cap stop has no exact physical-call proof')
            reached.add(name)
    return counts, sorted(reached)


def _semantic_review_mode() -> str:
    if os.environ.get("DATA_AGENT_SEMANTIC_AUDIT_TRIAL", "") not in {"", "0"}:
        raise SystemExit("semantic audit trial mode is retired; v2 uses bounded_once")
    return "bounded_once"


def _frozen_matrix_contract(root: Path, port: int, diagnostic_turns=None, turn_selection=None) -> dict[str, Any]:
    contract_path = (root / MATRIX_CONTRACT_PATH).resolve()
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    if contract.get("matrix") != MATRIX_IDS or set(contract.get("scenario_inputs", {})) != set(MATRIX_IDS):
        raise SystemExit("P08 matrix contract is incomplete or out of order")
    if contract.get("operator_protocol", {}).get("control_route") != "combined_http_api_browser":
        raise SystemExit("Current S5 batch requires the frozen combined HTTP and browser route")
    if (contract["operator_protocol"]["control_route"]=="combined_http_api_browser"
            and contract["operator_protocol"].get("visual_checkpoint")!="closed_ledger_stdin_v2"):
        raise SystemExit("P08 combined route requires its frozen visual checkpoint protocol")
    plan_path = (root / contract["matrix_plan"]["path"]).resolve()
    contract["matrix_plan"]["sha256"] = _sha256(plan_path)
    contract["contract_file"] = {
        "path": MATRIX_CONTRACT_PATH.as_posix(),
        "sha256": _sha256(contract_path),
    }
    contract["http_driver_digest"] = _sha256((root / HTTP_DRIVER_PATH).resolve())
    contract["operator_protocol"]["service_port"] = port
    from data_agent.config import get_config
    contract["operator_protocol"]["http_stream_read_timeout_seconds"] = max(190, get_config().llm_timeout_seconds + 70)
    if diagnostic_turns is not None and turn_selection is not None:
        raise SystemExit("select original turns or prefixes, not both")
    selection = turn_selection if turn_selection is not None else diagnostic_turns
    if selection is None:
        return contract
    if not isinstance(selection, dict) or not selection or set(selection) - set(MATRIX_IDS):
        raise SystemExit("selection must name original matrix scenarios")
    omitted = []
    for scenario, spec in contract["scenario_inputs"].items():
        prompts = spec["prompts"]
        if scenario not in selection:
            omitted.extend({"scenario": scenario, "turn": n} for n in range(1, len(prompts) + 1))
            continue
        numbers = selection[scenario]
        if diagnostic_turns is not None:
            if type(numbers) is not int or not 1 <= numbers <= len(prompts):
                raise SystemExit("diagnostic turns must be a non-empty original prefix")
            numbers = list(range(1, numbers + 1))
        if (not isinstance(numbers, list) or not numbers
                or any(type(n) is not int or not 1 <= n <= len(prompts) for n in numbers)
                or numbers != list(range(numbers[0], numbers[0] + len(numbers)))):
            raise SystemExit("turn selection requires ascending contiguous original question numbers")
        for n in numbers:
            for dep in spec.get("dependencies", {}).get(str(n), []):
                if dep.get("turn", n - 1) not in numbers:
                    raise SystemExit(f"{scenario}/{n} lacks a selected prerequisite")
        omitted.extend({"scenario": scenario, "turn": n} for n in range(1, len(prompts) + 1) if n not in numbers)
        spec["original_turn_numbers"] = numbers
        spec["prompts"] = [prompts[n - 1] for n in numbers]
        if "upload_stages" in spec:
            spec["upload_stages"] = [row for row in spec["upload_stages"] if row["before_prompt"] in numbers]
            spec["fixtures"] = [name for row in spec["upload_stages"] for name in row["fixtures"]]
        for key in ("confirmations", "dependencies"):
            spec[key] = {n: value for n, value in spec.get(key, {}).items() if int(n) in numbers}
        if numbers[-1] < len(prompts):
            spec["actions"] = [action for action in spec["actions"] if action == "refresh"
                               or action == "resume_frozen_confirmations" and spec["confirmations"]]
    contract["diagnostic_selection"] = selection
    contract["diagnostic_unexecuted_turns"] = omitted
    if turn_selection is not None:
        contract["turn_selection"] = selection
        contract["operator_protocol"]["scenario_order"], _ = _selection_scope(None, selection, None, DEFAULT_CALL_CAP)
        rubric = Path("docs/superpowers/validation/2026-09-30-trusted-answer-pipeline-acceptance.md")
        contract["operator_protocol"]["publication_rubric"] = {
            "path": rubric.as_posix(), "sha256": _sha256(root / rubric),
            "dimensions": ["coverage", "method", "interpretation", "boundaries", "readability"],
            "required_twos": ["coverage", "boundaries"], "minimum_total": 8,
        }
        contract["scenario_inputs"] = {s: spec for s, spec in contract["scenario_inputs"].items() if s in selection}
    return contract


def _sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _supplement_identity(root: Path, prior_run: Path | None) -> dict[str, Any] | None:
    """Bind a final-scenario addendum to one immutable call-cap failure."""
    if prior_run is None:
        return None
    prior = prior_run.resolve()
    if not prior.is_relative_to((root / "tmp").resolve()):
        raise SystemExit("supplement source must be inside repository tmp")
    freeze_path = prior / "freeze.json"
    ledger_path = prior / "provider-calls.jsonl"
    evidence_path = prior / "http-matrix.jsonl"
    if not all(path.is_file() for path in (freeze_path, ledger_path, evidence_path)):
        raise SystemExit("supplement source lacks frozen matrix evidence")
    base = json.loads(freeze_path.read_text(encoding="utf-8"))
    if base.get("matrix") != MATRIX_IDS or base.get("operator_protocol", {}).get("control_route") != "local_http_api":
        raise SystemExit("supplement source is not the complete HTTP matrix")
    events = [json.loads(line) for line in ledger_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    cap = base.get("call_cap")
    started = [event.get("call_number") for event in events if event.get("event") == "started"]
    dispatched = [event.get("call_number") for event in events if event.get("event") == "dispatched"]
    settled = [event.get("call_number") for event in events
               if event.get("event") in {"completed", "stream_exhausted"}]
    denied = [event for event in events if event.get("event") == "denied"]
    if (not isinstance(cap, int) or started != list(range(1, cap + 1))
            or sorted(dispatched) != started or sorted(settled) != started
            or any(event.get("event") in {"failed", "stream_failed", "stream_closed"} for event in events)
            or len(denied) != 1 or denied[0].get("reason") != "call_cap_reached"
            or events[-1] != denied[0]):
        raise SystemExit("supplement source is not a clean call-cap stop")
    records = [json.loads(line) for line in evidence_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    prior_scenarios = MATRIX_IDS[:-1]
    if [item.get("scenario") for item in records if item.get("action") == "ledger_reconciled"] != prior_scenarios:
        raise SystemExit("earlier scenarios lack sequential ledger reconciliation")
    final = records[-1] if records else {}
    if (final.get("scenario") != "M06" or final.get("action") != "persisted_reload"
            or final.get("run_state", {}).get("status") != "failed"
            or "resume: failed" not in final.get("errors", [])):
        raise SystemExit("M06 did not end as the recorded call-cap failure")
    session_id = final.get("session_id")
    state_path = prior / "sessions" / str(session_id) / "analysis_state.json"
    if not state_path.is_file() or json.loads(state_path.read_text(encoding="utf-8")).get("pending_confirmations"):
        raise SystemExit("failed M06 still has a resumable confirmation")
    return {
        "prior_run": prior.relative_to(root).as_posix(),
        "prior_source_commit": base.get("source_commit"),
        "prior_freeze_sha256": _sha256(freeze_path),
        "prior_ledger_sha256": _sha256(ledger_path),
        "prior_http_evidence_sha256": _sha256(evidence_path),
        "scenario": "M06",
    }


def _stdout_manifest(status: str, manifest: dict[str, Any]) -> str:
    """Return console-safe JSON while freeze.json retains readable UTF-8 text."""
    return json.dumps({"preflight": status, **manifest}, ensure_ascii=True)


def _write_csv(path: Path, columns: list[str], rows: list[list[Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        writer.writerows(rows)


def _write_fixtures(fixtures: Path) -> None:
    _write_csv(
        fixtures / "M01-sales.csv",
        ["order_id", "date", "channel", "amount"],
        [[f"O{i:02d}", f"2026-09-{i:02d}", "all", 10] for i in range(1, 13)],
    )
    _write_csv(
        fixtures / "M01-action.csv",
        ["date", "amount", "campaign_cost", "net_contribution", "orders"],
        [[f"2026-09-{day:02d}", 100, 20, 80, 10] for day in range(7, 14)]
        + [[f"2026-09-{day:02d}", 110, 25, 85, 11] for day in range(14, 21)],
    )
    _write_csv(
        fixtures / "M02-retention.csv",
        ["day", "retention"],
        [[day, value] for day, value in enumerate((0.55, 0.42, 0.31, 0.24, 0.18, 0.13, 0.10), 1)],
    )
    for number in range(1, 7):
        _write_csv(
            fixtures / f"M03-source-{number}.csv",
            ["source", "date", "amount"],
            [[f"source_{number}", "2026-09-01", number * 10], [f"source_{number}", "2026-09-02", number * 11]],
        )
    for filename, revenue in (("M06-promo.csv", [20,30,25,35]), ("M06-promo-v2.csv", [30,30,25,35])):
        _write_csv(fixtures / filename,
                   ["order_id", "channel", "order_amount", "incremental_revenue", "coupon_cost", "channel_cost"],
                   [[f"P{i+1}", "all", amount, value, coupon, channel]
                    for i,(amount,value,coupon,channel) in enumerate(zip([20,25,35,40],revenue,[3,4,2,5],[2,3,4,1]))])
    _write_csv(fixtures / "M04-hyp-v1.csv", ["date", "amount"], [["2026-09-01", 10], ["2026-09-02", 20], ["2026-09-03", 20]])
    _write_csv(fixtures / "M04-hyp-v2.csv", ["date", "amount"], [["2026-09-01", 10], ["2026-09-02", 10], ["2026-09-03", 10]])


def _git_head(root: Path) -> str:
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()


def _require_clean_source(root: Path) -> None:
    """A commit is an exact batch identity only when no source edits shadow it."""
    result = subprocess.run(
        ["git", "--no-optional-locks", "status", "--porcelain", "--untracked-files=all"],
        cwd=root, text=True, capture_output=True, check=True,
    )
    if result.stdout.strip():
        raise SystemExit("real Provider freeze requires a clean committed source tree")


def _diagnostic_identity(root: Path) -> dict:
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root, env=env)
    index = Path(git("rev-parse", "--git-path", "index").decode().strip())
    if not index.is_absolute(): index = root / index
    return {"status": git("status", "--porcelain", "--untracked-files=all").decode("utf-8"),
            "patch_sha256": "sha256:" + hashlib.sha256(git("diff", "--binary", "--no-ext-diff")).hexdigest(),
            "index_sha256": _sha256(index),
            "env_sha256": _sha256(root / ".env") if (root / ".env").exists() else None}


def _diagnostic_source_snapshot(root: Path, run_dir: Path) -> dict:
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
    names = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root, env=env).decode("utf-8").split("\0")
    names = sorted(set(names) | set(_source_inventory(root)))
    files = {}
    patch = run_dir / "candidate.patch"
    patch.write_bytes(subprocess.check_output(["git", "diff", "--binary", "--no-ext-diff"], cwd=root, env=env))
    target = run_dir / "source-snapshot.zip"
    with zipfile.ZipFile(target, "x", zipfile.ZIP_DEFLATED) as archive:
        for name in names:
            if not name: continue
            path = root / name
            if name == ".env" or path.name.startswith(".env.") and name != ".env.example":
                continue
            if not path.exists(): continue  # Deletions remain in the exact patch identity.
            if path.is_symlink() or not path.resolve().is_relative_to(root):
                raise SystemExit("diagnostic snapshot contains an external/symlink source")
            if not path.is_file(): continue
            files[name] = _sha256(path)
            archive.write(path, name)
    return {"path": target.relative_to(root).as_posix(), "sha256": _sha256(target), "files": files,
            "patch_path": patch.relative_to(root).as_posix(), "patch_sha256": _sha256(patch)}


def _configure_isolation(run_dir: Path, *, network_enabled: bool = False,
                         frozen: dict[str, Any] | None = None) -> dict[str, Any]:
    """Bind all evidence paths before config import; never repair a frozen run."""
    os.environ["DATA_AGENT_REAL_PROVIDER_NETWORK_ENABLED"] = "0"
    import sys
    source_root = str(Path(__file__).resolve().parents[2])
    if source_root not in sys.path:
        sys.path.insert(0, source_root)
    from scripts.testing.run_regression import EVIDENCE_ENVIRONMENT_NAMES

    run_dir = run_dir.resolve()
    evidence_env = {name: str(run_dir / "evidence" / f"e{i:02}")
                    for i, name in enumerate(EVIDENCE_ENVIRONMENT_NAMES)}
    directories = [Path(value) for value in evidence_env.values()]
    manifest_path = run_dir / "evidence-env.json"
    if any(path.resolve() != path for path in [manifest_path, *directories]):
        raise SystemExit("evidence isolation paths must not be redirected")
    if frozen is not None and (not manifest_path.is_file()
                               or any(not path.is_dir() for path in directories)):
        raise SystemExit("frozen evidence isolation files or directories are missing")
    if manifest_path.exists():
        try:
            saved = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise SystemExit("evidence isolation manifest cannot be read") from None
        if saved != evidence_env:
            raise SystemExit("evidence isolation manifest differs from this run")
    elif frozen is None:
        for path in directories:
            path.mkdir(parents=True, exist_ok=True)
        with manifest_path.open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(evidence_env, indent=2))
    if frozen is None:
        for path in directories:
            path.mkdir(parents=True, exist_ok=True)
    isolation = {"variables": evidence_env, "manifest_path": "evidence-env.json",
                 "manifest_sha256": _sha256(manifest_path)}
    if frozen is not None and frozen.get("evidence_environment") != isolation:
        raise SystemExit("frozen evidence isolation identity changed")
    os.environ.update(evidence_env, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
                      GIT_OPTIONAL_LOCKS="0")
    os.environ.update({
        "WORKSPACE_DIR": str(run_dir / "workspace"),
        "SESSIONS_DIR": str(run_dir / "sessions"),
        "DATA_AGENT_REAL_PROVIDER_NETWORK_ENABLED": "1" if network_enabled else "0",
        "MAX_TOKENS": str(P08_OUTPUT_MAX_TOKENS),
    })
    return isolation


def _source_inventory(root: Path) -> dict[str, str]:
    suffixes = {".py", ".js", ".html", ".css", ".json", ".md", ".yaml", ".yml", ".txt"}
    paths = [p for name in ("src", "scripts", "tests") for p in (root / name).rglob("*")
             if p.is_file() and p.suffix in suffixes and "__pycache__" not in p.parts]
    paths += [root / name for name in ("AGENTS.md", "docs/testing/acceptance-control-routes.md", "pyproject.toml", "uv.lock") if (root / name).is_file()]
    return {p.relative_to(root).as_posix(): _sha256(p) for p in sorted(paths)}


def _runtime_environment() -> dict[str, Any]:
    import sys
    from importlib.metadata import distributions
    return {"python":sys.version,"executable":sys.executable,
            "packages":{d.metadata["Name"]:d.version for d in distributions() if d.metadata["Name"]}}


def _public_config(cfg: Any) -> dict[str, Any]:
    return json.loads(cfg.model_dump_json(exclude={"api_key"}))


def _tokenizer_baseline(cfg: Any) -> dict[str, Any]:
    """Seal the local counting basis: identity, file digest and method.

    No asset is downloaded. A missing local GLM tokenizer keeps sealed runs on
    the historical conservative UTF-8 estimate; Provider usage stays separate.
    """
    from data_agent.llm.request_policy import _local_encoder
    path = getattr(cfg, "model_tokenizer", None)
    _, method = _local_encoder(cfg.model_id, path)
    file_digest = None
    if path and not str(path).startswith("tiktoken:"):
        candidate = Path(str(path))
        file_digest = _sha256(candidate) if candidate.is_file() else "missing"
    return {"model": cfg.model_id, "tokenizer": path, "tokenizer_file_sha256": file_digest,
            "counting_method": method,
            "note": "未配置本地分词器文件时保持历史 UTF-8 保守估算口径；新旧请求可用同一份固定分词器离线重算，Provider 实际用量分列。"}


def _selection_scope(diagnostic_turns, turn_selection, caps, total):
    if turn_selection is None:
        budgets = diagnostic_call_caps(diagnostic_turns, caps, total)
        return list(budgets) if budgets else MATRIX_IDS, budgets
    if diagnostic_turns is not None or not isinstance(turn_selection, dict) or not turn_selection:
        raise SystemExit("select one non-empty set of original question numbers")
    if set(turn_selection) - set(MATRIX_IDS):
        raise SystemExit("unknown selected matrix scenario")
    # The early protocol runs the rewrite and its follow-up before retention.
    order = [s for s in ("M01", "M05", "M02", "M03", "M04", "M06") if s in turn_selection]
    budgets = diagnostic_call_caps(turn_selection, caps, total) if caps is not None else {}
    return order, {s: budgets[s] for s in order if s in budgets}


def original_turns(spec):
    prompts = spec["prompts"]
    return zip(spec.get("original_turn_numbers", range(1, len(prompts) + 1)), prompts, strict=True)


def rehearsal_scenario(root, manifest, scenario):
    """Read the same original scenario as the real driver, without configuring a Provider."""
    selection = manifest.get("turn_selection")
    prefix = None if selection else manifest.get("diagnostic_selection")
    scope, _ = _selection_scope(prefix, selection, manifest.get("scenario_call_caps") or None,
                                manifest["call_cap"])
    if scope != manifest["execution_scope"] or scenario not in scope:
        raise ValueError("offline scenario not selected by the frozen execution scope")
    contract = _frozen_matrix_contract(root, manifest["operator_protocol"]["service_port"],
                                       prefix, selection)
    if (manifest["source_commit"] != _git_head(root) or manifest["source_inventory"] != _source_inventory(root)
            or manifest["scenario_inputs"] != contract["scenario_inputs"]
            or manifest["contract_file"] != contract["contract_file"]):
        raise ValueError("local candidate or original matrix inputs drifted")
    return manifest["scenario_inputs"][scenario]


def _prepare(root: Path, run_dir: Path, call_cap: int, port: int,
             prior_run: Path | None = None, diagnostic_turns=None, scenario_caps=None,
             dispatch_window_seconds: int | None = None, turn_selection=None) -> dict[str, Any]:
    if prior_run is not None:
        raise SystemExit("Current acceptance requires the complete M01-M06 matrix; historical supplements are read-only")
    if not 0 < call_cap <= DEFAULT_CALL_CAP:
        raise SystemExit("Current acceptance call cap must be between 1 and 800")
    diagnostic = diagnostic_turns is not None or turn_selection is not None
    scope, scenario_caps = _selection_scope(diagnostic_turns, turn_selection, scenario_caps, call_cap)
    if not diagnostic: _require_clean_source(root)
    tmp_root = (root / "tmp").resolve()
    if not run_dir.is_relative_to(tmp_root) or run_dir.exists():
        raise SystemExit("run directory must be a fresh path inside repository tmp")
    supplement = _supplement_identity(root, prior_run)
    fixtures = run_dir / "fixtures"
    workspace = run_dir / "workspace"
    sessions = run_dir / "sessions"
    fixtures.mkdir(parents=True)
    workspace.mkdir()
    sessions.mkdir()
    _write_fixtures(fixtures)

    evidence_isolation = _configure_isolation(run_dir)
    from data_agent.config import get_config
    cfg = get_config()
    if not cfg.api_base or not cfg.api_key:
        raise SystemExit("real Provider configuration is incomplete")
    manifest = {
        "schema_version": MATRIX_SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_commit": _git_head(root),
        "batch_kind": "diagnostic" if diagnostic else "acceptance",
        **({"diagnostic_identity": _diagnostic_identity(root),
            "source_snapshot": _diagnostic_source_snapshot(root, run_dir)} if diagnostic else {}),
        "source_inventory": _source_inventory(root),
        "agent_config": _public_config(cfg),
        "tokenizer_baseline": _tokenizer_baseline(cfg),
        "runtime_environment": _runtime_environment(),
        "evidence_environment": evidence_isolation,
        "request_capture": "full non-secret request JSON and response/chunks; request/response SHA in the same authoritative ledger",
        "failure_policy": "serial admission; isolate known closed SDK failures; streams also require captured partial SHA, close/unwind and session proofs; consecutive same error twice or unknown/inflight/unproven stream/auth/accounting faults stop batch; no retry/fallback/resume",
        "launcher_digest": _sha256(Path(__file__).resolve()),
        "request_policy": "one_shot",
        "provider_failure_policy": PROVIDER_FAILURE_POLICY,
        "semantic_review_mode": _semantic_review_mode(),
        "model": cfg.model_id,
        "provider_endpoint": cfg.api_base,
        "max_tokens_per_call": cfg.max_tokens,
        "call_cap": call_cap,
        "dispatch_window_seconds": dispatch_window_seconds,
        **({"scenario_call_caps": scenario_caps} if diagnostic else {}),
        "execution_scope": scope,
        "supplement_of": supplement,
        "fixtures": {path.name: _sha256(path) for path in sorted(fixtures.glob("*.csv"))},
        **_frozen_matrix_contract(root, port, diagnostic_turns, turn_selection),
        "workspace_dir": str(workspace.relative_to(root)),
        "sessions_dir": str(sessions.relative_to(root)),
        "provider_ledger": str((run_dir / "provider-calls.jsonl").relative_to(root)),
    }
    if supplement:
        base = json.loads((root / supplement["prior_run"] / "freeze.json").read_text(encoding="utf-8"))
        if (base.get("model") != manifest["model"]
                or base.get("provider_endpoint") != manifest["provider_endpoint"]
                or base.get("max_tokens_per_call") != manifest["max_tokens_per_call"]
                or base.get("semantic_review_mode") != manifest["semantic_review_mode"]
                or base.get("fixtures") != manifest["fixtures"]
                or base.get("scenario_inputs") != manifest["scenario_inputs"]
                or base.get("matrix_plan", {}).get("sha256") != manifest["matrix_plan"]["sha256"]
                or base.get("contract_file", {}).get("sha256") != manifest["contract_file"]["sha256"]):
            raise SystemExit("supplement changes model, mode or frozen scenario inputs")
    (run_dir / "freeze.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def _load_frozen_preflight(root: Path, run_dir: Path, call_cap: int, port: int,
                           prior_run: Path | None = None, diagnostic_turns=None, scenario_caps=None,
                           dispatch_window_seconds: int | None = None, turn_selection=None) -> dict[str, Any]:
    """Revalidate one preflight before serving it; never regenerate its inputs."""
    if prior_run is not None or not 0 < call_cap <= DEFAULT_CALL_CAP:
        raise SystemExit("Current acceptance requires a full matrix and a call cap no greater than 800")
    diagnostic = diagnostic_turns is not None or turn_selection is not None
    scope, scenario_caps = _selection_scope(diagnostic_turns, turn_selection, scenario_caps, call_cap)
    if not diagnostic: _require_clean_source(root)
    freeze_path = run_dir / "freeze.json"
    if not freeze_path.is_file():
        raise SystemExit("authorized serving requires a completed preflight freeze.json")
    if (run_dir / "provider-calls.jsonl").exists():
        raise SystemExit("authorized serving refuses a run directory with an existing Provider ledger")
    manifest = json.loads(freeze_path.read_text(encoding="utf-8"))
    # _frozen_matrix_contract reads get_config. Set storage isolation before
    # that first cached read; Provider admission remains disabled until checks.
    evidence_isolation = _configure_isolation(run_dir, frozen=manifest)
    expected = {
        "schema_version": MATRIX_SCHEMA_VERSION,
        "source_commit": _git_head(root),
        "evidence_environment": evidence_isolation,
        "batch_kind": "diagnostic" if diagnostic else "acceptance",
        **({"diagnostic_identity": _diagnostic_identity(root)} if diagnostic else {}),
        "launcher_digest": _sha256(Path(__file__).resolve()),
        "request_policy": "one_shot",
        "provider_failure_policy": PROVIDER_FAILURE_POLICY,
        "semantic_review_mode": _semantic_review_mode(),
        "call_cap": call_cap,
        "dispatch_window_seconds": dispatch_window_seconds,
        **({"scenario_call_caps": scenario_caps} if diagnostic else {}),
        "execution_scope": scope,
        "supplement_of": _supplement_identity(root, prior_run),
        **_frozen_matrix_contract(root, port, diagnostic_turns, turn_selection),
    }
    for key, value in expected.items():
        if manifest.get(key) != value:
            raise SystemExit(f"frozen preflight mismatch for {key}")
    if manifest.get("runtime_environment") != _runtime_environment():
        raise SystemExit("frozen Python/runtime dependency environment changed")
    if manifest.get("source_inventory") != _source_inventory(root):
        raise SystemExit("frozen source inventory changed, including ignored runtime assets")
    if diagnostic:
        snapshot = manifest["source_snapshot"]
        archive = (root / snapshot["path"]).resolve()
        if not archive.is_relative_to(run_dir) or _sha256(archive) != snapshot["sha256"]:
            raise SystemExit("diagnostic source snapshot changed")
        patch = (root / snapshot["patch_path"]).resolve()
        if (not patch.is_relative_to(run_dir) or _sha256(patch) != snapshot["patch_sha256"]
                or snapshot["patch_sha256"] != manifest["diagnostic_identity"]["patch_sha256"]):
            raise SystemExit("diagnostic source patch changed")
        if any(not (root / name).is_file() or _sha256(root / name) != sha for name, sha in snapshot["files"].items()):
            raise SystemExit("diagnostic complete candidate changed")
    fixtures = run_dir / "fixtures"
    actual_fixtures = {path.name: _sha256(path) for path in sorted(fixtures.glob("*.csv"))}
    if actual_fixtures != manifest.get("fixtures"):
        raise SystemExit("frozen preflight fixture digest mismatch")
    if not (run_dir / "workspace").is_dir() or not (run_dir / "sessions").is_dir():
        raise SystemExit("frozen preflight isolation directories are missing")
    from data_agent.config import get_config
    cfg = get_config()
    if not cfg.api_base or not cfg.api_key:
        raise SystemExit("real Provider configuration is incomplete")
    if _public_config(cfg) != manifest.get("agent_config"):
        raise SystemExit("frozen complete non-secret agent configuration mismatch")
    if (cfg.model_id != manifest.get("model")
            or cfg.api_base != manifest.get("provider_endpoint")
            or cfg.max_tokens != manifest.get("max_tokens_per_call")
            or cfg.max_tokens != P08_OUTPUT_MAX_TOKENS):
        raise SystemExit("frozen preflight Provider configuration mismatch")
    return manifest


def _install_one_shot_request_policy(client_module: Any, ledger=None) -> None:
    """Make this acceptance process count one physical attempt per LLM request."""
    client_class = client_module.LLMClient
    if getattr(client_class, "_p08_one_shot_init_installed", False):
        return
    if ledger is not None:
        original_request = client_class._request
        def deadline_accounted_request(self, kwargs):
            try:
                return original_request(self, kwargs)
            except client_module.HardRequestTimeout:
                with ledger._lock:
                    ledger._provider_fault = True
                    pending = sorted(ledger._pending)
                    ledger._deadline_calls.update(pending)
                    if not ledger.allow_closed_failures or not pending:
                        ledger._fatal_provider_fault = True
                    ledger._record_locked("gate_fault", reason="host_deadline_exceeded", call_numbers=pending)
                raise
        client_class._request = deadline_accounted_request
    original_init = client_class.__init__

    def acceptance_init(self, *args, **kwargs):
        from data_agent.llm.request_policy import ONE_SHOT
        kwargs["request_policy"] = ONE_SHOT
        original_init(self, *args, **kwargs)

    client_class.__init__ = acceptance_init
    client_class._p08_one_shot_init_installed = True


def _known_transport_failure(error):
    """Typed SDK/transport failures only; auth/config/rate errors stay global."""
    import litellm
    import httpx
    import openai
    known = (litellm.Timeout, litellm.APIConnectionError, litellm.ServiceUnavailableError,
             litellm.InternalServerError, httpx.TransportError, openai.APIConnectionError,
             openai.InternalServerError)
    seen = set()
    while error is not None:
        if id(error) in seen or len(seen) >= 5 or not isinstance(error, known): return False
        seen.add(id(error))
        status = getattr(error,"status_code",None)
        if status is not None and (type(status) is not int or status not in {408,500,502,503,504}): return False
        error = getattr(error,"original_exception",None)
    return True


class ProviderLedger:
    def __init__(self, path: Path, cap: int, *, model: str | None = None,
                 endpoint: str | None = None, allow_closed_failures: bool = False,
                 allow_closed_stream_failures: bool = False, scenario_caps: dict[str,int] | None = None,
                 dispatch_window_seconds: int | None = None, original_turns=None) -> None:
        self.path, self.cap, self.count = path, cap, 0
        self.model, self.endpoint = model, endpoint
        self.scenario_caps = dict(scenario_caps or {})
        if self.scenario_caps:
            diagnostic_call_caps(self.scenario_caps, self.scenario_caps, cap)
        self._dispatch_window_seconds = dispatch_window_seconds
        self._first_dispatch_at: float | None = None
        self._originals = tuple(original_turns or ())
        self._original_position = -1
        self._original_sessions = {}
        self._active_scenario = None
        self._scenario_counts = {name:0 for name in self.scenario_caps}
        self._scenario_sessions = {}
        self._begun_scenarios = []
        self._lock = threading.Lock()
        self._fault: BaseException | None = None
        self._provider_fault = False
        self._pending: set[int] = set()
        self._terminal_calls: set[int] = set()
        self.allow_closed_failures = allow_closed_failures
        self.allow_closed_stream_failures = allow_closed_stream_failures
        self._session_owners: dict[int, str] = {}
        self._failed_stream_sessions: set[str] = set()
        self._fatal_provider_fault = False
        self._deadline_calls: set[int] = set()
        self._last_closed_failure = None
        self._consecutive_closed_failures = 0

    def begin_scenario(self, name: str) -> None:
        """Select the next frozen partition in the same physical-call ledger."""
        with self._lock:
            remaining = [s for s in self.scenario_caps if s not in self._begun_scenarios]
            if self._fault or self._provider_fault or self._pending or not remaining or name != remaining[0]:
                raise RuntimeError('scenario admission requires the next frozen scenario and a closed healthy ledger')
            self._record_locked('scenario_started',scenario=name,cap=self.scenario_caps[name])
            self._active_scenario = name
            self._begun_scenarios.append(name)

    def begin_original(self, scenario, turn, session_id):
        with self._lock:
            address = (scenario, turn)
            remaining = self._originals[self._original_position + 1:]
            current = self._originals[self._original_position][0] if self._original_position >= 0 else None
            # A blocked dependent question may be left behind when the driver
            # advances to the next independent session.
            next_original = next((item for item in remaining
                                  if current is None or scenario == current or item[0] != current), None)
            if (self._pending or self._fault or self._provider_fault or type(turn) is not int
                    or address != next_original
                    or session_id != self._original_sessions.get(scenario)):
                raise ValueError('original turn or continuing session differs from frozen dispatch')
            self._original_position = self._originals.index(address)

    def _finish(self, event: str, call_number: int, **payload: Any) -> None:
        with self._lock:
            if call_number not in self._pending or call_number in self._terminal_calls:
                raise RuntimeError("P08 physical call already has a ledger terminal")
            stream_proven = (event == "stream_failed"
                and payload.get("transport_closed") is True and payload.get("reader_unwound") is True
                and payload.get("stream_closed") is True and payload.get("response_complete") is False
                and payload.get("session_id") == self._session_owners.get(call_number)
                and bool(payload.get("session_id")) and payload.get("response_path") and payload.get("response_sha256")
                and type(payload.get("received_chunks")) is int)
            sync_proven = event == "failed" and payload.get("transport_closed") is True
            closed_failure = ((sync_proven and self.allow_closed_failures) or
                              (stream_proven and self.allow_closed_stream_failures))
            complete = event in {"completed", "stream_exhausted"}
            if closed_failure:
                error_type = payload["error_type"]
                self._consecutive_closed_failures = (self._consecutive_closed_failures + 1
                    if error_type == self._last_closed_failure else 1)
                self._last_closed_failure = error_type
                payload["deadline_resolved"] = event == "failed" and call_number in self._deadline_calls
                if event == "failed": self._deadline_calls.discard(call_number)
                if stream_proven: self._failed_stream_sessions.add(payload["session_id"])
                payload["recoverable"] = (not self._fatal_provider_fault and not self._deadline_calls
                                           and self._consecutive_closed_failures < 2)
                self._provider_fault = not payload["recoverable"]
            elif complete:
                if call_number in self._deadline_calls:
                    # A late success is not proof the timed-out caller consumed it.
                    self._fatal_provider_fault = self._provider_fault = True
                self._last_closed_failure = None
                self._consecutive_closed_failures = 0
            else:
                self._fatal_provider_fault = self._provider_fault = True
            self._record_locked(event, call_number=call_number, **payload)
            self._terminal_calls.add(call_number)
            if complete or sync_proven or stream_proven:
                self._pending.remove(call_number)

    def _capture(self, call_number: int, kind: str, payload: Any) -> tuple[str, str]:
        directory = self.path.parent / "provider-requests"
        directory.mkdir(exist_ok=True)
        path = directory / f"{call_number:04d}-{kind}.json"
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        with path.open("xb") as handle:
            handle.write(raw); handle.flush(); os.fsync(handle.fileno())
        return path.relative_to(self.path.parent).as_posix(), "sha256:" + hashlib.sha256(raw).hexdigest()

    def _write(self, event: str, **payload: Any) -> None:
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"at": time.time(), "event": event, **payload}, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def _record_locked(self, event: str, **payload: Any) -> None:
        if self._fault is not None:
            raise RuntimeError("P08 Provider ledger is unavailable") from self._fault
        try:
            self._write(event, **payload)
        except BaseException as exc:
            self._fault = exc
            raise RuntimeError("P08 Provider ledger write failed") from exc

    def _record(self, event: str, **payload: Any) -> None:
        with self._lock:
            self._record_locked(event, **payload)

    def wrap(self, completion):
        def audited_completion(*args, **kwargs):
            from data_agent.agent.context import get_current_context
            from data_agent.llm.client import _request_purpose
            context = get_current_context()
            session_id = context.session_id if context is not None else None
            with self._lock:
                if self._fault is not None:
                    raise RuntimeError("P08 Provider ledger is unavailable") from self._fault
                if self._provider_fault or self._pending:
                    reason = "provider_failure_latched" if self._provider_fault else "in_flight_or_unknown"
                    self._record_locked("denied", reason=reason)
                    self._provider_fault = True
                    self._fatal_provider_fault = True
                    raise RuntimeError("P08 Provider admission blocked: " + reason)
                if self._dispatch_window_seconds is not None and self._first_dispatch_at is not None:
                    elapsed = time.monotonic() - self._first_dispatch_at
                    if elapsed >= self._dispatch_window_seconds:
                        self._record_locked("denied", reason="dispatch_window_expired",
                                            window_seconds=self._dispatch_window_seconds)
                        raise RuntimeError("P08 Provider dispatch window expired")
                if session_id in self._failed_stream_sessions:
                    self._fatal_provider_fault = self._provider_fault = True
                    self._record_locked("denied", reason="failed_stream_session_reused")
                    raise RuntimeError("P08 Provider admission blocked: failed stream session reused")
                if ((self.model is not None and kwargs.get("model") != self.model)
                        or (self.endpoint is not None and kwargs.get("api_base") != self.endpoint)
                        or kwargs.get("num_retries", 0) != 0
                        or (kwargs.get("max_tokens") is not None and (not isinstance(kwargs["max_tokens"], int) or kwargs["max_tokens"] > P08_OUTPUT_MAX_TOKENS))
                        or (self.model is not None and not isinstance(kwargs.get("max_tokens"), int))
                        or bool(args)):
                    self._record_locked("denied", reason="frozen_request_mismatch")
                    self._provider_fault = True
                    self._fatal_provider_fault = True
                    raise RuntimeError("P08 frozen Provider request mismatch")
                origin = {}
                if self._originals:
                    if self._original_position < 0 or not session_id:
                        raise RuntimeError('physical request lacks an admitted original turn')
                    selected, turn = self._originals[self._original_position]
                    owner = self._original_sessions.get(selected)
                    if ((owner and owner != session_id)
                            or not owner and session_id in self._original_sessions.values()):
                        raise RuntimeError('physical request used the wrong original session')
                    self._original_sessions[selected] = session_id
                    origin = {'original_scenario': selected, 'original_turn': turn}
                scenario = self._active_scenario
                if self.scenario_caps:
                    if scenario not in self.scenario_caps or not session_id or (session_id in self._scenario_sessions and self._scenario_sessions[session_id] != scenario):
                        self._record_locked('denied',reason='scenario_request_identity')
                        self._fatal_provider_fault = self._provider_fault = True
                        raise RuntimeError('Provider request has no frozen scenario/session owner')
                    if self._scenario_counts[scenario] >= self.scenario_caps[scenario]:
                        self._record_locked('scenario_cap_reached',scenario=scenario,session_id=session_id,
                            cap=self.scenario_caps[scenario],physical_calls=self._scenario_counts[scenario])
                        raise RuntimeError('P08 scenario physical call cap reached')
                if self.count >= self.cap:
                    self._record_locked("denied", reason="call_cap_reached", cap=self.cap)
                    raise RuntimeError("P08 Provider call cap reached")
                if self._first_dispatch_at is None:
                    self._first_dispatch_at = time.monotonic()
                self.count += 1
                call_number = self.count
                try:
                    request = {k: v for k, v in kwargs.items() if k not in {"api_key", "headers", "extra_headers"}}
                    request_path, request_sha = self._capture(call_number, "request", request)
                except BaseException as exc:
                    self._fault = exc
                    raise RuntimeError("P08 Provider request capture failed before transport") from exc
                if session_id: self._session_owners[call_number] = session_id
                if self.scenario_caps:
                    self._scenario_counts[scenario] += 1
                    self._scenario_sessions[session_id] = scenario
                self._record_locked("started", call_number=call_number, model=str(kwargs.get("model") or ""), stream=bool(kwargs.get("stream")), request_path=request_path, request_sha256=request_sha,
                                    purpose=_request_purpose.get(), **origin,
                                    **({"session_id":session_id} if session_id else {}),
                                    **({"scenario":scenario,"scenario_call_number":self._scenario_counts[scenario]} if self.scenario_caps else {}))
                self._pending.add(call_number)
            try:
                result = completion(*args, **kwargs)
            except BaseException as exc:
                # The wrapped transport has unwound. Only known SDK transport
                # failures can be treated as closed; unknown/auth/rate/storage
                # errors and incomplete streams remain batch faults.
                closed = _known_transport_failure(exc)
                self._finish("failed", call_number, error_type=type(exc).__name__,
                             **({"transport_closed": True} if closed else {}))
                raise
            try:
                self._record("dispatched", call_number=call_number)
            except BaseException:
                if kwargs.get("stream"):
                    from data_agent.llm.request_policy import close_stream
                    close_stream(result)
                raise
            if kwargs.get("stream"):
                try:
                    return _LedgerStream(result, self, call_number)
                except BaseException as exc:
                    self._finish("stream_failed", call_number, error_type=type(exc).__name__)
                    raise
            try:
                payload = result.model_dump() if hasattr(result, "model_dump") else result
                response_path, response_sha = self._capture(call_number, "response", payload)
            except BaseException as exc:
                self._finish("failed", call_number, error_type=type(exc).__name__, reason="response_capture_failed")
                raise
            self._finish("completed", call_number, response_path=response_path, response_sha256=response_sha)
            return result
        return audited_completion


class _LedgerStream:
    """Account for a returned stream only after it is consumed or closed."""

    def __init__(self, source: Any, ledger: ProviderLedger, call_number: int) -> None:
        self.source = source
        self.iterator = iter(source)
        self.ledger = ledger
        self.call_number = call_number
        self._lock = threading.Lock()
        self._settled = False
        self._source_closed = False
        self._finish_seen = False
        self.chunks = []
        self.first_chunk_at = None
        self.first_reasoning_at = None
        self.first_content_at = None

    def __iter__(self):
        return self

    def _settle(self, event: str, **payload: Any) -> None:
        with self._lock:
            if self._settled:
                return
            self._settled = True
        # Preserve received chunks even when the stream fails or is closed.
        # This is an incomplete original, never evidence of successful delivery.
        try:
            path, sha = self.ledger._capture(self.call_number, "response", self.chunks)
            payload.update(response_path=path, response_sha256=sha,
                           received_chunks=len(self.chunks), first_chunk_at=self.first_chunk_at,
                           first_reasoning_at=self.first_reasoning_at, first_content_at=self.first_content_at,
                           response_complete=event == "stream_exhausted")
        except BaseException as exc:
            self.ledger._finish("stream_failed", self.call_number, reason="response_capture_failed", error_type=type(exc).__name__)
            raise
        self.ledger._finish(event, self.call_number, **payload)

    def __next__(self):
        try:
            chunk = next(self.iterator)
            received_at = time.time()
            if self.first_chunk_at is None:
                self.first_chunk_at = received_at
            payload = chunk.model_dump() if hasattr(chunk, 'model_dump') else chunk
            for choice in payload.get("choices", []) if isinstance(payload, dict) else ():
                delta = choice.get("delta") or {} if isinstance(choice, dict) else {}
                if self.first_content_at is None and delta.get("content"):
                    self.first_content_at = received_at
                if self.first_reasoning_at is None and (delta.get("reasoning_content") or delta.get("reasoning")):
                    self.first_reasoning_at = received_at
            self.chunks.append(payload)
            if isinstance(payload, dict) and any(choice.get('finish_reason')
                    for choice in payload.get('choices', ()) if isinstance(choice, dict)):
                self._finish_seen = True
            return chunk
        except StopIteration:
            if self._finish_seen:
                self._settle('stream_exhausted')
            else:
                self._settle('stream_failed', error_type='IncompleteProviderStream', reader_unwound=True,
                             session_id=self.ledger._session_owners.get(self.call_number))
            raise
        except BaseException as exc:
            # Allow only typed SDK metadata; exception text/headers can contain
            # credentials and remain outside the Provider ledger.
            metadata = {}
            before_first = getattr(exc, "is_pre_first_chunk", None)
            if type(before_first) is bool:
                metadata["sdk_is_pre_first_chunk"] = before_first
            status = getattr(exc, "status_code", None)
            if type(status) is int and 100 <= status <= 599:
                metadata["status_code"] = status
            cause = getattr(exc, "original_exception", None)
            if cause is not None:
                metadata["cause_type"] = type(cause).__name__
            known = _known_transport_failure(exc)
            closed = False
            if known:
                from data_agent.llm.request_policy import close_stream
                try: closed = close_stream(self.source)
                except BaseException as close_error:
                    metadata["close_error_type"] = type(close_error).__name__
            self._source_closed = closed
            metadata.update(reader_unwound=True, stream_closed=closed, transport_closed=bool(known and closed),
                            session_id=self.ledger._session_owners.get(self.call_number))
            self._settle("stream_failed", error_type=type(exc).__name__, **metadata)
            raise

    def close(self) -> bool:
        if not self._source_closed:
            from data_agent.llm.request_policy import close_stream
            self._source_closed = close_stream(self.source)
        self._settle('stream_closed', stream_closed=self._source_closed)
        return self._source_closed

    def abort_local_contract(self, error_type: str, *, reader_unwound: bool) -> None:
        from data_agent.llm.request_policy import close_stream

        metadata = {}
        try:
            self._source_closed = close_stream(self.source)
        except Exception as exc:
            metadata['close_error_type'] = type(exc).__name__
        self._settle('stream_failed', error_origin='local_contract', error_type=error_type,
                     reader_unwound=reader_unwound, stream_closed=self._source_closed,
                     transport_closed=reader_unwound and self._source_closed,
                     session_id=self.ledger._session_owners.get(self.call_number), **metadata)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--call-cap", type=int, default=DEFAULT_CALL_CAP)
    parser.add_argument("--dispatch-window-seconds", type=int,
                        help="physical Provider admission window measured from the first call")
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--authorized", action="store_true")
    parser.add_argument("--verify-only", action="store_true", help="read back the freeze and preview dispatch with Provider disabled")
    parser.add_argument("--diagnostic-turns", type=json.loads,
                        help='original scenario prefixes, e.g. {"M01":2}; snapshot identity, never S5 acceptance')
    parser.add_argument('--turn-selection', type=json.loads,
                        help='original question numbers to run, e.g. {"M06":[3]}; every unselected question stays unexecuted')
    parser.add_argument('--scenario-call-caps', type=json.loads,
                        help='explicit physical call caps for exactly the diagnostic scenario selection')
    parser.add_argument("--supplement-of", type=Path,
                        help="prior complete matrix stopped at the Provider cap; run M06 only")
    args = parser.parse_args()
    if args.call_cap <= 0:
        raise SystemExit("call cap must be positive")
    if args.dispatch_window_seconds is not None and args.dispatch_window_seconds <= 0:
        raise SystemExit("dispatch window must be positive")
    root = Path(__file__).resolve().parents[2]
    run_dir = args.run_dir.resolve()
    if args.preflight:
        manifest = _prepare(root, run_dir, args.call_cap, args.port, args.supplement_of,
                            args.diagnostic_turns, args.scenario_call_caps, args.dispatch_window_seconds,
                            args.turn_selection)
        print(_stdout_manifest("passed", manifest))
        return
    if not args.authorized and not args.verify_only:
        raise SystemExit("real Provider serving requires --authorized")
    manifest = _load_frozen_preflight(root, run_dir, args.call_cap, args.port, args.supplement_of,
                                      args.diagnostic_turns, args.scenario_call_caps, args.dispatch_window_seconds,
                                      args.turn_selection)
    if args.verify_only:
        from scripts.testing.run_p08_http_matrix import dispatch_preview
        print(json.dumps(dispatch_preview(manifest), ensure_ascii=True))
        return
    _configure_isolation(run_dir, network_enabled=True, frozen=manifest)
    print(_stdout_manifest("revalidated", manifest))

    import data_agent.llm.client as client_module
    ledger = ProviderLedger(run_dir / "provider-calls.jsonl", args.call_cap,
                            model=manifest["model"], endpoint=manifest["provider_endpoint"],
                            allow_closed_failures=manifest["provider_failure_policy"]["continue_closed_transport_failure"],
                            allow_closed_stream_failures=manifest["provider_failure_policy"]["continue_proven_closed_stream_failure"],
                            original_turns=[(name, number) for name in manifest['execution_scope']
                                for number in manifest.get('turn_selection', {}).get(name, ())],
                            scenario_caps=manifest.get("scenario_call_caps"),
                            dispatch_window_seconds=manifest.get("dispatch_window_seconds"))
    _install_one_shot_request_policy(client_module, ledger=ledger)
    client_module.completion = ledger.wrap(client_module.completion)
    from data_agent.web.app import create_app
    app = create_app()

    @app.post('/p08-original')
    def p08_original():
        from flask import request
        value = request.get_json()
        if not isinstance(value, dict) or set(value) != {'scenario', 'turn', 'session_id'}:
            return {'error': 'invalid original selection'}, 400
        try:
            ledger.begin_original(value['scenario'], value['turn'], value['session_id'])
        except (TypeError, ValueError):
            return {'error': 'original turn or session admission rejected'}, 409
        return value

    @app.post('/p08-scenario')
    def p08_scenario():
        from flask import request
        value=request.get_json()
        if not isinstance(value,dict) or set(value)!={'scenario'}:
            return {'error':'invalid scenario selection'},400
        try:ledger.begin_scenario(value['scenario'])
        except (RuntimeError,TypeError):return {'error':'scenario admission rejected'},409
        return {'scenario':value['scenario'],'cap':ledger.scenario_caps[value['scenario']]}

    @app.get("/p08-freeze")
    def p08_freeze():
        return app.response_class((run_dir / "freeze.json").read_text(encoding="utf-8"), mimetype="application/json")

    @app.get("/p08-ledger")
    def p08_ledger():
        path = run_dir / "provider-calls.jsonl"
        return app.response_class(path.read_text(encoding="utf-8") if path.exists() else "", mimetype="application/x-ndjson")

    app.run(host="127.0.0.1", port=args.port, debug=False, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
