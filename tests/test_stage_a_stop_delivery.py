"""Stage A stop delivery: what a stopped turn delivers, seen through the normal HTTP entry.

Every case drives the real Flask/SSE entry with a scripted model and reads the
answer back cold. Assertions cover user-visible outcomes, exact dispatch counts
and saved structured fields; the only host wording asserted is what a user reads
to understand a stop.
"""
import json
import re

import pytest

from data_agent.agent.execution_control import BudgetExceeded
from data_agent.web.app import create_app
from tests.support.component_drafts import model_product_slots
from tests.support.publication_runtime import expand_answer_references
from tests.test_shared_contract_normal_chains import engine  # noqa: F401
from tests.test_stage_a_tool_failures import assert_class
from tests.support import turn_script as ts

SUM = {'name': 'sales', 'record_count': True, 'sum_columns': ['amount']}
KEPT = '。已保留本轮可核的结果，未完成项见答复。'
GAP = '第一份金额逐笔占比尚未交付'


@pytest.fixture
def amounts(tmp_path):
    source = tmp_path / 'sales.csv'
    source.write_text('amount\n10\n20\n', encoding='utf-8')
    return source


def load(name='sales', intent=None, stem=None):
    body = (lambda view: ts.chart_control(view, intent)) if intent else ''
    return ts.Tool('load_data', {'source': ts.TICKET + ':' + (stem or name), 'name': name}, body=body)


def stop_record(turn, code):
    """The internal record of one stop stage: the stop itself or its failed publication."""
    record, = [message['execution_error'] for message in turn.loop.messages
               if message.get('execution_internal') and message.get('execution_error', {}).get('code') == code]
    return record


def test_stop_before_the_draft_delivers_declared_results_and_the_cause(engine, monkeypatch, amounts):
    script = ts.Script([load(intent='required'), ts.Tool('describe_dataset', dict(SUM))],
                       stop=ts.Stop('tool', 'describe_dataset'))
    turn = ts.run(script, 'stage_a_stop_before_draft',
                  'Give me the total amount and create a chart showing the amounts.', amounts, monkeypatch=monkeypatch)
    # Nothing was requested or dispatched once the deadline passed; no review happened.
    assert script.requests == ['main', 'main']
    assert script.dispatched == [('load_data', False), ('describe_dataset', False)]
    assert turn.status == 'completed' and turn.end['run_state']['execution_stopped'] is True
    assert turn.notice == '**执行停止：** 本轮执行时间额度已用完' + KEPT
    body, rows = turn.body, ts.body_rows(turn.body)
    # The declared results are delivered; statistics the producer returned beside
    # its declared result are not.
    assert rows['记录数'][0].strip() == '2 条' and rows['amount：sum'][0].strip().startswith('30')
    assert not re.search(r'missing_count|mean|unique_values', body.replace('\\_', '_'))
    assert '部分完成' in body and '图表在停止前尚未生成' in body and '原问其余交付范围尚未核定' in body
    formal = turn.formal()
    assert formal['body'] == body == turn.saved[0]['content']
    assert [outcome['status'] for outcome in formal['requirement_outcomes']] == ['partial']
    assert 'stop_chart' not in json.dumps(turn.restored, ensure_ascii=False)
    assert 'publication' not in stop_record(turn, 'elapsed_time')


@pytest.mark.parametrize('case,code,clause', [
    ('time_limit', 'elapsed_time', '本轮执行时间额度已用完'),
    ('tool_budget', 'tool_calls', '本轮工具调用额度已用完'),
    ('provider_failure', 'provider_request_failed', '模型请求失败'),
    ('output_limit', 'output_budget', '模型输出达到长度上限'),
])
def test_each_stop_cause_is_shown_next_to_the_kept_results(engine, monkeypatch, amounts, case, code, clause):
    # The third model round asks for one more read-only tool; only the budget case refuses it.
    after_sum = {
        'time_limit': ([ts.Tool('preview_data', {'name': 'sales'})], ts.Stop('tool', 'describe_dataset')),
        'tool_budget': ([ts.Tool('preview_data', {'name': 'sales'})], None),
        'provider_failure': ([ts.Fail(RuntimeError('controlled provider outage'))], None),
        'output_limit': ([ts.Draft('截断的草稿', finish='length')], None),
    }[case]
    script = ts.Script([load(), ts.Tool('describe_dataset', dict(SUM)), *after_sum[0]], stop=after_sum[1],
                       tool_budget=2 if case == 'tool_budget' else None)
    turn = ts.run(script, 'stage_a_cause_' + case, 'Give me the total amount.', amounts, monkeypatch=monkeypatch)
    assert script.requests == ['main'] * (2 if case == 'time_limit' else 3)
    assert turn.status == 'completed' and turn.notice == '**执行停止：** ' + clause + KEPT
    assert re.search(r'amount：sum\s*\|\s*30(?:\D|$)', turn.body)
    assert [name for name, _ in script.dispatched] == ['load_data', 'describe_dataset']
    # The cause is public; the provider's own text stays internal.
    assert 'controlled provider outage' not in turn.public_text()
    assert 'publication' not in stop_record(turn, code)


