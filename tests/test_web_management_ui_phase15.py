from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_reference_ui_retains_read_search_and_evidence_index():
    html = (ROOT / "src/data_agent/web/templates/index.html").read_text(encoding="utf-8")
    js = (ROOT / "src/data_agent/web/static/js/app.js").read_text(encoding="utf-8")

    assert "重新索引" in html
    assert "全局搜索" in html
    assert 'managementDrawer' not in js and '/api/management/memory' not in js
    assert "indexEvidence" in js
    assert "globalManagementSearch" in js


def test_management_ui_keeps_chinese_utf8_text():
    html = (ROOT / "src/data_agent/web/templates/index.html").read_text(encoding="utf-8")
    js = (ROOT / "src/data_agent/web/static/js/app.js").read_text(encoding="utf-8")

    assert "返回应用" in html
    assert "知识库" in html
    assert "参考资料" in html and "静态方法材料" in html
    assert 'x-text="item.content"' in html and 'x-text="skill.name"' in html
