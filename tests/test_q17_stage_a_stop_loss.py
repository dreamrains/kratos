"""Stage A checks through Flask, the real SDK decoder and the saved reply."""

from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace as NS
from zipfile import ZipFile
import io
import json
import re

import pytest

from data_agent.agent.execution_control import BudgetExceeded
from data_agent.llm.client import LLMClient
from data_agent.llm.request_policy import ONE_SHOT, RequestPolicy
from data_agent.web.agent_manager import AgentManager
from data_agent.web.app import create_app
from tests.support.publication_runtime import read_sse_events
from tests.support.component_drafts import model_product_slots
from tests.support.publication_runtime import expand_answer_references
from tests.test_shared_contract_normal_chains import engine


EVIDENCE = Path('docs/audit/evidence/q17-stage-a')


def _original(name):
    manifest = json.loads((EVIDENCE / 'manifest.json').read_bytes())
    record, = [row for row in manifest['entries'] if row.get('file') == name]
    if record.get('archive'):
        with ZipFile(EVIDENCE / record['archive']) as archive:
            raw = archive.read(name)
    else:
        raw = (EVIDENCE / name).read_bytes()
    assert len(raw) == record['bytes'] and sha256(raw).hexdigest() == record['sha256']
    return raw


def _local_original(source):
    manifest = json.loads((EVIDENCE / 'manifest.json').read_bytes())
    record, = [row for row in manifest['entries'] if row.get('source') == source]
    assert record['location'] == 'local-workspace'
    raw = Path(source).read_bytes()
    assert len(raw) == record['bytes'] and sha256(raw).hexdigest() == record['sha256']
    return raw


def _sdk_object(value):
    if isinstance(value, dict):
        return NS(**{key: _sdk_object(item) for key, item in value.items()})
    if isinstance(value, list):
        return [_sdk_object(item) for item in value]
    return value


def _wire(stream, *, calls=(), body='', finish=None):
    finish = finish or ('tool_calls' if calls else 'stop')
    calls = [NS(type='function', id=call['id'], index=index,
                function=NS(name=call['name'], arguments=call['arguments']))
             for index, call in enumerate(calls)]
    if not stream:
        return NS(choices=[NS(message=NS(content=body, tool_calls=calls), finish_reason=finish)])
    return iter((NS(choices=[NS(delta=NS(content=body, tool_calls=calls), finish_reason=finish)]),))


def _rebind(transport, call_id, arguments, **updates):
    for field, value in updates.items():
        transport.rebindings.append({'tool_call_id': call_id, 'field': field,
                                     'original': arguments[field], 'replay': value})
    return {**arguments, **updates}


def _turn(transport, sid, question, file, *, expected_sha=None, terminal_lost=False, request_policy=None):
    from data_agent.config import get_config

    app = create_app()
    llm = LLMClient(model_id='private/q17-stage-a-offline', max_tokens=16384,
                    transport=transport, request_policy=request_policy or ONE_SHOT)
    app.config['agent_manager'] = AgentManager(client_factory=lambda **_: llm,
                                               auxiliary_client_factory=lambda: llm.for_purpose())
    transport.app = app
    transport.rebindings = []
    files = file if isinstance(file, (list, tuple)) else [file]
    with app.test_client() as http:
        uploads = []
        transport.tickets = {}
        for path in files:
            raw = path.read_bytes()
            if expected_sha:
                assert sha256(raw).hexdigest() == expected_sha
            upload = http.post('/api/upload', data={'file': (io.BytesIO(raw), path.name)})
            assert upload.status_code == 200
            ticket = upload.get_json()
            transport.tickets[path.stem] = 'upload:' + ticket['upload_id']
            uploads.append(ticket)
        transport.ticket = next(iter(transport.tickets.values()))
        events = read_sse_events(http.post('/api/chat', json={
            'session_id': sid, 'message': question, 'uploads': uploads}))
        terminals = [row for kind, row in events if kind == 'turn_end']
        assert len(terminals) == (0 if terminal_lost else 1)
        end = None if terminal_lost else terminals[0]
    with create_app().test_client() as cold:
        restored = cold.get('/api/sessions/' + sid)
        assert restored.status_code == 200
    if transport.rebindings:
        evidence = get_config().sessions_resolved.parent / (sid + '-replay-identity-map.json')
        evidence.write_text(json.dumps(transport.rebindings, ensure_ascii=False, indent=2), encoding='utf-8')
    return events, end, restored.get_json()


def _decision(view, fn):
    return json.dumps({'command': 'submit_review', 'decisions': {
        slot: fn(part) for slot, part in view['parts'].items()}}, ensure_ascii=False)


def _dataset_product_slots(view):
    fields = view['claim_fields']
    scopes = view['catalog_context']['scopes']
    claim_datasets = {row[fields.index('id')]: scopes[row[fields.index('scope_ref')]].get('dataset')
                      for row in view['claims']}
    return [(slot, row, claim_datasets.get(row['ref'])) for slot, row in model_product_slots(view).items()]


def _chart_control(request, intent, *, source_ref=None):
    view = json.loads(request['messages'][0]['content'].split('</accepted_answer_contract>\n', 1)[1])
    offered = view['stop_chart_input']
    return 'stop_chart: ' + json.dumps({'intent': intent, 'source_ref': source_ref or offered['source_ref']})


@pytest.fixture
def two_amounts(tmp_path):
    source = tmp_path / 'sales.csv'
    source.write_text('amount\n10\n20\n', encoding='utf-8')
    return source


@pytest.mark.parametrize('streaming', [False, True], ids=['sync', 'http-sse'])
def test_stage_a_main_transport_cannot_retry_after_deadline(engine, monkeypatch, two_amounts, streaming):
    from data_agent.agent.context import get_current_context
    from data_agent.agent.loop import AgentLoop
    from data_agent.tools.registry import registry

    class RetryableConnectionError(RuntimeError):
        pass

    starts = []
    dispatched = []
    execute = registry.execute

    def record_tool(name, arguments):
        dispatched.append(name)
        return execute(name, arguments)

    monkeypatch.setattr(registry, 'execute', record_tool)
    monkeypatch.setattr(LLMClient, '_RETRYABLE', (RetryableConnectionError,))
    policy = RequestPolicy(max_attempts=2, retry_delay_seconds=0)

    def replay(**request):
        turn = get_current_context().turn_state
        starts.append((request.get('stream', False), turn.deadline_reached))
        if len(starts) == 1:
            turn.budget.max_elapsed_seconds = turn.elapsed_seconds
            raise RetryableConnectionError('recoverable failure before content')
        return _wire(request.get('stream', False), body='Late provider text.')

    sid = 'stage_a_retry_deadline'
    if streaming:
        events, end, restored = _turn(replay, sid, 'Explain the data.', two_amounts, request_policy=policy)
        assert end['status'] == 'failed' and end['answer_id'] is None
        assert any(kind == 'error' and row.get('message') == '本轮执行时间额度已用完。' for kind, row in events)
        assert '执行时间额度已用完' in end['execution_notice']
        assert not any(kind == 'tool_call' for kind, _ in events)
        assert not any(row.get('answer_id') for row in restored['messages'])
    else:
        client = LLMClient(model_id='private/q17-stage-a-offline', max_tokens=16384,
                           transport=replay, request_policy=policy)
        loop = AgentLoop(client=client, session_id=sid)
        result = loop.run_turn_structured('Explain the data.')
        assert result.content == '本轮执行时间额度已用完。'
        assert not loop.context.analysis_state.tool_receipts and not loop.context.analysis_state.accepted_answers
    assert starts == [(streaming, False)] and not dispatched


@pytest.mark.parametrize('boundary', ['review-view', 'sdk-admission'])
def test_stage_a_first_review_cannot_dispatch_after_deadline(engine, monkeypatch, two_amounts, boundary):
    from data_agent.agent.context import get_current_context
    from data_agent.agent.publication import live_review

    starts = []
    crossed = []

    def expire():
        turn = get_current_context().turn_state
        crossed.append(turn.deadline_reached)
        turn.budget.max_elapsed_seconds = turn.elapsed_seconds

    if boundary == 'review-view':
        review_view = live_review.review_view

        def expire_after_build(request):
            view = review_view(request)
            expire()
            return view

        monkeypatch.setattr(live_review, 'review_view', expire_after_build)
    else:
        admit = LLMClient._admit_request

        def expire_after_sdk_admission(client, request):
            budget = admit(client, request)
            if request.get('response_format'):
                expire()
            return budget

        monkeypatch.setattr(LLMClient, '_admit_request', expire_after_sdk_admission)

    private = 'The uploaded file is available for analysis.'

    def replay(**request):
        starts.append(('review' if request.get('response_format') else 'main',
                       get_current_context().turn_state.deadline_reached))
        if request.get('response_format'):
            return _wire(False, body=_decision(json.loads(request['messages'][-1]['content']),
                                               lambda _: {'disposition': 'accept'}))
        return _wire(request['stream'], body=private)

    events, end, restored = _turn(replay, 'stage_a_review_deadline', 'Explain the limits of the data.', two_amounts)
    assert crossed == [False] and starts == [('main', False)]
    assert end['status'] == 'failed' and end['answer_id'] is None
    assert any(kind == 'error' and row.get('message') == '本轮执行时间额度已用完。' for kind, row in events)
    assert '执行时间额度已用完' in end['execution_notice']
    assert not any(kind == 'tool_call' for kind, _ in events)
    assert private not in json.dumps([events, restored], ensure_ascii=False)


@pytest.mark.parametrize('echo', ['渠道导致下降', '渠道，导致下降', '下降是渠道造成的'],
                         ids=['verbatim', 'punctuation', 'paraphrase'])
def test_stage_a_short_rejected_claim_cannot_return_in_public_gap(engine, two_amounts, echo):
    from data_agent.session.public_messages import read_accepted_reply

    withheld = '渠道导致下降'
    missing = '渠道归因仍缺可对照的分渠道数据。'
    independent = '还需要额外记录才能完成比较。'
    diagnostic = '内部记录 CI-410'
    reviews = []

    def replay(**request):
        if not request.get('response_format'):
            return _wire(request['stream'], body='\n\n'.join((independent, missing, withheld)))
        view = json.loads(request['messages'][-1]['content'])
        reviews.append(view)
        rejected, = [part for part in view['parts'].values()
                     if part['kind'] == 'text' and withheld in part.get('text', '')]

        def assess(part):
            if part['kind'] == 'request':
                return {'disposition': 'gap', 'reason': diagnostic + '。' + missing + echo + '。'}
            if part is rejected:
                return {'disposition': 'gap', 'reason': '缺少因果证据。'}
            return {'disposition': 'accept'}

        return _wire(False, body=_decision(view, assess))

    events, end, restored = _turn(replay, 'stage_a_public_gap', '下降是由什么造成的？', two_amounts)
    assert len(reviews) == 1 and end['status'] == 'completed' and end['answer_id']
    saved, = [row for row in restored['messages'] if row.get('answer_id') == end['answer_id']]
    assert saved['content'] == end['reply_content'] and saved['reply_id'] == end['reply_id']
    assert missing.rstrip('。') in saved['content'] and independent in saved['content']
    with create_app().test_client() as http:
        evidence = http.get('/api/sessions/stage_a_public_gap/replies/' + end['reply_id'] + '/evidence')
    assert evidence.status_code == 200 and evidence.get_json()['body'] == saved['content']
    visible = json.dumps([events, restored, evidence.get_json()], ensure_ascii=False)
    assert all(value not in visible for value in (withheld, echo, diagnostic))
    accepted = read_accepted_reply(saved, 'stage_a_public_gap')
    reason, = [row['reason'] for row in accepted['render_trace'] if row['kind'] == 'request']
    assert diagnostic in reason and echo in reason


