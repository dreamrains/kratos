"""The existing ticket-bound local load can precede a C14 consumer."""
from copy import deepcopy
import io

import pytest

from data_agent.agent.local_analysis_permission import recorded_local_input_allowed
from data_agent.agent.publication.contracts import ContractError
from data_agent.agent.execution_authorization import require_tool_permission
from tests.test_shared_contract_normal_chains import _Main, _app, _events
from tests.test_n2_request_delivery import RemainingReview
from tests.test_trusted_publication_semantics import engine  # noqa: F401


def test_local_load_handoff_rechecks_the_original_ticket_and_actual_before_write_identity(engine):
    main = _Main([], [])
    reviewer = RemainingReview()
    reviewer.authorization_permissions = 'all'
    app, manager = _app(main, reviewer)
    sid = 'local_load_handoff'
    with app.test_client() as http:
        uploaded = http.post('/api/upload', data={'file': (io.BytesIO(b'amount\n10\n20\n'), 'prior.csv')},
                             content_type='multipart/form-data').get_json()
        other = http.post('/api/upload', data={'file': (io.BytesIO(b'amount\n999\n'), 'other.csv')},
                          content_type='multipart/form-data').get_json()
        consume = {'name': 'local_source_doubled', 'record_count': False, 'sum_columns': ['doubled']}
        main.actions = [
            ('load_data', {'source': 'upload:' + uploaded['upload_id'], 'name': 'local_source'}),
            ('start_analysis', {'datasets': ['local_source']}),
            ('derive_field', {'name': 'local_source', 'field_name': 'doubled', 'expression': 'amount * 2'}),
            ('describe_dataset', consume),
        ]
        main.batch_actions = True
        main.coalesce_tools = {name for name, _ in main.actions}
        events = _events(http.post('/api/chat', json={'session_id': sid, 'uploads': [uploaded],
            'message': '请将prior.csv加载为local_source。另将local_source的amount乘2派生成doubled，报告派生合计。'}))
    end, = [row for name, row in events if name == 'turn_end']
    assert end['status'] == 'completed', events
    loop = manager.get(sid)
    state = loop.context.analysis_state
    loaded, = [r for r in state.tool_receipts if r['tool_name'] == 'load_data']
    root = next(r for r in state.answer_requirements if r['id'] == loaded['request_requirement_id'])
    assert len(reviewer.authorization_requests) == 1
    assert recorded_local_input_allowed(loop, root, loaded)
    assert any(r['tool_name'] == 'describe_dataset' and r['arguments'] == consume for r in state.tool_receipts)
    from data_agent.config import get_config
    import json
    result_receipt = next(r for r in state.tool_receipts if r['tool_name'] == 'describe_dataset')
    result = json.loads((get_config().sessions_resolved / sid / result_receipt['detail_ref']['path']).read_text('utf-8'))
    assert next(c for c in result['field_statistics'] if c['name'] == 'doubled')['stats']['sum'] == 60
    for fault in ('sha', 'source_id', 'existing_alias', 'other_ticket'):
        row = deepcopy(loaded)
        if fault in {'sha', 'source_id'}:
            row['operation_binding']['input_file']['sha256' if fault == 'sha' else 'source_id'] = 'sha256:' + '0' * 64
        elif fault == 'existing_alias':
            row['operation_binding']['target_before'] = {'version_id': 'already_exists'}
        else:
            row['arguments']['source'] = 'upload:' + other['upload_id']
        assert not recorded_local_input_allowed(loop, root, row), fault
    before = len(state.tool_receipts)
    own_request = loaded['request_requirement_id']
    loaded['request_requirement_id'] = 'another_request'
    try:
        with pytest.raises(ContractError):
            require_tool_permission(loop, 'describe_dataset', consume)
    finally:
        loaded['request_requirement_id'] = own_request
    assert len(state.tool_receipts) == before
