"""Confirmation reuse, current upload scope, and original follow-up delivery."""
from data_agent.agent.confirmation import runtime as confirmation_runtime
from tests.support.publication_runtime import declare_review_original

import hashlib
import io
import json
from copy import deepcopy

import pytest

from data_agent.agent.publication.contracts import encode

from tests.support.publication_runtime import (
    _NativeProductModel,
    is_publication_review,
    read_sse_events as _askq_events,
)
from tests.support.session_publication import (
    _comparison_products,
    _s3_assert_exact_evidence,
)
from tests.test_shared_contract_normal_chains import engine as http_engine


def _s3_original_comparison_product(claim,dataset,path,kind,quantity=None):
 """Locate the original native product by its actual receipt and result path."""
 target=claim.get('target',{});product=target.get('business_product',{});basis=claim.get('basis_refs',[])
 return (target.get('tool')=='compare_periods' and target.get('dataset')==dataset
     and claim.get('scope',{}).get('dataset')==dataset and len(basis)==1
     and basis[0].get('tool_name')=='compare_periods' and basis[0].get('result_path')==path
     and product.get('kind')==kind and product.get('metrics')==['amount']
     and product.get('parameters',{}).get('comparison_output')==('comparison' if kind=='table' else 'measurement')
     and (quantity is None or product.get('quantity')==quantity))


