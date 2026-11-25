import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
import json
from copy import deepcopy
from tests.test_trusted_publication_semantics import engine

from data_agent.agent.context import AgentContext, use_agent_context
from data_agent.config import get_config
from data_agent.session.history import save_session
from data_agent.session.workspace import Workspace
from data_agent.tools.report import export_session_history


def _use_tmp_sessions(tmp_path):
    cfg = get_config()
    old_sessions = cfg.sessions_dir
    cfg.sessions_dir = tmp_path / "sessions"
    return cfg, old_sessions


def test_export_conversation_supports_markdown_and_html(tmp_path):
    cfg, old_sessions = _use_tmp_sessions(tmp_path)
    session_id = "export_basic"
    save_session(
        [
            {"role": "user", "content": "Analyze revenue"},
            {
                "role": "assistant",
                "content": "## Conclusion\nRevenue increased, with a short sample-window limitation.",
            },
        ],
        session_id,
    )
    ctx = AgentContext(session_id=session_id, workspace=Workspace())

    try:
        with use_agent_context(ctx):
            md_result = export_session_history(session_id,format="markdown")
            html_result = export_session_history(session_id,format="html")

        assert md_result["artifact_path"].endswith(".md")
        assert html_result["artifact_path"].endswith(".html")
        assert (tmp_path / md_result["artifact_path"]).exists()
        assert (tmp_path / html_result["artifact_path"]).exists()
    finally:
        cfg.sessions_dir = old_sessions


def test_web_export_pdf_uses_existing_converter(tmp_path):
    cfg, old_sessions = _use_tmp_sessions(tmp_path)
    session_id = "web_export"
    save_session(
        [
            {"role": "user", "content": "Analyze funnel"},
            {
                "role": "assistant",
                "content": "The registration-to-payment step has the largest drop-off.",
            },
        ],
        session_id,
    )

    try:
        from data_agent.web.app import create_app

        app = create_app()
        client = app.test_client()

        pdf_resp = client.get(f"/api/sessions/{session_id}/export?format=pdf")

        assert pdf_resp.status_code == 200
        body = pdf_resp.get_json()
        assert body["format"] == "pdf"
        assert body["status"] in {"exported", "degraded"}
        assert body["outputs"]
        assert "source_binding" in body
    finally:
        cfg.sessions_dir = old_sessions


def test_removed_report_route_has_no_compatibility_endpoint(tmp_path):
    cfg, old_sessions = _use_tmp_sessions(tmp_path)
    session_id = "web_report_deprecated"
    save_session(
        [
            {"role": "user", "content": "Summarize the analysis"},
            {"role": "assistant", "content": "Use the conversation synthesis instead."},
        ],
        session_id,
    )

    try:
        from data_agent.web.app import create_app

        client = create_app().test_client()

        response = client.get(f"/api/sessions/{session_id}/report")
        assert response.status_code == 404
    finally:
        cfg.sessions_dir = old_sessions


