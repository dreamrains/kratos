from __future__ import annotations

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
    assert len(registry.tool_names) == len(set(manifest["tools"])) == 80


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


def test_read_file_receipt_sha_binds_original_crlf_bytes_without_changing_text_view(tmp_path,monkeypatch):
    import hashlib,json
    from data_agent.config import get_config
    from data_agent.tools.file_ops import read_file
    cfg=get_config();monkeypatch.setattr(cfg,"workspace_dir",tmp_path)
    raw=("row1\r\nrow2\r\n"*400).encode("utf-8");(tmp_path/"crlf.txt").write_bytes(raw)
    page=json.loads(read_file("crlf.txt",max_chars=100,expected_sha256=hashlib.sha256(raw).hexdigest()))
    assert page["sha256"]==hashlib.sha256(raw).hexdigest() and "\r" not in page["content"]
    wrong=hashlib.sha256(raw.replace(b"\r\n",b"\n")).hexdigest()
    assert "file_changed" in read_file("crlf.txt",expected_sha256=wrong)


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
