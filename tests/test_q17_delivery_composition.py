"""Reproduce the independent Q17 review witnesses through normal HTTP and cold readback."""

import re

import pytest

from data_agent.agent.context import use_agent_context
from data_agent.agent.publication import runtime
from data_agent.session.source_revocation import revoke_dataset_version
from tests.support import turn_script as ts
from tests.support.component_drafts import model_product_slots
from tests.test_shared_contract_normal_chains import engine  # noqa: F401


def test_web_links_for_verified_receipts_are_the_same_live_and_after_refresh(engine, monkeypatch, tmp_path):
    from data_agent.web.blueprints import artifacts

    refused = []
    read = artifacts._receipt_file_bytes

    def observe(*args):
        try:
            return read(*args)
        except ValueError as exc:
            refused.append(str(exc))
            raise

    monkeypatch.setattr(artifacts, '_receipt_file_bytes', observe)
    source = tmp_path / '订单.csv'
    source.write_bytes(b'amount\n10\n20\n')
    script = ts.Script([
        ts.Tool('load_data', {'source': ts.TICKET, 'name': 'sales'}),
        ts.Tool('describe_dataset', {'name': 'sales', 'record_count': True}),
        ts.Draft(lambda view: '[[product:' + ts.product_slots(view, tool='describe_dataset', statistic='rows')[0] + ']]'),
        ts.Review(ts.accept_all),
    ])
    turn = ts.run(script, 'web_receipt_link', '请读取订单表并统计记录数。', source, monkeypatch=monkeypatch)
    result, = [row['web'] for kind, row in turn.events if kind == 'tool_result' and row['name'] == 'load_data']
    url = re.search(r'\]\((/api/files/[^)]+)\)', result['summary'])[1]
    message, = [item for item in turn.restored['messages'] if item.get('name') == 'load_data' and item['role'] == 'tool']
    assert url in message['content']
    stored, = [item for item in turn.loop.messages if item.get('name') == 'load_data' and item['role'] == 'tool']
    assert '/api/files/' not in stored['public_summary']
    with script.app.test_client() as http:
        download = http.get(url)
        assert download.status_code == 200 and download.data == source.read_bytes(), refused
        assert http.get(url + '&receipt_id=another').status_code == 403


@pytest.mark.parametrize("case", ["ordinary", "unselected_file_lost", "stopped_all_delivered", "stopped_prose_lost"])
def test_identical_reviewed_deliverables_keep_complete_coverage(engine, monkeypatch, tmp_path, case):
    import plotly.graph_objects as go

    def unavailable_png(*args, **kwargs):
        raise OSError("PNG unavailable")

    monkeypatch.setattr(go.Figure, "to_image", unavailable_png)
    _, config = engine
    sid = "zr4_" + case
    source = tmp_path / "sales.csv"
    source.write_text("line,amount,orders\n1,10,2\n2,20,5\n", encoding="utf-8")
    needs_prose = case == "stopped_prose_lost"
    prose = "最大单笔金额是 20。"
    publish = runtime.publish
    commit = runtime._commit
    observed = {}

    def observe_review(loop, draft):
        result = publish(loop, draft)
        answer = loop._accepted_answer
        observed["selected"] = [row["ref"] for row in answer["render_trace"]
                                if row["kind"] == "artifact" and row["disposition"] == "accepted"]
        observed["statuses"] = [row["status"] for row in answer["requirement_outcomes"]]
        observed["audit_status"] = answer["audit_status"]
        return result

    def observe_commit(loop, assistant_msg, final_text, **kwargs):
        if case == "unselected_file_lost":
            unused, = [file for file in (config.sessions_resolved / sid / "charts").glob("*.html")
                       if "Unselected orders chart" in file.read_text(encoding="utf-8")]
            unused.unlink()
        return commit(loop, assistant_msg, final_text, **kwargs)

    monkeypatch.setattr(runtime, "publish", observe_review)
    monkeypatch.setattr(runtime, "_commit", observe_commit)

    def draft(view):
        charts = {slot: row for slot, row in model_product_slots(view).items() if row["kind"] == "artifact"}
        assert len(charts) == 2
        chart, = [slot for slot, row in charts.items() if row["target"]["parameters"]["title"] == "Requested amount chart"]
        total, = ts.product_slots(view, tool="describe_dataset", statistic="sum", dataset="sales")
        body = f"[[product:{total}]]\n\n[[product:{chart}]]"
        return body + "\n\n" + prose if needs_prose else body

    def chart(title, column):
        return ts.Tool("create_chart", {
            "chart_type": "line", "data": "sales", "x_col": "line", "y_col": column,
            "title": title, "purpose": "evidence",
            "evidence_ids": lambda view: ts.product_ref(view, tool="describe_dataset", statistic="rows", dataset="sales"),
        })

    script = ts.Script([
        ts.Tool("load_data", {"source": ts.TICKET, "name": "sales"}),
        ts.Tool("describe_dataset", {"name": "sales", "sum_columns": ["amount"], "record_count": True}),
        ts.Tool("tool_search", {"keyword": "create_chart"}),
        chart("Requested amount chart", "amount"),
        chart("Unselected orders chart", "orders"),
        ts.Draft(draft),
        ts.Review(lambda part, _: {"disposition": "accept", **(
            {"reason": "原问所需合计、金额图和明确要求的正文说明已交付。"
             if needs_prose else "原问所需合计和唯一要求的金额图都已交付。"} if part["kind"] == "request" else {})}),
    ], stop=ts.Stop("review") if case.startswith("stopped_") else None)
    question = "给出金额合计并画一张每笔金额图，再在正文指出最大单笔金额。" if needs_prose else "只需给出金额合计并画一张每笔金额图。"
    turn = ts.run(script, sid, question, source, monkeypatch=monkeypatch)
    assert script.requests == ["main"] * 6 + ["review"]
    assert len(script.dispatched) == 5
    assert observed["audit_status"] == "reviewed" and observed["statuses"] == ["answered"]
    assert turn.status == "completed" and ts.shows(turn.body, "amount：sum", "30")
    saved, = turn.saved
    assert len(saved["accepted_artifacts"]) == len(observed["selected"]) == 1
    assert "Requested amount chart" in saved["content"] and "Unselected orders chart" not in saved["content"]
    assert prose not in saved["content"]
    assert [row["status"] for row in turn.formal()["requirement_outcomes"]] == [
        "partial" if needs_prose else "answered"
    ], turn.body

    if needs_prose:
        assert '已审正文说明未随正式答复交付' in turn.body
    elif case == 'stopped_all_delivered':
        assert '本轮所求结果已交付' in turn.notice