def test_export_includes_publication_receipt_and_pending_findings(engine):
    """Exports carry the same accepted source and explicit evidence gap."""
    from tests.test_n2_multiturn_context import ReturnAuthor, SUM, original_request_gap, run
    from tests.test_native_business_contracts import seed

    loop, cfg = engine
    seed(loop)
    sdk = []
    measured = run(loop, ReturnAuthor("当前 amount 合计", [
        ('start_analysis', {'datasets': ['orders']}), SUM,
    ], ('start_analysis', 'describe_dataset'), [], statistic='sum'), sdk, streaming=True)
    total, = [row for row in measured['source_snapshot']['claims']
              if row['target'].get('statistic') == 'sum' and row['target'].get('metric') == 'amount']
    assert total['value'] == 180 and "180" in measured['body']
    rid = total['basis_refs'][0]['receipt_id']

    class EvidenceGap(ReturnAuthor):
        def review_live(self, view):
            return original_request_gap(super().review_live(view), view, self.original,
                                        "没有可核证据识别对订单量的因果影响。")

    gap = run(loop, EvidenceGap("订单量因果影响", [], 'none',
        [{'purpose': 'limitation', 'text': '当前证据不足，无法判定对订单量的因果影响。'}]),
        sdk, streaming=True)
    assert gap['requirement_outcomes'][0]['status'] != 'answered'
    for fmt in ("markdown","html"):
        result=export_session_history(loop.session_id,format=fmt)
        text=(cfg.sessions_resolved.parent/result["artifact_path"]).read_text(encoding="utf-8")
        assert "接受答案来源" in text and all(row["answer_id"] in text for row in (measured, gap))
        assert rid in text and "原需求交付" in text
        assert gap['requirement_outcomes'][0]['status'] in text and "订单量因果影响" in text
        assert "180" in text and "证据不足" in text
        from data_agent.web.app import create_app
        from data_agent.session.public_messages import public_artifacts
        from contextvars import Context
        raw=(cfg.sessions_resolved.parent/result['artifact_path']).read_bytes()
        for catalog in (public_artifacts(loop.session_id,context=loop.context),Context().run(lambda:public_artifacts(loop.session_id))):
            assert any(row['path']==result['artifact_path'] for row in catalog)
        with create_app().test_client() as http:
            response=http.get('/api/files/'+result['artifact_path'])
            assert response.status_code==200 and response.data==raw



def test_chart_exports_keep_values_and_status_without_internal_metadata(tmp_path):
    from data_agent.tools.report import _validated_chart_entries
    from data_agent.session.history import session_charts_dir
    cfg, old_sessions = _use_tmp_sessions(tmp_path)
    try:
        charts = session_charts_dir("export_projection")
        metadata = {"title": "Observed values", "validation_status": "valid", "purpose": "exploratory",
                    "figure": {"data": [{"type": "bar", "x": [1, 2], "y": [10, 11]}]},
                    "data_identity": {"dataset": "sales", "version_id": "v_current",
                                      "source_path": "C:/private/internal/source.csv", "fingerprint": "private-fingerprint"},
                    "evidence_ids": [], "static_image": {"status": "failed"}}
        (charts / "observed.json").write_text(json.dumps(metadata), encoding="utf-8")
        (charts / "observed.html").write_text("chart", encoding="utf-8")
        from data_agent.session.history import register_artifact
        register_artifact('export_projection', 'sessions/export_projection/charts/observed.html', 'chart', 'Observed values')
        entry = _validated_chart_entries("export_projection")[0]
        for body in (entry["markdown"], entry["html"]):
            assert "sales" in body and "v_current" in body and "探索图" in body
            assert "source_path" not in body and "private/internal" not in body
            assert "evidence_ids" not in body and "private-fingerprint" not in body
        assert '"y":[10,11]' in entry["html"]
        assert json.loads((charts / "observed.json").read_text("utf-8")) == metadata
    finally:
        cfg.sessions_dir = old_sessions


from pathlib import Path
from html.parser import HTMLParser
import pytest
from tests.conftest import forbid_unmocked_provider_requests
class _Tags(HTMLParser):
 def __init__(self):super().__init__();self.tags=[];self.text=[]
 def handle_starttag(self,tag,attrs):self.tags.append((tag,attrs))
 def handle_data(self,value):self.text.append(value)
@pytest.mark.parametrize('text',['D onerror=ops','Docs javascript:reference','plain record','<img src=x onerror=bad>','[click](javascript:alert(1))','[click](vbscript:bad)','[click](data:text/html;base64,PHNjcmlwdD4=)','[click](&#106;avascript:alert(1))','[click](java&#x73;cript:bad)','[click](JaVaScRiPt:bad)','<script>alert(1)</script>','[ok](https://example.test/path)'])
def test_s3_html_existing_renderer_preserves_literal_values_and_blocks_active_payloads(text):
 from data_agent.tools.report import _markdown_to_html
 html=_markdown_to_html(text);p=_Tags();p.feed(html)
 if text in ['D onerror=ops','Docs javascript:reference','plain record']:assert ''.join(p.text).strip()==text
 assert not any(t in ['script','img','iframe'] or any(k.lower().startswith('on') or k in ['href','src'] and str(v).lower().startswith(('javascript:','vbscript:','data:text/html')) for k,v in attrs) for t,attrs in p.tags)
 if text.startswith('[ok]'):assert ('a',[('href','https://example.test/path')]) in p.tags


