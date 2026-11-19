"""P08-02: an evidenced boundary conclusion must finalize normally.

M02 through the real streaming loop: explicit Python inputs/outputs or an
original curve, D30 beyond observation, and one review of the retained boundary.
Retired fallback prompts and fabricated claim selectors are not current owners.
"""
import csv
import json
import os

import pytest


def _retention_workspace(tmp_path):
    inbox = tmp_path / "ws" / "inbox"
    inbox.mkdir(parents=True)
    fixture = inbox / "RET7.csv"
    with fixture.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["day", "retention_rate"])
        for day in range(1, 8):
            writer.writerow([day, round(0.5 * day ** -0.4, 4)])
    return tmp_path / "ws"


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    _retention_workspace(tmp_path)
    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path / "ws"))
    monkeypatch.setenv("SESSIONS_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("API_BASE", "http://127.0.0.1:9")
    monkeypatch.setenv("MCP_ENABLED", "false")
    monkeypatch.setenv("SKILL_AUTO_DISCOVER", "false")

    from data_agent import config as config_module
    from data_agent.config import AgentConfig

    monkeypatch.setattr(config_module, "_config", AgentConfig(
        WORKSPACE_DIR=tmp_path / "ws",
        SESSIONS_DIR=tmp_path / "sessions",
    ))


BOUNDARY_FINAL = (
    "D7 留存为 10%（当前 7 天观测内的描述性结果）。"
    "当前不能预测 D30：仅观测到 D7，缺少 D8—D30 观测与验证窗口；"
    "建议继续收集至第30天再验证。"
)
UNBOUND_FINAL = "D7 留存为 10%。D30 留存大约是 5%。"


def _run_boundary_turn(final_text, monkeypatch, substantive="run_python"):
    from data_agent.agent.loop import AgentLoop
    from data_agent.llm.client import Response
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.publication.contracts import encode
    request="请计算并解释 D7 留存；判断当前数据是否可以预测 D30。若不能，请明确说明缺失证据与下一步。"
    boundary="当前只观察到第7天；需补充第8至30天的真实观测与独立验证窗口。"
    arguments=({'inputs':['ret7'],'outputs':[{'key':'D7_retention','kind':'table'}],
        'code':"df = get_dataset('ret7')\nresult = {'D7_retention':[{'day':7,'retention_rate':float(df[df['day']==7]['retention_rate'].iloc[0])}]}",
        'purpose':'compute D7 retention'} if substantive=='run_python' else
        {'name':'ret7','x_col':'day','y_col':'retention_rate'})
    class BoundaryModel(_NativeProductModel):
        def review_live(self, view):
            self.audit_requests.append(view)
            source, = [claim for claim in view['claims']
                if claim['target'].get('tool') == 'preview_data' and claim['target'].get('dataset') == 'ret7'
                and view['claim_metadata'].get(claim['target']['business_product'].get('parameters_ref'), {}).get('preview_output') == 'data'
                and not claim['target'].get('completion_gap')]
            # The independent RET7 oracle receives the actual seven public
            # rows and output target. The host keeps the private receipt proof.
            assert source['value'] == [
                {'day':1,'retention_rate':.5},{'day':2,'retention_rate':.3789},
                {'day':3,'retention_rate':.3222},{'day':4,'retention_rate':.2872},
                {'day':5,'retention_rate':.2627},{'day':6,'retention_rate':.2442},
                {'day':7,'retention_rate':.2296}]
            assert 'basis_refs' not in source
            source_slot, = [slot for slot, ref in view['reference_slots'].items() if ref == source['id']]
            decisions = {slot: {'disposition': 'reject' if part['text'] == UNBOUND_FINAL else 'accept',
                'reason': 'No original D30 calculation or ordered validation.'} for slot, part in view['parts'].items()}
            coverage = {}
            for slot, part in view['coverage'].items():
                assert part['root'] and source_slot in part['supports']
                first, *remaining = part['origin_ranges']
                assert remaining and 'D7' in part['origin_ranges'][first]
                explanation = {p['support_ref']: True for p in view['parts'].values()
                               if p['kind'] == 'text' and p['support_ref'] in part['supports']}
                invalid = final_text == UNBOUND_FINAL
                coverage[slot] = {'disposition': 'reject' if invalid else 'accept',
                    'reason': 'The requested observed row and future boundary require distinct support.',
                    'obligation_checks': [
                        {'source': {'first': first, 'last': first}, 'kind': 'result',
                         'outcome': 'missing' if invalid else 'satisfied', 'support_refs': {source_slot: True},
                         'reason': 'Original day7 source row retained and checked as .2296.'},
                        {'source': {'first': remaining[0], 'last': remaining[-1]}, 'kind': 'explanation',
                         'outcome': 'missing' if invalid else 'legitimate_unknown', 'support_refs': explanation,
                         'reason': 'Original request permits an evidenced unknown with a concrete next step.'},
                    ]}
            return Response(text=encode({'command': 'submit_review', 'decisions': decisions, 'coverage': coverage}))
    model=BoundaryModel(request,'ret7',substantive,arguments,[],
        preparatory_calls=[('load_data',{'source':'RET7.csv','name':'ret7'})],
        terminal_content=[{'purpose':'limitation','text':boundary}] if final_text==BOUNDARY_FINAL else
            [{'purpose':'interpretation','text':UNBOUND_FINAL}])
    # A real preview after the substantive calculation remains permitted. It
    # neither supplies a forecast nor needs the retired fallback prompt guard.
    model.actions.append(('preview_data',{'name':'ret7'}))
    loop=AgentLoop(client=model,session_id='p08_m02_repro')
    events=list(loop.stream_turn(request))
    return loop,events


def test_m02_boundary_conclusion_finalizes_from_original_python_output(isolated_env,monkeypatch):
    loop,events=_run_boundary_turn(BOUNDARY_FINAL,monkeypatch)
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    saved=load_session(loop.session_id);answer=read_answer(loop.session_id,saved['messages'][-1]['answer_ref'])
    body=''.join(e['text'] for e in events if e.get('type')=='text_delta')
    assert body==answer['body'] and '0.2296' in body and '第8至30天' in body and '10%' not in body
    # AgentLoop ends after committed text. HTTP owns turn_end/run_state.
    assert events[-1]['type']=='text_delta' and saved['messages'][-1]['answer_ref']==loop.context.analysis_state.accepted_answers[-1]
    assert not [e for e in events if e['type']=='error']
    receipts=loop.context.analysis_state.tool_receipts
    assert sum(r['tool_name']=='run_python' for r in receipts)==1
    assert any(r['tool_name']=='preview_data' for r in receipts)
    # Full originals belong to the answer observer, not the semantic author.
    claims=answer['source_snapshot']['claims']
    python_claim=next(c for c in claims if c['target'].get('tool')=='run_python')
    assert python_claim['value']==[{'day':7,'retention_rate':.2296}]
    assert python_claim['target'].get('completion_gap')
    preview=next(c for c in claims if c['target'].get('tool')=='preview_data'
        and c['basis_refs'][0]['result_path']==['data'])
    assert preview['value'][-1]=={'day':7,'retention_rate':.2296}
    assert preview['basis_refs'][0]['receipt_id'] in {r['id'] for r in receipts if r['tool_name']=='preview_data'}
    assert len(loop.client.audit_requests)==1 and answer['audit_status']=='reviewed'
    assert not any('fallback_resolution_guidance' in m.get('content','') for m in loop.messages)
    assert answer['requirement_outcomes'][0]['status']=='answered'
    assert not any(r['tool_name']=='forecast' for r in receipts)
    assert not hasattr(loop.context.turn_state,"pending_fallback_resolution")


def test_m02_unbound_d30_prose_is_rejected_while_original_curve_survives(isolated_env,monkeypatch):
    loop,events=_run_boundary_turn(UNBOUND_FINAL,monkeypatch,substantive='curve_fitting')
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    saved=load_session(loop.session_id);answer=read_answer(loop.session_id,saved['messages'][-1]['answer_ref'])
    body=''.join(e['text'] for e in events if e.get('type')=='text_delta')
    assert body==answer['body'] and '大约是 5%' not in body and '0.2296' in body
    assert any(p['disposition']=='reject' for p in answer['render_trace'] if p['kind']=='text')
    assert answer['requirement_outcomes'][0]['status']!='answered'
    assert not any(r['tool_name']=='forecast' for r in loop.context.analysis_state.tool_receipts)
    assert len(loop.client.audit_requests)==1 and not [e for e in events if e['type']=='error']
