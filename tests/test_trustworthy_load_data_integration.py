from data_agent.llm.client import ToolCall
import json
from pathlib import Path

import pandas as pd

from data_agent.agent.analysis_state import AnalysisSessionState
from data_agent.agent.loop import AgentLoop
from tests.support.publication_inputs import load_original_input, read_original_frame
from data_agent.config import AgentConfig


def _write_orders_csv(path: Path) -> None:
    pd.DataFrame({
        "date": pd.date_range("2026-01-01", periods=8),
        "channel": ["app", "web"] * 4,
        "gmv": [100, 120, 90, 150, 160, 170, 130, 180],
    }).to_csv(path, index=False)


def _assert_under(path: Path, base: Path) -> None:
    assert path.resolve().is_relative_to(base.resolve())


def test_load_data_creates_trust_workflow_records(tmp_path):
    from data_agent import config

    old_cfg = config._config
    config._config = AgentConfig(
        PROJECT_DIR=tmp_path / "project",
        SESSIONS_DIR=tmp_path / "sessions",
    )
    try:
        source = tmp_path / "orders.csv"
        _write_orders_csv(source)

        engine = AgentLoop(client=object(), session_id="trust_load")
        receipt_id, loaded = load_original_input(engine, source, "orders")
        assert receipt_id and loaded["status"] == "loaded", loaded
        state = engine.context.analysis_state
        result = loaded["message"]

        assert "[trust_workflow]" in result
        assert "contract=duc_orders_" in result
        route_count = len(state.route_proposals)
        assert f"routes={route_count}" in result
        assert len(state.cleaning_logs) == 2
        assert {ref['dataset'] for ref in state.cleaning_logs} == {'orders','orders__raw'}
        assert len({ref['id'] for ref in state.cleaning_logs}) == 2
        assert len(state.preview_digests) == 2
        assert {ref['dataset'] for ref in state.preview_digests} == {'orders','orders__raw'}
        assert len({ref['id'] for ref in state.preview_digests}) == 2
        assert len(state.dataset_contracts) == 2
        assert {ref['dataset'] for ref in state.dataset_contracts} == {'orders','orders__raw'}
        assert len({ref['id'] for ref in state.dataset_contracts}) == 2
        assert state.data_pool[0]["dataset_contract_id"] == next(ref["id"] for ref in state.dataset_contracts if ref["dataset"]=="orders")
        # Approved exit: load creates source metadata, not automatic analysis routes.
        assert route_count == 0
        assert read_original_frame(engine, "orders")["gmv"].tolist() == [100, 120, 90, 150, 160, 170, 130, 180]

        tool_outputs_dir = tmp_path / "sessions" / "trust_load" / "tool_outputs"
        refs_by_kind = {
            "cleaning_log": state.cleaning_logs,
            "preview_digest": state.preview_digests,
            "dataset_contract": state.dataset_contracts,
            "route_proposal": state.route_proposals,
        }
        for refs in refs_by_kind.values():
            for ref in refs:
                artifact_path = Path(ref["artifact_path"])
                assert artifact_path.exists()
                _assert_under(artifact_path, tool_outputs_dir)
                artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
                assert artifact["id"] == ref["id"]
                assert artifact["dataset"] == ref["dataset"]
                assert ref['dataset'] in {'orders','orders__raw'}

        saved_state = tmp_path / "sessions" / "trust_load" / "analysis_state.json"
        assert saved_state.exists()
        saved = json.loads(saved_state.read_text(encoding="utf-8"))
        assert len(saved["cleaning_logs"]) == 2
        assert {ref['dataset'] for ref in saved["cleaning_logs"]} == {'orders','orders__raw'}
        assert len(saved["preview_digests"]) == 2
        assert {ref['dataset'] for ref in saved["preview_digests"]} == {'orders','orders__raw'}
        assert len(saved["dataset_contracts"]) == 2
        assert {ref['dataset'] for ref in saved["dataset_contracts"]} == {'orders','orders__raw'}
        assert len(saved["route_proposals"]) == route_count
    finally:
        config._config = old_cfg


