import http.client
import json
import threading
import numpy as np
import pytest

from data_agent.agent.context import AgentContext, use_agent_context
from data_agent.config import get_config
from data_agent.session.history import load_session, save_session
from data_agent.session.workspace import Workspace


@pytest.mark.parametrize("array", [list, np.array], ids=["plain-list", "numpy-typed-payload"])
def test_public_history_and_both_export_scopes_share_confirmation_and_charts(tmp_path, monkeypatch, array):
    import plotly.graph_objects as go
    from data_agent.tools.visualization import _save_chart
    from data_agent.tools.report import export_conversation, export_assistant_reply
    from data_agent.web.app import create_app
    cfg = get_config()
    monkeypatch.setattr(cfg, "sessions_dir", tmp_path / "sessions")
    monkeypatch.setattr(cfg, "workspace_dir", tmp_path / "workspace")
    sid = "export-projection"
    context = AgentContext(session_id=sid, workspace=Workspace())
    with use_agent_context(context):
        chart = _save_chart(go.Figure([go.Scatter(x=array([1,2]),y=array([2,3]),name="actual"),
                                      go.Scatter(x=array([1,2]),y=array([2.1,2.9]),name="fit")]), "retained curves",
                            {"validation_status":"valid","purpose":"exploratory","title":"retained curves"})
        protocol = '<confirmation_response confirmation_id="c">\nOriginal question: methods\nUser answered: confirm_method\n</confirmation_response>'
        save_session([{"role":"user","content":"Analyze"}, {"role":"assistant","content":"Choose a method"}, {"role":"user","content":protocol},
                      {"role":"assistant","content":"","tool_calls":[]},
                      {"role":"tool","content":chart.to_cli()},
                      {"role":"assistant","content":"Fit and actual use the same result: 0.98240474."}], sid)
        client = create_app().test_client()
        snapshot = client.get(f"/api/sessions/{sid}").get_json()
        assert snapshot["messages"][2]["content"] == "confirm_method"
        assert snapshot["messages"][2]["is_confirmation_response"] is True
        assert load_session(sid)["messages"][2]["content"] == protocol
        for format in ("html", "markdown"):
            whole = json.loads(export_conversation(format=format))
            reply = export_assistant_reply(sid, "Fit and actual use the same result: 0.98240474.", format)
            for exported in (whole, reply):
                text = (tmp_path / exported["artifact_path"]).read_text(encoding="utf8")
                assert "confirmation_response" not in text
                assert "0.98240474" in text
                if format == "html":
                    assert text.lower().count("<!doctype html>") == 1
                    assert 'class="plotly-graph-div"' in text
                    assert '<script src="/static/' not in text
                    assert '"name":"actual"' in text and '"name":"fit"' in text
                else:
                    assert "data:image/png;base64,iVBOR" in text
            assert "confirm_method" in (tmp_path / whole["artifact_path"]).read_text(encoding="utf8")
            assert "confirm_method" not in (tmp_path / reply["artifact_path"]).read_text(encoding="utf8")
        assert export_assistant_reply("another-session", "Fit and actual use the same result: 0.98240474.")["error_type"] == "unbound_reply"
        assert client.post(f"/api/sessions/{sid}/export-reply", json={"content":"invented result"}).status_code == 400


def test_finite_sse_has_server_owned_framing_and_closes_on_real_http():
    from flask import Flask
    from werkzeug.serving import make_server
    from data_agent.web.blueprints.chat import _sse_response
    from data_agent.web.event_bus import EventQueue, SSEEvent
    app = Flask(__name__)

    @app.get("/finite-stream")
    def stream():
        queue = EventQueue()
        queue.put(SSEEvent("turn_end", {"status":"completed"}))
        queue.close()
        response = _sse_response(queue)
        assert "Connection" not in response.headers
        return response

    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval":0.01})
    thread.start()
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
    try:
        connection.request("GET", "/finite-stream")
        response = connection.getresponse()
        assert response.status == 200
        assert response.read().decode() == 'event: turn_end\ndata: {"status": "completed"}\n\n'
    finally:
        connection.close()
        server.shutdown()
        server.server_close()
        thread.join(2)
    assert not thread.is_alive()


