from pathlib import Path

import pytest

from tests.support.real_data_manifest import REFERENCE_DATA_AVAILABLE, REFERENCE_DATA_DIR

import data_agent.config as config_module
from data_agent.config import AgentConfig
from data_agent.knowledge.evidence import EvidenceStore
import sqlite3


from data_agent.session.history import save_session


TEST_DOC_DIR = REFERENCE_DATA_DIR


def _configure(tmp_path: Path, monkeypatch):
    cfg = AgentConfig(WORKSPACE_DIR=tmp_path / "workspace", SESSIONS_DIR=tmp_path / "sessions")
    monkeypatch.setattr(config_module, "_config", cfg)
    return cfg


@pytest.mark.skipif(not REFERENCE_DATA_AVAILABLE, reason="canonical reference data is not installed")
def test_ordinary_real_data_analysis_does_not_create_memory_candidates(tmp_path: Path, monkeypatch):
    cfg = _configure(tmp_path, monkeypatch)
    data_file = TEST_DOC_DIR / "游戏B留存.xlsx"

    save_session(
        [
            {
                "role": "user",
                "content": f"请分析这个留存文件：{data_file.name}，重点看次日留存和7日留存趋势。",
            },
            {
                "role": "assistant",
                "content": "已读取字段：日期、日活跃、日新增、1天后、7天后，并准备做趋势分析。",
            },
        ],
        "ordinary_retention_analysis",
        extra_meta={"project_name": "game-retention-review"},
    )

    evidence=EvidenceStore(cfg.knowledge_dir,sessions_dir=cfg.sessions_resolved)
    assert evidence.index_session('ordinary_retention_analysis')==2
    assert evidence.search('7日留存')
    with sqlite3.connect(cfg.knowledge_dir/'knowledge.sqlite3') as conn:
        tables={row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert 'memory_items' not in tables
