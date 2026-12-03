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
from data_agent.llm.request_policy import ONE_SHOT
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


def _turn(transport, sid, question, file, *, expected_sha=None):
    app = create_app()
    llm = LLMClient(model_id='private/q17-stage-a-offline', max_tokens=16384,
                    transport=transport, request_policy=ONE_SHOT)
    app.config['agent_manager'] = AgentManager(client_factory=lambda **_: llm,
                                               auxiliary_client_factory=lambda: llm.for_purpose())
    transport.app = app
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
        end, = [row for kind, row in events if kind == 'turn_end']
    with create_app().test_client() as cold:
        restored = cold.get('/api/sessions/' + sid)
        assert restored.status_code == 200
    return events, end, restored.get_json()


def _decision(view, fn):
    return json.dumps({'command': 'submit_review', 'decisions': {
        slot: fn(part) for slot, part in view['parts'].items()}}, ensure_ascii=False)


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


def _recorded_wire(request, row, ticket):
    actions = [dict(action) for action in row['tool_calls']]
    for action in actions:
        args = json.loads(action['arguments'])
        if action['name'] == 'load_data':
            action['arguments'] = json.dumps({**args, 'source': ticket}, ensure_ascii=False)
        if action['name'] == 'read_file' and args['path'].startswith('tool_outputs/'):
            # Rebind only to the original producer at this position. The
            # describe receipt and this exact output are unique in the prefix.
            describe, = [message for message in request['messages']
                         if message.get('role') == 'tool'
                         and message.get('tool_call_id') == 'call_24e858f536be4cd7aebcd835']
            path = re.search(r'tool_outputs/result-[\w-]+_detail\.json', describe['content'])
            assert path, describe['tool_call_id']
            action['arguments'] = json.dumps({**args, 'path': path[0]}, ensure_ascii=False)
    return _wire(request.get('stream', False), calls=actions, body=row['content'] or '')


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
                + '\n\n## 每日订单\n\n[[product:' + slot + ']]'))
        if index == len(source['llm_outputs']) - 1:
            row = source['llm_outputs'][index]
            _, product = daily_product(request)
            actions = [dict(action) for action in row['tool_calls']]
            chart, = [action for action in actions if action['name'] == 'create_chart']
            args = json.loads(chart['arguments'])
            # tr_bc125ab9f5ea, path measurement_records, is the original
            # resample's output. Its subject is still the upstream source.
            assert args['evidence_ids'] == 'c_2989d90a48aca0e2df4543c0'
            chart['arguments'] = json.dumps({**args, 'evidence_ids': product['ref']}, ensure_ascii=False)
            return _wire(request['stream'], calls=actions, body=row['content'] or '')
        return _recorded_wire(request, source['llm_outputs'][index], replay.ticket)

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


@pytest.mark.parametrize('correction', ['explicit', 'unknown_handle', 'bare_number', 'bad_root', 'timeout'])
def test_s2_recorded_fit_and_controlled_correction(engine, correction):
    source = json.loads(_original('samples/project-S2.json'))
    attachment, = source['files']
    archive = json.loads(_original('answer_d7357a8719c73dc4975221c6.json'))
    original_failures = {item['part_id']: item for item in archive['issues']
                         if item.get('code') == 'audit_correction_quantity'}
    assert set(original_failures) == {'s3p0', 's6p0', 's9p0'}
    assert any(item['code'] == 'audit_unit_composition' for item in archive['issues'])
    assert any(item['status'] == 'partial' for item in archive['requirement_outcomes'])
    prefix = source['llm_outputs'][:9]
    actions, reviews = [], []
    independent = '本次拟合只描述当前观测范围。'

    def replay(**request):
        assert request['num_retries'] == 0
        if request.get('response_format'):
            view = json.loads(request['messages'][-1]['content'])
            reviews.append(view)
            if correction == 'bad_root':
                return _wire(False, body='[]')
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
            suffix = {'explicit': '{{' + fitted + '}}', 'unknown_handle': '{{b99999}}',
                      'bare_number': '0.1842327238060525'}[correction]
            fixed = ('幂律在第 1 天的拟合值为 ' + suffix + '。最大绝对残差为 {{' + maximum
                     + '}}。指数族参数 a 为 {{' + exponent + '}}。')
            return _wire(False, body=_decision(view, lambda row: (
                {'disposition': 'fix', 'fixed_text': fixed}
                if row is part else {'disposition': 'accept', 'reason': '保留原范围。'}
                if row['kind'] == 'request' else {'disposition': 'accept'})))
        index = len(actions)
        actions.append(index)
        if index < len(prefix):
            return _recorded_wire(request, prefix[index], replay.ticket)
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
            + '\n\n[[product:' + slot + ']]'))

    _, end, readback = _turn(replay, 'stage_a_s2', source['question'], Path(attachment['path']),
                             expected_sha=attachment['sha256'])
    assert len(actions) == 10 and len(reviews) == 1 and end['answer_id']
    part, = [part for part in reviews[0]['parts'].values() if part['text'].startswith('幂律在第 1 天')]
    assert re.search(r'0\.13963480995\d*', part['text']), part['text']
    assert any(row['role'].get('family') == 'power' and
               float(row['literal']) == pytest.approx(.1842327238060525, abs=1e-14, rel=0)
               for row in part.get('correction_bindings', {}).values()), part
    answer = end['reply_content']
    assert (independent in answer) is (correction not in {'bad_root', 'timeout'})
    assert '幂律在第 1 天的拟合值为 0.1396348099534823' not in answer
    match = re.search(r'幂律在第 1 天的拟合值为 ([0-9.]+)。', answer)
    if correction == 'explicit':
        assert match and float(match[1]) == pytest.approx(.1842327238060525, abs=1e-14, rel=0)
        assert '最大绝对残差为 0.0162070487。' in answer
        assert '指数族参数 a 为 0.10520436。' in answer
    else:
        assert match is None
    assert any(row.get('answer_id') == end['answer_id'] and row['content'] == answer
               for row in readback['messages'])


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
                        operation['arguments'] = json.dumps({**arguments, 'source': replay.ticket}, ensure_ascii=False)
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
            original_fragments[0]['arguments'] = json.dumps({
                **arguments, 'path': detail['path'],
                'expected_sha256': detail['sha256'].removeprefix('sha256:')}, ensure_ascii=False)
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