def test_failed_stop_publication_keeps_the_real_reason(engine, monkeypatch, amounts):
    from data_agent.session import history
    monkeypatch.setattr(history, 'commit_accepted_answer',
                        lambda *args, **kwargs: (_ for _ in ()).throw(OSError('controlled commit failure')))
    script = ts.Script([load(), ts.Tool('describe_dataset', dict(SUM))], stop=ts.Stop('tool', 'describe_dataset'))
    turn = ts.run(script, 'stage_a_failed_stop', 'Give me the total amount.', amounts, monkeypatch=monkeypatch)
    assert turn.status == 'failed' and not turn.saved and not any(kind == 'text_delta' for kind, _ in turn.events)
    assert turn.notice == '**执行停止：** 本轮执行时间额度已用完，未生成可交付的正式答复。'
    # The internal records now carry the stop and why it delivered nothing.
    assert 'publication' not in stop_record(turn, 'elapsed_time')
    failure = stop_record(turn, 'publication_stopped')
    assert failure['stop_code'] == 'elapsed_time'
    assert 'OSError' in failure['messages'][0] and 'controlled commit failure' not in failure['messages'][0]
    # The original error stays in the session's rejected-candidate archive.
    _, cfg = engine
    archived, = (cfg.sessions_resolved / 'stage_a_failed_stop' / 'publication_rejected').glob('candidate_*.json')
    assert 'controlled commit failure' in archived.read_text(encoding='utf-8')
    assert 'controlled commit failure' not in turn.public_text()


def test_cancelled_turn_delivers_no_answer(engine, monkeypatch, amounts):
    def interrupt(script):
        run = script.app.config['agent_manager'].runs.snapshot('stage_a_cancelled')
        with script.app.test_client() as client:
            response = client.post('/api/chat/interrupt', json={
                'session_id': 'stage_a_cancelled', 'turn_id': run['turn_id']})
        assert response.get_json()['status'] == 'cancelling'

    script = ts.Script([load(), ts.Tool('describe_dataset', dict(SUM)), ts.Hook(interrupt),
                        ts.Fail(BudgetExceeded('受控派发窗口结束', code='elapsed_time'))])
    turn = ts.run(script, 'stage_a_cancelled', 'Give me the total amount.', amounts, monkeypatch=monkeypatch)
    assert turn.status == 'cancelled' and not turn.saved
    assert not any(kind == 'text_delta' for kind, _ in turn.events)
    assert turn.notice == '**已停止：** 本轮执行已取消，未完成的分析不代表有效结论。'


def two_datasets(tmp_path):
    files = [tmp_path / 'first.csv', tmp_path / 'second.csv']
    files[0].write_text('amount\n11\n22\n', encoding='utf-8')
    files[1].write_text('amount\n31\n44\n', encoding='utf-8')
    return files


def reviewed_gap_script(selected):
    def draft(view):
        slots = {name: ts.product_slots(view, tool='describe_dataset', statistic='sum', dataset=name)[0]
                 for name in ('first', 'second')}
        quantity, = [slot for slot, row in expand_answer_references(view).items()
                     if row.get('value') == 33 and row['kind'] == 'quantity']
        rows = ['[[product:' + slots['first'] + ']]']
        if selected == 'both':
            rows.append('[[product:' + slots['second'] + ']]')
        return '\n\n'.join([*rows, GAP + '（以合计[[value:' + quantity + ']]为分母）。'])

    def decide(part, view):
        if part['kind'] == 'request':
            return {'disposition': 'gap', 'reason': '逐笔占比未交付。'}
        if GAP in part.get('text', ''):
            return {'disposition': 'accept', 'segment_sources_only': True, 'stop_gap': True}
        return {'disposition': 'accept'}

    return ts.Script([
        load('first'), load('second'),
        ts.Tool('describe_dataset', {'name': 'first', 'sum_columns': ['amount']}),
        ts.Tool('describe_dataset', {'name': 'second', 'sum_columns': ['amount']}),
        ts.Draft(draft), ts.Review(decide)], stop=ts.Stop('review'))