@pytest.mark.parametrize('question,expects_chart', [
    ('Give me the total amount and create a chart showing the amounts.', True),
    ('给我金额合计，并绘制一张对比图。', True),
    ('Give me the total amount and create a chart. Actually, do not create a chart.', False),
    ('合计并画图。更正，不用画图。', False),
    ('请算出金额合计，并画一张各笔金额柱状图', True),
    ('Give me the total amount and a bar chart of the amounts.', True),
    ('合计并画图。更正，别再画图了，只要金额合计。', False),
    ('请算出各笔金额合计，并画各笔金额图。', True),
    ('合计并画图。更正，不要画各笔金额图，只给金额合计。', False),
], ids=['explicit-en', 'explicit-zh', 'withdrawn-en', 'withdrawn-zh',
        'named-chart-zh', 'shared-verb-en', 'revised-no-chart-zh', 'specific-profit-chart', 'specific-withdrawal'])
def test_stage_a_stop_before_chart_preserves_total_and_named_gap(engine, monkeypatch, two_amounts, question, expects_chart):
    from data_agent.agent.context import get_current_context
    from data_agent.session.history import load_canonical_history
    from data_agent.tools.registry import registry

    starts, dispatched = [], []
    execute = registry.execute

    def expire_after_sum(name, arguments):
        turn = get_current_context().turn_state
        dispatched.append((name, turn.deadline_reached))
        result = execute(name, arguments)
        if name == 'describe_dataset':
            turn.budget.max_elapsed_seconds = turn.elapsed_seconds
        return result

    monkeypatch.setattr(registry, 'execute', expire_after_sum)
    sid = 'stage_a_explicit_chart_gap'

    def replay(**request):
        starts.append((bool(request.get('response_format')), get_current_context().turn_state.deadline_reached))
        assert all('stop_chart:' not in (row.get('content') or '') for row in request['messages'][1:])
        if len(starts) == 1:
            name, arguments = 'load_data', {'source': replay.ticket, 'name': 'sales'}
            body = _chart_control(request, 'required' if expects_chart else 'withdrawn')
        elif len(starts) == 2:
            name = 'describe_dataset'
            arguments = {'name': 'sales', 'record_count': True, 'sum_columns': ['amount']}
            body = ''
        else:
            pytest.fail('a new SDK request reached the adapter after the deadline')
        return _wire(request['stream'], calls=[{
            'id': f'call_{len(starts)}', 'name': name, 'arguments': json.dumps(arguments)}], body=body)

    events, end, restored = _turn(replay, sid, question, two_amounts)
    assert starts == [(False, False), (False, False)]
    assert dispatched == [('load_data', False), ('describe_dataset', False)]
    assert [row['name'] for kind, row in events if kind == 'tool_call'] == ['load_data', 'describe_dataset']
    assert end['status'] == 'completed' and end['run_state']['execution_stopped']
    saved, = [row for row in restored['messages'] if row.get('answer_id') == end['answer_id']]
    body = end['reply_content']
    assert saved['content'] == body and saved['reply_id'] == end['reply_id']
    assert re.search(r'amount：sum\s*\|\s*30(?:\D|$)', body) and '部分完成' in body
    assert ('图表在停止前尚未生成' in body) is expects_chart
    assert '原问其余交付范围尚未核定' not in body and 'stop_chart' not in json.dumps(restored)
    committed, = [row for row in load_canonical_history(sid).messages if row.get('answer_ref')]
    assert committed['answer_id'] == end['answer_id']


@pytest.mark.parametrize('case', ['missing', 'wrong-source', 'conflict', 'late', 'truncated', 'unspecified'])
def test_stage_a_stop_with_missing_or_invalid_chart_intent(engine, monkeypatch, two_amounts, case):
    from data_agent.agent.context import get_current_context
    from data_agent.tools.registry import registry

    late_response = case in {'late', 'truncated'}
    calls, dispatched = [], []
    execute = registry.execute

    def stop_at_sum(name, arguments):
        turn = get_current_context().turn_state
        dispatched.append((name, turn.deadline_reached))
        result = execute(name, arguments)
        if name == 'describe_dataset' and not late_response:
            turn.budget.max_elapsed_seconds = turn.elapsed_seconds
        return result

    monkeypatch.setattr(registry, 'execute', stop_at_sum)

    def replay(**request):
        turn = get_current_context().turn_state
        calls.append((bool(request.get('response_format')), turn.deadline_reached))
        body = ''
        finish = None
        if len(calls) == 1:
            name, arguments = 'load_data', {'source': replay.ticket, 'name': 'sales'}
            if case == 'wrong-source':
                body = _chart_control(request, 'required', source_ref='src_' + '0' * 24)
            elif case in {'conflict', 'unspecified'}:
                body = _chart_control(request, 'required' if case == 'conflict' else 'unspecified')
        else:
            name = 'describe_dataset'
            arguments = {'name': 'sales', 'record_count': True, 'sum_columns': ['amount']}
            if len(calls) == 2 and case == 'conflict':
                body = _chart_control(request, 'withdrawn')
            elif len(calls) == 3 and late_response:
                body = _chart_control(request, 'required')
                if case == 'late':
                    turn.budget.max_elapsed_seconds = turn.elapsed_seconds
                else:
                    finish = 'length'
        call = {'id': 'chart_intent_' + str(len(calls)), 'name': name, 'arguments': json.dumps(arguments)}
        return _wire(request['stream'], calls=[call], body=body, finish=finish)

    question = '请给出金额合计。' if case == 'unspecified' else '请合计金额，并画每笔金额图。'
    events, end, cold = _turn(replay, 'stage_a_unknown_chart', question, two_amounts)
    assert calls == [(False, False)] * (3 if late_response else 2)
    assert dispatched == [('load_data', False), ('describe_dataset', False)]
    assert [row['name'] for kind, row in events if kind == 'tool_call'] == ['load_data', 'describe_dataset']
    assert end['status'] == 'completed' and end['run_state']['execution_stopped']
    saved, = [row for row in cold['messages'] if row.get('answer_id') == end['answer_id']]
    body = end['reply_content']
    assert saved['content'] == body and saved['reply_id'] == end['reply_id']
    assert '部分完成' in body and re.search(r'amount：sum\s*\|\s*30(?:\D|$)', body)
    assert ('原问其余交付范围尚未核定' in body) is (case != 'unspecified')
    assert '图表' not in body and 'stop_chart' not in json.dumps([cold, events], ensure_ascii=False)


def test_stage_a_stop_does_not_reuse_chart_intent_from_previous_request(engine, monkeypatch, two_amounts):
    from data_agent.agent.context import get_current_context
    from data_agent.tools.registry import registry

    execute = registry.execute
    prior_control = []
    dispatched = []

    def stop_at_sum(name, arguments):
        turn = get_current_context().turn_state
        dispatched.append((name, turn.deadline_reached))
        result = execute(name, arguments)
        if name == 'describe_dataset':
            turn.budget.max_elapsed_seconds = turn.elapsed_seconds
        return result

    monkeypatch.setattr(registry, 'execute', stop_at_sum)
    sid = 'stage_a_changed_chart_request'

    def run(question, expected_intent, dataset):
        calls = []

        def replay(**request):
            calls.append(request.get('response_format'))
            if len(calls) == 1:
                name, arguments = 'load_data', {'source': replay.ticket, 'name': dataset}
                if expected_intent:
                    prior_control.append(_chart_control(request, expected_intent))
                body = prior_control[0]
            else:
                name, arguments = 'describe_dataset', {'name': dataset, 'record_count': True, 'sum_columns': ['amount']}
                body = ''
            call = {'id': dataset + str(len(calls)), 'name': name, 'arguments': json.dumps(arguments)}
            return _wire(request['stream'], calls=[call], body=body)

        _, end, cold = _turn(replay, sid, question, two_amounts)
        assert calls == [None, None]
        assert end['status'] == 'completed' and end['run_state']['execution_stopped']
        saved, = [row for row in cold['messages'] if row.get('answer_id') == end['answer_id']]
        assert saved['reply_id'] == end['reply_id'] and saved['content'] == end['reply_content']
        assert re.search(r'amount：sum\s*\|\s*30(?:\D|$)', saved['content'])
        return saved

    first = run('请合计金额并画各笔金额图。', 'required', 'sales_first')
    second = run('上次的图取消，这一次只给金额合计。', None, 'sales_second')
    assert '图表在停止前尚未生成' in first['content']
    assert '图表' not in second['content'] and '原问其余交付范围尚未核定' in second['content']
    assert first['answer_id'] != second['answer_id']
    assert dispatched == [('load_data', False), ('describe_dataset', False)] * 2


@pytest.mark.parametrize('free_input', [False, True], ids=['selected-option', 'free-revision'])
def test_stage_a_confirmation_changes_chart_version_only_for_free_input(engine, free_input):
    from data_agent.agent.request_context import chart_requirement_at_stop, current_request_message, stop_chart_input

    loop, _ = engine
    loop._begin_turn_input('请合计金额并画图，先问我采用哪种口径。')
    loop._prepare_analysis_turn('')
    original = stop_chart_input(loop)
    request_id = current_request_message(loop.session_id, loop.messages)['request_id']
    loop.messages.append({'role': 'system', 'content': '', 'execution_internal': True,
                          'stop_chart_requirement': dict(original, request_id=request_id, intent='required')})
    answer = '更正，不要画图，只给合计。' if free_input else 'net'
    suspension = NS(confirmation_id='scope_id', version=1, question='请选择金额口径。')
    record = NS(question=suspension.question, response=answer,
                options=[NS(value='net', label='按净额', description='')])
    loop._append_confirmation_response(suspension, answer, record)
    loop._auto_save()
    from data_agent.session.history import load_canonical_history
    loop.messages = list(load_canonical_history(loop.session_id).messages)
    current = stop_chart_input(loop)
    if free_input:
        assert current['source_ref'] != original['source_ref'] and current['confirmation_text'] == answer
        assert chart_requirement_at_stop(loop, request_id) is None
    else:
        assert current == original and chart_requirement_at_stop(loop, request_id) == 'required'


