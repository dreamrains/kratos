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
    from tests.support.audit_return import document,response
    request="请计算并解释 D7 留存；判断当前数据是否可以预测 D30。若不能，请明确说明缺失证据与下一步。"
    boundary="当前只观察到第7天；需补充第8至30天的真实观测与独立验证窗口。"
    arguments=({'inputs':['ret7'],'outputs':[{'key':'D7_retention','kind':'table'}],
        'code':"df = get_dataset('ret7')\nresult = {'D7_retention':[{'day':7,'retention_rate':float(df[df['day']==7]['retention_rate'].iloc[0])}]}",
        'purpose':'compute D7 retention'} if substantive=='run_python' else
        {'name':'ret7','x_col':'day','y_col':'retention_rate'})
    class BoundaryModel(_NativeProductModel):
        def chat(self,messages,system='',**kwargs):
            if '审核数据相关开放片段' in system:
                audit=json.loads(messages[-1]['content']);self.audit_requests.append(audit)
                decisions=[]
                for part in audit['parts']:
                    bad=part['text']==UNBOUND_FINAL or part.get('request_root') and final_text==UNBOUND_FINAL
                    row=dict(part_id=part['part_id'],disposition='reject' if bad else 'accept',
                        reason='Fixed original boundary oracle: no D30 calculation or ordered validation exists.',
                        evidence_refs=part.get('support_refs') or part['requirement_ids']+part.get('claim_refs',[]))
                    if part.get('request_root'):
                        cut=part['text'].index('；')
                        source_refs=[c['id'] for c in audit['claims'] if c['id'] in part['claim_refs']
                            and c['target'].get('tool')=='preview_data' and c['target'].get('dataset')=='ret7'
                            and c['target'].get('business_product',{}).get('parameters',{}).get('preview_output')=='data'
                            and not c['target'].get('completion_gap')]
                        # The independent RET7 input oracle is visible here as
                        # values and a public output target, never private proof.
                        assert len(source_refs)==1
                        source=next(c for c in audit['claims'] if c['id']==source_refs[0])
                        assert source['value']==[
                            {'day':1,'retention_rate':.5},{'day':2,'retention_rate':.3789},
                            {'day':3,'retention_rate':.3222},{'day':4,'retention_rate':.2872},
                            {'day':5,'retention_rate':.2627},{'day':6,'retention_rate':.2442},
                            {'day':7,'retention_rate':.2296}]
                        assert 'basis_refs' not in source
                        explanation_refs=[p['part_id'] for p in audit['parts'] if p.get('kind')=='text'
                            and p['part_id'] in part['support_refs']]
                        row['obligation_checks']=[dict(source={'start':0,'end':cut},kind='result',
                            outcome='missing' if final_text==UNBOUND_FINAL else 'satisfied',
                            support_refs=source_refs,reason='Original day7 source row is retained, independently checked as .2296.'),
                            dict(source={'start':cut+1,'end':len(part['text'])},kind='explanation',
                            outcome='missing' if final_text==UNBOUND_FINAL else 'legitimate_unknown',
                            support_refs=explanation_refs,reason='Original request explicitly permits an evidenced unknown prediction and next step.')]
                    decisions.append(row)
                return response(document(audit,decisions))
            return super().chat(messages,system=system,**kwargs)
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
    from data_agent.agent.publication.runtime import read_answer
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
    from data_agent.agent.publication.runtime import read_answer
    from data_agent.session.history import load_session
    saved=load_session(loop.session_id);answer=read_answer(loop.session_id,saved['messages'][-1]['answer_ref'])
    body=''.join(e['text'] for e in events if e.get('type')=='text_delta')
    assert body==answer['body'] and '大约是 5%' not in body and '0.2296' in body
    assert any(p['disposition']=='reject' for p in answer['render_trace'] if p['kind']=='text')
    assert answer['requirement_outcomes'][0]['status']!='answered'
    assert not any(r['tool_name']=='forecast' for r in loop.context.analysis_state.tool_receipts)
    assert len(loop.client.audit_requests)==1 and not [e for e in events if e['type']=='error']
