import json

from data_agent.agent.analysis_state import AnalysisSessionState

import pytest


# Decision 96: actual compact producer records must cross every host entry.
from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize("interface", ["source_metadata"])
@pytest.mark.parametrize("fault", ["current", "changed_source", "other_session", "missing_original", "tampered_original", "no_original_binding", "revoked_permission", "inline_self_report", "dataset_self_report"])
def test_actual_cleaning_producer_current_original_boundary(engine, monkeypatch, interface, fault):
    from pathlib import Path
    from copy import deepcopy
    from contextlib import nullcontext
    import json
    from data_agent.tools.data_io import _record_trust_workflow
    from data_agent.agent.publication.source_archives import hydrate_refs
    loop, cfg = engine
    state = loop.context.analysis_state
    ws = loop.context.workspace
    state.set_active_dataset("orders")
    state.active_scope["active_mode"] = "data_loaded"
    _record_trust_workflow(session_id=loop.session_id, state=state, dataset="orders", df=ws.get("orders"),
        applied=[], needs_confirm=[{"column":"amount", "action":"ambiguous_numeric", "requires_confirmation":True,
        "reason":"The amount scale needs a business choice."}], quality={"quality_score":90},
        interpretation_data={"columns_classified":{"time_columns":["day"], "key_metrics":["amount"]}}, detail_path="")
    log = state.cleaning_logs[0]
    denied = None
    if fault == "changed_source":
        ws.add("orders", ws.get("orders").assign(amount=999))
    elif fault == "other_session":
        original = Path(log["artifact_path"])
        denied = cfg.sessions_resolved / "foreign_owner" / "tool_outputs" / "cleaning.json"
        denied.parent.mkdir(parents=True)
        denied.write_bytes(original.read_bytes())
        log["artifact_path"] = str(denied)
    elif fault == "missing_original":
        log["artifact_path"] = str(cfg.sessions_resolved / loop.session_id / "tool_outputs" / "missing.json")
    elif fault == "tampered_original":
        original = Path(log["artifact_path"])
        payload = json.loads(original.read_text(encoding="utf-8"))
        payload["decisions"] = []
        original.write_text(json.dumps(payload), encoding="utf-8")
    elif fault == "no_original_binding":
        for refs in [state.dataset_contracts, state.route_proposals, state.cleaning_logs]:
            for ref in refs: ref.pop("source_binding", None)
    if fault == "inline_self_report":
        for name in ["dataset_contracts", "route_proposals", "cleaning_logs"]:
            setattr(state, name, [json.loads(Path(ref["artifact_path"]).read_text(encoding="utf-8"))
                                 for ref in getattr(state, name)])
    if fault == "dataset_self_report":
        log["dataset"] = "another_object"
    before = deepcopy(state.to_dict())
    originals = {Path(ref["artifact_path"]):Path(ref["artifact_path"]).read_bytes()
        for refs in [state.dataset_contracts, state.route_proposals, state.cleaning_logs]
        for ref in refs if ref.get("artifact_path") and Path(ref["artifact_path"]).is_file()}
    reads = []
    old_text, old_bytes = Path.read_text, Path.read_bytes
    def observed_text(p, *args, **kwargs):
        if denied is not None and p.resolve() == denied.resolve(): reads.append(str(p))
        return old_text(p, *args, **kwargs)
    def observed_bytes(p, *args, **kwargs):
        if denied is not None and p.resolve() == denied.resolve(): reads.append(str(p))
        return old_bytes(p, *args, **kwargs)
    monkeypatch.setattr(Path, "read_text", observed_text)
    monkeypatch.setattr(Path, "read_bytes", observed_bytes)
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    boundary = loop.context.bind_workspace_scope(WorkspaceScopeSnapshot(
        phase='execution', session_id=loop.session_id, allowed_datasets=frozenset())) if fault == "revoked_permission" else nullcontext()
    with boundary:
        records = hydrate_refs(state.cleaning_logs, trust_records=True)
        risks = [item['column'] for record in records if record['trust_resolution']['status']=='current'
                 for item in record.get('decisions', []) if item.get('decision_type')=='needs_confirmation']
    assert not reads, "Foreign-session original was read before authorization."
    assert state.to_dict() == before
    assert all(old_bytes(path) == raw for path, raw in originals.items())
    if fault == "current":
        assert risks == ["amount"], "The real compact producer's material decision was omitted."
    else:
        assert risks == [], "Old, unowned or unverified fields cannot become a current business question."
        assert all(record["trust_resolution"]["status"]=="unassessed" for record in records), records