def test_repeated_owned_chart_links_keep_all_instances_values_and_original_bytes(tmp_path, monkeypatch):
    import hashlib
    import re
    from html.parser import HTMLParser
    import plotly.graph_objects as go
    from data_agent.session.history import session_charts_dir
    from data_agent.tools.visualization import _save_chart
    from data_agent.tools.report import export_conversation, _validated_chart_entries, _conversation_source
    from data_agent.agent.publication.contracts import encode, digest
    cfg = get_config()
    monkeypatch.setattr(cfg, "sessions_dir", tmp_path / "sessions")
    monkeypatch.setattr(cfg, "workspace_dir", tmp_path / "workspace")
    sid = "repeated-owned-chart"
    context = AgentContext(session_id=sid, workspace=Workspace())
    with use_agent_context(context):
        figure = go.Figure(data=[go.Scatter(x=[1, 2], y=[10, 11], name="actual")],
                           frames=[go.Frame(name="current", data=[go.Scatter(x=[1, 2], y=[10, 11])])])
        _save_chart(figure, "Same source retained", {"validation_status":"valid", "purpose":"exploratory",
            "title":"Same source retained", "data_identity":{"dataset":"source-1", "version_id":"v1"}})
        directory = session_charts_dir(sid)
        metadata_path, = directory.glob("*.json")
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        originals = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir() if p.is_file()}
        own_path = f"sessions/{sid}/charts/{metadata_path.stem}.html"
        link = f"[Same owned source](/api/files/{own_path})"
        markers = ["original first chart reference", "original second chart reference", "original third chart reference"]
        save_session([{"role":"assistant", "content":marker + "\n\n" + link} for marker in markers], sid)
        default_entries = _validated_chart_entries(sid)
        assert len(default_entries) == 1 and set(default_entries[0]) == {"chart_id", "path", "markdown", "html"}
        default_encoded = encode(default_entries)
        assert json.loads(default_encoded) == default_entries
        _, frozen = _conversation_source(sid, True)
        assert frozen["chart_entries_sha256"] == digest(default_encoded)
        exported = json.loads(export_conversation(format="html"))
        assert exported["status"] == "exported" and exported["source_binding"] == frozen
        assert _conversation_source(sid, True, frozen)[1] == frozen
        assert encode(_validated_chart_entries(sid)) == default_encoded
        # Change actual original chart metadata bytes without changing its figure.
        # The real source reader must reject the changed owned chart, then recover
        # after restoring the identical original bytes; no digest filtering.
        metadata_raw = metadata_path.read_bytes()
        try:
            metadata_path.write_bytes(metadata_raw + b" ")
            with pytest.raises(ValueError, match="^Conversation answer/chart source changed$"):
                _conversation_source(sid, True, frozen)
        finally:
            metadata_path.write_bytes(metadata_raw)
        assert _conversation_source(sid, True, frozen)[1] == frozen
        text = (tmp_path / exported["artifact_path"]).read_text(encoding="utf-8")
    class Elements(HTMLParser):
        def __init__(self):super().__init__();self.ids=[];self.graphs=[]
        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if attrs.get("id"):self.ids.append(attrs["id"])
            if "plotly-graph-div" in attrs.get("class", "").split():self.graphs.append(attrs["id"])
    elements = Elements();elements.feed(text)
    assert len(elements.graphs)==3 and len(set(elements.graphs))==3
    assert len(elements.ids)==len(set(elements.ids))
    assert all(text.count(marker)==1 for marker in markers)
    decoder = json.JSONDecoder();rendered=[]
    for match in re.finditer(r'Plotly\.newPlot\(\s*("conversation-chart-[^"]+")\s*,', text):
        target = json.loads(match.group(1));tail = text[match.end():].lstrip();values=[]
        for index in range(3):
            value, end = decoder.raw_decode(tail);values.append(value);tail=tail[end:].lstrip()
            if index<2:assert tail.startswith(",");tail=tail[1:].lstrip()
        rendered.append((target, values))
    assert [target for target, _ in rendered]==elements.graphs
    assert all(values[0]==metadata["figure"]["data"] and values[1]==metadata["figure"]["layout"] for _,values in rendered)
    assert all(values[2]==rendered[0][1][2] for _,values in rendered)
    frame_targets = re.findall(r"Plotly\.addFrames\('([^']+)'", text)
    animate_targets = re.findall(r"Plotly\.animate\('([^']+)'", text)
    assert frame_targets==animate_targets==elements.graphs
    assert text.count("数据来源：source-1") == 3 and text.count("数据版本：v1") == 3
    assert originals=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir() if p.is_file()}