@pytest.mark.parametrize('change', ['unchanged', 'author_subset', 'revoked', 'revised'])
def test_reviewed_stop_delivers_the_reviewed_composition(engine, monkeypatch, tmp_path, change):
    from data_agent.agent.context import use_agent_context
    from data_agent.session.source_revocation import revoke_dataset_version

    script = reviewed_gap_script('first' if change == 'author_subset' else 'both')
    if change == 'revoked':
        def revoke(s):
            loop = s.app.config['agent_manager'].get('stage_a_reviewed_stop')
            with use_agent_context(loop.context):
                version = loop.context.workspace._publication_source_identities()['first']['version_id']
            revoke_dataset_version('stage_a_reviewed_stop', 'first', version, delete=False)
        script.steps.insert(5, ts.Hook(revoke))
    if change == 'revised':
        def revise(s):
            loop = s.app.config['agent_manager'].get('stage_a_reviewed_stop')
            loop.context.analysis_state.requirement_revision += 1
            loop.context.requirement_revision = loop.context.analysis_state.requirement_revision
        script.steps.insert(5, ts.Hook(revise))
    turn = ts.run(script, 'stage_a_reviewed_stop',
                  '请分别给出 first 和 second 的 amount 合计，再列出两份各自的逐笔占比。',
                  two_datasets(tmp_path), monkeypatch=monkeypatch)
    # Exactly one review, nothing after it.
    assert script.requests == ['main'] * 5 + ['review']
    assert [name for name, _ in script.dispatched] == ['load_data', 'load_data', 'describe_dataset', 'describe_dataset']
    if change == 'revised':
        # The reviewed answer no longer belongs to the current requirements.
        assert turn.status == 'failed' and not turn.saved
        assert turn.notice == '**执行停止：** 本轮执行时间额度已用完，未生成可交付的正式答复。'
        assert 'publication' not in stop_record(turn, 'elapsed_time')
        assert 'requirement_revision' in stop_record(turn, 'publication_stopped')['messages'][0]
        return
    assert turn.status == 'completed' and turn.end['run_state']['execution_stopped'] is True
    assert turn.notice == '**执行停止：** 本轮执行时间额度已用完' + KEPT
    body = turn.body
    assert turn.saved[0]['content'] == body == ''.join(row['text'] for kind, row in turn.events if kind == 'text_delta')
    # Accepted products and the reviewed named gap; the reviewer's reason never.
    assert ('33' in body) is (change != 'revoked')
    assert ('75' in body) is (change != 'author_subset')
    assert (GAP in body) is (change in {'unchanged', 'author_subset'})
    assert '逐笔占比未交付' not in turn.public_text()
    formal = turn.formal()
    assert [outcome['status'] for outcome in formal['requirement_outcomes']] == ['partial']
    if change in {'unchanged', 'author_subset'}:
        trace, = [row for row in formal['render_trace'] if row.get('stop_gap') is True]
        assert trace['semantic_reviewed'] is True and body[trace['start']:trace['end']].startswith(GAP)
        assert '原问其余交付范围尚未核定' not in body
    else:
        assert '原问其余交付范围尚未核定' in body


TEXT_ONLY = '已检查金额列，可以用于后续汇总。'
SAME_RECEIPTS = '请给出金额合计。'


def sum_slot(view):
    return ts.product_slots(view, tool='describe_dataset', statistic='sum')[0]


@pytest.mark.parametrize('case', ['before_review', 'reviewed_subset', 'reviewed_text_only'])
def test_the_same_receipts_deliver_what_the_stop_finds(engine, monkeypatch, amounts, case):
    """One batch of receipts, three stops: before any review, after a review that selected
    part of it, and after a review of a text-only answer that selected nothing."""
    after, stop, budget = {
        'before_review': ([ts.Tool('preview_data', {'name': 'sales'})], None, 2),
        'reviewed_subset': ([ts.Draft(lambda view: '合计如下。\n\n[[product:' + sum_slot(view) + ']]'),
                             ts.Review(ts.accept_all)], ts.Stop('review'), None),
        'reviewed_text_only': ([ts.Draft(TEXT_ONLY), ts.Review(ts.accept_all)], ts.Stop('review'), None),
    }[case]
    script = ts.Script([load(), ts.Tool('describe_dataset', dict(SUM)), *after], stop=stop, tool_budget=budget)
    turn = ts.run(script, 'stage_a_same_receipts_' + case,
                  '请检查金额列，只用文字概括，别给数表或汇总数字。' if case == 'reviewed_text_only' else SAME_RECEIPTS,
                  amounts, monkeypatch=monkeypatch)
    # The same two tools produced the same receipts; nothing was dispatched after the stop.
    assert [name for name, _ in script.dispatched] == ['load_data', 'describe_dataset']
    assert script.requests == (['main'] * 3 if case == 'before_review' else ['main'] * 3 + ['review'])
    if case == 'reviewed_text_only':
        # Open prose stays internal, and a result the author did not select is not promoted.
        # Nothing is deliverable: the cause only, and no publication failed.
        assert turn.status == 'failed' and not turn.saved
        assert turn.body == turn.notice == '**执行停止：** 本轮执行时间额度已用完，未生成可交付的正式答复。'
        # No answer text reached the client, and the cold session holds only the notice.
        assert not any(kind == 'text_delta' for kind, _ in turn.events)
        assistant = [row['content'] for row in turn.restored['messages']
                     if row['role'] == 'assistant' and not row.get('tool_calls') and row.get('content')]
        assert assistant == [turn.notice] and TEXT_ONLY not in turn.public_text()
        assert not [message for message in turn.loop.messages if message.get('execution_internal')
                    and message.get('execution_error', {}).get('code') == 'publication_stopped']
        return
    assert turn.status == 'completed' and turn.notice == '**执行停止：** ' + (
        '本轮工具调用额度已用完' if case == 'before_review' else '本轮执行时间额度已用完') + KEPT
    assert turn.saved[0]['content'] == turn.body
    if case == 'before_review':
        # Nobody has chosen yet: both declared measurements are the deliverable.
        rows = ts.body_rows(turn.body)
        assert rows['amount：sum'][0].strip().startswith('30') and rows['记录数'][0].strip() == '2 条'
    else:
        # After the review only what the author selected is delivered, without open prose.
        assert re.search(r'amount：sum：30', turn.body) and '2 条' not in turn.body and '合计如下' not in turn.body
        assert turn.formal()['body'] == turn.body


