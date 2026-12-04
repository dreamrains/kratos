"""Stage A status and read-back: what a client sees live, cold and after a lost notification."""
import json
from hashlib import sha256

import pytest

from data_agent.web.app import create_app
from tests.support.chart_publication import _chart_aggregation_values
from tests.support.component_drafts import model_product_slots
from data_agent.session.public_messages import read_accepted_reply
from tests.test_shared_contract_normal_chains import engine  # noqa: F401
from tests.test_stage_a_tool_failures import assert_class
from tests.support import turn_script as ts
from tests.support.turn_script import TICKET

EXPLANATION = '日表显示订单在第二天达到观测期峰值。'
GAP = '本轮未取得渠道数据，渠道归因尚未完成。'
COMPLETED_REASON = '真实每日订单趋势图及第二日峰值说明均已交付。'
KEPT = '。已保留本轮可核的结果，未完成项见答复。'


@pytest.fixture
def orders(tmp_path):
    source = tmp_path / 'orders.csv'
    source.write_text('日期,订单\n2025-01-01,12\n2025-01-02,17\n2025-01-03,14\n', encoding='utf-8')
    return source


@pytest.fixture(autouse=True)
def no_png(monkeypatch):
    import plotly.graph_objects as go

    def unavailable(*args, **kwargs):
        raise OSError('PNG unavailable')
    monkeypatch.setattr(go.Figure, 'to_image', unavailable)


def chart(evidence):
    return ts.Tool('create_chart', {'chart_type': 'line', 'data': 'orders', 'x_col': '日期', 'y_col': '订单',
                                    'title': '每日订单趋势', 'purpose': 'evidence', 'evidence_ids': evidence})


ROWS_REF = lambda view: ts.product_ref(  # noqa: E731 - the source-table record count
    view, tool='describe_dataset', statistic='rows', dataset='orders')


def author(explanation=EXPLANATION, gap=''):
    def draft(view):
        slot, = [slot for slot, row in model_product_slots(view).items() if row['kind'] == 'artifact']
        return '\n\n'.join(part for part in (explanation, '[[product:' + slot + ']]', gap) if part)
    return ts.Draft(draft)


def verdict(reason):
    return ts.Review(lambda part, view: (
        {'disposition': 'accept', 'reason': reason} if part['kind'] == 'request' else {'disposition': 'accept'}))