@pytest.mark.parametrize('case', ['generation_failed', 'generated_not_published', 'withdrawn_after_attempt'])
def test_stage_a_stopped_chart_uses_actual_output_and_formal_selection(engine, monkeypatch, tmp_path, case):
    import plotly.graph_objects as go
    from data_agent.agent.context import get_current_context
    from data_agent.tools import visualization
    from data_agent.tools.registry import registry

    _, cfg = engine
    file = tmp_path / 'two-rows.csv'
    file.write_text('line,amount\n1,10\n2,20\n', encoding='utf-8')
    calls, dispatched = [], []
    execute = registry.execute

    def expire_after_chart(name, arguments):
        turn = get_current_context().turn_state
        dispatched.append((name, turn.deadline_reached))
        result = execute(name, arguments)
        if name == 'create_chart':
            turn.budget.max_elapsed_seconds = turn.elapsed_seconds
        return result

    def fail_before_write(*args, **kwargs):
        raise OSError('controlled write failure')

    monkeypatch.setattr(registry, 'execute', expire_after_chart)
    monkeypatch.setattr(go.Figure, 'to_image', fail_before_write)
    if case == 'generation_failed':
        monkeypatch.setattr(visualization, '_save_chart', fail_before_write)

    def replay(**request):
        calls.append((bool(request.get('response_format')), get_current_context().turn_state.deadline_reached))
        tools = {row['function']['name'] for row in request.get('tools', ())}
        body = ''
        if len(calls) == 1:
            name, arguments = 'load_data', {'source': replay.ticket, 'name': 'sales'}
            body = _chart_control(request, 'withdrawn' if case == 'withdrawn_after_attempt' else 'required')
        elif len(calls) == 2:
            name, arguments = 'describe_dataset', {'name': 'sales', 'record_count': True, 'sum_columns': ['amount']}
        elif 'create_chart' not in tools:
            name, arguments = 'tool_search', {'keyword': 'create_chart'}
        else:
            context = json.loads(request['messages'][0]['content'].split('</accepted_answer_contract>\n', 1)[1])
            proof = next(row['ref'] for row in model_product_slots(context).values()
                         if row.get('target', {}).get('statistic') == 'rows'
                         and row['target'].get('tool') == 'describe_dataset')
            name = 'create_chart'
            arguments = {'chart_type': 'line', 'data': 'sales', 'x_col': 'line', 'y_col': 'amount',
                         'title': '各笔金额', 'purpose': 'evidence', 'evidence_ids': proof}
        return _wire(request['stream'], body=body, calls=[{
            'id': 'amount_chart_' + str(len(calls)), 'name': name, 'arguments': json.dumps(arguments)}])

    sid = 'stage_a_chart_at_cutoff'
    question = '请合计金额并画每笔金额图。'
    if case == 'withdrawn_after_attempt':
        question += '更正，只给合计，不要画图。'
    events, end, cold = _turn(replay, sid, question, file)
    assert [name for name, expired in dispatched if not expired] == [
        'load_data', 'describe_dataset', 'tool_search', 'create_chart']
    assert all(not expired for _, expired in dispatched) and calls == [(False, False)] * 4
    assert end['status'] == 'completed' and end['run_state']['execution_stopped']
    saved, = [row for row in cold['messages'] if row.get('answer_id') == end['answer_id']]
    body = end['reply_content']
    assert saved['content'] == body and saved['reply_id'] == end['reply_id']
    assert '部分完成' in body and re.search(r'amount：sum\s*\|\s*30(?:\D|$)', body)
    assert not saved['accepted_artifacts'] and not end['reply_artifacts']
    charts = list((cfg.sessions_resolved / sid / 'charts').glob('*.html'))
    if case == 'generation_failed':
        assert not charts and '图表生成失败，未交付' in body
        assert any(kind == 'tool_issue' and row['code'] == 'chart_write_failed' for kind, row in events)
    else:
        assert len(charts) == 1
        assert ('所求图表尚未随正式答复交付' in body) is (case == 'generated_not_published')
    assert '图表在停止前尚未生成' not in body
    if case == 'withdrawn_after_attempt':
        assert '图表' not in body


def _assert_weighted_retention(body, oracle):
    expected = {name[1:] + '天后': float(value) for name, value in oracle['weighted'].items()}
    rows = [line.strip('|').split('|') for line in body.splitlines() if line.startswith('| ')]
    observed = {row[0].strip(): row[1:] for row in rows if row[0].strip() in expected}
    assert observed.keys() == expected.keys()
    for name, value in expected.items():
        measures = observed[name]
        assert int(measures[3]) == oracle['cohorts']
        assert float(measures[4]) == oracle['weight']
        assert float(measures[-1]) == pytest.approx(value, rel=1e-10)


def _recorded_wire(request, row, transport):
    actions = [dict(action) for action in row['tool_calls']]
    for action in actions:
        args = json.loads(action['arguments'])
        if action['name'] == 'load_data':
            action['arguments'] = json.dumps(_rebind(transport, action['id'], args, source=transport.ticket),
                                             ensure_ascii=False)
        if action['name'] == 'read_file' and args['path'].startswith('tool_outputs/'):
            # Rebind only to the original producer at this position. The
            # describe receipt and this exact output are unique in the prefix.
            describe, = [message for message in request['messages']
                         if message.get('role') == 'tool'
                         and message.get('tool_call_id') == 'call_24e858f536be4cd7aebcd835']
            path = re.search(r'tool_outputs/result-[\w-]+_detail\.json', describe['content'])
            assert path, describe['tool_call_id']
            action['arguments'] = json.dumps(_rebind(transport, action['id'], args, path=path[0]), ensure_ascii=False)
    return _wire(request.get('stream', False), calls=actions, body=row['content'] or '')


def _rebind_archived_author(transport, session_id, context, archived_answer, candidate):
    """Use producer/field identities as the bridge from original to current slots."""
    from data_agent.agent.publication.answer_references import build_reference_catalog, reference_slots

    prepared = json.loads(candidate['raw_draft'])
    markdown = prepared['submission_trace']['raw_arguments']
    stored = archived_answer['source_snapshot']
    catalog = build_reference_catalog(stored['claims'], requirements=stored['requirements'])
    old = {slot: catalog[ref] for slot, ref in reference_slots(catalog).items()}
    loop = transport.app.config['agent_manager'].get(session_id)
    current = loop._publication_runtime.snapshot.as_dict()

    def identity(row):
        target = row['target']
        return json.dumps([target.get('tool'), target.get('business_product'), row['scope'],
                           [basis['result_path'] for basis in row['basis_refs']]], sort_keys=True)

    original_claims = {row['id']: identity(row) for row in stored['claims']}
    current_by_origin = {}
    for row in current['claims']:
        current_by_origin.setdefault(identity(row), []).append(row['id'])
    refs = expand_answer_references(context)
    replacements = {}
    for token in dict.fromkeys(re.findall(r'\bq[0-9a-f]{8,64}\b', markdown)):
        original = old.get(token)
        if not original or original.get('kind') != 'quantity':
            continue  # Preserve every unresolved reference in the original.
        mapped = current_by_origin.get(original_claims[original['claim_id']], ())
        matches = [slot for slot, ref in refs.items() if ref.get('claim_id') in mapped
                   and ref.get('kind') == original['kind'] and ref.get('path') == original['path']]
        if len(matches) == 1:
            replacements[token] = matches[0]
    markers = list(dict.fromkeys(re.findall(r'\[\[product:([^\]]+)\]\]', markdown)))
    archived_products = [part['ref'] for section in prepared['sections'] for part in section['parts']
                         if part['kind'] == 'claim']
    product_slots = model_product_slots(context)
    for slot, ref in zip(markers, archived_products):
        mapped = current_by_origin.get(original_claims[ref], ())
        matches = [key for key, row in product_slots.items() if row['ref'] in mapped]
        if len(matches) == 1:
            replacements[slot] = matches[0]
    assert set(markers) <= replacements.keys(), [(slot, replacements.get(slot)) for slot in markers]
    for old_slot, new_slot in replacements.items():
        transport.rebindings.append({'field': 'author_reference', 'original': old_slot, 'replay': new_slot})
    return re.sub(r'\b(?:q[0-9a-f]{8,64}|product_\d+)\b',
                  lambda match: replacements.get(match[0], match[0]), markdown)


def test_s1b_prefix_and_controlled_bad_reference_review(engine):
    source = json.loads(_original('samples/project-S1b.json'))
    attachment, = source['files']
    independent = '原表有 71 笔订单。售价的币种和实收金额未知。不能证明任何活动或渠道的因果效果。'
    gap = '每日订单趋势图未生成，已保留按创建日期汇总的同口径表。'
    calls, reviews = [], []

    def daily_product(request):
        context = json.loads(request['messages'][0]['content'].split('</accepted_answer_contract>\n', 1)[1])
        return next((slot, row) for slot, row in model_product_slots(context).items()
                    if row.get('target', {}).get('tool') == 'transform_data'
                    and row['target'].get('parameters', {}).get('save_as') == '每日订单趋势'
                    and row['target'].get('business_product', {}).get('parameters', {}).get('transform_output')
                    == 'measurement_records')

    def replay(**request):
        assert request['num_retries'] == 0
        if request.get('response_format'):
            view = json.loads(request['messages'][-1]['content'])
            reviews.append(view)
            affected, = [part for part in view['parts'].values() if part.get('reference_issue')]
            assert '仅在确认' in affected['text'] and '不得下结论' in affected['text']
            assert '【未解析引用】' in affected['text']
            return _wire(request.get('stream', False), body=_decision(view, lambda part: (
                {'disposition': 'fix', 'fixed_text': independent} if part is affected else
                {'disposition': 'gap', 'reason': gap} if part['kind'] == 'request' else
                {'disposition': 'accept'})))
        index = len(calls)
        calls.append(index)
        if index == len(source['llm_outputs']):
            slot, _ = daily_product(request)
            return _wire(request['stream'], body=(
                independent + '\n仅在确认 [[value:unavailable]] 原币种后才可换算，否则不得下结论。'
                + '\n\n## 每日订单\n\n[[product:' + slot + ']]\n\n' + gap))
        if index == len(source['llm_outputs']) - 1:
            row = source['llm_outputs'][index]
            _, product = daily_product(request)
            actions = [dict(action) for action in row['tool_calls']]
            chart, = [action for action in actions if action['name'] == 'create_chart']
            args = json.loads(chart['arguments'])
            # tr_bc125ab9f5ea, path measurement_records, is the original
            # resample's output. Its subject is still the upstream source.
            assert args['evidence_ids'] == 'c_2989d90a48aca0e2df4543c0'
            chart['arguments'] = json.dumps(_rebind(replay, chart['id'], args, evidence_ids=product['ref']), ensure_ascii=False)
            return _wire(request['stream'], calls=actions, body=row['content'] or '')
        return _recorded_wire(request, source['llm_outputs'][index], replay)

    events, end, readback = _turn(replay, 'stage_a_s1b', source['question'], Path(attachment['path']),
                                  expected_sha=attachment['sha256'])
    assert len(calls) == 9 and len(reviews) == 1, events
    failures = [row for kind, row in events if kind == 'tool_issue' and row['name'] == 'create_chart']
    assert len(failures) == 1 and failures[0]['code'] == 'chart_evidence_binding_mismatch'
    assert end['status'] == 'completed' and end['answer_id']
    assert independent in end['reply_content'] and gap in end['reply_content']
    assert '不得下结论' not in end['reply_content'] and 'unavailable' not in end['reply_content']
    assert '2026-04-07' in end['reply_content'] and '2026-05-06' in end['reply_content']
    saved, = [row for row in readback['messages'] if row.get('answer_id') == end['answer_id']]
    assert saved['content'] == end['reply_content']