@pytest.mark.parametrize('fault', ['budget', 'save_failed', 'cancelled'])
def test_flash_controlled_native_measurement_stop(engine, monkeypatch, fault):
    from data_agent.tools import curve_fitting
    from data_agent.session import history

    prefix = [json.loads(_original(f'{index:04d}-response.json')) for index in range(1, 4)]
    question = _original('flash/prompt.txt').decode().strip()
    oracle = json.loads(_original('flash/oracle.json'))
    file = Path('reference/test_doc/游戏B留存.xlsx')
    calls = []
    fitted_families = []
    fit = curve_fitting._fit

    def observe_fit(x, y, family):
        fitted_families.append(family)
        return fit(x, y, family)

    monkeypatch.setattr(curve_fitting, '_fit', observe_fit)

    def replay(**request):
        assert request['num_retries'] == 0 and not request.get('response_format')
        index = len(calls)
        calls.append(index)
        if index < len(prefix):
            chunks = prefix[index]
            if index == 0:
                for chunk in chunks:
                    for choice in chunk['choices']:
                        for call in choice['delta'].get('tool_calls') or ():
                            operation = call['function']
                            args = json.loads(operation['arguments'])
                            operation['arguments'] = json.dumps({**args, 'source': replay.ticket}, ensure_ascii=False)
            return iter(_sdk_object(chunks))
        tools = {tool['function']['name'] for tool in request.get('tools', ())}
        if index == 3 and 'curve_fitting' not in tools:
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
    assert len(calls) in {6, 7}, events
    assert sorted(fitted_families) == ['exponential', 'logarithmic', 'power']
    tool_index, = [i for i, (kind, row) in enumerate(events)
                   if kind == 'tool_call' and row['tool_call_id'] == 'window_count']
    assert not any(kind == 'tool_call' for kind, _ in events[tool_index + 1:])
    if fault != 'budget':
        assert end['status'] == ('failed' if fault == 'save_failed' else 'cancelled')
        assert not end['answer_id']
        assert not any(kind == 'text_delta' for kind, _ in events)
    else:
        assert end['status'] == 'completed' and end['run_state']['execution_stopped']
        body = end['reply_content']
        assert '部分完成' in body and '730657' in body and re.search(r'\|\s*32\s*\|', body)
        assert '2020-07-01' in body and '2020-08-01' in body
        assert '日活跃' not in body and 'missing\\_count' not in body
        _assert_weighted_retention(body, oracle)
        swapped = body.replace('| 7天后 |', '| misplaced |').replace('| 30天后 |', '| 7天后 |')
        with pytest.raises(AssertionError):
            _assert_weighted_retention(swapped.replace('| misplaced |', '| 30天后 |'), oracle)
        saved, = [row for row in readback['messages'] if row.get('answer_id') == end['answer_id']]
        assert saved['content'] == body
        from data_agent.agent.context import use_agent_context
        from data_agent.agent.publication.runtime import publish_stopped_turn

        loop = replay.app.config['agent_manager'].get('stage_a_native_stop')
        with use_agent_context(loop.context):
            assert publish_stopped_turn(loop, 'elapsed_time') == body
        assert len([message for message in loop.messages if message.get('answer_id') == end['answer_id']]) == 1
        assert len(calls) in {6, 7}


@pytest.mark.parametrize('revoke', [None, 'retained_a', 'both'])
def test_stopped_delivery_follows_live_source_revocation(engine, tmp_path, revoke):
    from data_agent.agent.context import use_agent_context
    from data_agent.session.source_revocation import revoke_dataset_version, revoked_versions

    first, second = [tmp_path / f'retained_{suffix}.csv' for suffix in ('a', 'b')]
    first.write_text('amount\n11\n22\n', encoding='utf-8')
    second.write_text('amount\n31\n44\n', encoding='utf-8')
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
    assert '75' in saved['content'] and ('33' in saved['content']) is (revoke is None)
