from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pandas as pd

from tests.support.real_data_manifest import REFERENCE_DATA_DIR
from tests.test_trusted_publication_semantics import engine

from data_agent.agent.analysis_quality_rubric import score_analysis_quality


MANIFEST_PATH = Path(__file__).with_name("scenario_manifest.json")
SCRIPT_PATH = Path(__file__).resolve().parents[2] / "scripts" / "run_multifile_quality_scenarios.py"


def _data_dir() -> Path:
    return REFERENCE_DATA_DIR


def _manifest() -> dict:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def test_manifest_declares_safe_multifile_modes_and_existing_files() -> None:
    manifest = _manifest()
    required_names = {
        "游戏Abanner汇总数据.xlsx",
        "游戏A内购数据.xlsx",
        "游戏A激励视频汇总数据报表.xlsx",
        "游戏B留存.xlsx",
        "省钱卡订单.xlsx",
        "省钱卡0201到0510购卡用户付费数据.xlsx",
    }
    declared_names = {
        name
        for scenario in manifest["scenarios"]
        for name in scenario.get("required_files", [])
    }

    assert manifest["forbidden_modes"] == ["joint", "aggregate_then_join"]
    assert required_names <= declared_names
    assert all(not scenario["executed_join"] for scenario in manifest["scenarios"])
    assert all((_data_dir() / name).is_file() for name in required_names)






def test_scenario_runner_writes_report_without_modifying_source_files(tmp_path: Path) -> None:
    data_dir = _data_dir()
    before = {
        path.name: (path.stat().st_size, path.stat().st_mtime_ns)
        for path in data_dir.glob("*.xlsx")
    }

    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT_PATH),
            "--data-dir",
            str(data_dir),
            "--output-root",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    result_path = Path(completed.stdout.strip())
    result = json.loads(result_path.read_text(encoding="utf-8"))
    after = {
        path.name: (path.stat().st_size, path.stat().st_mtime_ns)
        for path in data_dir.glob("*.xlsx")
    }

    assert result_path.is_file()
    assert result["schema_version"] == "multifile_quality_results.v2"
    assert result["evidence_status"]=="not_evaluated"
    assert all(item["status"] == "ready_for_execution" for item in result["scenarios"])
    assert before == after


def test_scenario_runner_rejects_malformed_manifest(tmp_path: Path) -> None:
    malformed = tmp_path / "bad.json"
    malformed.write_text('{"scenarios": "not-a-list"}', encoding="utf-8")

    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT_PATH),
            "--manifest",
            str(malformed),
            "--data-dir",
            str(_data_dir()),
            "--output-root",
            str(tmp_path / "output"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode != 0
    assert "malformed manifest" in completed.stderr.lower()


def test_original_card_time_coverage_and_actual_duplicate_key_pairs():
    from collections import Counter
    orders=pd.read_excel(_data_dir()/'省钱卡订单.xlsx')
    flow=pd.read_excel(_data_dir()/'省钱卡0201到0510购卡用户付费数据.xlsx')
    left,right=Counter(orders['user_id']),Counter(flow['user_id'])
    common=left.keys() & right.keys()
    assert sum(left[k] for k in common)==70 and sum(right[k] for k in common)==13757
    assert sum(left[k]>1 and right[k]>1 for k in common)==7
    assert sum(left[k]*right[k] for k in common)==15315
    order_times=pd.to_datetime(orders['支付时间'],errors='coerce')
    flow_times=pd.to_datetime(flow['支付时间'],errors='coerce')
    assert order_times.notna().all() and flow_times.notna().all()
    assert flow_times.min()<order_times.min() and flow_times.max()>order_times.max()


def test_actual_merge_keeps_duplicate_null_and_composite_key_semantics_and_rejects_missing_key(engine):
    from tests.support.publication_inputs import persist_original_data,read_original_frame
    from tests.support.publication_runtime import native_method_call,native_operation_request
    loop,_=engine
    left=pd.DataFrame({'user_id':[1,1,None],'period':['A','A','B'],'left_row':[0,1,2]})
    right=pd.DataFrame({'user_id':[1,1,2,None],'period':['A','B','B','B'],'right_row':[0,1,2,3]})
    persist_original_data(loop,'left',left);persist_original_data(loop,'right',right)
    native_operation_request(loop,'合并left和right，分别按user_id单键和user_id、period复合键保存；保留原重复和空键语义。',['transform_data'])
    before=loop.context.workspace._publication_source_identities()
    bad=json.loads(native_method_call(loop,'transform_data','left','merge',other_name='right',merge_on='missing_key',save_as='bad'))
    assert bad.get('error') and not loop.context.workspace._publication_dataset_exists('bad')
    assert loop.context.workspace._publication_source_identities()==before
    for name,keys in [('single',['user_id']),('composite',['user_id','period'])]:
        result=json.loads(native_method_call(loop,'transform_data','left','merge',params=json.dumps({'other_name':'right','on':keys,'how':'inner'}),save_as=name))
        assert not result.get('error'),result
        actual=read_original_frame(loop,name)
        def key(row):return tuple(None if pd.isna(row[k]) else row[k] for k in keys)
        pairs={(int(a['left_row']),int(b['right_row'])) for _,a in left.iterrows() for _,b in right.iterrows() if key(a)==key(b)}
        assert set(zip(actual['left_row'],actual['right_row']))==pairs
        assert len(actual)==(5 if name=='single' else 3)
        assert len(loop.context.workspace._publication_data_identity(name)['parent_version_ids'])==2
    assert loop.context.workspace._publication_data_identity('left')==before['left']
    assert loop.context.workspace._publication_data_identity('right')==before['right']
