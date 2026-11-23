"""Main LLMClient raw sync/fragmented-stream boundary through normal app endpoints."""
from __future__ import annotations
from tests.support.publication_runtime import is_publication_review

import hashlib
import io
import json
from types import SimpleNamespace as NS

import pytest

from tests.test_trusted_publication_semantics import engine


class RawTransport:
    """Fixed public model decisions encoded as raw transport objects, never host state."""
    def __init__(self, model, fault):
        self.model, self.fault, self.calls = model, fault, []
        self.fault_emitted = False

    def __call__(self, **kwargs):
        messages = list(kwargs['messages'])
        system = messages.pop(0)['content'] if messages and messages[0]['role'] == 'system' else ''
        response = self.model.chat(messages, system=system, tools=kwargs.get('tools'))
        from tests.support.execution_authorization import is_authorization_request
        purpose=('execution_authorization' if is_authorization_request(kwargs.get('tools')) else
                 'publication_review' if is_publication_review(system) else 'main')
        self.calls.append({'purpose':purpose,'stream': bool(kwargs.get('stream')), 'num_retries': kwargs['num_retries'],
                           'tools': [c.name for c in response.tool_calls]})
        raw_calls = [NS(id=c.id, function=NS(name=c.name, arguments=json.dumps(c.arguments, ensure_ascii=False))) for c in response.tool_calls]
        if self.fault == 'nonfinite_arguments':
            for call in raw_calls:
                if call.function.name == 'distribution_analysis':
                    self.fault_emitted = True
                    call.function.arguments = '{"name":"原始金额","columns":"amount","source_unit_columns":{"amount":1e309}}'
        if not kwargs.get('stream'):
            return NS(choices=[NS(message=NS(content=response.text, tool_calls=raw_calls), finish_reason='stop')])

        def chunks():
            def chunk(content=None, calls=None, finish=None):
                return NS(choices=[NS(delta=NS(content=content, tool_calls=calls), finish_reason=finish)])
            for index, call in enumerate(raw_calls):
                arguments = call.function.arguments
                targeted = call.function.name == 'distribution_analysis'
                if targeted and self.fault == 'malformed_arguments':
                    self.fault_emitted = True
                    arguments = '{"name":'
                # Split JSON and Unicode at arbitrary character boundaries.
                for offset in range(0, len(arguments), 7):
                    yield chunk(calls=[NS(index=index, id=call.id if offset == 0 else None,
                        function=NS(name=call.function.name if offset == 0 else None, arguments=arguments[offset:offset+7]))])
                if targeted and self.fault == 'missing_terminal':
                    self.fault_emitted = True
                    return
            for offset in range(0, len(response.text), 13):
                yield chunk(content=response.text[offset:offset+13])
            yield chunk(finish='tool_calls' if raw_calls else 'stop')
        return chunks()