def _s2_original_review(view):
    def handle(row, *, family, kind=None, parameter=None, statistic=None, x=None):
        key, = [key for key, value in row.get('correction_bindings', {}).items()
                if value['role'].get('family') == family
                and (kind is None or value['role'].get('kind') == kind)
                and (parameter is None or value['role'].get('parameter') == parameter)
                and (statistic is None or value['role'].get('statistic') == statistic)
                and (x is None or value['role'].get('x') == x)]
        return '{{' + key + '}}'

    def decision(row):
        text = row.get('text', '')
        if row['kind'] == 'request':
            return {'disposition': 'accept', 'reason': '拟合结论、模型比较、计算方法、限制及后续分析已交付。'}
        if text.startswith('# 拟合结论'):
            fixed = '# 拟合结论：在所比三族中幂律拟合最好'
        elif text.startswith('- x ='):
            maximum = handle(row, family='power', statistic='max_abs_residual')
            first = handle(row, family='power', kind='fit_prediction', x=1)
            fixed = ('横轴是注册后的天数，留存率按小数口径拟合。幂律最大绝对残差为 ' + maximum
                     + '。幂律第 1 天拟合值为 ' + first + '。')
        elif text.startswith('| 曲线族 |'):
            exponent = handle(row, family='exponential', parameter='a')
            fixed = ('幂律在所比三族中拟合最好。对数族在观测窗口末端给出负估计。'
                     '指数族公式系数 a 为 ' + exponent + '，其首日拟合偏低。')
        elif text.startswith('- 数据：'):
            fixed = ('按注册日划分同期群，各留存天数按日新增人数加权。'
                     '拟合按排除零值的配置运行。源数据未声明零值语义，成熟度仍待核。')
        else:
            return {'disposition': 'accept'}
        return {'disposition': 'fix', 'fixed_text': fixed}

    return _decision(view, decision)


def test_s2_full_archived_candidate_and_coverage(engine):
    source = json.loads(_original('samples/project-S2.json'))
    attachment, = source['files']
    archive = json.loads(_original('answer_d7357a8719c73dc4975221c6.json'))
    candidate = json.loads(_original('candidate_31c68b08d3eee2359cb482fc.json'))
    prefix = source['llm_outputs'][:9]
    calls, reviews = [], []

    def replay(**request):
        assert request['num_retries'] == 0
        if request.get('response_format'):
            view = json.loads(request['messages'][-1]['content'])
            reviews.append(view)
            assert not any(row.get('reference_issue') for row in view['parts'].values())
            return _wire(False, body=_s2_original_review(view))
        index = len(calls)
        calls.append(index)
        if index < len(prefix):
            return _recorded_wire(request, prefix[index], replay)
        context = json.loads(request['messages'][0]['content'].split('</accepted_answer_contract>\n', 1)[1])
        markdown = _rebind_archived_author(replay, 'stage_a_s2_full', context, archive, candidate)
        return _wire(request['stream'], body=markdown)

    _, end, cold = _turn(replay, 'stage_a_s2_full', source['question'], Path(attachment['path']),
                        expected_sha=attachment['sha256'])
    assert len(calls) == len(prefix) + 1 and len(reviews) == 1 and end['answer_id']
    body = end['reply_content']
    assert all(text in body for text in ('在所比三族中幂律拟合最好', '0.0162070487', '0.10520436',
                                        '源数据未声明零值语义', '按日新增人数加权', '使用限制',
                                        '拟合口径', '延伸建议', '不能外推'))
    assert re.search(r'幂律第 1 天拟合值为 0\.184232723806052[45]', body)
    assert '最大绝对残差为 62' not in body
    saved, = [row for row in cold['messages'] if row.get('answer_id') == end['answer_id']]
    assert saved['content'] == body
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session

    original, = [row for row in load_session('stage_a_s2_full')['messages'] if row.get('answer_id') == end['answer_id']]
    formal = read_answer('stage_a_s2_full', original['answer_ref'])
    assert [row['status'] for row in formal['requirement_outcomes']] == ['answered']
    assert sum(row['kind'] == 'text' and row['disposition'] == 'accepted' for row in formal['render_trace']) == 13


@pytest.mark.parametrize('correction', ['explicit', 'unknown_handle', 'bare_number', 'wrong_slot',
                                        'bad_root', 'truncated', 'timeout', 'equal_wrong_role'])
def test_s2_recorded_fit_and_controlled_correction(engine, correction):
    source = json.loads(_original('samples/project-S2.json'))
    attachment, = source['files']
    archive = json.loads(_original('answer_d7357a8719c73dc4975221c6.json'))
    original_failures = {item['part_id']: item for item in archive['issues']
                         if item.get('code') == 'audit_correction_quantity'}
    assert set(original_failures) == {'s3p0', 's6p0', 's9p0'}
    assert any(item['code'] == 'audit_unit_composition' for item in archive['issues'])
    assert any(item['status'] == 'partial' for item in archive['requirement_outcomes'])
    assert len(archive['render_trace']) == 33
    assert sum(row['disposition'] == 'accepted' for row in archive['render_trace']) == 28
    assert any(row['part_id'] == 's8p0' and row['disposition'] != 'accepted' for row in archive['render_trace'])
    assert '实际最大绝对残差为 0.0162070487' in original_failures['s3p0']['submitted_decision']['reason']
    assert '指数族公式系数 a' in original_failures['s6p0']['submitted_decision']['reason']
    assert '源数据未声明零值语义' in original_failures['s9p0']['submitted_decision']['fixed_text']
    prefix = source['llm_outputs'][:9]
    actions, reviews = [], []
    independent = '本次拟合只描述当前观测范围。'
    maturity_claim = '零值一定是未到期占位，不能按真实留存为零解释。'
    maturity_limit = '源数据未声明零值语义。拟合按排除零值的配置执行，成熟度仍需核实。'

    def replay(**request):
        assert request['num_retries'] == 0
        if request.get('response_format'):
            view = json.loads(request['messages'][-1]['content'])
            reviews.append(view)
            if correction == 'bad_root':
                return _wire(False, body='[]')
            if correction == 'truncated':
                return _wire(False, body='{"command":"submit_review","decisions":', finish='length')
            if correction == 'timeout':
                raise TimeoutError('controlled timeout during the one review')
            part, = [part for part in view['parts'].values()
                     if part['kind'] == 'text' and part['text'].startswith('幂律在第 1 天')]
            assert re.search(r'0\.13963480995\d*', part['text'])
            offered = part['correction_bindings']
            fitted, = [key for key, row in offered.items()
                       if row['role'].get('family') == 'power' and row['role']['kind'] == 'fit_prediction'
                       and float(row['literal']) == pytest.approx(.1842327238060525, abs=1e-14, rel=0)]
            maximum, = [key for key, row in offered.items()
                        if row['role'].get('family') == 'power'
                        and row['role'].get('statistic') == 'max_abs_residual']
            exponent, = [key for key, row in offered.items()
                         if row['role'].get('family') == 'exponential'
                         and row['role'].get('parameter') == 'a']
            if correction == 'equal_wrong_role':
                parameter, = [key for key, row in offered.items()
                              if row['role'].get('family') == 'power' and row['role'].get('parameter') == 'a']
                assert round(float(offered[parameter]['literal']), 8) == round(float(offered[fitted]['literal']), 8)
                fitted = parameter
            suffix = {'unknown_handle': '{{b99999}}', 'bare_number': '0.1842327238060525'}.get(
                correction, '{{' + fitted + '}}')
            fixed = ('幂律在第 1 天的拟合值为 ' + suffix + '。最大绝对残差为 {{' + maximum
                     + '}}。指数族参数 a 为 {{' + exponent + '}}。')
            decision = _decision(view, lambda row: (
                {'disposition': 'fix', 'fixed_text': fixed}
                if row is part else {'disposition': 'fix', 'fixed_text': maturity_limit}
                if row.get('text') == maturity_claim else {'disposition': 'accept', 'reason': '保留原范围。'}
                if row['kind'] == 'request' else {'disposition': 'accept'}))
            if correction == 'wrong_slot':
                response = json.loads(decision)
                affected = next(slot for slot, row in view['parts'].items() if row is part)
                response['decisions']['outside_current_review'] = response['decisions'].pop(affected)
                decision = json.dumps(response, ensure_ascii=False)
            return _wire(False, body=decision)
        index = len(actions)
        actions.append(index)
        if index < len(prefix):
            return _recorded_wire(request, prefix[index], replay)
        context = json.loads(request['messages'][0]['content'].split('</accepted_answer_contract>\n', 1)[1])
        slot, ref = next((slot, row['ref']) for slot, row in model_product_slots(context).items()
                         if row.get('target', {}).get('business_product', {}).get('kind') == 'fit')
        refs = expand_answer_references(context)
        value, = [slot for slot, row in refs.items()
                  if row.get('claim_id') == ref and row['kind'] == 'quantity'
                  and row.get('producer_role', {}).get('family') == 'logarithmic'
                  and row.get('value') == pytest.approx(.1396348099534823, abs=1e-14, rel=0)]
        coefficient, = [slot for slot, row in refs.items()
                         if row.get('claim_id') == ref and row['kind'] == 'quantity'
                         and row.get('producer_role', {}).get('family') == 'logarithmic'
                         and row['producer_role'].get('parameter') == 'a']
        return _wire(request['stream'], body=(
            '幂律在第 1 天的拟合值为 [[value:' + value + ']]。最大绝对残差为 [[value:' + value
            + ']]。指数族参数 a 为 [[value:' + coefficient + ']]。\n\n' + independent
            + '\n\n' + maturity_claim + '\n\n[[product:' + slot + ']]'))

    _, end, readback = _turn(replay, 'stage_a_s2', source['question'], Path(attachment['path']),
                             expected_sha=attachment['sha256'])
    assert len(actions) == 10 and len(reviews) == 1 and end['answer_id']
    part, = [part for part in reviews[0]['parts'].values() if part['text'].startswith('幂律在第 1 天')]
    assert re.search(r'0\.13963480995\d*', part['text']), part['text']
    assert any(row['role'].get('family') == 'power' and
               float(row['literal']) == pytest.approx(.1842327238060525, abs=1e-14, rel=0)
               for row in part.get('correction_bindings', {}).values()), part
    answer = end['reply_content']
    reviewed = correction not in {'bad_root', 'truncated', 'timeout'}
    assert (independent in answer) is reviewed
    assert (maturity_limit in answer) is reviewed and maturity_claim not in answer
    assert '幂律在第 1 天的拟合值为 0.1396348099534823' not in answer
    match = re.search(r'幂律在第 1 天的拟合值为 ([0-9.]+)。', answer)
    if correction == 'explicit':
        assert match and float(match[1]) == pytest.approx(.1842327238060525, abs=1e-14, rel=0)
        assert '最大绝对残差为 0.0162070487。' in answer
        assert '指数族参数 a 为 0.10520436。' in answer
    elif correction == 'equal_wrong_role':
        from data_agent.session.history import load_session
        from data_agent.agent.publication.accepted_answers import read_answer

        messages = load_session('stage_a_s2')['messages']
        saved = read_answer('stage_a_s2', next(row['answer_ref'] for row in messages
                                              if row.get('answer_id') == end['answer_id']))
        assert match and round(float(match[1]), 8) == .18423272
        corrected, = [row for row in saved['render_trace'] if row.get('host_bindings')]
        assert corrected['host_bindings'][0]['proof']['path'] != next(
            row['path'] for row in part['correction_bindings'].values()
            if row['role'].get('family') == 'power' and row['role'].get('kind') == 'fit_prediction'
            and float(row['literal']) == pytest.approx(.1842327238060525, abs=1e-14, rel=0))
    else:
        assert match is None
    assert any(row.get('answer_id') == end['answer_id'] and row['content'] == answer
               for row in readback['messages'])


