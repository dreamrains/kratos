"""Stage A tool failures: a failed call is classified, corrected or named without losing the turn."""
import json
import re

import pytest

from tests.test_shared_contract_normal_chains import engine  # noqa: F401
from tests.support import turn_script as ts
from tests.support.turn_script import TICKET

EXPLANATION = '日表显示订单在第二天达到观测期峰值。'
GAP = '附表订单图未生成，附表当前无读取权限。'

# How the host classifies each failed call stage A handles: (phase, fault scope, recoverability).
# A call-scoped proposal is corrected at the original entry; a call-scoped execution failure
# leaves the turn to compose and review; a turn-scoped failure stops the turn. The public event
# carries the code only. Witnesses: the three tests below, the corrected retry in
# test_stage_a_status_readback and the hard stop in test_stage_a_stop_delivery.
CLASSES = {
    'invalid_tool_arguments': ('admission', 'call', 'correct_proposal'),
    'chart_evidence_reference_unknown': ('proposal', 'call', 'correct_proposal'),
    'stale_request_source': ('admission', 'call', 'correct_proposal'),
    'chart_write_failed': ('execution', 'call', 'continue'),
    'tool_execution_error': ('execution', 'turn', 'stop'),
}


def assert_class(turn, code):
    """One failed call carries exactly the class the table gives its code, and nothing more in public."""
    record, = [message['tool_issue'] for message in turn.loop.messages
               if message.get('role') == 'tool' and message.get('tool_issue', {}).get('code') == code]
    public, = [row for kind, row in turn.events if kind == 'tool_issue' and row['code'] == code]
    assert set(public) == {'tool_call_id', 'name', 'code'}
    assert (record['phase'], record['fault_scope'], record['recoverability']) == CLASSES[code]
    return record


@pytest.fixture
def orders(tmp_path):
    source = tmp_path / 'orders.csv'
    source.write_text('日期,订单\n2025-01-01,12\n2025-01-02,17\n2025-01-03,14\n', encoding='utf-8')
    return source


def rows_ref(view):
    return ts.product_ref(view, tool='describe_dataset', statistic='rows')


def chart(data='orders'):
    return ts.Tool('create_chart', {'chart_type': 'line', 'data': data, 'x_col': '日期', 'y_col': '订单',
                                    'title': '每日订单趋势', 'purpose': 'evidence', 'evidence_ids': rows_ref})


def prepare(data='orders'):
    return [ts.Tool('load_data', {'source': TICKET + ':' + data, 'name': data}),
            ts.Tool('describe_dataset', {'name': data, 'record_count': True, 'sum_columns': ['订单']}),
            ts.Tool('tool_search', {'keyword': 'create_chart'})]


def text_then_product(view, text):
    slot, = ts.product_slots(view, tool='describe_dataset', statistic='sum', metric='订单')
    return text + '\n\n[[product:' + slot + ']]'


def test_chart_write_failure_is_local_and_the_turn_still_completes(engine, monkeypatch, orders):
    from data_agent.tools import visualization
    _, cfg = engine

    def fail_before_write(*args, **kwargs):
        raise OSError('controlled write failure')
    monkeypatch.setattr(visualization, '_save_chart', fail_before_write)
    script = ts.Script([*prepare(), chart(),
                        ts.Draft(lambda view: text_then_product(view, EXPLANATION)),
                        ts.Review(ts.accept_all)])
    turn = ts.run(script, 'stage_a_write_failure', '按原日期展示每日订单趋势图，并指出峰值。', orders, monkeypatch=monkeypatch)
    issue, = [row for kind, row in turn.events if kind == 'tool_issue']
    assert issue['name'] == 'create_chart'
    assert_class(turn, 'chart_write_failed')
    # The failure is local to the call: no stop, the author's text is reviewed and published.
    assert script.requests == ['main'] * 5 + ['review'] and turn.status == 'completed'
    assert 'execution_stopped' not in turn.end['run_state'] and turn.notice == ''
    assert EXPLANATION in turn.body and ts.shows(turn.body, '订单：sum', '43') and '部分完成' not in turn.body
    assert not turn.end['reply_artifacts'] and not list((cfg.sessions_resolved / 'stage_a_write_failure' / 'charts').glob('*.html'))
    assert 'controlled write failure' not in turn.public_text()


