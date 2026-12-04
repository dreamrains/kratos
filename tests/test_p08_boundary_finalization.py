"""P08-02: an evidenced boundary conclusion must finalize normally.

M02 through the real streaming loop: explicit Python inputs/outputs or an
original curve, D30 beyond observation, and one review of the retained boundary.
Retired fallback prompts and fabricated claim selectors are not current owners.
"""

from data_agent.session.history import committed_answer_refs
from tests.support.publication_runtime import declare_review_original
import csv
import json
import os

import pytest


def _retention_workspace(tmp_path):
    inbox = tmp_path / "ws" / "inbox"
    inbox.mkdir(parents=True)
    fixture = inbox / "RET7.csv"
    from tests.support.slice3_original_inputs import _n_retention_input
    original, _, _ = _n_retention_input()
    original.rename(columns={'retention':'retention_rate'}).to_csv(fixture,index=False)
    return tmp_path / "ws"


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    _retention_workspace(tmp_path)
    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path / "ws"))
    monkeypatch.setenv("SESSIONS_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("API_BASE", "http://127.0.0.1:9")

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
    import data_agent.agent.loop as loop_module
    monkeypatch.setattr(loop_module,'_interaction_mode','web')
    from data_agent.agent.loop import AgentLoop
    from data_agent.llm.client import Response
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.agent.publication.contracts import encode
    request="请计算并解释 D7 留存；判断当前数据是否可以预测 D30。若不能，请明确说明缺失证据与下一步。"
    boundary="当前只观察到第7天；需补充第8至30天的真实观测与独立验证窗口。"
    arguments=({'inputs':['ret7'],'outputs':[{'key':'D7_retention','kind':'table'},{'key':'observation_plan','kind':'table'}],
        'code':"df = get_dataset('ret7')\nresult = {'D7_retention':[{'day':7,'retention_rate':float(df[df['day']==7]['retention_rate'].iloc[0])}], 'observation_plan':[{'next_day':int(df['day'].max())+1}]}",
        'purpose':'compute D7 retention'} if substantive=='run_python' else
        {'name':'ret7','x_col':'day','y_col':'retention_rate','value_scale':'fraction'})
    class BoundaryModel(_NativeProductModel):
        def chat(self,messages,system='',**kwargs):
            response=super().chat(messages,system=system,**kwargs)
            for call in response.tool_calls:
                if call.name!='submit_answer':continue
                from tests.support.component_drafts import model_product_slots
                from data_agent.agent.publication.answer_references import expand_reference_tables
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                refs=expand_reference_tables(view)
                part,=call.arguments['content']
                if final_text==BOUNDARY_FINAL:
                    plan_ids={row['ref'] for row in model_product_slots(view).values()
                              if row['kind']=='claim' and row['target'].get('tool')=='run_python'}
                    next_day,=[key for key,row in refs.items() if row['kind']=='quantity'
                               and row.get('claim_id') in plan_ids and row.get('path')==[0,'next_day']]
                    request_refs={number:next(key for key,row in refs.items()
                        if row['kind']=='request_literal' and row['text']==number) for number in ('7','30')}
                    part.pop('text')
                    part['runs']=[{'text':'当前只观察到第'},{'ref':request_refs['7']},
                        {'text':'天；需补充第'},{'ref':next_day,'display':{'style':'raw','decimals':0}},
                        {'text':'至'},{'ref':request_refs['30']},{'text':'天的真实观测与独立验证窗口。'}]
                else:
                    series={row['ref'] for row in model_product_slots(view).values()
                            if row['kind']=='claim' and row['target'].get('tool')=='curve_fitting'
                            and row['target'].get('business_product',{}).get('kind')=='series'}
                    observed={index:next(key for key,row in refs.items() if row['kind']=='quantity'
                        and row.get('claim_id') in series and row.get('path')==[index,'y']) for index in (4,5,6)}
                    part.pop('text')
                    part['runs']=[{'coordinate_label':'D7'},{'text':' 留存为 '},
                        {'ref':observed[6],'display':{'style':'percent','decimals':0}},{'text':'。'},
                        {'coordinate_label':'D30'},{'text':' 留存大约是 '},
                        {'expression':{'op':'percentage_display','inputs':[{'op':'difference',
                            'inputs':[{'ref':observed[4]},{'ref':observed[5]}]}]},
                         'display':{'style':'percent','decimals':0}},{'text':'。'}]
                call.raw_arguments=json.dumps(call.arguments,ensure_ascii=False)
            return response

        def review_live(self, view):
            self.validate_review_input(view)
            self.audit_requests.append(view)
            source, = [claim for claim in view['claims']
                if claim.get('dataset') == 'ret7' and claim['label']=='源表当前顺序前行预览']
            # The independent RET7 oracle checks the public seven rows.
            # Receipt paths, product targets and proof selection stay host-side.
            assert source['value'] == [
                {'day':1,'retention_rate':.55},{'day':2,'retention_rate':.42},
                {'day':3,'retention_rate':.31},{'day':4,'retention_rate':.24},
                {'day':5,'retention_rate':.18},{'day':6,'retention_rate':.13},
                {'day':7,'retention_rate':.10}]
            assert 'basis_refs' not in source and 'target' not in source
            assert any(product.get('source')==source['id'] for product in view['products'].values())
            roots=[part for part in view['parts'].values() if part['kind']=='request']
            assert len(roots)==1 and roots[0]['text']==request
            invalid=final_text==UNBOUND_FINAL
            members = [view['parts'][slot] for slot in roots[0]['segments']]
            assert [part['text'] for part in members if part['kind']=='text'] == ([UNBOUND_FINAL] if invalid else [boundary])
            preview, = [part for part in members if part.get('presentation_position', {}).get('readonly')]
            assert json.loads(preview['text']) == source['value']
            decisions={slot:{'disposition':'gap' if invalid else 'accept',
                'reason':'原F-RET7的D7行按独立七点核为.10；D30无实测/验证，只允许保留具名证据缺口与收集验证下一步。'}
                for slot in view['parts']}
            return Response(text=encode({'command':'submit_review','decisions':decisions}))
    preparation=[('load_data',{'source':'RET7.csv','name':'ret7'})]
    if substantive=='curve_fitting':
        # The original question does not declare a source scale. Use the
        # existing real card and independent fraction response, rather than
        # treating value_scale or a field name as proof of a percent fact.
        preparation.append(('ask_user_question',{'measurement_mapping':{
            'exact_span':'D7 留存','dataset':'ret7','column':'retention_rate',
            'x_column':'day','x_start':1,'x_end':7}}))
    model=BoundaryModel(request,'ret7',substantive,arguments,[],
        preparatory_calls=preparation,batch_actions=False,
        
        terminal_content=[{'purpose':'limitation','text':boundary}] if final_text==BOUNDARY_FINAL else
            [{'purpose':'interpretation','text':UNBOUND_FINAL}])
    # A real preview after the substantive calculation remains permitted. It
    # neither supplies a forecast nor needs the retired fallback prompt guard.
    model.product_filters=[{'kind':'claim','tool':'preview_data','dataset':'ret7',
        'parameters':{'preview_n':10,'preview_output':'data'}}]
    if substantive=='curve_fitting':
        model.product_filters.append({'kind':'claim','tool':'curve_fitting','dataset':'ret7','product_kind':'series'})
    model.actions.append(('preview_data',{'name':'ret7'}))
    from data_agent.config import get_config
    from hashlib import sha256
    fixture=get_config().workspace_resolved/'inbox'/'RET7.csv'
    loop=AgentLoop(client=model,session_id='p08_m02_repro')
    declare_review_original(loop,original=request)
    events=list(loop.stream_turn(request))
    if substantive=='curve_fitting':
        suspended,=[event for event in events if event['type']=='suspended']
        from data_agent.agent.confirmation import runtime as confirmation_runtime
        card=confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)
        assert card.confirmation_id==suspended['confirmation_id']
        events.extend(loop.resume_turn_streaming(card.confirmation_id,'fraction',
            expected_version=card.version,idempotency_key='original_F_RET7_fraction'))
    return loop,events