def test_s3_html_business_cell_keeps_literal_newline_and_safe_special_characters():
 from data_agent.tools.report import _markdown_to_html
 from data_agent.agent.publication.renderer import _table
 class Cells(HTMLParser):
  def __init__(self):super().__init__();self.cells=[];self.current=None;self.tags=[]
  def handle_starttag(self,tag,attrs):
   self.tags.append((tag,attrs))
   if tag=='td':self.current=[]
  def handle_data(self,text):
   if self.current is not None:self.current.append(text)
  def handle_endtag(self,tag):
   if tag=='td':self.cells.append(''.join(self.current));self.current=None
 text='A|<img src=x onerror=bad>\nDocs javascript:reference [link]'
 p=Cells();p.feed(_markdown_to_html(_table(['group'],[[text]])))
 assert p.cells==[text] and not any(t=='img' or any(k.startswith('on') for k,v in attrs) for t,attrs in p.tags)


@pytest.mark.parametrize('original',['  保留开头与结尾  \n','原文后有空格   '])
def test_exact_accepted_answer_export_preserves_whitespace_and_source_binding(engine,original):
    from tests.test_trusted_publication_runtime import request
    from data_agent.agent.publication.contracts import encode
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from data_agent.web.app import create_app
    loop,cfg=engine;request(loop,'请解释一般分析方法',kind='knowledge');snap=component_snapshot(loop);rid=snap.as_dict()['requirements'][0]['id'];body,error=component_candidate(loop,snapshot=component_snapshot(loop),sections=_component_json.loads(encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':[rid],'parts':[{'kind':'text','purpose':'knowledge','text':original,'claim_refs':[]}]}]})).get('sections', []));assert error is None and body==original;assert persist_component_answer(loop,{'role':'assistant'},body) is None;message=load_session(loop.session_id)['messages'][-1]
    direct=export_assistant_reply(loop.session_id,body,'md');assert 'artifact_path' in direct;path=cfg.sessions_resolved.parent/direct['artifact_path'];assert body in path.read_text(encoding='utf-8')
    app=create_app()
    with app.test_client() as http:
        response=http.post('/api/sessions/'+loop.session_id+'/export-reply',json={'reply_id':message['reply_id'],'format':'markdown'});assert response.status_code==200;result=response.get_json();assert body in (cfg.sessions_resolved.parent/result['artifact_path']).read_text(encoding='utf-8')



@pytest.mark.parametrize("route",["assign","projection"])
@pytest.mark.parametrize("accepted",[False,True])
def test_s3_r07_execution_notice_keeps_accepted_reply_identity_separate(route,accepted):
    from data_agent.session.public_messages import assign_reply_ids,assistant_replies
    answer={"role":"assistant","content":"原接受答案：3行。","reply_id":"original_reply"}
    if accepted:answer.update(answer_id="original_answer",answer_ref={"answer_id":"original_answer"},answer_sha256="original_digest")
    notice={"role":"assistant","content":"执行失败：冲突回答。"}
    if route=="projection":notice["reply_id"]="failure_reply"
    messages=[{"role":"user","content":"计算全表记录数。"},answer,notice]
    if route=="assign":
        assign_reply_ids(messages)
        assert (messages[1]["reply_id"]!=messages[2]["reply_id"]) is accepted
        assert messages[1]["reply_id"]=="original_reply"
    else:
        replies=assistant_replies(messages,"s3_identity")
        assert len(replies)==(2 if accepted else 1)
        assert replies[0]["reply_id"]=="original_reply"
        if accepted:
            assert replies[0]["content"]==answer["content"] and replies[0]["answer_ref"]==answer["answer_ref"]
            assert replies[1]["reply_id"]=="failure_reply" and not replies[1].get("answer_ref")


@pytest.mark.parametrize("route", ["public", "grouped", "writer"])
def test_s3_r07_historical_reply_collision_is_read_only(route):
    from copy import deepcopy
    from data_agent.session.public_messages import assign_reply_ids, public_messages, assistant_replies
    # Real archived AA/reference bytes qualify the identity preflight. Only
    # the colliding presentation ID/notice is constructed in this grouping
    # witness; protocol read-only behavior has its own session API witness.
    import hashlib
    from pathlib import Path
    root = Path(__file__).parent / 'fixtures' / 'h03_legacy_execution'
    original_bytes = (root / 'original_answer.json').read_bytes()
    state_bytes = (root / 'original_first_snapshot.json').read_bytes()
    assert hashlib.sha256(original_bytes).hexdigest() == 'f8ecb3f176d7e30bdb920082c87a0a44da8bb3a444d1ca5981c5940033bc669f'
    assert hashlib.sha256(state_bytes).hexdigest() == '686b10432a88550c70365b670f0e08be91167832c64d317a29f984708505c182'
    accepted = json.loads(original_bytes)
    state = json.loads(state_bytes)['analysis']['state']
    reference = next(ref for ref in state['accepted_answers'] if ref['answer_id'] == accepted['answer_id'])
    assert reference['sha256'] == 'sha256:' + hashlib.sha256(original_bytes).hexdigest()
    answer = {'role':'assistant', 'content':accepted['body'], 'reply_id':'original_reply',
              'answer_id':accepted['answer_id'], 'answer_ref':deepcopy(reference),
              'answer_sha256':accepted['content_sha256']}
    notice = {"role": "assistant", "content": "执行失败：冲突回答。", "reply_id": "original_reply"}
    messages = [{"role": "user", "content": "计算全表记录数。"}, answer, notice]
    original = deepcopy(messages)
    if route == "writer":
        assign_reply_ids(messages)
        assert messages == original, "Saving legacy history must not migrate persisted reply identities."
        return
    project = public_messages if route == "public" else assistant_replies
    replies = [m for m in project(messages, "historical_collision") if m.get("role", "assistant") == "assistant"]
    assert messages == original
    assert replies == [m for m in project(messages, "historical_collision") if m.get("role", "assistant") == "assistant"]
    assert len(replies) == 2
    assert replies[0]["reply_id"] == answer["reply_id"] and replies[0]["content"] == answer["content"]
    assert replies[0]["answer_ref"] == answer["answer_ref"]
    assert replies[1]["reply_id"].startswith("legacy_") and replies[1]["reply_id"] != answer["reply_id"]
    assert replies[1]["content"] == notice["content"] and not replies[1].get("answer_ref")


_HOST_COMPARISON_DETAILS = '<details><summary>观测与日均详情</summary>'


@pytest.mark.parametrize('summary',['观测与日均详情','原方法与范围审计详情','源整体审计'])
def test_host_comparison_disclosure_contains_real_tables_without_literal_markup(summary):
    from data_agent.agent.publication.renderer import _table
    from data_agent.tools.report import _markdown_to_html

    source = ('<details><summary>'+summary+'</summary>' + '\n\n'
              + _table(['时段', '原始数', '有效数'], [['前期', 12, 11], ['后期', 7, 7]])
              + '\n\n</details>')
    rendered = _markdown_to_html(source)
    parsed = _Tags()
    parsed.feed(rendered)
    assert parsed.tags.count(('details', [])) == 1
    assert parsed.tags.count(('summary', [])) == 1
    assert parsed.tags.count(('table', [])) == 1
    assert rendered.index('<details>') < rendered.index('<table>') < rendered.index('</details>')
    assert summary in ''.join(parsed.text)
    assert '<details>' not in ''.join(parsed.text)
    assert all(value in ''.join(parsed.text) for value in ['前期', '后期', '12', '11', '7'])


@pytest.mark.parametrize('summary',['观测与日均详情','原方法与范围审计详情','源整体审计'])
@pytest.mark.parametrize('form', ['code', 'inline', 'cell', 'entities', 'attribute', 'other_summary', 'same_block_payload'])
def test_literal_and_noncanonical_disclosures_remain_inert_in_exports(form,summary):
    from html import escape as html_escape
    from data_agent.agent.publication.renderer import _table
    from data_agent.tools.report import _markdown_to_html

    opener='<details><summary>'+summary+'</summary>'
    marker = opener + '\n\n正文\n\n</details>'
    source = {
        'code': '```html\n' + marker + '\n```',
        'inline': '`' + opener + '`',
        'cell': _table(['原字段'], [[opener]]),
        'entities': html_escape(marker),
        'attribute': marker.replace('<details>', '<details open ontoggle="bad()">'),
        'other_summary': marker.replace(summary, '原始用户输入'),
        'same_block_payload': opener + '<img src=x onerror=bad()>',
    }[form]
    rendered = _markdown_to_html(source)
    parsed = _Tags()
    parsed.feed(rendered)
    assert not any(tag in {'details', 'summary'} for tag, _ in parsed.tags)
    assert (summary if form != 'other_summary' else '原始用户输入') in ''.join(parsed.text)
    assert not any(key.startswith('on') for _, attrs in parsed.tags for key, _ in attrs)


@pytest.mark.parametrize('payload', [
    '<script>bad()</script>',
    '<img src=x onerror="bad()">',
    '<svg onload="bad()"><script>bad()</script></svg>',
    '<iframe src="https://example.test/"></iframe>',
    '<style>body{display:none}</style>',
    '[click](javascript:bad)',
    '[click](&#106;avascript:bad)',
    '[click](data:text/html;base64,PHNjcmlwdD4=)',
])
def test_comparison_disclosure_never_enables_raw_payloads_or_unsafe_urls(payload):
    from data_agent.tools.report import _markdown_to_html

    rendered = _markdown_to_html(_HOST_COMPARISON_DETAILS + '\n\n' + payload + '\n\n</details>')
    parsed = _Tags()
    parsed.feed(rendered)
    assert parsed.tags.count(('details', [])) == 1
    assert not any(tag in {'script', 'img', 'svg', 'iframe', 'style'} for tag, _ in parsed.tags)
    assert not any(key.lower().startswith('on') or key in {'href', 'src'}
                   and str(value).lower().startswith(('javascript:', 'vbscript:', 'data:text/html'))
                   for _, attrs in parsed.tags for key, value in attrs)


@pytest.mark.parametrize('scenario', ['M01', 'M03'])
def test_current_comparison_exports_render_same_saved_details_through_cold_http(
        engine, tmp_path, monkeypatch, scenario):
    from contextvars import Context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from tests.test_n2_publication_simplification import run_original
    from tests.test_shared_contract_normal_chains import _app

    from plotly.graph_objects import Figure
    def unavailable_png(*args, **kwargs):
        raise OSError('Optional PNG unavailable; original HTML is required.')
    monkeypatch.setattr(Figure, 'to_image', unavailable_png)
    loop, saved, answer, main, reviewer = run_original(engine, tmp_path, scenario)
    count = answer['body'].count(_HOST_COMPARISON_DETAILS)
    assert count == (5 if scenario == 'M01' else 6)
    cfg = engine[1]
    sid = loop.session_id
    answer_path = cfg.sessions_resolved / sid / saved['answer_ref']['path']
    original_bytes = answer_path.read_bytes()
    receipts = json.dumps(loop.context.analysis_state.tool_receipts, sort_keys=True)
    calls = len(main.views), len(reviewer.wire)

    def cold_exports():
        app, manager = _app(object(), object())
        with app.test_client() as http:
            current = manager.get_or_create(session_id=sid)
            with use_agent_context(current.context):
                assert read_answer(sid, saved['answer_ref']) == answer
            public = http.get('/api/sessions/' + sid).get_json()
            formal, = [m for m in public['messages'] if m.get('answer_id') == answer['answer_id']]
            for route in ('reply', 'session'):
                if route == 'reply':
                    response = http.post('/api/sessions/' + sid + '/export-reply', json={
                        'reply_id': formal['reply_id'], 'format': 'html'})
                else:
                    response = http.get('/api/sessions/' + sid + '/export?format=html')
                assert response.status_code == 200, response.get_json()
                result = response.get_json()
                artifact = result['artifact_path']
                downloaded = http.get('/api/files/' + artifact)
                assert downloaded.status_code == 200
                raw = downloaded.get_data()
                assert raw == (cfg.sessions_resolved.parent / artifact).read_bytes()
                parsed = _Tags()
                parsed.feed(raw.decode('utf-8'))
                assert parsed.tags.count(('details', [])) == count
                assert parsed.tags.count(('summary', [])) == count
                assert '<details>' not in ''.join(parsed.text)
                assert '观测与日均详情' in ''.join(parsed.text)
                assert answer['answer_id'] in raw.decode('utf-8')
                assert answer_path.read_bytes() == original_bytes
            assert json.dumps(current.context.analysis_state.tool_receipts, sort_keys=True) == receipts
            with use_agent_context(current.context):
                assert read_answer(sid, saved['answer_ref']) == answer
    Context().run(cold_exports)
    assert (len(main.views), len(reviewer.wire)) == calls


def test_native_export_and_download_use_the_same_exact_persisted_answer(engine,monkeypatch):
    from tests.test_n2_multiturn_context import ReturnAuthor,SUM,run
    from tests.test_native_business_contracts import seed
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    from data_agent.web.app import create_app
    import data_agent.tools.report as report
    loop,cfg=engine;seed(loop)
    answer=run(loop,ReturnAuthor('当前 amount 合计',[
        ('start_analysis',{'datasets':['orders']}),SUM],('start_analysis','describe_dataset')),[])
    original='将同一已保存公开会话导出为HTML，不重算原答案。'
    args={'format':'html'}
    native_operation_request(loop,original,['export_conversation'])
    rid,queued=native_tool_receipt(loop,'registry','export_conversation',args)
    assert rid and queued['status']=='deferred',queued
    from tests.support.publication_runtime import finish_deferred_report
    exported=finish_deferred_report(loop,original,args)
    references=deepcopy(loop.context.analysis_state.accepted_answers)
    receipts=deepcopy(loop.context.analysis_state.tool_receipts)
    def forbidden(*args,**kwargs):raise AssertionError('HTTP download cannot invoke a model tool')
    monkeypatch.setattr(report,'export_conversation',forbidden)
    with create_app().test_client() as http:
        response=http.get('/api/sessions/'+loop.session_id+'/export?format=html')
        assert response.status_code==200,response.get_json()
        downloaded=response.get_json()
        assert downloaded['source_binding']['answer_refs'][:len(exported['source_binding']['answer_refs'])]==exported['source_binding']['answer_refs']
        assert downloaded['parameters']==exported['parameters']
        for result in (exported,downloaded):
            file=cfg.sessions_resolved.parent/result['artifact_path']
            text=file.read_text(encoding='utf-8')
            assert answer['answer_id'] in text and '180' in text
            assert http.get('/api/files/'+result['artifact_path']).status_code==200
        assert http.get('/api/sessions/'+loop.session_id+'/export?format=unknown').status_code==400
    assert loop.context.analysis_state.accepted_answers==references
    assert loop.context.analysis_state.tool_receipts==receipts


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('target',['current_answer','conversation'])
@pytest.mark.parametrize('verdict',['accept','gap','unavailable','capacity'])
def test_report_title_is_the_exact_once_reviewed_text_before_any_export(engine,route,target,verdict):
    from contextvars import Context
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame,prepare_terminal_draft
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.session.history import load_session,list_artifacts
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt,_NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.native_publication_cases import _operation_spec
    from tests.test_core_business_scope import scope
    loop,cfg=engine
    historical=None
    if route=='registry' and target=='conversation' and verdict=='accept':
        warm=_NativeProductModel('Historical report: conversion remained limited; extrapolation was not validated.',None,None,None,[])
        loop.client=loop.auxiliary_llm_client=warm
        loop.run_turn_structured('Save the original historical method report for later export.')
        historical=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])['body']
    title='Original <report> & 🧪' if verdict=='accept' else 'PRIVATE_REPORT_Alice'
    if verdict=='capacity':title='Original capacity title '+('x'*13000)+' END_TITLE'
    args={'title':title,'format':'html','include_charts':False,'reply_target':target}
    original='Export the exact requested source with its proposed title only if that title is accepted; retain the saved answer and original export request on refusal.'
    native_operation_request(loop,original,['export_conversation'])
    author=authorize_existing_request(loop,permitted=['export_conversation'],
        business_scope=scope(datasets=(),operations=('conversation_export',)),
        proposed=[ToolCall('original_report','export_conversation',args)])
    rid,queued=native_tool_receipt(loop,route,'export_conversation',args)
    assert rid and queued['status']=='deferred' and not list_artifacts(loop.session_id)
    assert resolve_operation_effect(session_id=loop.session_id,receipt_id=rid) is None
    class Review(_NativeProductModel):
        def review_live(self,view):
            parts=[part for part in view['parts'].values() if part.get('purpose')=='report_title']
            assert len(parts)==1 and parts[0]['text']==title
            assert 'execution_context_ref' not in parts[0]
            report=parts[0]['report_source'];bound=parts[0]['report_title_binding']
            assert bound['receipt_id']==rid and bound['reply_target']==target and report['target']==target
            from data_agent.agent.publication.contracts import digest
            assert bound['source_sha256']==digest(encode(report))
            if target=='current_answer':assert report['content_ref']=='rendered_candidate'
            else:
                receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
                assert report['source_binding']==receipt['operation_binding']['source_snapshot']
                if historical is not None:
                    assert any(row.get('role')=='assistant' and row.get('content')==historical for row in report['public_messages'])
                    assert historical not in view['rendered_candidate']
            assert view['current_disclosure']['decision']=='allow'
            if verdict=='capacity':
                from copy import copy
                from data_agent.agent.publication.live_review import INSTRUCTIONS
                from data_agent.llm.request_policy import resolve_request_budget,RequestCapacityError
                tiny=copy(cfg);tiny.model_max_input_tokens=1
                assert len(parts[0]['text'])>12000 and parts[0]['text'].endswith(' END_TITLE')
                self.audit_requests.append(deepcopy(view))
                with pytest.raises(RequestCapacityError) as refused:
                    resolve_request_budget(cfg.model_id,tiny,cfg.max_tokens).admit([
                        {'role':'system','content':INSTRUCTIONS},{'role':'user','content':encode(view)}])
                assert refused.value.code=='request_context_capacity'
                raise refused.value
            response=super().review_live(view);document=json.loads(response.text)
            for slot,part in view['parts'].items():
                if part.get('purpose')=='report_title':document['decisions'][slot]={'disposition':verdict,'reason':'Independent exact title fixture.'}
            return Response(text=encode(document))
    reviewer=Review('',None,'export_conversation',args,[],review_original=original,
        review_proposals=[_operation_spec('export_conversation',args)],expected_result_available=False)
    loop.auxiliary_llm_client=reviewer
    if verdict=='unavailable':
        def unavailable(*args,**kwargs):raise RuntimeError('original once review unavailable')
        reviewer.chat_once=unavailable
    runtime.publication_prompt(loop)
    frame=RequestFrame.capture(loop,tools=loop._tools_for_current_round());loop._active_request_frame=frame
    response=Response(tool_calls=[ToolCall('original_title_answer','submit_answer',{'products':[],'content':[]})]);response.request_frame=frame
    prepared=prepare_terminal_draft(loop,response)
    body,error=runtime.publish(loop,prepared)
    assert error is None and not list_artifacts(loop.session_id) and title not in body
    if route=='registry' and target=='current_answer' and verdict=='accept':
        from data_agent.agent.publication.contracts import digest
        from data_agent.agent.publication.review_rules import validate_rule_context
        original_answer=deepcopy(loop._accepted_answer);original_service=loop._publication_service
        read=loop._publication_runtime;rules=getattr(loop,'_publication_rule_context',{})
        issue={'code':'repair_capacity_refusal','reason':'Bounded recovery-entry title retention fixture.'}
        def retained(answer):
            return runtime._publish_fallback(loop,read.snapshot,issue,prepared.as_dict(),prepared=prepared,retain_from=answer)
        def accepted_title(answer):
            return any(row.get('purpose')=='report_title' and row['disposition']=='accepted' for row in answer['render_trace'])
        try:
            assert accepted_title(retained(original_answer))
            wrong=deepcopy(original_answer)
            next(row for row in wrong['render_trace'] if row.get('purpose')=='report_title')['report_title_binding']['parameters_sha256']='sha256:'+'0'*64
            assert not accepted_title(retained(wrong))
            different_context=deepcopy(original_answer)
            next(row for row in different_context['render_trace'] if row.get('purpose')=='report_title')['report_context_sha256']='sha256:'+'0'*64
            assert not accepted_title(retained(different_context))
            changed=deepcopy(original_answer)
            changed['review_context']['current_disclosure']['decision']='deny'
            assert not accepted_title(retained(changed))
            layers=[*rules.get('layers',[]),{'scope':'session','source':'session:'+loop.session_id,
                'text':'Do not retain an old export title without review.'}]
            layers[-1]['sha256']=digest(layers[-1]['text'])
            loop._publication_rule_context=validate_rule_context({'layers':layers,'sha256':digest(encode(layers)),
                'prompt':'<project_rules>\n'+'\n---\n'.join(row['text'] for row in layers if row['text'].strip())+'\n</project_rules>'})
            assert not accepted_title(retained(original_answer))
            assert len(reviewer.audit_requests)==1
        finally:
            loop._publication_rule_context=rules
            loop._accepted_answer=original_answer;loop._publication_service=original_service
    title_trace,=[row for row in loop._accepted_answer['render_trace'] if row.get('purpose')=='report_title']
    assert (title_trace['disposition']=='accepted') is (verdict=='accept')
    assert title_trace['report_title_binding']['receipt_id']==rid and title_trace['proposed_text']==title
    assert loop._persist_accepted_answer({'role':'assistant','content':body},body) is None
    assert len(author.requests)==1 and len(reviewer.audit_requests)==(0 if verdict=='unavailable' else 1)
    effects=[effect for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='export_conversation'
        and (effect:=resolve_operation_effect(session_id=loop.session_id,receipt_id=row['id']))]
    assert len(effects)==(1 if verdict=='accept' else 0)
    if effects:
        output=cfg.sessions_resolved.parent/effects[0]['object']['name']
        content=output.read_text(encoding='utf-8')
        assert 'Original &lt;report&gt; &amp; 🧪' in content and '<report>' not in content
        if target=='current_answer':assert effects[0]['details']['source_reply']['answer_ref']==loop.context.analysis_state.accepted_answers[-1]
        else:
            actual=next(row for row in reversed(loop.context.analysis_state.tool_receipts) if row['tool_name']=='export_conversation')
            assert actual['operation_binding']['source_snapshot']==next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)['operation_binding']['source_snapshot']
    else:
        assert not list_artifacts(loop.session_id) and loop._post_commit_export_failed
    reference=loop.context.analysis_state.accepted_answers[-1]
    path=cfg.sessions_resolved/loop.session_id/reference['path'];raw=path.read_bytes()
    answer=read_answer(loop.session_id,reference);public,_=build_view(answer,'turn')
    assert 'PRIVATE_REPORT_Alice' not in encode(public)
    assert Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn'))[0]==public
    assert next(row for row in load_session(loop.session_id)['messages'] if row.get('answer_ref')==reference)['content']==body
    assert path.read_bytes()==raw