CHART_QUESTION = '请合计金额并画每笔金额图。'


def chart_steps(intent='required'):
    return [
        load('sales', intent, stem='two-rows'), ts.Tool('describe_dataset', dict(SUM)),
        ts.Tool('tool_search', {'keyword': 'create_chart'}),
        ts.Tool('create_chart', {'chart_type': 'line', 'data': 'sales', 'x_col': 'line', 'y_col': 'amount',
                                 'title': '各笔金额', 'purpose': 'evidence',
                                 'evidence_ids': lambda view: ts.product_ref(
                                     view, tool='describe_dataset', statistic='rows')})]


@pytest.fixture
def lines(tmp_path):
    source = tmp_path / 'two-rows.csv'
    source.write_text('line,amount\n1,10\n2,20\n', encoding='utf-8')
    return source


def charts(cfg, sid):
    return list((cfg.sessions_resolved / sid / 'charts').glob('*.html'))


LOST_CHART = '未交付，提交前失效'


@pytest.mark.parametrize('case', ['normal', 'stopped', 'one_of_two', 'control', 'control_two'])
def test_a_reviewed_chart_lost_before_the_commit_is_named_by_its_product(engine, monkeypatch, tmp_path, case):
    """The commit re-check names each reviewed chart it no longer holds, by the title the
    reviewed answer showed, and still delivers the charts it holds. Neither needs the
    early chart declaration, and a stop adds no model request, dispatch or recomputation."""
    from hashlib import sha256
    from data_agent.agent.publication import runtime
    _, cfg = engine
    two = case.endswith('two')
    lost = not case.startswith('control')
    stopped = case not in {'normal', 'control'}
    sid = 'stage_a_chart_lost_' + case
    source = tmp_path / 'sales.csv'
    source.write_text('line,amount,orders\n1,10,2\n2,20,5\n', encoding='utf-8')
    inner = runtime._commit
    removed = []

    def losing_commit(loop, assistant_msg, final_text, **kwargs):
        if lost:
            file, = [file for file in charts(cfg, sid) if 'Amount chart' in file.read_text(encoding='utf-8')]
            file.unlink()
            removed.append(file.name)
        return inner(loop, assistant_msg, final_text, **kwargs)
    monkeypatch.setattr(runtime, '_commit', losing_commit)

    def draft(view):
        slots = [ts.product_slots(view, tool='describe_dataset', statistic='sum')[0],
                 *[slot for slot, row in model_product_slots(view).items() if row['kind'] == 'artifact']]
        return '\n\n'.join('[[product:' + slot + ']]' for slot in slots)

    def chart(title, column):
        return ts.Tool('create_chart', {'chart_type': 'line', 'data': 'sales', 'x_col': 'line', 'y_col': column,
                                        'title': title, 'purpose': 'evidence',
                                        'evidence_ids': lambda view: ts.product_ref(
                                            view, tool='describe_dataset', statistic='rows')})

    created = 2 if two else 1
    script = ts.Script([load('sales', 'required' if two else None), ts.Tool('describe_dataset', dict(SUM)),
                        ts.Tool('tool_search', {'keyword': 'create_chart'}),
                        chart('Amount chart', 'amount'), *([chart('Orders chart', 'orders')] if two else []),
                        ts.Draft(draft), ts.Review(ts.accept_all)], stop=ts.Stop('review') if stopped else None)
    question = ('请合计金额并画两张图，分别展示每笔金额和订单数。' if two
                else '请合计金额并画一张每笔金额图。')
    turn = ts.run(script, sid, question, source, monkeypatch=monkeypatch)
    dispatched = ['load_data', 'describe_dataset', 'tool_search'] + ['create_chart'] * created
    assert script.requests == ['main'] * (4 + created) + ['review']
    assert [name for name, _ in script.dispatched] == dispatched
    assert [row['name'] for row in turn.restored['messages'] if row.get('role') == 'tool'] == dispatched
    assert len(removed) == int(lost) and turn.status == 'completed'
    saved, = turn.saved
    body = turn.body
    assert saved['content'] == body == turn.formal()['body'] and ts.shows(body, 'amount：sum', '30')
    # Live, cold and persisted copies are one answer; each delivered chart is the real file.
    delivered = saved['accepted_artifacts']
    kept = [file for file in charts(cfg, sid) if file.name not in removed]
    assert len(delivered) == len(kept) == created - int(lost) and delivered == turn.end['reply_artifacts']
    with create_app().test_client() as http:
        for artifact in delivered:
            assert (artifact['type'], artifact['path'].startswith('sessions/' + sid + '/charts/')) == ('chart', True)
            downloaded = http.get('/api/files/' + artifact['path'])
            assert downloaded.status_code == 200
            assert artifact['sha256'] == 'sha256:' + sha256(downloaded.data).hexdigest()
        cold = http.get('/api/sessions/' + sid).get_json()
        state = http.get('/api/sessions/' + sid + '/run-state').get_json()
    cold_saved, = [row for row in cold['messages'] if row.get('answer_id')]
    assert cold_saved['content'] == body and state['answer_id'] == saved['answer_id']
    assert state['status'] == 'completed' and (state.get('execution_stopped') is True) is stopped
    if lost:
        assert '图表《Amount chart》' + LOST_CHART in body
    else:
        assert '》' + LOST_CHART not in body and '提交前失效' not in body
    if two:
        assert 'Orders chart' in body
    if stopped:
        assert '执行已停止。已保留本轮可核的结果' in body and '原问其余交付范围尚未核定' in body
        assert turn.notice == '**执行停止：** 本轮执行时间额度已用完' + KEPT
    else:
        assert turn.notice == '' and state['status'] == 'completed'
        assert ('提交前部分产物失效' in body) is lost and '执行已停止' not in body
    # The early declaration's whole-turn sentence never doubles or hides a named product.
    assert not any(phrase in body for phrase in ('所求图表', '未能核验图产物', '尚未生成', '生成失败'))