def test_chart_on_a_revoked_source_is_not_generated_and_the_rest_is_delivered(engine, monkeypatch, tmp_path):
    from data_agent.agent.context import use_agent_context
    from data_agent.session.source_revocation import revoke_dataset_version
    _, cfg = engine
    main, side = tmp_path / 'orders.csv', tmp_path / 'revoked_orders.csv'
    main.write_text('日期,订单\n2025-01-01,12\n2025-01-02,17\n2025-01-03,14\n', encoding='utf-8')
    side.write_text('日期,订单\n2025-01-01,901\n2025-01-02,902\n', encoding='utf-8')
    sid = 'stage_a_revoked_chart'

    def revoke_side(script):
        loop = script.app.config['agent_manager'].get(sid)
        with use_agent_context(loop.context):
            version = loop.context.workspace._publication_source_identities()[side.stem]['version_id']
        revoke_dataset_version(sid, side.stem, version, delete=False)

    script = ts.Script([
        ts.Tool('load_data', {'source': TICKET + ':orders', 'name': 'orders'}),
        ts.Tool('load_data', {'source': TICKET + ':revoked_orders', 'name': side.stem}),
        ts.Tool('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['订单']}),
        ts.Tool('tool_search', {'keyword': 'create_chart'}), ts.Hook(revoke_side), chart(side.stem),
        ts.Draft(lambda view: text_then_product(view, '主表的订单合计保留如下。\n\n' + GAP)),
        ts.Review(lambda part, view: {'disposition': 'gap', 'reason': GAP} if part['kind'] == 'request'
                  else {'disposition': 'accept'})])
    turn = ts.run(script, sid, '汇总主表的订单，再按原日期展示附表的订单趋势图。', [main, side], monkeypatch=monkeypatch)
    assert script.requests == ['main'] * 6 + ['review'] and turn.status == 'completed'
    issue, = [row for kind, row in turn.events if kind == 'tool_issue']
    assert issue['name'] == 'create_chart'
    assert_class(turn, 'stale_request_source')
    body = turn.saved[0]['content']
    # The main table's verified sum and the named gap are delivered; nothing of the revoked table is.
    assert ts.shows(body, '订单：sum', '43') and GAP in body and '部分完成' in body
    assert '901' not in body and '902' not in body
    assert not list((cfg.sessions_resolved / sid / 'charts').glob('*.html')) and not turn.end['reply_artifacts']


def test_local_call_refusal_is_correctable_and_leaves_a_named_gap(engine, monkeypatch, tmp_path):
    """A proposal the host refuses (unknown argument) fails that call only; the turn completes."""
    source = tmp_path / 'orders.csv'
    source.write_text('日期,订单\n2025-01-01,12\n2025-01-02,17\n', encoding='utf-8')
    bad = ts.Tool('describe_dataset', {'name': 'orders', 'record_count': True, 'not_a_parameter': 1})
    script = ts.Script([
        ts.Tool('load_data', {'source': TICKET, 'name': 'orders'}), bad,
        ts.Tool('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['订单']}),
        ts.Draft(lambda view: text_then_product(view, '订单合计如下。')),
        ts.Review(ts.accept_all)])
    turn = ts.run(script, 'stage_a_call_refusal', '给出订单合计。', source, monkeypatch=monkeypatch)
    issue, = [row for kind, row in turn.events if kind == 'tool_issue']
    assert issue['name'] == 'describe_dataset'
    assert_class(turn, 'invalid_tool_arguments')
    assert turn.status == 'completed' and ts.shows(turn.body, '订单：sum', '29') and '部分完成' not in turn.body
    assert [name for name, _ in script.dispatched] == ['load_data', 'describe_dataset']
    assert json.dumps(turn.events, ensure_ascii=False).count('not_a_parameter') == 0