@pytest.mark.parametrize('echo_rejected,full_candidate', [(False, False), (True, False), (False, True)])
def test_savings_card_original_prefix_and_independent_limit(engine, echo_rejected, full_candidate):
    root = 'sessions/e0175d7bba5c'
    conversation = json.loads(_local_original(root + '/conversation.json'))
    archive = json.loads(_local_original(root + '/analyses/answer_f3a34ab84955f996a5d3fa4a.json'))
    rejected = json.loads(_local_original(root + '/publication_rejected/candidate_19207847b4553df40e5db778.json'))
    dropped = {row['part_id']: row['submitted_part']['text'] for row in rejected['reasons']
               if row.get('code') == 'value_reference_unknown'}
    assert set(dropped) == {'content:5', 'content:11', 'content:14'}
    limit = '这只是描述性算术对比，不能证明任何活动或渠道的因果效果。'
    assert limit in dropped['content:11'] and limit not in archive['body']
    original_user = conversation[0]['content']
    prefix = [row for row in conversation if row.get('tool_calls')]
    raw = _local_original('reference/test_doc/省钱卡订单.xlsx')
    calls, reviews = [], []
    private_id = re.search(r'user_id (\d+)', dropped['content:14'])[1]
    gap = '复购订单人数及比例缺少可核依据。'
    unproved = '下滑不是周末占比差异造成的'

    def replay(**request):
        assert request['num_retries'] == 0
        if request.get('response_format'):
            view = json.loads(request['messages'][-1]['content'])
            reviews.append(view)
            comparison, = [part for part in view['parts'].values() if limit in part.get('text', '')]
            private, = [part for part in view['parts'].values()
                        if part['kind'] == 'text' and private_id in part.get('text', '')]
            assert comparison['reference_issue']
            if not full_candidate:
                assert '仅当复购范围已核' in comparison['text'] and '否则不能判断' in comparison['text']
            assert private['reference_issue']
            if full_candidate:
                assert any('按支付时间做周聚合' in row.get('text', '') for row in view['parts'].values())
                preview, = [row for row in view['parts'].values()
                            if row.get('presentation_position', {}).get('readonly') and private_id in row.get('text', '')]

                def assess(part):
                    text = part.get('text', '')
                    if part['kind'] == 'request':
                        return {'disposition': 'gap', 'reason': gap + '按周销售趋势及到期续费等待核实。'}
                    if part is comparison:
                        return {'disposition': 'fix', 'fixed_text': limit}
                    if part is private:
                        return {'disposition': 'gap', 'reason': '该段含未核内容。'}
                    if part is preview:
                        return {'disposition': 'gap', 'reason': '本题的总体分析无需披露逐行用户标识。'}
                    headings = {'商品结构': '## 商品结构', '销售节奏': '## 按支付日的销售节奏',
                                '前后两期对比': '## 前后两期的描述性对比', '用户复购': '## 样本内重复购买'}
                    if text.startswith('## '):
                        for term, title in headings.items():
                            if term in text:
                                return {'disposition': 'fix', 'fixed_text': title}
                    if part.get('reference_issue'):
                        if text.startswith('月卡 '):
                            return {'disposition': 'fix', 'fixed_text': '分产品表按原始售价汇总，金额单位未声明。'}
                        return {'disposition': 'gap', 'reason': '该段含未核引用。'}
                    if any(phrase in text for phrase in ('按支付时间做周聚合', '增长靠拉新驱动',
                                                         '当期不会再买', '已有3人两种卡都买')):
                        return {'disposition': 'gap', 'reason': '该段含超出实际计算口径的结论。'}
                    return {'disposition': 'accept'}

                return _wire(False, body=_decision(view, assess))
            return _wire(False, body=_decision(view, lambda part: (
                {'disposition': 'fix', 'fixed_text': limit} if part is comparison else
                {'disposition': 'gap', 'reason': '该段含未核内容。'} if part is private else
                {'disposition': 'gap', 'reason': unproved + '。' if echo_rejected else gap} if part['kind'] == 'request' else
                {'disposition': 'accept'})))
        index = len(calls)
        calls.append(index)
        if index < len(prefix):
            recorded = prefix[index]
            row = dict(recorded, tool_calls=[dict(call['function'], id=call['id']) for call in recorded['tool_calls']])
            return _recorded_wire(request, row, replay)
        context = json.loads(request['messages'][0]['content'].split('</accepted_answer_contract>\n', 1)[1])
        if full_candidate:
            original_draft = _rebind_archived_author(replay, 'stage_a_card', context, archive, rejected)
            return _wire(request['stream'], body=original_draft + '\n\n' + gap)
        chosen, = [slot for slot, row in model_product_slots(context).items()
                   if row.get('target', {}).get('tool') == 'describe_dataset'
                   and row['target'].get('statistic') == 'sum' and row['target'].get('metric') == '售价']
        return _wire(request['stream'], body=(
            '## 两期对比\n\n' + dropped['content:11'] + '仅当复购范围已核，否则不能判断。'
            + '\n\n## 售价合计\n\n[[product:' + chosen + ']]\n\n## 复购\n\n' + dropped['content:14']
            + ('\n\n' + gap if not echo_rejected else '')))

    events, end, readback = _turn(replay, 'stage_a_card', original_user, Path('reference/test_doc/省钱卡订单.xlsx'),
                                  expected_sha=sha256(raw).hexdigest())
    assert len(calls) == len(prefix) + 1 and len(reviews) == 1
    assert [row['name'] for kind, row in events if kind == 'tool_call'] == [
        call['function']['name'] for message in prefix for call in message['tool_calls']]
    assert end['status'] == 'completed' and end['answer_id']
    body = end['reply_content']
    assert limit in body and '部分完成' in body
    assert (gap in body) is not echo_rejected
    assert all(term not in body for term in (private_id, '否则不能判断', unproved, 'value:'))
    if full_candidate:
        assert all(term in body for term in ('71 笔订单', '2502', '商品结构', '按支付日的销售节奏',
                                             '前后两期的描述性对比', '限制说明'))
        assert '后半期收入近乎腰斩' not in body and '增长靠拉新驱动' not in body
        assert body.index('商品结构') < body.index('按支付日的销售节奏') < body.index('前后两期的描述性对比')
        assert body.index('前后两期的描述性对比') < body.index(limit) < body.index('限制说明')
    else:
        assert body.index(limit) < body.index('售价合计') < body.index('原请求')
    saved, = [row for row in readback['messages'] if row.get('answer_id') == end['answer_id']]
    assert saved['content'] == body
    if full_candidate:
        exposed = [(kind, row.get('name')) for kind, row in events if private_id in json.dumps(row)]
        assert not exposed
        assert private_id not in json.dumps(readback)
        with create_app().test_client() as http:
            evidence = http.get('/api/sessions/stage_a_card/replies/' + end['reply_id'] + '/evidence')
        assert evidence.status_code == 200 and private_id not in evidence.get_data(as_text=True)


@pytest.mark.parametrize('fault', ['complete', 'notification_lost', 'cancel_before_commit',
                                   'unknown_chart_effect', 'revoked_chart', 'missing_request_reason'])