def test_two_chart_losses_at_separate_checks_are_both_reported(engine, monkeypatch, tmp_path):
    import plotly.graph_objects as go

    def unavailable_png(*args, **kwargs):
        raise OSError("PNG unavailable")

    monkeypatch.setattr(go.Figure, "to_image", unavailable_png)
    _, config = engine
    sid = "zr3_sum_two"
    first = tmp_path / "first.csv"
    second = tmp_path / "second.csv"
    totals = tmp_path / "totals.csv"
    first.write_text("line,amount\n1,10\n2,20\n", encoding="utf-8")
    second.write_text("line,amount\n1,25\n2,35\n", encoding="utf-8")
    totals.write_text("amount\n31\n44\n", encoding="utf-8")

    stop = runtime.publish_stopped_turn
    commit = runtime._commit
    seen = {}

    def revoke_before_fallback(loop, code, *, tool_name=None):
        with use_agent_context(loop.context):
            version = loop.context.workspace._publication_source_identities()["first"]["version_id"]
        revoke_dataset_version(sid, "first", version, delete=False)
        return stop(loop, code, tool_name=tool_name)

    def delete_during_commit(loop, assistant_msg, final_text, **kwargs):
        seen["before_commit"] = final_text
        deleted, = [file for file in (config.sessions_resolved / sid / "charts").glob("*.html")
                    if "Second chart" in file.read_text(encoding="utf-8")]
        deleted.unlink()
        return commit(loop, assistant_msg, final_text, **kwargs)

    monkeypatch.setattr(runtime, "publish_stopped_turn", revoke_before_fallback)
    monkeypatch.setattr(runtime, "_commit", delete_during_commit)

    def draft(view):
        slots = [slot for slot, row in model_product_slots(view).items() if row["kind"] == "artifact"]
        assert len(slots) == 2
        total, = ts.product_slots(view, tool="describe_dataset", statistic="sum", dataset="totals")
        return "\n\n".join(f"[[product:{slot}]]" for slot in [total, *slots])

    def chart(name, title):
        return ts.Tool("create_chart", {
            "chart_type": "line", "data": name, "x_col": "line", "y_col": "amount",
            "title": title, "purpose": "evidence",
            "evidence_ids": lambda view: ts.product_ref(view, tool="describe_dataset", statistic="rows", dataset=name),
        })

    script = ts.Script([
        *(ts.Tool("load_data", {"source": ts.TICKET + ":" + source.stem, "name": source.stem})
          for source in (first, second, totals)),
        *(ts.Tool("describe_dataset", {"name": item, "record_count": True}) for item in ("first", "second")),
        ts.Tool("describe_dataset", {"name": "totals", "sum_columns": ["amount"]}),
        ts.Tool("tool_search", {"keyword": "create_chart"}),
        chart("first", "First chart"),
        chart("second", "Second chart"),
        ts.Draft(draft),
        ts.Review(ts.accept_all),
    ], stop=ts.Stop("review"))
    turn = ts.run(script, sid, "请给出 totals 金额合计，同时绘制 first 和 second 的两张逐笔金额图。",
                  [first, second, totals], monkeypatch=monkeypatch)
    assert "所求图表未交付，提交前失效" in seen["before_commit"]
    assert turn.status == "completed" and ts.shows(turn.body, "amount：sum", "75")
    saved, = turn.saved
    assert saved["content"] == turn.body and not saved["accepted_artifacts"]
    assert "图表《Second chart》未交付，提交前失效" in turn.body
    assert "所求图表未交付，提交前失效" in turn.body, turn.body