def test_completed_turn_reads_back_the_same_answer_and_chart(engine, monkeypatch, orders):
    _, cfg = engine
    script = ts.Script([
        ts.Tool('load_data', {'source': TICKET, 'name': 'orders'}),
        ts.Tool('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['订单']}),
        ts.Tool('tool_search', {'keyword': 'create_chart'}), chart(ROWS_REF),
        author(), verdict(COMPLETED_REASON)])
    turn = ts.run(script, 'stage_a_complete', '按原日期展示每日订单趋势图，并指出峰值。', orders, monkeypatch=monkeypatch)
    assert script.requests == ['main'] * 5 + ['review']
    assert turn.status == 'completed' and turn.notice == '' and 'execution_stopped' not in turn.end['run_state']
    saved, = turn.saved
    assert saved['content'] == turn.body and EXPLANATION in saved['content']
    assert '部分完成' not in saved['content']
    # Live, cold and persisted copies are one answer.
    formal = read_accepted_reply(saved, 'stage_a_complete')
    persisted, = (cfg.sessions_resolved / 'stage_a_complete' / 'analyses').glob('answer_*.json')
    assert formal == json.loads(persisted.read_bytes())
    assert [outcome['status'] for outcome in formal['requirement_outcomes']] == ['answered']
    decision, = [row for row in formal['render_trace'] if row['kind'] == 'request']
    assert decision['disposition'] == 'accepted' and decision['reason'] == COMPLETED_REASON
    # The chart is the real artifact, downloadable and bound by its bytes.
    artifact, = turn.end['reply_artifacts']
    assert saved['accepted_artifacts'] == [artifact] and artifact['type'] == 'chart'
    with create_app().test_client() as http:
        chart_file, = (cfg.sessions_resolved / 'stage_a_complete' / 'charts').glob('*.html')
        downloaded = http.get('/api/files/sessions/stage_a_complete/charts/' + chart_file.name)
        state = http.get('/api/sessions/stage_a_complete/run-state').get_json()
    assert downloaded.status_code == 200 and downloaded.data == chart_file.read_bytes()
    assert artifact['sha256'] == 'sha256:' + sha256(downloaded.data).hexdigest()
    trace, = json.loads(chart_file.with_suffix('.json').read_bytes())['figure']['data']
    assert _chart_aggregation_values(trace['y']) == [12, 17, 14]
    assert state['status'] == 'completed' and state['answer_id'] == saved['answer_id'] and not state.get('notice')


def test_lost_terminal_notification_still_reads_back_the_same_answer_and_chart(engine, monkeypatch, orders):
    from data_agent.web.event_bus import EventQueue

    dropped = []
    send = EventQueue.put

    def drop_terminal(queue, event):
        if event.event == 'turn_end':
            dropped.append(event.data)
        else:
            send(queue, event)
    monkeypatch.setattr(EventQueue, 'put', drop_terminal)
    script = ts.Script([
        ts.Tool('load_data', {'source': TICKET, 'name': 'orders'}),
        ts.Tool('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['订单']}),
        ts.Tool('tool_search', {'keyword': 'create_chart'}),
        # The first chart cites a reference that does not exist; the corrected
        # retry resolves the earlier issue instead of adding a second failure.
        chart('c_' + '0' * 24), chart(ROWS_REF),
        author(gap=GAP), ts.Review(lambda part, view: (
            {'disposition': 'gap', 'reason': GAP} if part['kind'] == 'request' else {'disposition': 'accept'}))])
    turn = ts.run(script, 'stage_a_lost_notice', '按原日期展示每日订单趋势图，并核渠道能否解释变化。', orders,
                  monkeypatch=monkeypatch, terminal_lost=True)
    assert script.requests == ['main'] * 6 + ['review']
    offers = [row for kind, row in turn.events if kind == 'tool_call']
    assert [row['name'] for row in offers] == ['load_data', 'describe_dataset', 'tool_search', 'create_chart', 'create_chart']
    assert all('arguments' not in row for row in offers)
    failure, = [row for kind, row in turn.events if kind == 'tool_issue']
    assert failure['name'] == 'create_chart' and failure['code'] == 'chart_evidence_reference_unknown'
    assert_class(turn, 'chart_evidence_reference_unknown')
    calls = [row['tool_call_id'] for row in offers if row['name'] == 'create_chart']
    last_chart = [row for row in turn.restored['messages'] if row.get('name') == 'create_chart'][-1]
    assert last_chart['tool_call_id'] == calls[-1] and calls[0] in last_chart['resolves']
    terminal, = dropped
    saved, = turn.saved
    assert terminal['status'] == 'completed' and terminal['answer_id'] == saved['answer_id']
    assert saved['content'] == terminal['reply_content'] and saved['reply_id'] == terminal['reply_id']
    assert saved['accepted_artifacts'] == terminal['reply_artifacts'] and EXPLANATION in saved['content']
    assert '部分完成' in saved['content'] and GAP in saved['content']


def test_request_verdict_without_its_reason_leaves_the_request_partial(engine, monkeypatch, orders):
    script = ts.Script([
        ts.Tool('load_data', {'source': TICKET, 'name': 'orders'}),
        ts.Tool('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['订单']}),
        ts.Tool('tool_search', {'keyword': 'create_chart'}), chart(ROWS_REF),
        author(), ts.Review(lambda part, view: {'disposition': 'accept'})])
    turn = ts.run(script, 'stage_a_no_reason', '按原日期展示每日订单趋势图，并指出峰值。', orders, monkeypatch=monkeypatch)
    assert turn.status == 'completed'
    saved, = turn.saved
    assert saved['content'] == turn.body and EXPLANATION in saved['content'] and '部分完成' in saved['content']
    formal = read_accepted_reply(saved, 'stage_a_no_reason')
    assert [outcome['status'] for outcome in formal['requirement_outcomes']] == ['partial']
    decision, = [row for row in formal['render_trace'] if row['kind'] == 'request']
    assert decision['disposition'] == 'unassessed' and decision['semantic_reviewed'] is False
    issue, = [row for row in formal['issues'] if row['part_id'] == decision['part_id']]
    assert issue['code'] == 'invalid_fields' and issue['submitted_decision'] == {'disposition': 'accept'}


def test_cancel_during_commit_publishes_nothing(engine, monkeypatch, orders):
    from data_agent.session import history
    commit = history.commit_accepted_answer

    def cancel_commit(*args, **kwargs):
        kwargs['interrupt_event'].set()
        return commit(*args, **kwargs)
    monkeypatch.setattr(history, 'commit_accepted_answer', cancel_commit)
    script = ts.Script([
        ts.Tool('load_data', {'source': TICKET, 'name': 'orders'}),
        ts.Tool('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['订单']}),
        ts.Tool('tool_search', {'keyword': 'create_chart'}), chart(ROWS_REF),
        author(), verdict(COMPLETED_REASON)])
    turn = ts.run(script, 'stage_a_cancel_commit', '按原日期展示每日订单趋势图，并指出峰值。', orders, monkeypatch=monkeypatch)
    assert turn.status == 'cancelled' and not turn.saved
    assert not any(kind == 'text_delta' for kind, _ in turn.events)


def stop_script():
    """Two results, then a third call the tool budget refuses: the turn stops before any draft."""
    return ts.Script([
        ts.Tool('load_data', {'source': TICKET, 'name': 'orders'}),
        ts.Tool('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['订单']}),
        ts.Tool('preview_data', {'name': 'orders'})], tool_budget=2)


def test_stop_cause_is_shown_live_and_after_a_cold_refresh(engine, monkeypatch, orders):
    turn = ts.run(stop_script(), 'stage_a_stop_refresh', '汇总每天的订单。', orders, monkeypatch=monkeypatch)
    assert turn.status == 'completed'
    assert turn.end['execution_notice'] == '**执行停止：** 本轮工具调用额度已用完' + KEPT
    saved, = turn.saved
    # The canonical reply stays the answer body; the cause is run state only.
    assert saved['content'] == turn.body and '执行停止' not in saved['content']
    with create_app().test_client() as http:
        state = http.get('/api/sessions/stage_a_stop_refresh/run-state').get_json()
        cold = http.get('/api/sessions/stage_a_stop_refresh').get_json()
    assert state['status'] == 'completed' and state['execution_stopped'] is True
    assert state['notice'] == turn.end['execution_notice'] and state['answer_id'] == saved['answer_id']
    cold_saved, = [row for row in cold['messages'] if row.get('answer_id')]
    assert cold_saved['content'] == turn.body
    assert not any('执行停止' in row.get('content', '') for row in cold['messages'] if row['role'] == 'assistant')


def test_stop_cause_is_saved_with_the_answer_even_if_the_stream_never_settles(engine, monkeypatch, orders):
    """The commit itself saved the cause: losing the stream's finalisation afterwards loses nothing."""
    from data_agent.session.run_state import RunStates, StaleRun
    finish = RunStates.finish
    unsettled = []

    def lost(self, sid, turn_id, status, **kwargs):
        if sid != 'stage_a_stop_unsettled':
            return finish(self, sid, turn_id, status, **kwargs)
        unsettled.append(self.snapshot(sid))
        raise StaleRun('controlled loss of the stream finalisation after the commit')
    monkeypatch.setattr(RunStates, 'finish', lost)
    turn = ts.run(stop_script(), 'stage_a_stop_unsettled', '汇总每天的订单。', orders,
                  monkeypatch=monkeypatch, terminal_lost=True)
    saved, = turn.saved
    committed, = unsettled
    assert committed['status'] == 'completed' and committed['answer_id'] == saved['answer_id']
    assert committed['notice'] == '**执行停止：** 本轮工具调用额度已用完' + KEPT
    with create_app().test_client() as http:
        cold = http.get('/api/sessions/stage_a_stop_unsettled/run-state').get_json()
    assert cold['notice'] == committed['notice'] and cold['execution_stopped'] is True


def test_stop_cause_survives_a_lost_turn_end_notification(engine, monkeypatch, orders):
    """The live turn_end is lost after the stream settled; a refresh still shows the cause."""
    from data_agent.web.event_bus import EventQueue
    put = EventQueue.put

    def drop(queue, event):
        if event.event != 'turn_end':
            put(queue, event)
    monkeypatch.setattr(EventQueue, 'put', drop)
    turn = ts.run(stop_script(), 'stage_a_stop_lost_end', '汇总每天的订单。', orders,
                  monkeypatch=monkeypatch, terminal_lost=True)
    saved, = turn.saved
    with create_app().test_client() as http:
        state = http.get('/api/sessions/stage_a_stop_lost_end/run-state').get_json()
        cold = http.get('/api/sessions/stage_a_stop_lost_end').get_json()
    cold_saved, = [row for row in cold['messages'] if row.get('answer_id')]
    assert cold_saved['content'] == saved['content'] and '43' in saved['content']
    assert state['status'] == 'completed' and state['answer_id'] == saved['answer_id']
    assert state['notice'] == '**执行停止：** 本轮工具调用额度已用完' + KEPT
    assert not any('执行停止' in row.get('content', '') for row in cold['messages'] if row['role'] == 'assistant')
