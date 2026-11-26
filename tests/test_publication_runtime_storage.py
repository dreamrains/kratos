"""Historical material stays data; current computation uses its actual source."""
import io
import json
from hashlib import sha256

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import _NativeProductModel, published_refs


@pytest.mark.parametrize('text', ['METRIC_CTX OLD\r\nreference\nend\r', 'METRIC_CTX 中文 <rule> & "原件"'])
def test_readonly_reference_exact_bytes_do_not_replace_actual_data(engine, text):
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.workspace_metadata import workspace_metadata_datasets

    origin, cfg = engine
    origin._reset_turn_tracking()
    path = cfg.workspace_resolved / 'knowledge/library/general/old-material.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))
    original = path.read_bytes()
    content = '加载上传文件为experiment，查阅METRIC_CTX参考资料；只报告该表真实记录数，资料不能代替计算事实。'
    limitation = '知识检索服务已退出，本次未查阅该知识材料；当前数据记录数来自实际计算。'
    model = _NativeProductModel(content, 'experiment', 'describe_dataset',
        {'name': 'experiment', 'record_count': True}, [],
        terminal_content=[{'purpose': 'limitation', 'text': limitation}],
        expected_root_outcome='missing',
        authorization_permissions=('load_data', 'describe_dataset', 'tool_search'),
        product_filters=[{'kind': 'claim', 'statistic': 'rows', 'dataset': 'experiment'}])
    model.review_texts.add(limitation)
    factory = lambda: AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    manager = factory()
    app = create_app()
    app.config['agent_manager'] = manager
    raw = b'amount\n10\n20\n30\n'
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), 'experiment.csv')}, content_type='multipart/form-data').get_json()
        assert ticket['sha256'] == 'sha256:' + sha256(raw).hexdigest()
        model.ticket = ticket
        response = http.post('/api/chat', json={'session_id': 'reference_original', 'message': content, 'uploads': [ticket]})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        refreshed = http.get('/api/sessions/reference_original').get_json()
    saved = load_session('reference_original')['messages'][-1]
    answer = read_answer('reference_original', saved['answer_ref'])
    end, = [value for kind, value in events if kind == 'turn_end']
    assert end['status'] == 'completed' and end['reply_content'] == saved['content'] == answer['body']
    claim, = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    assert claim['value'] == 3 and claim['basis_refs'][0]['tool_name'] == 'describe_dataset'
    assert limitation in answer['body'] and answer['requirement_outcomes'][0]['status'] == 'partial'
    assert not {'search_knowledge', 'retrieve_knowledge_context', 'show_project_rules'}.intersection(model.calls)
    meta = workspace_metadata_datasets(json.loads((cfg.sessions_resolved / 'reference_original/workspace_meta.json').read_text('utf-8')))['experiment']
    assert meta['upload_binding'] == {'_upload_id': ticket['upload_id'], '_original_filename': 'experiment.csv', '_source_sha256': ticket['sha256']}
    assert answer['source_snapshot']['data_identities']['experiment'] == meta['data_identity']
    assert any(m.get('answer_ref') == saved['answer_ref'] and m['content'] == answer['body'] for m in refreshed['messages'])
    app.config['agent_manager'] = factory()
    with app.test_client() as http:
        cold = http.get('/api/sessions/reference_original').get_json()
    assert any(m.get('answer_ref') == saved['answer_ref'] and m['content'] == answer['body'] for m in cold['messages'])
    assert read_answer('reference_original', saved['answer_ref']) == answer
    assert path.read_bytes() == original == text.encode('utf-8')