def test_stage_a_chart_and_formal_readback(engine, monkeypatch, tmp_path, fault):
    import plotly.graph_objects as go
    from data_agent.session import history
    from data_agent.tools import visualization
    from data_agent.web.event_bus import EventQueue

    _, cfg = engine
    sid = 'stage_a_chart'
    file = tmp_path / 'orders.csv'
    file.write_text('日期,订单\n2025-01-01,12\n2025-01-02,17\n2025-01-03,14\n', encoding='utf-8')
    second = tmp_path / 'revoked_orders.csv'
    if fault == 'revoked_chart':
        second.write_text('日期,订单\n2025-01-01,901\n2025-01-02,902\n', encoding='utf-8')
    calls, reviews, dropped, failed_writes = [], [], [], []
    request_votes = []
    explanation = '日表显示订单在第二天达到观测期峰值。'
    completed_request_reason = '真实每日订单趋势图及第二日峰值说明均已交付。'
    gap = ('附表订单图未生成，附表当前无读取权限。' if fault == 'revoked_chart' else
           '本轮未取得渠道数据，渠道归因尚未完成。')
    def no_png(*args, **kw):
        raise OSError('PNG unavailable')

    monkeypatch.setattr(go.Figure, 'to_image', no_png)
    if fault == 'notification_lost':
        send = EventQueue.put

        def drop_terminal(queue, event):
            if event.event == 'turn_end' and event.data['session_id'] == sid:
                dropped.append(event.data)
            else:
                send(queue, event)

        monkeypatch.setattr(EventQueue, 'put', drop_terminal)
    elif fault == 'cancel_before_commit':
        commit = history.commit_accepted_answer

        def cancel_commit(*args, **kw):
            kw['interrupt_event'].set()
            return commit(*args, **kw)

        monkeypatch.setattr(history, 'commit_accepted_answer', cancel_commit)
    elif fault == 'unknown_chart_effect':
        def unknown_effect(*args):
            failed_writes.append(args[1])
            raise RuntimeError('controlled unknown output state')

        monkeypatch.setattr(visualization, '_save_chart', unknown_effect)

    def replay(**request):
        assert request['num_retries'] == 0
        if request.get('response_format'):
            view = json.loads(request['messages'][-1]['content'])
            reviews.append(view)

            def assess(part):
                if part['kind'] != 'request' or fault == 'missing_request_reason':
                    return {'disposition': 'accept'}
                if fault == 'complete':
                    return {'disposition': 'accept', 'reason': completed_request_reason}
                return {'disposition': 'gap', 'reason': gap}

            payload = _decision(view, assess)
            request_slot, = [slot for slot, part in view['parts'].items() if part['kind'] == 'request']
            request_votes.append(json.loads(payload)['decisions'][request_slot])
            return _wire(False, body=payload)
        tools = {tool['function']['name'] for tool in request.get('tools', ())}
        context = json.loads(request['messages'][0]['content'].split('</accepted_answer_contract>\n', 1)[1])
        slots = model_product_slots(context)
        index = len(calls)
        if index == 0:
            name, args = 'load_data', {'name': 'orders', 'source': replay.ticket}
        elif index == 1 and fault == 'revoked_chart':
            name, args = 'load_data', {'name': second.stem, 'source': replay.tickets[second.stem]}
        elif 'describe_dataset' not in calls:
            name, args = 'describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['订单']}
        elif 'create_chart' not in tools:
            name, args = 'tool_search', {'keyword': 'create_chart'}
        elif calls.count('create_chart') < (2 if fault == 'notification_lost' else 1):
            evidence = next(row['ref'] for row in slots.values()
                            if row.get('target', {}).get('statistic') == 'rows'
                            and row['target'].get('tool') == 'describe_dataset')
            name, args = 'create_chart', {'chart_type': 'line', 'data': 'orders', 'x_col': '日期', 'y_col': '订单',
                                          'title': '每日订单趋势', 'purpose': 'evidence', 'evidence_ids': evidence}
            if fault == 'notification_lost' and name not in calls:
                args['evidence_ids'] = 'c_' + '0' * 24
            if fault == 'revoked_chart':
                from data_agent.agent.context import use_agent_context
                from data_agent.session.source_revocation import revoke_dataset_version

                loop = replay.app.config['agent_manager'].get(sid)
                with use_agent_context(loop.context):
                    version = loop.context.workspace._publication_source_identities()[second.stem]['version_id']
                revoke_dataset_version(sid, second.stem, version, delete=False)
                args['data'] = second.stem
        else:
            assert fault != 'unknown_chart_effect'
            if fault == 'revoked_chart':
                retained, = [slot for slot, row in slots.items()
                             if row.get('target', {}).get('metric') == '订单'
                             and row['target'].get('statistic') == 'sum']
                calls.append('author')
                return _wire(request['stream'], body='主表的订单合计保留如下。\n\n[[product:' + retained + ']]\n\n' + gap)
            chart, = [slot for slot, row in slots.items() if row['kind'] == 'artifact']
            calls.append('author')
            return _wire(request['stream'], body=explanation + '\n\n[[product:' + chart + ']]'
                         + ('\n\n' + gap if fault == 'notification_lost' else ''))
        calls.append(name)
        dispatch = {'id': f'chart_call_{index}', 'name': name, 'arguments': json.dumps(args, ensure_ascii=False)}
        if fault == 'unknown_chart_effect' and name == 'create_chart':
            return _wire(request['stream'], calls=[dispatch, {'id': 'never_dispatched', 'name': 'describe_dataset',
                                                             'arguments': '{"name":"orders"}'}])
        return _wire(request['stream'], calls=[dispatch],
                     body=_chart_control(request, 'required') if index == 0 and fault == 'unknown_chart_effect' else '')

    question = ('汇总主表的订单，再按原日期展示附表的订单趋势图。' if fault == 'revoked_chart' else
                '按原日期展示每日订单趋势图，并指出峰值。' if fault in {'complete', 'missing_request_reason'} else
                '按原日期展示每日订单趋势图，并核渠道能否解释变化。')
    files = [file, second] if fault == 'revoked_chart' else file
    events, end, cold = _turn(replay, sid, question, files,
                              terminal_lost=fault == 'notification_lost')
    offers = [row for kind, row in events if kind == 'tool_call']
    assert [row['name'] for row in offers] == [name for name in calls if name != 'author']
    assert not any(row['tool_call_id'] == 'never_dispatched' for row in offers)
    assert all('arguments' not in row for row in offers)
    saved = [row for row in cold['messages'] if row.get('answer_id')]
    if fault == 'cancel_before_commit':
        assert len(reviews) == 1 and end['status'] == 'cancelled'
        assert not saved and not any(kind == 'text_delta' for kind, _ in events)
        return
    if fault == 'unknown_chart_effect':
        assert failed_writes and not reviews and 'author' not in calls
        assert not list((cfg.sessions_resolved / sid / 'charts').glob('*.html'))
        answer, = saved
        assert end['run_state']['execution_stopped'] and '43' in answer['content']
        assert '图表未交付，停止前未能核验图产物' in answer['content']
        assert 'controlled unknown output state' not in answer['content'] and explanation not in answer['content']
        return
    if fault == 'revoked_chart':
        answer, = saved
        assert len(reviews) == 1 and 'author' in calls
        assert end['status'] == 'completed' and '43' in answer['content'] and gap in answer['content']
        assert '901' not in answer['content'] and '902' not in answer['content']
        assert not list((cfg.sessions_resolved / sid / 'charts').glob('*.html'))
        assert any(kind == 'tool_issue' and row['name'] == 'create_chart' for kind, row in events)
        return
    if fault == 'notification_lost':
        original, = dropped
        failure, = [row for kind, row in events if kind == 'tool_issue']
        assert failure['name'] == 'create_chart' and failure['code'] == 'chart_evidence_reference_unknown'
        chart_calls = [row['tool_call_id'] for row in offers if row['name'] == 'create_chart']
        history_tools = [row for row in history.load_session(sid)['messages'] if row.get('name') == 'create_chart']
        assert history_tools[-1]['tool_call_id'] == chart_calls[-1] and chart_calls[0] in history_tools[-1]['resolves']
    else:
        original = end
    answer, = saved
    assert len(reviews) == 1 and original['status'] == 'completed'
    assert answer['answer_id'] == original['answer_id'] and answer['content'] == original['reply_content']
    assert answer['reply_id'] == original['reply_id']
    assert answer['accepted_artifacts'] == original['reply_artifacts']
    assert explanation in answer['content']
    assert ('部分完成' in answer['content']) is (fault != 'complete')
    if fault == 'notification_lost':
        assert gap in answer['content']

    from data_agent.session.public_messages import read_accepted_reply

    persisted_path, = (cfg.sessions_resolved / sid / 'analyses').glob('answer_*.json')
    persisted = json.loads(persisted_path.read_bytes())
    cold_answer = read_accepted_reply(answer, sid)
    assert cold_answer == persisted
    outcome, = persisted['requirement_outcomes']
    decision, = [row for row in persisted['render_trace'] if row['kind'] == 'request']
    assert decision['requirement_ids'] == [outcome['requirement_id']]
    if fault == 'complete':
        assert decision['disposition'] == 'accepted' and decision['semantic_reviewed']
        vote, = request_votes
        assert vote['reason'] and decision['reason'] == vote['reason']
        assert outcome['status'] == 'answered'
    elif fault == 'missing_request_reason':
        assert decision['disposition'] == 'unassessed' and not decision['semantic_reviewed']
        assert outcome['status'] == 'partial'
        issue, = [row for row in persisted['issues'] if row['part_id'] == decision['part_id']]
        assert issue['code'] == 'invalid_fields' and issue['submitted_decision'] == {'disposition': 'accept'}
    chart_path, = (cfg.sessions_resolved / sid / 'charts').glob('*.html')
    metadata = json.loads(chart_path.with_suffix('.json').read_bytes())
    trace, = metadata['figure']['data']
    from tests.support.chart_publication import _chart_aggregation_values
    assert _chart_aggregation_values(trace['y']) == [12, 17, 14]
    with create_app().test_client() as http:
        artifact = http.get('/api/files/sessions/' + sid + '/charts/' + chart_path.name)
        assert artifact.status_code == 200 and artifact.data == chart_path.read_bytes()
        chart_entry, = [row for row in cold_answer['source_snapshot']['artifacts'] if row['type'] == 'chart']
        assert chart_entry['sha256'] == 'sha256:' + sha256(artifact.data).hexdigest()
        chart_text = artifact.get_data(as_text=True)
        assert '每日订单趋势' in chart_text and '实际数值范围' in chart_text
        assert '源记录数=3' in chart_text
        state = http.get('/api/sessions/' + sid + '/run-state').get_json()
        assert state['answer_id'] == answer['answer_id'] and state['status'] == 'completed'


@pytest.mark.parametrize('stop_after', [4, 8])
def test_flash_original_sdk_prefix_keeps_unreviewed_python_output_internal(engine, stop_after):
    _, cfg = engine
    prefix = [json.loads(_original(f'{index:04d}-response.json')) for index in range(1, stop_after + 1)]
    question = _original('flash/prompt.txt').decode().strip()
    file = Path('reference/test_doc/游戏B留存.xlsx')
    requests = []

    def replay(**request):
        assert request['num_retries'] == 0 and not request.get('response_format')
        index = len(requests)
        requests.append(True)
        if index == len(prefix):
            raise BudgetExceeded('受控派发窗口结束', code='elapsed_time')
        chunks = prefix[index]
        if index == 0:
            for chunk in chunks:
                for choice in chunk['choices']:
                    for call in choice['delta'].get('tool_calls') or ():
                        operation = call['function']
                        arguments = json.loads(operation['arguments'])
                        operation['arguments'] = json.dumps(_rebind(replay, call['id'], arguments, source=replay.ticket),
                                                            ensure_ascii=False)
        elif index in {4, 5, 6}:
            # These original reads address three offsets in the same program
            # detail. Rebind its path and digest as a pair to that receipt.
            run = replay.app.config['agent_manager'].get('stage_a_flash')
            receipt, = [row for row in run.context.analysis_state.tool_receipts
                        if row['tool_name'] == 'run_python']
            original_fragments = [call['function'] for chunk in chunks for choice in chunk['choices']
                                  for call in (choice['delta'].get('tool_calls') or ())
                                  if call.get('function', {}).get('arguments') is not None]
            arguments = json.loads(''.join(row['arguments'] for row in original_fragments))
            assert arguments['path'] == 'tool_outputs/result-2d04df7c7079-c531d23cfdda_detail.json'
            assert arguments['expected_sha256'] == '50d427731cea9eb6e2f522252102663891dfc8c8da4759cee332af0f7fb0f70d'
            detail = receipt['detail_ref']
            call_id, = [call['id'] for chunk in chunks for choice in chunk['choices']
                        for call in (choice['delta'].get('tool_calls') or ()) if call.get('id')]
            original_fragments[0]['arguments'] = json.dumps(_rebind(replay, call_id, arguments,
                path=detail['path'], expected_sha256=detail['sha256'].removeprefix('sha256:')), ensure_ascii=False)
            for row in original_fragments[1:]:
                row['arguments'] = ''
        return iter(_sdk_object(chunks))

    events, end, _ = _turn(replay, 'stage_a_flash', question, file,
                           expected_sha='63f72f645b34f2ca5456871fabd2a2785d2cf14c5a8ae147d344e85d2f5cbbe0')
    assert len(requests) == stop_after + 1 and end['status'] == 'completed' and end['answer_id'], events
    program_start, = [i for i, (kind, row) in enumerate(events) if kind == 'tool_call' and row['name'] == 'run_python']
    subsequent = [row['name'] for kind, row in events[program_start + 1:] if kind == 'tool_call']
    assert subsequent == (['read_file'] * 3 + ['preview_data', 'record_evidence_record'] if stop_after == 8 else [])
    assert not any(kind == 'tool_issue' and row['name'] == 'read_file' for kind, row in events)
    state = json.loads((cfg.sessions_resolved / 'stage_a_flash' / 'analysis_state.json').read_bytes())
    receipt, = [row for row in state['tool_receipts'] if row['tool_name'] == 'run_python']
    result_file = cfg.sessions_resolved / 'stage_a_flash' / receipt['detail_ref']['path']
    actual = json.loads(result_file.read_bytes())['result_data']
    assert sum(row['tool_name'] == 'read_file' for row in state['tool_receipts']) == (3 if stop_after == 8 else 0)
    assert actual['cohort_count'] == 32 and actual['weight_sum'] == 730657
    assert {key: actual[key] for key in ('w_d1', 'w_d7', 'w_d14', 'w_d21', 'w_d30')} == pytest.approx({
        'w_d1': .157488, 'w_d7': .049069, 'w_d14': .029545, 'w_d21': .021554, 'w_d30': .015095}, abs=.0000005)
    assert '部分完成' in end['reply_content'] and '32 条' in end['reply_content']
    assert '730657' not in end['reply_content'] and '15.7488%' not in end['reply_content']