@pytest.mark.parametrize('restart', [False, True])
def test_s3_normal_auto_window_answer_then_equivalent_followup_is_not_suspended(http_engine, monkeypatch, restart):
    import os
    from pathlib import Path
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    _, cfg = http_engine
    first_text = '加载上传数据并将其命名为experiment，比较amount的变化；由我选择比较范围。'
    followup = '再次比较experiment的amount，沿用同一比较范围。'
    params = {'comparison_date_col': 'day', 'comparison_dimensions': [], 'comparison_formulas': {}, 'period_a': '2026-10-01~2026-10-07', 'period_b': '2026-10-08~2026-10-14', 'comparison_output': 'comparison'}
    specs = [{'kind': 'table', 'scope': {'datasets': ['experiment'], 'metrics': ['amount'], 'parameters': params}}]

    class Model(_NativeProductModel):
        second = False
        continued = False

        def chat(self, messages, system='', tools=None, **kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            if not is_publication_review(system) and self.second and (not self.continued):
                self.batch_actions = True
                self.coalesce_tools = {'continue_analysis', 'compare_periods'}
                self.actions = [('continue_analysis', {}), ('compare_periods', {'name': 'experiment', 'date_col': 'day', 'metrics': 'amount', 'period_a': params['period_a'], 'period_b': params['period_b']})]
            response = super().chat(messages, system=system, tools=tools, **kw)
            if not is_publication_review(system) and response.tool_calls[0].name == 'submit_answer':
                from tests.support.publication_runtime import public_product_slots
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                slots = public_product_slots(view, _comparison_products('experiment'))
                assert len(slots) == int(not self.second)
                response.tool_calls[0].arguments['products'] = slots
            return response
    question = {'question': '请选择experiment的比较范围。', 'confirmation_type': 'time_window', 'blocking_reason': '两期窗口决定比较量，原请求尚未选择。', 'options': [{'label': '10月1—7日对比10月8—14日', 'value': 'last_7_vs_previous_7'}, {'label': '仅按前四日与后四日比较', 'value': 'four_days'}]}
    model = Model(first_text, 'experiment', 'compare_periods', {'name': 'experiment', 'date_col': 'day', 'metrics': 'amount', 'period_a': params['period_a'], 'period_b': params['period_b']}, specs, [('start_analysis', {'datasets': ['experiment']}), ('ask_user_question', question)], necessary_scope_proposal={'choices': [{'value': 'last_7_vs_previous_7', 'label': '10月1—7日对比10月8—14日', 'results': [{'source_ref': '$original_message', 'meaning': '比较experiment的amount在所选两期的变化', 'scope': {'datasets': ['experiment'], 'metrics': ['amount'], 'parameters': {'period_a': params['period_a'], 'period_b': params['period_b']}}}], 'explicit_limit_refs': ['$original_message']}, {'value': 'four_days', 'label': '仅按前四日与后四日比较', 'results': [{'source_ref': '$original_message', 'meaning': '比较experiment的amount在前四日与后四日的变化', 'scope': {'datasets': ['experiment'], 'metrics': ['amount'], 'parameters': {'period_a': '2026-10-01~2026-10-04', 'period_b': '2026-10-11~2026-10-14'}}}], 'explicit_limit_refs': ['$original_message']}]})
    factory = lambda: AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    manager = factory()
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'auto_window_' + str(restart)
    raw = ('day,amount\n' + ''.join((f'2026-10-{i:02d},{(10 if i <= 7 else 20)}\n' for i in range(1, 15)))).encode()
    events = lambda response: [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), 'experiment.csv')}, content_type='multipart/form-data').get_json()
        model.ticket = ticket
        first = events(http.post('/api/chat', json={'session_id': sid, 'message': first_text, 'uploads': [ticket]}))
        detail = http.get('/api/sessions/' + sid).get_json()
        active = detail.get('active_confirmation')
        assert active and active['confirmation_type'] == 'scope_confirmation', {'events': first, 'detail': detail}
        resumed = events(http.post('/api/chat/resume', json={'session_id': sid, 'confirmation_id': active['confirmation_id'], 'expected_version': active['version'], 'idempotency_key': 'window_once', 'user_response': 'last_7_vs_previous_7'}))
        saved_first = load_session(sid)
        accepted_first = read_answer(sid, saved_first['messages'][-1]['answer_ref'])
        assert accepted_first['requirement_outcomes'][0]['status'] == 'answered', resumed
        if restart:
            manager = factory()
            app.config['agent_manager'] = manager
        model.second = True
        second = events(http.post('/api/chat', json={'session_id': sid, 'message': followup}))
        refreshed = http.get('/api/sessions/' + sid).get_json()
        trust = http.get('/api/sessions/'+sid+'/replies/'+next(m['reply_id'] for m in reversed(load_session(sid)['messages']) if m.get('answer_ref'))+'/evidence').get_json()
    saved = load_session(sid)
    loop = manager.get(sid)
    last = next((m for m in reversed(saved['messages']) if m.get('answer_ref')), None)
    answer = read_answer(sid, last['answer_ref']) if last else None
    _s3_assert_exact_evidence(trust, answer)
    out = Path(os.environ.get('DATA_AGENT_S3_ASK_EVIDENCE', str(cfg.sessions_resolved / 'evidence')))
    out.mkdir(parents=True, exist_ok=True)
    (out / ('normal_auto_window_' + str(restart) + '.json')).write_text(json.dumps({'raw_hex': raw.hex(), 'ticket': ticket, 'first': first, 'active': active, 'resumed': resumed, 'second': second, 'saved': saved, 'refreshed': refreshed, 'trust': trust, 'answer': answer, 'first_answer': accepted_first, 'state': loop.context.analysis_state.to_dict(), 'calls': model.calls, 'provider_calls': 0}, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    assert not [e for e in second if e[0] in {'suspended', 'error'}], second
    assert len([e for e in second if e[0] == 'turn_end']) == 1
    assert [e[1]['status'] for e in second if e[0] == 'turn_end'] == ['completed']
    assert refreshed['active_confirmation'] is None
    assert answer['body'] == last['content'] and all((r['status'] == 'answered' for r in answer['requirement_outcomes']))
    original_ref = saved_first['messages'][-1]['answer_ref']
    readback, = [part for part in answer['render_trace'] if part['kind'] == 'continuation']
    assert readback['answer_ref'] == original_ref and read_answer(sid, original_ref) == accepted_first
    assert len([r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'compare_periods']) == 1