@pytest.mark.parametrize('moment', ['before_composition', 'inside_commit'])
def test_a_chart_whose_source_is_revoked_before_delivery_is_named_without_its_title(
        engine, monkeypatch, tmp_path, moment):
    """The source of a reviewed chart is revoked before the answer is delivered, either before
    the stopped turn composes or between that composition and its commit: the independent result
    is still delivered, the chart is named by the generic label, and nothing of the revoked
    source is repeated."""
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication import runtime
    from data_agent.session.source_revocation import revoke_dataset_version
    files = [tmp_path / 'revoked.csv', tmp_path / 'kept.csv']
    files[0].write_text('line,amount\n1,10\n2,20\n', encoding='utf-8')
    files[1].write_text('amount\n31\n44\n', encoding='utf-8')
    sid = 'stage_a_chart_revoked_' + moment

    def revoke(loop):
        with use_agent_context(loop.context):
            version = loop.context.workspace._publication_source_identities()['revoked']['version_id']
        revoke_dataset_version(sid, 'revoked', version, delete=False)

    if moment == 'before_composition':
        stopped_turn = runtime.publish_stopped_turn

        def revoking_stop(loop, code, *, tool_name=None):
            revoke(loop)
            return stopped_turn(loop, code, tool_name=tool_name)
        monkeypatch.setattr(runtime, 'publish_stopped_turn', revoking_stop)
    else:
        inner = runtime._commit

        def revoking_commit(loop, assistant_msg, final_text, **kwargs):
            revoke(loop)
            return inner(loop, assistant_msg, final_text, **kwargs)
        monkeypatch.setattr(runtime, '_commit', revoking_commit)

    def draft(view):
        chart, = [slot for slot, row in model_product_slots(view).items() if row['kind'] == 'artifact']
        kept_sum, = ts.product_slots(view, tool='describe_dataset', statistic='sum', dataset='kept')
        return '[[product:' + kept_sum + ']]\n\n[[product:' + chart + ']]'

    script = ts.Script([
        load('revoked'), load('kept'),
        ts.Tool('describe_dataset', {'name': 'revoked', 'record_count': True}),
        ts.Tool('describe_dataset', {'name': 'kept', 'sum_columns': ['amount']}),
        ts.Tool('tool_search', {'keyword': 'create_chart'}),
        ts.Tool('create_chart', {'chart_type': 'line', 'data': 'revoked', 'x_col': 'line', 'y_col': 'amount',
                                 'title': 'Revoked trend up to 20', 'purpose': 'evidence',
                                 'evidence_ids': lambda view: ts.product_ref(
                                     view, tool='describe_dataset', statistic='rows')}),
        ts.Draft(draft), ts.Review(ts.accept_all)], stop=ts.Stop('review'))
    turn = ts.run(script, sid, '请给出 kept 的金额合计，并画一张 revoked 的金额趋势图。', files, monkeypatch=monkeypatch)
    assert script.requests == ['main'] * 7 + ['review'] and turn.status == 'completed'
    saved, = turn.saved
    body = turn.body
    assert saved['content'] == body and ts.shows(body, 'amount：sum', '75')
    assert not saved['accepted_artifacts'] and not turn.end['reply_artifacts']
    assert '所求图表未交付，提交前失效' in body and '图表《' not in body
    assert 'Revoked trend' not in body and '20' not in body.replace('2025', '')
    assert '执行已停止。已保留本轮可核的结果' in body
    assert turn.notice == '**执行停止：** 本轮执行时间额度已用完' + KEPT