@pytest.mark.parametrize('fault', [
    'budget', 'before_main_deadline', 'reviewed_deadline', 'reviewed_fixed_gap',
    'review_reason_only', 'reviewed_unmarked_gap', 'save_failed', 'cancelled',
])
def test_flash_controlled_native_measurement_stop(engine, monkeypatch, fault):
    from data_agent.tools import curve_fitting
    from data_agent.session import history
    from data_agent.tools.registry import registry

    _, cfg = engine
    reviewed_deadline = fault.startswith('review')
    keeps_gap = fault in {'reviewed_deadline', 'reviewed_fixed_gap'}
    prefix = [json.loads(_original(f'{index:04d}-response.json'))
              for index in range(1, 5 if reviewed_deadline else 4)]
    question = _original('flash/prompt.txt').decode().strip()
    oracle = json.loads(_original('flash/oracle.json'))
    file = Path('reference/test_doc/游戏B留存.xlsx')
    calls = []
    reviews = []
    gap = '各阶段降幅对比和趋势解读尚未完成，推广渠道判断和能区分解释的下一步也尚未交付。'
    diagnostic = '内部审核诊断：' + gap + '下降是渠道造成的。'
    private_text = '某个渠道造成全部下降。'
    unmarked_text = '后续可以单独调查渠道的投放结构。'
    fitted_families = []
    dispatched_tools = []
    stopped_counts = []
    fit = curve_fitting._fit
    execute = registry.execute

    def observe_fit(x, y, family):
        fitted_families.append(family)
        return fit(x, y, family)

    monkeypatch.setattr(curve_fitting, '_fit', observe_fit)
    from data_agent.agent.context import get_current_context

    def counts():
        return len(calls), len(dispatched_tools), len(fitted_families)

    def observe_dispatch(name, arguments):
        dispatched_tools.append(name)
        result = execute(name, arguments)
        if (fault == 'before_main_deadline' and name == 'describe_dataset'
                and arguments.get('sum_columns') == ['日新增']):
            turn = get_current_context().turn_state
            turn.budget.max_elapsed_seconds = turn.elapsed_seconds
            stopped_counts.append(counts())
        return result

    monkeypatch.setattr(registry, 'execute', observe_dispatch)

    def replay(**request):
        assert request['num_retries'] == 0
        index = len(calls)
        calls.append('review' if request.get('response_format') else 'main')
        if request.get('response_format'):
            assert reviewed_deadline and not reviews
            view = json.loads(request['messages'][-1]['content'])
            reviews.append(view)
            loop = replay.app.config['agent_manager'].get('stage_a_native_stop')
            execution = loop.context.turn_state
            # The response belongs to the one review that was already in
            # flight when the elapsed budget was reached.
            execution.budget.max_elapsed_seconds = execution.elapsed_seconds
            stopped_counts.append(counts())

            def assess(part):
                if part['kind'] == 'request':
                    return {'disposition': 'gap', 'reason': diagnostic}
                if part.get('text') == private_text:
                    return {'disposition': 'gap', 'reason': '这段归因没有证据。'}
                if gap in part.get('text', ''):
                    if keeps_gap:
                        decision = {'disposition': 'accept', 'segment_sources_only': True, 'stop_gap': True}
                        assert 'stop_gap' in part['return_contract']['accept']['optional']
                        if fault == 'reviewed_fixed_gap':
                            decision.update(disposition='fix', fixed_text=gap)
                        return decision
                    return {'disposition': 'accept', 'segment_sources_only': True}
                return {'disposition': 'accept'}

            return _wire(False, body=_decision(view, assess))
        if index < len(prefix):
            chunks = prefix[index]
            if index == 0:
                for chunk in chunks:
                    for choice in chunk['choices']:
                        for call in choice['delta'].get('tool_calls') or ():
                            operation = call['function']
                            args = json.loads(operation['arguments'])
                            operation['arguments'] = json.dumps(_rebind(replay, call['id'], args, source=replay.ticket),
                                                                ensure_ascii=False)
            return iter(_sdk_object(chunks))
        tools = {tool['function']['name'] for tool in request.get('tools', ())}
        if index == len(prefix) and 'curve_fitting' not in tools:
            return _wire(True, calls=[{'id': 'discover_fit', 'name': 'tool_search',
                                       'arguments': '{"keyword":"curve_fitting"}'}])
        if not any(message.get('role') == 'tool' and message.get('tool_call_id') == 'native_window'
                   for message in request['messages']):
            assert 'curve_fitting' in tools
            return _wire(True, calls=[{'id': 'native_window', 'name': 'curve_fitting',
                'arguments': json.dumps({'name': '游戏B留存_0701_0801',
                    'series_columns': '1天后,7天后,14天后,21天后,30天后',
                    'weight_col': '日新增', 'zero_values': 'keep', 'value_scale': 'fraction'},
                    ensure_ascii=False)}])
        if not any(message.get('role') == 'tool' and message.get('tool_call_id') == 'window_count'
                   for message in request['messages']):
            return _wire(True, calls=[{'id': 'window_count', 'name': 'describe_dataset',
                'arguments': json.dumps({'name': '游戏B留存_0701_0801', 'record_count': True, 'sum_columns': ['日新增']},
                                        ensure_ascii=False)}])
        assert fault != 'before_main_deadline', 'a new SDK request reached the adapter after the deadline'
        if reviewed_deadline:
            context = json.loads(request['messages'][0]['content'].split('</accepted_answer_contract>\n', 1)[1])
            products = []
            for slot, row, dataset in _dataset_product_slots(context):
                if dataset != '游戏B留存_0701_0801':
                    continue
                target = row['target']
                kind = target.get('business_product', {}).get('kind')
                if (target.get('tool') == 'curve_fitting' and kind == 'series'
                        or target.get('tool') == 'transform_data' and kind == 'measurement'
                        or target.get('tool') == 'describe_dataset'
                        and (target.get('statistic') == 'rows'
                             or target.get('statistic') == 'sum' and target.get('metric') == '日新增')):
                    products.append(slot)
            assert products
            paragraphs = [private_text, unmarked_text]
            if fault != 'review_reason_only':
                paragraphs.append('显然，' + gap if fault == 'reviewed_fixed_gap' else gap)
            return _wire(request['stream'], body='\n\n'.join([
                *('[[product:' + slot + ']]' for slot in products), *paragraphs]))
        if fault == 'cancelled':
            run = replay.app.config['agent_manager'].runs.snapshot('stage_a_native_stop')
            with replay.app.test_client() as client:
                response = client.post('/api/chat/interrupt',
                                       json={'session_id': 'stage_a_native_stop', 'turn_id': run['turn_id']})
                assert response.status_code == 200 and response.json['status'] == 'cancelling'
        raise BudgetExceeded('受控派发窗口结束', code='elapsed_time')

    if fault == 'save_failed':
        def fail(*args, **kwargs):
            raise OSError('controlled commit failure')

        monkeypatch.setattr(history, 'commit_accepted_answer', fail)
    events, end, readback = _turn(replay, 'stage_a_native_stop', question, file,
                                  expected_sha=oracle['input_sha256'])
    expected_requests = {8, 9} if reviewed_deadline else {5, 6} if fault == 'before_main_deadline' else {6, 7}
    assert len(calls) in expected_requests, events
    assert sorted(fitted_families) == ['exponential', 'logarithmic', 'power']
    if stopped_counts:
        assert stopped_counts == [counts()]
    tool_index, = [i for i, (kind, row) in enumerate(events)
                   if kind == 'tool_call' and row['tool_call_id'] == 'window_count']
    assert not any(kind == 'tool_call' for kind, _ in events[tool_index + 1:])
    if fault == 'before_main_deadline':
        assert not any(kind == 'llm_call_start' for kind, _ in events[tool_index + 1:])
    if fault in {'save_failed', 'cancelled'}:
        assert end['status'] == ('failed' if fault == 'save_failed' else 'cancelled')
        assert not end['answer_id']
        assert not any(kind == 'text_delta' for kind, _ in events)
    else:
        assert end['status'] == 'completed' and end['run_state']['execution_stopped']
        body = end['reply_content']
        assert '部分完成' in body and '730657' in body and re.search(r'\|\s*32\s*\|', body)
        assert '2020-07-01' in body and '2020-08-01' in body
        assert '日活跃' not in body and 'missing\\_count' not in body
        assert body.count('实际方法') == 1 and '人数权重字段' in body
        _assert_weighted_retention(body, oracle)
        if reviewed_deadline:
            assert len(reviews) == 1 and calls[-1] == 'review'
            assert (gap in body) is keeps_gap
            candidate_has_gap = any(gap in part.get('text', '') for part in reviews[0]['parts'].values())
            assert candidate_has_gap is (fault != 'review_reason_only')
            if not keeps_gap:
                assert '原问其余交付范围尚未核定' in body
            state = json.loads((cfg.sessions_resolved / 'stage_a_native_stop' / 'analysis_state.json').read_bytes())
            raw, = [row for row in state['tool_receipts'] if row['tool_name'] == 'run_python']
            actual = json.loads((cfg.sessions_resolved / 'stage_a_native_stop' / raw['detail_ref']['path']).read_bytes())['result_data']
            assert actual['cohort_count'] == oracle['cohorts'] and actual['weight_sum'] == oracle['weight']
            for day, expected in oracle['weighted'].items():
                assert actual['w_' + day.lower()] == pytest.approx(float(expected), abs=0.0000005)
        else:
            assert not reviews and gap not in body
        swapped = body.replace('| 7天后 |', '| misplaced |').replace('| 30天后 |', '| 7天后 |')
        with pytest.raises(AssertionError):
            _assert_weighted_retention(swapped.replace('| misplaced |', '| 30天后 |'), oracle)
        saved, = [row for row in readback['messages'] if row.get('answer_id') == end['answer_id']]
        assert saved['content'] == body and saved['reply_id'] == end['reply_id']
        if reviewed_deadline:
            from data_agent.session.public_messages import read_accepted_reply

            formal = read_accepted_reply(saved, 'stage_a_native_stop')
            answers = cfg.sessions_resolved / 'stage_a_native_stop' / 'analyses'
            assert len(list(answers.glob('answer_*.json'))) == 1
            assert [item['status'] for item in formal['requirement_outcomes']] == ['partial']
            assert formal['body'] == body
            if keeps_gap:
                trace, = [row for row in formal['render_trace'] if row.get('stop_gap') is True]
                assert trace['semantic_reviewed'] is True and body[trace['start']:trace['end']] == gap
            with create_app().test_client() as http:
                evidence = http.get('/api/sessions/stage_a_native_stop/replies/' + end['reply_id'] + '/evidence')
            assert evidence.status_code == 200 and evidence.get_json()['body'] == body
            streamed = ''.join(row['text'] for kind, row in events if kind == 'text_delta')
            assert streamed == body
            visible = json.dumps([events, readback, evidence.get_json()], ensure_ascii=False)
            assert all(value not in visible for value in (private_text, unmarked_text, diagnostic, '下降是渠道造成的。', '显然，', 'stop_gap'))
            assert (gap in visible) is keeps_gap
        from data_agent.agent.context import use_agent_context
        from data_agent.agent.publication.runtime import publish_stopped_turn

        loop = replay.app.config['agent_manager'].get('stage_a_native_stop')
        with use_agent_context(loop.context):
            assert publish_stopped_turn(loop, 'elapsed_time') == body
        assert len([message for message in loop.messages if message.get('answer_id') == end['answer_id']]) == 1
        assert len(calls) in expected_requests
        if reviewed_deadline:
            record = {
                'case': fault, 'input_sha256': oracle['input_sha256'], 'sealed_sdk_responses': len(prefix),
                'model_dispatches': calls, 'tool_dispatches': dispatched_tools,
                'native_fit_families': fitted_families, 'counts_at_stop': stopped_counts[0],
                'counts_after_repeat': counts(), 'answer_id': end['answer_id'], 'reply_id': end['reply_id'],
                'formal_body_sha256': sha256(body.encode()).hexdigest(), 'named_gap_retained': keeps_gap,
            }
            (cfg.sessions_resolved.parent / 'flash-stop-observed.json').write_text(
                json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')


@pytest.mark.parametrize('revoke,equal', [(None, False), ('retained_a', False), ('both', False), ('retained_a', True)])
def test_stopped_delivery_follows_live_source_revocation(engine, tmp_path, revoke, equal):
    from data_agent.agent.context import use_agent_context
    from data_agent.session.source_revocation import revoke_dataset_version, revoked_versions

    first, second = [tmp_path / f'retained_{suffix}.csv' for suffix in ('a', 'b')]
    first.write_text('amount\n11\n22\n', encoding='utf-8')
    second.write_text('amount\n15\n18\n' if equal else 'amount\n31\n44\n', encoding='utf-8')
    sid = 'stage_a_revoke'
    dispatch = []

    def replay(**request):
        assert request['num_retries'] == 0 and not request.get('response_format')
        index = len(dispatch)
        dispatch.append(index)
        if index < 4:
            dataset = first.stem if index % 2 == 0 else second.stem
            name, args = (('load_data', {'name': dataset, 'source': replay.tickets[dataset]})
                          if index < 2 else ('describe_dataset', {'name': dataset, 'sum_columns': ['amount']}))
            return _wire(True, calls=[{'id': f'revocation_{index}', 'name': name, 'arguments': json.dumps(args)}])
        if revoke:
            loop = replay.app.config['agent_manager'].get(sid)
            with use_agent_context(loop.context):
                sources = loop.context.workspace._publication_source_identities()
            # The HTTP endpoint serializes revoke with idle sessions. Inject
            # the same durable revocation owner to model a change made
            # elsewhere while this attempt is still stopping.
            for name in (first.stem, second.stem) if revoke == 'both' else (revoke,):
                revoke_dataset_version(sid, name, sources[name]['version_id'], delete=False)
                assert sources[name]['version_id'] in revoked_versions(sid)
        raise BudgetExceeded('受控派发窗口结束', code='elapsed_time')

    events, end, readback = _turn(replay, sid, '请分别给出 retained_a 和 retained_b 的 amount 合计。',
                                  [first, second])
    assert len(dispatch) == 5
    assert len([row for kind, row in events if kind == 'tool_call' and row['name'] == 'describe_dataset']) == 2
    assert len(revoked_versions(sid)) == {None: 0, 'retained_a': 1, 'both': 2}[revoke]
    if revoke == 'both':
        assert end['status'] == 'failed' and not end['answer_id']
        return
    assert end['run_state']['execution_stopped'] and end['answer_id']
    saved, = [row for row in readback['messages'] if row.get('answer_id') == end['answer_id']]
    assert saved['content'] == end['reply_content']
    public = saved['content'].replace('\\_', '_')
    assert 'retained_b' in public
    assert ('retained_a' in public) is (revoke is None)
    assert ('33' if equal else '75') in public
    if not equal:
        assert ('33' in public) is (revoke is None)
    if revoke is None:
        from data_agent.agent.publication.runtime import publish_stopped_turn

        loop = replay.app.config['agent_manager'].get(sid)
        with use_agent_context(loop.context):
            identity = loop.context.workspace._publication_source_identities()[first.stem]
            revoke_dataset_version(sid, first.stem, identity['version_id'], delete=False)
            repeated = publish_stopped_turn(loop, 'elapsed_time')
        with create_app().test_client() as http:
            after = http.get('/api/sessions/' + sid).get_json()['messages']
        assert '33' not in (repeated or '') and '75' in repeated
        assert not any('33' in row.get('content', '') for row in after if row['role'] == 'assistant')
        assert len([row for row in loop.messages if row.get('answer_id') == end['answer_id']]) == 1
        assert len(dispatch) == 5


@pytest.mark.parametrize('change', ['unchanged', 'revoked', 'revised', 'new_delivery'])
def test_stopped_reviewed_gap_follows_current_composition(engine, tmp_path, monkeypatch, change):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication import runtime
    from data_agent.session.source_revocation import revoke_dataset_version

    files = [tmp_path / 'first.csv', tmp_path / 'second.csv']
    files[0].write_text('amount\n11\n22\n', encoding='utf-8')
    files[1].write_text('amount\n31\n44\n', encoding='utf-8')
    sid = 'stage_a_reviewed_gap_scope'
    gap = '第一份金额逐笔占比尚未交付'
    second_gap = '第二份金额合计尚未交付'
    dispatch = []
    admitted = []
    publish = runtime.publish

    def observe_candidate(loop, draft):
        result = publish(loop, draft)
        answer = loop._accepted_answer
        admitted.extend(runtime.rendered_text(answer, row) for row in answer['render_trace']
                        if row.get('stop_gap') is True and row['disposition'] == 'accepted')
        return result

    monkeypatch.setattr(runtime, 'publish', observe_candidate)

    def replay(**request):
        reviewed = bool(request.get('response_format'))
        assert request['num_retries'] == 0
        dispatch.append('review' if reviewed else 'main')
        if reviewed:
            view = json.loads(request['messages'][-1]['content'])
            loop = replay.app.config['agent_manager'].get(sid)
            if change == 'revoked':
                with use_agent_context(loop.context):
                    version = loop.context.workspace._publication_source_identities()['first']['version_id']
                revoke_dataset_version(sid, 'first', version, delete=False)
            elif change == 'revised':
                # Inject a newer effective revision after the original review
                # was dispatched, before its otherwise valid decision arrives.
                state = loop.context.analysis_state
                state.requirement_revision += 1
                loop.context.requirement_revision = state.requirement_revision
            turn = loop.context.turn_state
            turn.budget.max_elapsed_seconds = turn.elapsed_seconds

            def assess(part):
                if part['kind'] == 'request':
                    return {'disposition': 'gap', 'reason': '逐笔占比未交付。'}
                if change == 'new_delivery' and second_gap in part.get('text', ''):
                    return {'disposition': 'accept', 'segment_sources_only': True, 'stop_gap': True}
                if gap in part.get('text', ''):
                    assert part['text'].startswith(gap + '（以合计33为分母）')
                    assert part.get('retained_bindings')
                    return {'disposition': 'accept', 'segment_sources_only': True, 'stop_gap': True}
                return {'disposition': 'accept'}

            return _wire(False, body=_decision(view, assess))
        index = len(dispatch) - 1
        if index < 4:
            dataset = files[index % 2].stem
            name, args = (('load_data', {'name': dataset, 'source': replay.tickets[dataset]})
                          if index < 2 else ('describe_dataset', {'name': dataset, 'sum_columns': ['amount']}))
            return _wire(True, calls=[{'id': f'gap_scope_{index}', 'name': name, 'arguments': json.dumps(args)}])
        assert index == 4
        context = json.loads(request['messages'][0]['content'].split('</accepted_answer_contract>\n', 1)[1])
        slots = {dataset: (slot, row['ref']) for slot, row, dataset in _dataset_product_slots(context)
                 if row.get('target', {}).get('statistic') == 'sum'}
        assert set(slots) == {'first', 'second'}
        rows = ['[[product:' + slots['first'][0] + ']]']
        if change == 'new_delivery':
            rows.append(second_gap + '。')
        else:
            rows.append('[[product:' + slots['second'][0] + ']]')
            quantity, = [key for key, row in expand_answer_references(context).items()
                         if row.get('claim_id') == slots['first'][1] and row.get('value') == 33
                         and row['kind'] == 'quantity']
            rows.append(gap + '（以合计[[value:' + quantity + ']]为分母）。')
        return _wire(True, body='\n\n'.join(rows))

    question = '请分别给出 first 和 second 的 amount 合计，再列出两份各自的逐笔占比。'
    events, end, restored = _turn(replay, sid, question, files)
    assert dispatch == ['main'] * 5 + ['review']
    accepted, = admitted
    assert (second_gap if change == 'new_delivery' else gap) in accepted
    assert [row['name'] for kind, row in events if kind == 'tool_call'] == [
        'load_data', 'load_data', 'describe_dataset', 'describe_dataset']
    assert end['status'] == 'completed' and end['run_state']['execution_stopped']
    saved, = [row for row in restored['messages'] if row.get('answer_id') == end['answer_id']]
    body = saved['content']
    assert body == end['reply_content'] == ''.join(row['text'] for kind, row in events if kind == 'text_delta')
    assert '75' in body and ('33' in body) is (change != 'revoked')
    assert (gap in body) is (change == 'unchanged')
    assert second_gap not in body
