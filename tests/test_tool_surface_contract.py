from __future__ import annotations
from data_agent.llm.client import ToolCall

import json
from pathlib import Path

from data_agent.agent import execution_control, loop
from data_agent.tools import discover_tools
from data_agent.tools.registry import DEFAULT_TOOL_CAPABILITIES, TOOL_GROUPS, registry


ROOT = Path(__file__).resolve().parents[1]
TOOL_MANIFEST = ROOT / "tests" / "support" / "tool_surface_manifest.json"


def _tool_manifest() -> dict:
    return json.loads(TOOL_MANIFEST.read_text(encoding="utf-8"))


def test_registered_tool_surface_matches_reviewed_manifest_exactly():
    discover_tools()
    manifest = _tool_manifest()
    assert manifest["schema_version"] == "tool_surface_manifest.v1"
    assert set(registry.tool_names) == set(manifest["tools"])
    assert len(registry.tool_names) == len(set(manifest["tools"])) == 56


def test_static_tool_references_resolve_to_registered_tools():
    discover_tools()
    registered = set(registry.tool_names)
    grouped = set().union(*TOOL_GROUPS.values())
    referenced = (
        grouped
        | set(DEFAULT_TOOL_CAPABILITIES)
        | set(loop._SUBSTANTIVE_TOOLS)
        | set(execution_control._META_TOOLS)
    )
    assert referenced - registered == set()


def test_removed_or_never_registered_tools_have_no_runtime_references():
    removed = set(_tool_manifest()["removed_tools"]) | {"record_insight_record"}
    offenders: list[str] = []
    for path in sorted((ROOT / "src").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        matched = sorted(name for name in removed if name in text)
        if matched:
            offenders.append(f"{path.relative_to(ROOT)}: {matched}")
    assert offenders == []


def test_read_file_receipt_sha_binds_original_crlf_bytes_without_changing_text_view(tmp_path, monkeypatch):
    import hashlib
    from data_agent import config
    from data_agent.config import AgentConfig
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt
    from tests.support.execution_authorization import authorize_existing_request

    monkeypatch.setattr(config, "_config", AgentConfig(
        PROJECT_DIR=tmp_path/"project", WORKSPACE_DIR=tmp_path/"workspace",
        SESSIONS_DIR=tmp_path/"sessions"))
    cfg = config.get_config()
    cfg.workspace_resolved.mkdir(parents=True)
    raw = ("row1\r\nrow2\r\n" * 400).encode("utf-8")
    path = cfg.workspace_resolved/"crlf.txt"
    path.write_bytes(raw)
    engine = loop.AgentLoop(client=object(), session_id="crlf_surface")
    native_operation_request(engine, "分页读取选定的 crlf.txt 原文件，保持原字节身份。", ["read_file"])
    digest = hashlib.sha256(raw).hexdigest()
    author = authorize_existing_request(engine,proposed=[ToolCall('original_crlf_page','read_file',{'path':'crlf.txt','max_chars':100,'expected_sha256':digest})], permitted=["read_file"],
        files=[{"path": str(path), "sha256": "sha256:"+digest}])
    rid, page = native_tool_receipt(engine, "registry", "read_file", {
        "path": "crlf.txt", "max_chars": 100, "expected_sha256": digest})
    assert rid and page["sha256"] == digest and "\r" not in page["content"]
    wrong = hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()
    bad_id, bad = native_tool_receipt(engine, "registry", "read_file", {
        "path": "crlf.txt", "expected_sha256": wrong})
    assert not bad_id and bad["error_type"] == "file_changed", bad
    assert path.read_bytes() == raw and len(author.requests) == 1


def test_argument_validation_keeps_strict_integers_and_current_schema_callable():
    from data_agent.tools.registry import ToolDefinition

    def count_rows(count):
        return count

    definition = ToolDefinition("count_rows", "Count rows", count_rows, {
        "type": "object", "properties": {"count": {"type": "integer"}},
        "required": ["count"],
    })
    assert definition.argument_errors({"count": 0}) == []
    for value in (False, True, 1.0):
        assert any(error["path"] == ["count"]
                   for error in definition.argument_errors({"count": value}))
    assert definition.argument_errors({}, partial=True) == []
    assert definition.argument_errors({})

    def count_total(total):
        return total

    definition.func = count_total
    definition.parameters = {
        "type": "object", "properties": {"total": {"type": "integer", "minimum": 2}},
        "required": ["total"],
    }
    assert definition.argument_errors({"total": 2}) == []
    assert definition.argument_errors({}, partial=True) == []
    assert definition.argument_errors({})
    assert any(error["path"] == ["total"]
               for error in definition.argument_errors({"total": 1}))
    assert any(error["path"] == ["count"]
               for error in definition.argument_errors({"count": 2}))
    assert "additionalProperties" not in definition.parameters