@pytest.mark.parametrize('case,intent,sentence', [
    ('not_generated', 'required', '图表在停止前尚未生成'),
    ('withdrawn', 'withdrawn', None),
])
def test_chart_required_but_never_attempted_is_named(engine, monkeypatch, amounts, case, intent, sentence):
    script = ts.Script([load(intent=intent), ts.Tool('describe_dataset', dict(SUM))],
                       stop=ts.Stop('tool', 'describe_dataset'))
    turn = ts.run(script, 'stage_a_chart_' + case, CHART_QUESTION, amounts, monkeypatch=monkeypatch)
    assert turn.status == 'completed' and re.search(r'amount：sum\s*\|\s*30(?:\D|$)', turn.body)
    assert ('图表' in turn.body) is (sentence is not None)
    if sentence:
        assert sentence in turn.body
    assert '原问其余交付范围尚未核定' in turn.body


@pytest.mark.parametrize('case,sentence,files', [
    ('failed', '图表生成失败，未交付', 0),
    ('generated_not_published', '所求图表尚未随正式答复交付', 1),
    ('withdrawn_after_attempt', None, 1),
])
def test_chart_attempted_before_the_stop_is_reported_by_its_actual_state(
        engine, monkeypatch, lines, case, sentence, files):
    from data_agent.tools import visualization
    _, cfg = engine
    if case == 'failed':
        def fail(*args, **kwargs):
            raise OSError('controlled write failure')
        monkeypatch.setattr(visualization, '_save_chart', fail)
    script = ts.Script(chart_steps('withdrawn' if case == 'withdrawn_after_attempt' else 'required'),
                       stop=ts.Stop('tool', 'create_chart'))
    turn = ts.run(script, 'stage_a_chart_' + case, CHART_QUESTION, lines, monkeypatch=monkeypatch)
    assert script.requests == ['main'] * 4 and all(not reached for _, reached in script.dispatched)
    assert turn.status == 'completed' and re.search(r'amount：sum\s*\|\s*30(?:\D|$)', turn.body)
    assert '部分完成' in turn.body
    # An unreviewed chart artifact is never delivered with a stopped answer.
    assert not turn.saved[0]['accepted_artifacts'] and not turn.end['reply_artifacts']
    assert len(charts(cfg, 'stage_a_chart_' + case)) == files
    assert ('图表' in turn.body) is (sentence is not None)
    if sentence:
        assert sentence in turn.body and '图表在停止前尚未生成' not in turn.body
    if case == 'failed':
        assert any(kind == 'tool_issue' and row['name'] == 'create_chart' and row['code'] == 'chart_write_failed'
                   for kind, row in turn.events)