def test_load_data_trust_artifacts_do_not_escape_sessions_dir(tmp_path, monkeypatch):
    import pytest
    from data_agent import config
    from data_agent.tools.data_io import _persist_trust_record, _save_trust_state
    from data_agent.tools._utils import persist_detail

    sessions_dir = tmp_path / "sessions"
    monkeypatch.setattr(config, "_config", AgentConfig(
        PROJECT_DIR=tmp_path / "project", SESSIONS_DIR=sessions_dir,
    ))
    source = tmp_path / "orders.csv"
    _write_orders_csv(source)
    engine = AgentLoop(client=object(), session_id="trust_boundary")
    receipt_id, loaded = load_original_input(engine, source, "orders")
    assert receipt_id and loaded["status"] == "loaded", loaded
    state = engine.context.analysis_state
    all_refs = state.cleaning_logs + state.preview_digests + state.dataset_contracts
    assert len(all_refs) == 6
    for ref in all_refs:
        path = Path(ref["artifact_path"])
        assert path.is_file() and path.parent.name == "tool_outputs"
        _assert_under(path, sessions_dir / engine.session_id)
    originals = {p: p.read_bytes() for p in sessions_dir.rglob("*") if p.is_file()}
    reads = []
    real_read = Path.read_bytes
    def observe(path):
        if path == source: reads.append(path)
        return real_read(path)
    monkeypatch.setattr(Path, "read_bytes", observe)
    # Invalid identity is rejected by the existing session owner before a load.
    with pytest.raises(ValueError, match="Invalid analysis-state session id"):
        AgentLoop(client=object(), session_id="..\\escape")
    for writer in (lambda: _persist_trust_record("..\\escape", "orders", "contract", {"id": "bad"}),
                   lambda: persist_detail("..\\escape", "bad", {"id": "bad"})):
        with pytest.raises(ValueError, match="Invalid session id"): writer()
    with pytest.raises(ValueError, match="different session"):
        _save_trust_state(state, "foreign")
    assert state.session_id == engine.session_id and reads == []
    assert {p: p.read_bytes() for p in sessions_dir.rglob("*") if p.is_file()} == originals
    assert not (tmp_path / "escape").exists()


def test_load_and_cold_restore_do_not_run_full_profile_but_requested_quality_still_runs(tmp_path, monkeypatch):
    from contextvars import Context
    from data_agent import config
    from data_agent.tools import data_io, data_understand
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.tools.registry import registry

    monkeypatch.setattr(config, '_config', AgentConfig(
        PROJECT_DIR=tmp_path/'project', SESSIONS_DIR=tmp_path/'sessions'))
    source = tmp_path/'orders.csv'
    _write_orders_csv(source)
    original = source.read_bytes()
    loop = AgentLoop(client=object(), session_id='on_demand_input')
    record = data_io._record_trust_workflow
    recorded = []
    def forbidden(*args, **kwargs):
        raise AssertionError('Input/restore cannot start an unrequested full diagnostic')
    def metadata_only(**kwargs):
        recorded.append(kwargs['dataset'])
        with monkeypatch.context() as bounded:
            bounded.setattr(pd.Series, 'nunique', forbidden)
            return record(**kwargs)
    with monkeypatch.context() as lazy:
        lazy.setattr(data_io, '_record_trust_workflow', metadata_only)
        for name in ('_quality_result', '_quick_profile_result', '_interpret_result'):
            lazy.setattr(data_understand, name, forbidden)
        receipt, loaded = load_original_input(loop, source, 'orders')
        assert receipt and loaded['status']=='loaded', loaded
        def cold_read():
            reopened = AgentLoop(client=object(), session_id=loop.session_id)
            reopened._restore_workspace()
            assert not reopened.context.analysis_state.route_proposals
            assert not reopened.context.analysis_state.file_relationships
            return read_original_frame(reopened, 'orders')
        pd.testing.assert_frame_equal(Context().run(cold_read), read_original_frame(loop, 'orders'))
    assert recorded==['orders', 'orders__raw'] and source.read_bytes()==original
    native_operation_request(loop, '检查orders的实际数据质量；本轮只核原表，不改数据。', ['detect_data_quality'])
    author = authorize_existing_request(loop,proposed=[ToolCall('original_quality','detect_data_quality',{'name':'orders'})], permitted=('detect_data_quality',), business_scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':[registry.get('detect_data_quality').execution_domain],'fields':None,'row_scope':None,'allow_derived':False} for _source_name in ['orders']],
        'operations':[registry.get('detect_data_quality').execution_domain],
        'parameter_limits':[],
        'files':[],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]})
    receipt, quality = native_tool_receipt(loop, 'registry', 'detect_data_quality', {'name':'orders'})
    assert receipt, quality
    diagnostic, = [row for row in quality['column_diagnostics'] if row['column']=='gmv']
    assert diagnostic['source_rows']==8 and diagnostic['missing_count']==0
    assert read_original_frame(loop, 'orders')['gmv'].tolist()==[100,120,90,150,160,170,130,180]
    assert len(author.requests)==1 and source.read_bytes()==original


def test_second_dataset_becomes_active_without_deleting_first_dataset(tmp_path):
    state = AnalysisSessionState(session_id="multi_upload")

    first = state.add_dataset_contract_ref({"id": "contract_sales", "dataset": "sales"})
    second = state.add_dataset_contract_ref({"id": "contract_orders", "dataset": "orders"})

    assert first["dataset"] == "sales"
    assert second["dataset"] == "orders"
    assert [item["dataset"] for item in state.dataset_contracts] == ["sales", "orders"]
    assert state.active_scope["active_dataset"] == "orders"
    assert state.active_scope["active_mode"] == "data_loaded"