@pytest.mark.parametrize('fault', ['malformed_arguments', 'nonfinite_arguments', 'missing_terminal', 'none'])
def test_main_raw_transport_normal_app_receipts_and_fail_closed(engine, tmp_path, fault):
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import _NativeProductModel

    _, cfg = engine
    content = '分析上传文件，将其命名为原始金额；计算amount均值。'
    model = _NativeProductModel(content, '原始金额', 'distribution_analysis',
        {'name': '原始金额', 'columns': 'amount'},
        [{'kind': 'measurement', 'scope': {'datasets': ['原始金额'], 'metrics': ['amount'], 'quantity': 'mean'}}],
        authorization_permissions=('load_data','start_analysis','tool_search','distribution_analysis'))
    raw = RawTransport(model, fault)
    main = LLMClient(model_id='private/offline-raw-app', transport=raw, request_policy=ONE_SHOT, max_tokens=4096)
    app = create_app()
    app.config['agent_manager'] = AgentManager(client_factory=lambda **_: main, auxiliary_client_factory=lambda: main.for_purpose())
    sid = 'raw_app_' + fault
    csv = ('amount\n' + ''.join(f'{i}\n' for i in range(1, 31))).encode()
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(csv), 'amount.csv')}, content_type='multipart/form-data').get_json()
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(csv).hexdigest()
        model.ticket = ticket
        response = http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1]))
                  for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        durable = http.get(f'/api/sessions/{sid}/run-state').get_json()
        session = http.get(f'/api/sessions/{sid}').get_json()
        ends = [d for e, d in events if e == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == durable['status']
        assert ends[0]['turn_id'] == durable['turn_id']
        assert any(c['stream'] for c in raw.calls)
        front=[c for c in raw.calls if c['purpose']=='execution_authorization']
        main_calls=[c for c in raw.calls if c['purpose']=='main']
        reviews=[c for c in raw.calls if c['purpose']=='publication_review']
        # The real local ticket load precedes C14. An undecodable calculation
        # proposal never grants a C14 or reaches semantic publication.
        assert len(front)==(1 if fault=='none' else 0)
        assert all(not call['stream'] for call in front)
        assert any('distribution_analysis' in call['tools'] for call in main_calls), 'The original raw calculation response must actually be reached'
        assert raw.fault_emitted is (fault!='none'), 'A preliminary permission or discovery failure cannot stand in for the raw SDK fault'
        assert len(raw.calls)==len(front)+len(main_calls)+len(reviews)
        if fault!='none':
            assert main_calls and all(c['stream'] for c in main_calls)
            assert reviews==[]
        else:
            assert len(reviews)==1 and not reviews[0]['stream']
        assert all(c['num_retries'] == 0 for c in raw.calls)
        if fault != 'none':
            assert ends[0]['status'] == 'failed'
        else:
            assert ends[0]['status'] == 'completed'
        saved = load_session(sid)
        answers = [m for m in saved['messages'] if m.get('answer_ref')]
        if fault != 'none':
            assert not answers
            from data_agent.agent.analysis_state import load_analysis_state
            state=load_analysis_state(sid)
            loads=[r for r in state.tool_receipts if r['tool_name']=='load_data']
            assert len(loads)==1 and loads[0]['arguments']['name']=='原始金额'
            assert loads[0]['arguments']['source']=='upload:'+ticket['upload_id']
            assert loads[0]['operation_binding']['input_file']['sha256']==ticket['sha256']
            assert not any(r['tool_name']=='distribution_analysis' for r in state.tool_receipts)
            errors=[m['execution_error'] for m in saved['messages'] if m.get('execution_error')]
            assert len(errors)==1
            detail=str(errors[0])
            assert ('invalid_json' in detail) if fault in {'malformed_arguments','nonfinite_arguments'} else ('finish_reason' in detail)
        else:
            answer = read_answer(sid, answers[-1]['answer_ref'])
            body = ''.join(d['text'] for e, d in events if e == 'text_delta')
            assert body == answer['body'] == ends[0]['reply_content'] == answers[-1]['content']
            claims = answer['source_snapshot']['claims']
            means = [c for c in claims if c.get('target', {}).get('tool') == 'distribution_analysis']
            if fault=='none':
                assert any(c['value'] == 15.5 for c in means)
                assert all(o['status'] == 'answered' for o in answer['requirement_outcomes'])
                exported = http.post(f'/api/sessions/{sid}/export-reply', json={'reply_id': ends[0]['reply_id'], 'format': 'markdown'}).get_json()
                path = cfg.sessions_resolved / sid / exported['artifact_path'].split(sid + '/', 1)[-1]
                # Export reference is app-relative; retain exact accepted body.
                if not path.is_file():
                    path = cfg.project_root / exported['artifact_path']
                assert body in path.read_text('utf-8')
    (tmp_path / 'raw-app-evidence.json').write_text(json.dumps({'calls': raw.calls, 'events': events,
        'durable': durable, 'session': session, 'provider_calls': 0, 'remote_mcp_calls': 0}, ensure_ascii=False, indent=2), encoding='utf-8')