def test_hard_stopped_tool_keeps_results_and_later_calls_are_not_dispatched(engine, monkeypatch, tmp_path):
    from data_agent.tools import visualization
    _, cfg = engine
    source = tmp_path / 'orders.csv'
    source.write_text('日期,订单\n2025-01-01,12\n2025-01-02,17\n2025-01-03,14\n', encoding='utf-8')

    def unknown_effect(*args):
        raise RuntimeError('controlled unknown output state')
    monkeypatch.setattr(visualization, '_save_chart', unknown_effect)
    create = ts.Tool('create_chart', {'chart_type': 'line', 'data': 'orders', 'x_col': '日期', 'y_col': '订单',
                                      'title': '每日订单趋势', 'purpose': 'evidence',
                                      'evidence_ids': lambda view: ts.product_ref(view, tool='describe_dataset', statistic='rows')},
                     also=[ts.Tool('describe_dataset', {'name': 'orders'})])
    script = ts.Script([
        ts.Tool('load_data', {'source': ts.TICKET, 'name': 'orders'},
                body=lambda view: ts.chart_control(view, 'required')),
        ts.Tool('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['订单']}),
        ts.Tool('tool_search', {'keyword': 'create_chart'}), create])
    turn = ts.run(script, 'stage_a_hard_stop', '按原日期展示每日订单趋势图，并指出峰值。', source, monkeypatch=monkeypatch)
    assert [name for name, _ in script.dispatched] == ['load_data', 'describe_dataset', 'tool_search', 'create_chart']
    assert_class(turn, 'tool_execution_error')
    offered = [row['tool_call_id'] for kind, row in turn.events if kind == 'tool_call']
    assert offered == ['call_1', 'call_2', 'call_3', 'call_4'], offered  # the batch's later call is not offered
    assert turn.status == 'completed' and turn.end['run_state']['execution_stopped']
    assert turn.notice == '**执行停止：** 工具执行中止了本轮' + KEPT
    body = turn.saved[0]['content']
    assert re.search(r'订单：sum\s*\|\s*43(?:\D|$)', body) and '图表未交付，停止前未能核验图产物' in body
    assert 'controlled unknown output state' not in turn.public_text()
    assert not charts(cfg, 'stage_a_hard_stop') and not turn.end['reply_artifacts']


@pytest.mark.parametrize('case', ['wrong_source', 'conflict', 'late', 'truncated', 'unspecified'])
def test_chart_requirement_without_a_valid_declaration_is_not_guessed(engine, monkeypatch, amounts, case):
    def first(view):
        if case == 'wrong_source':
            return ts.chart_control(view, 'required', source_ref='src_' + '0' * 24)
        return ts.chart_control(view, 'unspecified' if case == 'unspecified' else 'required')
    second_body = (lambda view: ts.chart_control(view, 'withdrawn')) if case == 'conflict' else ''
    # 'late': the declaration arrives with the response that meets the deadline;
    # 'truncated': it arrives in a response cut by the output limit.
    late = case in {'late', 'truncated'}
    script = ts.Script([
        ts.Tool('load_data', {'source': ts.TICKET, 'name': 'sales'}, body='' if late else first),
        ts.Tool('describe_dataset', dict(SUM), body=second_body),
        *([ts.Tool('preview_data', {'name': 'sales'}, body=first, finish='length' if case == 'truncated' else None)]
          if late else [])],
        stop=ts.Stop('request', 3) if case == 'late' else None)
    turn = ts.run(script, 'stage_a_chart_intent_' + case, '请合计金额，并画每笔金额图。' if case != 'unspecified' else '请给出金额合计。',
                  amounts, monkeypatch=monkeypatch)
    assert script.requests == ['main'] * (3 if late else 2)
    assert [name for name, _ in script.dispatched] == ['load_data', 'describe_dataset']
    assert turn.status == 'completed' and turn.end['run_state']['execution_stopped']
    assert re.search(r'amount：sum\s*\|\s*30(?:\D|$)', turn.body)
    # The host never infers a chart requirement: no chart sentence, and the
    # remainder of the request is explicitly unassessed.
    assert '图表' not in turn.body and 'stop_chart' not in json.dumps([turn.restored, turn.events], ensure_ascii=False)
    assert '原问其余交付范围尚未核定' in turn.body


def test_chart_requirement_is_not_reused_from_an_earlier_request(engine, monkeypatch, amounts):
    sid = 'stage_a_chart_previous'
    first = ts.run(ts.Script([load('sales_first', 'required', stem='sales'),
                              ts.Tool('describe_dataset', dict(SUM, name='sales_first'))],
                             stop=ts.Stop('tool', 'describe_dataset')),
                   sid, '请合计金额并画各笔金额图。', amounts, monkeypatch=monkeypatch)
    second = ts.run(ts.Script([load('sales_second', stem='sales'),
                               ts.Tool('describe_dataset', dict(SUM, name='sales_second'))],
                              stop=ts.Stop('tool', 'describe_dataset')),
                    sid, '上次的图取消，这一次只给金额合计。', amounts, monkeypatch=monkeypatch)
    assert first.status == second.status == 'completed', (first.status, first.notice, second.status, second.notice)
    assert first.saved[0]['answer_id'] != second.saved[0]['answer_id']
    assert '图表在停止前尚未生成' in first.body
    assert '图表' not in second.body and '原问其余交付范围尚未核定' in second.body
    assert [name for name, _ in second.script.dispatched] == ['load_data', 'describe_dataset']


@pytest.mark.parametrize('free_input', [False, True], ids=['selected-option', 'free-revision'])
def test_a_confirmation_changes_the_chart_requirement_version_only_for_a_free_revision(engine, free_input):
    """Choosing an option on a card keeps the effective request; a free-text revision is a new one."""
    from types import SimpleNamespace as NS
    from data_agent.agent.request_context import chart_requirement_at_stop, current_request_message, stop_chart_input
    from data_agent.session.history import load_canonical_history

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
    loop.messages = list(load_canonical_history(loop.session_id).messages)
    current = stop_chart_input(loop)
    if free_input:
        # The free revision is the effective request: the earlier declaration no longer binds it.
        assert current['source_ref'] != original['source_ref'] and current['confirmation_text'] == answer
        assert chart_requirement_at_stop(loop, request_id) is None
    else:
        # An existing option reuses the effective request and its declaration.
        assert current == original and chart_requirement_at_stop(loop, request_id) == 'required'


@pytest.mark.parametrize('revoke,equal', [(None, False), ('retained_a', False), ('both', False), ('retained_a', True)])
def test_stopped_delivery_follows_source_revocation(engine, monkeypatch, tmp_path, revoke, equal):
    from data_agent.agent.context import use_agent_context
    from data_agent.session.source_revocation import revoke_dataset_version, revoked_versions

    files = [tmp_path / 'retained_a.csv', tmp_path / 'retained_b.csv']
    files[0].write_text('amount\n11\n22\n', encoding='utf-8')
    # Equal values in both sources: a revocation follows the source identity, never the value.
    files[1].write_text('amount\n11\n22\n' if equal else 'amount\n31\n44\n', encoding='utf-8')
    sid = 'stage_a_revoke_' + str(revoke) + ('_equal' if equal else '')

    def revoke_now(script):
        loop = script.app.config['agent_manager'].get(sid)
        with use_agent_context(loop.context):
            sources = loop.context.workspace._publication_source_identities()
        for name in (('retained_a', 'retained_b') if revoke == 'both' else (revoke,)):
            revoke_dataset_version(sid, name, sources[name]['version_id'], delete=False)

    script = ts.Script([
        load('retained_a'), load('retained_b'),
        ts.Tool('describe_dataset', {'name': 'retained_a', 'sum_columns': ['amount']}),
        ts.Tool('describe_dataset', {'name': 'retained_b', 'sum_columns': ['amount']}),
        *([ts.Hook(revoke_now)] if revoke else []),
        ts.Fail(BudgetExceeded('受控派发窗口结束', code='elapsed_time'))])
    turn = ts.run(script, sid, '请分别给出 retained_a 和 retained_b 的 amount 合计。', files, monkeypatch=monkeypatch)
    assert script.requests == ['main'] * 5
    assert len(revoked_versions(sid)) == {None: 0, 'retained_a': 1, 'both': 2}[revoke]
    if revoke == 'both':
        assert turn.status == 'failed' and not turn.saved
        return
    assert turn.status == 'completed' and turn.end['run_state']['execution_stopped']
    public = turn.saved[0]['content'].replace('\\_', '_')
    assert 'retained_b' in public and ('33' if equal else '75') in public
    assert ('retained_a' in public) is (revoke is None)
    if not equal:
        assert ('33' in public) is (revoke is None)
    if revoke is None:
        # A revocation after the commit is honoured on every later read.
        loop = script.app.config['agent_manager'].get(sid)
        with use_agent_context(loop.context):
            identity = loop.context.workspace._publication_source_identities()['retained_a']['version_id']
            revoke_dataset_version(sid, 'retained_a', identity, delete=False)
            repeated = turn.repeat_stop()
        with create_app().test_client() as http:
            later = http.get('/api/sessions/' + sid).get_json()['messages']
        assert '33' not in repeated and '75' in repeated
        assert not any('33' in row.get('content', '') for row in later if row['role'] == 'assistant')
        assert len(turn.saved) == 1 and script.requests == ['main'] * 5


@pytest.mark.parametrize('streaming', [False, True], ids=['sync', 'http-sse'])
def test_transport_cannot_retry_after_the_deadline(engine, monkeypatch, amounts, streaming):
    from data_agent.agent.context import get_current_context
    from data_agent.agent.loop import AgentLoop
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import RequestPolicy
    from data_agent.tools.registry import registry

    class RetryableConnectionError(RuntimeError):
        pass

    starts, dispatched = [], []
    execute = registry.execute
    monkeypatch.setattr(registry, 'execute', lambda name, arguments: dispatched.append(name) or execute(name, arguments))
    monkeypatch.setattr(LLMClient, '_RETRYABLE', (RetryableConnectionError,))
    policy = RequestPolicy(max_attempts=2, retry_delay_seconds=0)

    def replay(**request):
        turn = get_current_context().turn_state
        starts.append((request.get('stream', False), turn.deadline_reached))
        turn.budget.max_elapsed_seconds = turn.elapsed_seconds
        raise RetryableConnectionError('recoverable failure before content')

    sid = 'stage_a_retry_deadline'
    if streaming:
        script = ts.Script([], request_policy=policy)
        script.__call__ = lambda **request: replay(**request)  # the scripted steps are replaced by the failure
        turn = ts.run(ScriptedFailure(replay, policy), sid, 'Explain the data.', amounts, monkeypatch=monkeypatch)
        assert turn.status == 'failed' and not turn.saved
        assert any(kind == 'error' and row.get('message') == '本轮执行时间额度已用完。' for kind, row in turn.events)
        assert '执行时间额度已用完' in turn.notice and not any(kind == 'tool_call' for kind, _ in turn.events)
    else:
        loop = AgentLoop(client=LLMClient(model_id='private/stage-a-offline', max_tokens=16384,
                                          transport=replay, request_policy=policy), session_id=sid)
        result = loop.run_turn_structured('Explain the data.')
        assert result.content == '本轮执行时间额度已用完。'
        assert not loop.context.analysis_state.tool_receipts and not loop.context.analysis_state.accepted_answers
    assert starts == [(streaming, False)] and not dispatched


class ScriptedFailure(ts.Script):
    """A transport that ignores the script and always raises, keeping the harness's uploads."""

    def __init__(self, transport, policy):
        super().__init__([], request_policy=policy)
        self.transport = transport

    def __call__(self, **request):
        return self.transport(**request)


@pytest.mark.parametrize('boundary', ['review_view', 'sdk_admission'])
def test_review_cannot_be_dispatched_after_the_deadline(engine, monkeypatch, amounts, boundary):
    from data_agent.agent.context import get_current_context
    from data_agent.agent.publication import live_review
    from data_agent.llm.client import LLMClient

    crossed = []

    def expire():
        turn = get_current_context().turn_state
        crossed.append(turn.deadline_reached)
        turn.budget.max_elapsed_seconds = turn.elapsed_seconds

    if boundary == 'review_view':
        build = live_review.review_view

        def expire_after_build(request):
            view = build(request)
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
    script = ts.Script([ts.Draft(private), ts.Review(lambda part, view: {'disposition': 'accept'})])
    turn = ts.run(script, 'stage_a_review_deadline', 'Explain the limits of the data.', amounts, monkeypatch=monkeypatch)
    assert script.requests == ['main'] and crossed == [False]
    assert turn.status == 'failed' and not turn.saved
    assert '执行时间额度已用完' in turn.notice
    assert private not in turn.public_text()