def test_m02_boundary_conclusion_finalizes_from_original_python_output(isolated_env,monkeypatch):
    loop,events=_run_boundary_turn(BOUNDARY_FINAL,monkeypatch)
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    saved=load_session(loop.session_id);answer=read_answer(loop.session_id,saved['messages'][-1]['answer_ref'])
    body=''.join(e['text'] for e in events if e.get('type')=='text_delta')
    assert body==answer['body'] and '0.1' in body and '第8至30天' in body
    # AgentLoop ends after committed text. HTTP owns turn_end/run_state.
    assert events[-1]['type']=='text_delta' and saved['messages'][-1]['answer_ref']==committed_answer_refs(loop.session_id)[-1]
    assert not [e for e in events if e['type']=='error']
    receipts=loop.context.analysis_state.tool_receipts
    assert sum(r['tool_name']=='run_python' for r in receipts)==1
    assert any(r['tool_name']=='preview_data' for r in receipts)
    # Full originals belong to the answer observer, not the semantic author.
    claims=answer['source_snapshot']['claims']
    python_claim=next(c for c in claims if c['target'].get('tool')=='run_python')
    assert python_claim['value']==[{'day':7,'retention_rate':.10}]
    assert python_claim['target'].get('completion_gap')
    preview=next(c for c in claims if c['target'].get('tool')=='preview_data'
        and c['basis_refs'][0]['result_path']==['data'])
    assert preview['value']==[{'day':day,'retention_rate':value}
        for day,value in enumerate([.55,.42,.31,.24,.18,.13,.10],1)]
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
    assert body==answer['body'] and '大约是 5%' not in body and '0.1' in body
    assert any(p['disposition']=='reject' for p in answer['render_trace'] if p['kind']=='text')
    assert answer['requirement_outcomes'][0]['status']!='answered'
    assert not any(r['tool_name']=='forecast' for r in loop.context.analysis_state.tool_receipts)
    assert len(loop.client.audit_requests)==1 and not [e for e in events if e['type']=='error']
