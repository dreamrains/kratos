"""Declared H lifecycle: real receipts and formal fragments, fixed SDK only.

These programs are part of S2 migration. They must not run before S4 approval.
The fixture checks original means 20/30 and six exact rows independently;
the fixed reviewer supplies only finite semantic votes on its actual request.
"""
from copy import deepcopy
import json

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_filter_scope_proof import _frame, _run_filter_actions, CONDITION, WINDOW


class WindowReview:
    def __init__(self, original, declaration, statement, *, missing_chart=False, wrong_window=False):
        from tests.support.publication_runtime import _NativeProductModel
        self.guard = _NativeProductModel('', None, None, None, [], review_original=original,
                                         review_proposals=[declaration])
        self.guard.review_hypotheses.add(statement)
        self.original, self.statement = original, statement
        self.missing_chart, self.wrong_window = missing_chart, wrong_window
        self.requests = []

    def chat_once(self, messages, system='', response_format=None, **kwargs):
        assert response_format == {'type': 'json_object'}
        return self.chat(messages, system=system, **kwargs)

    def chat(self, messages, system='', tools=None, **kwargs):
        from data_agent.agent.publication.live_review import INSTRUCTIONS
        from data_agent.llm.client import Response
        if system != INSTRUCTIONS:
            return self.guard.chat(messages, system=system, tools=tools, **kwargs)
        view = json.loads(messages[-1]['content'])
        self.guard.validate_review_input(view)
        self.requests.append(deepcopy(view))
        assert len(self.requests) == 1
        assert any(claim['dataset'] == 'native_child' and claim['value'] == 30
                   and 'mean' in claim['label'] for claim in view['claims'])
        executions = [row for context in view['hypothesis_execution_contexts'].values()
                      for row in context['executions']]
        assert any(row['method'] == 'transform_data' and row['arguments']['condition'] == CONDITION
                   for row in executions)
        assert any(row['method'] == 'describe_dataset' and row['arguments']['name'] == 'native_child'
                   for row in executions)
        votes = {}
        for slot, part in view['parts'].items():
            row = dict(disposition='accept', reason='Original six bounded rows support only their window mean.')
            if part['kind'] == 'hypothesis':
                assert part['text'] == self.statement
                row.update(relation='supported', limitations=['仅原窗口均值；不代表全表，不证明因果。'])
                if self.wrong_window:
                    row.update(disposition='gap', relation='unresolved', limitations=['原执行窗口不同，原命题未完成。'])
            else:
                assert part['kind'] == 'request'
                if part.get('purpose') != 'business_obligation':
                    assert part['text'] in self.guard.review_originals
                    if self.missing_chart or self.wrong_window:
                        row.update(disposition='gap', reason='原图尚未交付。' if self.missing_chart else '原窗口未完成。')
            votes[slot] = row
        return Response(text=json.dumps(dict(command='submit_review', decisions=votes), ensure_ascii=False))


def _window_subject(engine, tmp_path, *, missing_chart=False, wrong_window=False, lose_optional_chart=False):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame
    from data_agent.tools.analysis_flow import commit_analysis_plan
    from data_agent.session.task_manager import task_manager
    from tests.support.component_drafts import component_draft
    from tests.test_n2_multiturn_context import fixed_client
    loop, cfg = engine
    frame = _frame()
    assert frame['amount'].mean() == 20
    selected = frame[(frame['day'] >= '2026-09-07') & (frame['day'] <= '2026-09-12')]
    assert selected['row_id'].tolist() == [6, 7, 8, 9, 10, 11]
    assert selected['amount'].tolist() == [30] * 6
    path = cfg.workspace_resolved / 'inbox' / 'literal-original.csv'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(frame.to_csv(index=False), encoding='utf-8')
    requested = dict(WINDOW, start_date='2026-09-06') if wrong_window else dict(WINDOW)
    statement = 'original在' + requested['start_date'] + '至2026-09-12的amount均值为30。'
    original = ('读取literal-original.csv并命名为original，精确筛选原窗口；检验命题“' + statement +
                '”并交付当前证据，不把子表均值当成全表均值。' + ('还需交付原窗口图。' if missing_chart else ''))
    declaration = dict(kind='hypothesis', scope=dict(datasets=['original'], metrics=['amount'], parameters=requested))
    actions = [
        ('load_data', dict(source=str(path), name='original')),
        ('start_analysis', dict(datasets=['original'], obligations=[dict(declaration, source_text=original)])),
        ('propose_hypotheses', dict(data='original', candidates=[dict(statement=statement,
            claim_type='descriptive', target_metrics=['amount'])])),
        ('transform_data', dict(name='original', operation='filter', condition=CONDITION, save_as='native_child')),
        ('describe_dataset', dict(name='native_child', record_count=True, sum_columns=['amount'])),
    ]
    if lose_optional_chart:
        actions.append(('create_chart', dict(data='native_child', chart_type='line', x_col='day',
            y_col='amount', purpose='evidence', scale_mode='raw', title='独立可选原窗口图')))
    root, results = _run_filter_actions(loop, original, actions)
    state = loop.context.analysis_state
    plan = deepcopy(state.analysis_plan)
    assert plan and plan['id']
    measured = next(step for step in plan['method_plan'] if step.get('method') == 'describe_dataset')
    assert measured['dataset_inputs'] == ['native_child']
    dependencies = [measured['step_id']]
    if missing_chart:
        # A legal, unexecuted chart producer is the missing hard dependency.
        # The actual describe step and its original receipt remain unchanged.
        plan['method_plan'].append(dict(step_id='required_window_chart', combination_mode='independent',
            goal='交付原窗口必需图', expected_output='原窗口的真实图件', dataset_inputs=['native_child'],
            method='create_chart', method_parameters=dict(data='native_child', chart_type='line',
                x_col='day', y_col='amount', purpose='evidence', scale_mode='raw', title='原窗口必需图'),
            required_evidence_step_ids=[measured['step_id']], evidence_requirements=['原筛选及原测量回执'],
            required_deliveries=[dict(requirement_id=root['id'], kind='chart', label='原窗口必需图',
                scope=dict(datasets=['native_child'], metrics=['amount']))]))
        dependencies.append('required_window_chart')
    plan['method_plan'].append(dict(step_id='formal_hypothesis', combination_mode='synthesis',
        goal='交付原窗口的正式假设关系', expected_output='同次审核的正式假设及真实测量', dataset_inputs=[],
        required_evidence_step_ids=dependencies, evidence_requirements=['原筛选及原测量回执'],
        required_deliveries=[dict(requirement_id=root['id'], label='原窗口假设交付', **declaration)]))
    for key in ('plan_sha256', 'created_at', 'review_status', 'workflow_id'):
        plan.pop(key, None)
    plan['requirement_revision'] = state.requirement_revision
    with use_agent_context(loop.context):
        committed = commit_analysis_plan(plan)['plan']
    assert committed['id'] == state.analysis_plan['id']
    task, = [item for item in task_manager.list_active_for_scope(session_id=loop.session_id)
             if item.get('step_id') == 'formal_hypothesis']
    assert task['status'] != 'completed'
    reviewer = WindowReview(original, declaration, statement, missing_chart=missing_chart, wrong_window=wrong_window)
    sdk = []
    loop.auxiliary_llm_client = fixed_client(reviewer, sdk)
    with use_agent_context(loop.context):
        runtime.publication_prompt(loop)
        snapshot = loop._publication_runtime.snapshot
        response_frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
        loop._active_request_frame = response_frame
        sections = []
        if lose_optional_chart:
            artifact, = snapshot.as_dict()['artifacts']
            sections = [dict(requirement_ids=[root['id']], parts=[dict(kind='artifact', ref=artifact['id'])])]
        body, error = runtime.publish(loop, component_draft(snapshot, sections=sections))
        assert error is None
        if lose_optional_chart:
            artifact, = loop._accepted_answer['artifact_refs']
            target = (cfg.sessions_resolved / loop.session_id / artifact['path']).resolve()
            assert target.is_relative_to((cfg.sessions_resolved / loop.session_id).resolve())
            target.unlink()  # Isolated actual artifact loss immediately before commit.
        assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    answer = loop._accepted_answer
    assert len(reviewer.requests) == 1 and sum(row['purpose'] == 'publication_review' for row in sdk) == 1
    assert answer['source_snapshot']['hypotheses'][0]['dataset'] == 'original'
    assert any(claim.get('target', {}).get('source_scope', {}).get('source_dataset') == 'original'
               for claim in answer['source_snapshot']['claims'])
    return loop, cfg, task_manager, task, answer, results[4][0], dict(original=original, declaration=declaration, statement=statement)


@pytest.mark.parametrize('case', ['complete', 'blocked_chart', 'wrong_window', 'receipt_bytes', 'new_version'])
def test_current_hypothesis_synthesis_parent_window_dependency_and_cold_proofs(engine, tmp_path, case):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.task_manager import TaskManager
    loop, cfg, manager, task, answer, receipt_id, _ = _window_subject(engine, tmp_path,
        missing_chart=case == 'blocked_chart', wrong_window=case == 'wrong_window')
    reference = deepcopy(loop.context.analysis_state.accepted_answers[-1])
    answer_path = cfg.sessions_resolved / loop.session_id / reference['path']
    original_answer = answer_path.read_bytes()
    current = manager.get(task['id'])
    traces = [part for part in answer['render_trace'] if part['kind'] == 'hypothesis']
    assert len(traces) == 1
    if case == 'blocked_chart':
        assert current['status'] != 'completed' and current['blockedBy']
        assert traces[0]['disposition'] == 'accepted' and traces[0]['delivery_ids']
        assert any(row['status'] == 'partial' for row in answer['requirement_outcomes'])
    elif case == 'wrong_window':
        assert current['status'] != 'completed' and not traces[0].get('delivery_ids')
    else:
        assert current['status'] == 'completed' and not current['blockedBy']
        assert traces[0]['disposition'] == 'accepted' and traces[0]['relation'] == 'supported'
        assert set(task['required_delivery_ids']) <= set(traces[0]['delivery_ids'])
        assert all(row['status'] == 'answered' for row in answer['requirement_outcomes'])
        if case in {'receipt_bytes', 'new_version'}:
            assert manager.update(task['id'], status='in_progress')['status'] == 'in_progress'
            if case == 'receipt_bytes':
                receipt = next(row for row in loop.context.analysis_state.tool_receipts if row['id'] == receipt_id)
                detail = cfg.sessions_resolved / loop.session_id / receipt['detail_ref']['path']
                detail.write_bytes(detail.read_bytes() + b'changed')
            else:
                loop.context.workspace.add('original', _frame().assign(amount=[99] * 12))
                assert loop.context.workspace.persist_dataset(loop.session_id, 'original')
                loop.context.workspace.save_meta(loop.session_id)
            with use_agent_context(loop.context):
                assert manager.update(task['id'], status='completed') is None
            assert manager.get(task['id'])['status'] == 'in_progress'
    cold = TaskManager(tasks_dir=manager.dir)
    assert cold.get(task['id']) == manager.get(task['id'])
    from data_agent.web.agent_manager import AgentManager
    restored = AgentManager(client_factory=lambda **_: object(), auxiliary_client_factory=lambda: object()).get_or_create(loop.session_id)
    with use_agent_context(restored.context):
        projection = cold._task_delivery_projection(cold.get(task['id']))
    if case=='complete':
        assert all(projection[key]['gap'] is None for key in task['required_delivery_ids'])
    else:
        assert any(key not in projection or projection[key]['gap'] is not None for key in task['required_delivery_ids'])
    assert read_answer(loop.session_id, reference) == answer
    assert answer_path.read_bytes() == original_answer


def test_current_hypothesis_new_actual_measurement_reaudits_and_unchanged_continuation_reuses(engine, tmp_path):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import _NativeProductModel, declare_review_original
    from tests.support.review_observation import observed_turn
    from tests.test_n2_multiturn_context import fixed_client
    loop, cfg, manager, _, old, _, inputs = _window_subject(engine, tmp_path)
    original_ref = deepcopy(loop.context.analysis_state.accepted_answers[-1])
    original_path = cfg.sessions_resolved / loop.session_id / original_ref['path']
    raw = original_path.read_bytes()
    prompt = '继续检验原窗口命题，另计算original全表amount均值；全表均值不得冒充原窗口均值。'
    declaration = dict(kind='measurement', scope=dict(datasets=['original'], metrics=['amount'], quantity='mean'))
    main = _NativeProductModel(prompt, 'original', 'describe_dataset',
        dict(name='original', record_count=False, sum_columns=['amount']), [declaration],
        [('continue_analysis', {'obligations':[dict(declaration, source_text=prompt)]})], terminal_content=[])
    main.bind_new_business = False
    reviewer = WindowReview(inputs['original'], inputs['declaration'], inputs['statement'])
    declare_review_original(reviewer.guard, original=prompt, proposals=[declaration])
    # This separate host observer asserts the pre-AA task read. It never
    # supplies a vote or data to the independent fixed SDK author.
    task_reads = []
    def before_review(request):
        state = loop.context.analysis_state
        original_owner = old['source_snapshot']['hypotheses'][0]['business_requirement_id']
        request_ids = {req['id'] for req in state.answer_requirements
                       if req.get('business_requirement_id') == original_owner}
        assert len(request_ids) > 1
        latest = next(row for row in reversed(state.tool_receipts)
                      if row['tool_name'] == 'describe_dataset' and row['arguments']['name'] == 'original')
        assert set(latest['requirement_ids']) & request_ids
        task, = [row for row in manager.list_active_for_scope(session_id=loop.session_id)
                 if row.get('step_id') == 'formal_hypothesis']
        projection = manager._task_delivery_projection(task)
        assert all(key not in projection or projection[key]['gap'] is not None
                   for key in task['required_delivery_ids'])
        task_reads.append(deepcopy(projection))
    reviewer.observe_host_review = before_review
    sdk = []
    loop.client, loop.auxiliary_llm_client = main, fixed_client(reviewer, sdk)
    result = observed_turn(loop, prompt)
    assert len(task_reads) == 1
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert answer['answer_id'] != old['answer_id'], result
    assert any(c['value']==20 and c['target'].get('dataset')=='original'
               and c['target'].get('statistic')=='mean' for c in answer['source_snapshot']['claims'])
    assert any(c['value']==30 and c['target'].get('dataset')=='native_child'
               and c['target'].get('statistic')=='mean' for c in answer['source_snapshot']['claims'])
    assert len(reviewer.requests)==1
    assert sum(part['kind']=='hypothesis' for part in reviewer.requests[0]['parts'].values())==1
    assert original_path.read_bytes()==raw and read_answer(loop.session_id, original_ref)==old
    current_h = answer['source_snapshot']['hypotheses'][0]
    assert set(current_h['claim_refs']) > set(old['source_snapshot']['hypotheses'][0]['claim_refs'])
    # The next actual unchanged continuation must carry the exact formal H;
    # its existing one review judges only the new request, not the old relation.
    from tests.test_n2_current_evidence import ContinueMain
    from tests.test_n2_request_delivery import RemainingReview
    follow = ContinueMain()
    phrase = '继续沿用原窗口结论，不新增计算。'
    review = RemainingReview(originals=[inputs['original'], prompt, phrase],
        texts=['原请求已经完成，本轮没有新增计算结果。'], proposals=[inputs['declaration'], declaration])
    dispatches=[]
    loop.client, loop.auxiliary_llm_client = follow, fixed_client(review, dispatches)
    before = deepcopy(loop.context.analysis_state.tool_receipts)
    observed_turn(loop, phrase)
    newest = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert len(review.wire)==1 and not any(part['kind']=='hypothesis' for part in review.wire[0]['parts'].values())
    assert all(receipt['tool_name']=='continue_analysis' for receipt in loop.context.analysis_state.tool_receipts[len(before):])
    assert any(part['kind']=='hypothesis' for requirement in newest['source_snapshot']['requirements']
               for prior in requirement.get('prior_deliveries', ()) for part in prior.get('text_parts', ()))
    assert original_path.read_bytes()==raw


def test_current_hypothesis_commit_recovery_keeps_the_same_formal_fragment_without_reaudit(engine, tmp_path, monkeypatch):
    from plotly.graph_objects import Figure
    from data_agent.agent.publication.accepted_answers import read_answer
    monkeypatch.setattr(Figure, 'to_image', lambda *a, **k: (_ for _ in ()).throw(OSError('Use actual HTML')))
    loop, cfg, _, _, answer, _, inputs = _window_subject(engine, tmp_path, lose_optional_chart=True)
    trace, = [part for part in answer['render_trace'] if part['kind']=='hypothesis']
    assert trace['ref'] and trace['disposition']=='accepted' and trace['semantic_reviewed'] is True
    assert trace['relation']=='supported' and inputs['statement'] in trace['rendered_text']
    assert trace['delivery_ids'] and not answer['artifact_refs']
    assert all(ref in {claim['id'] for claim in answer['source_snapshot']['claims']} for ref in trace['claim_refs'])
    reference = loop.context.analysis_state.accepted_answers[-1]
    assert read_answer(loop.session_id, reference)==answer
    assert any(issue['code']=='publication_product_invalidated' for issue in answer['issues'])


@pytest.mark.parametrize('change', ['append', 'whole_step', 'formal_plan'])
def test_reviewed_hypothesis_plan_applicability_reaches_task_and_normal_continuation(engine, tmp_path, change):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.analysis_flow import commit_analysis_plan
    from tests.support.publication_runtime import declare_review_original
    from tests.support.review_observation import observed_turn
    from tests.test_n2_current_evidence import ContinueMain
    from tests.test_n2_multiturn_context import fixed_client
    from tests.test_n2_request_delivery import RemainingReview
    loop, cfg, manager, _, original, _, inputs = _window_subject(engine, tmp_path)
    state = loop.context.analysis_state
    reference = deepcopy(state.accepted_answers[-1])
    original_path = cfg.sessions_resolved / loop.session_id / reference['path']
    original_bytes = original_path.read_bytes()
    previous = deepcopy(state.analysis_plan)
    plan = deepcopy(previous)
    owner = original['source_snapshot']['hypotheses'][0]['business_requirement_id']
    if change == 'append':
        plan['method_plan'].append(dict(step_id='independent_scope_limit', combination_mode='independent',
            goal='保留原描述边界', expected_output='原窗口限制', dataset_inputs=['original'],
            required_evidence_step_ids=[], evidence_requirements=['原样本边界'],
            required_deliveries=[dict(requirement_id=owner, kind='limitation', label='独立原限制',
                scope=dict(datasets=['original'], metrics=['amount']))]))
    elif change == 'whole_step':
        next(step for step in plan['method_plan'] if step['step_id'] == 'formal_hypothesis')['goal'] = '按当前整步骤重新核原窗口命题'
    else:
        plan.pop('id')
    for key in ('plan_sha256', 'created_at', 'review_status', 'workflow_id'):
        plan.pop(key, None)
    plan['requirement_revision'] = state.requirement_revision
    with use_agent_context(loop.context):
        current = commit_analysis_plan(plan)['plan']
        task, = [row for row in manager.list_active_for_scope(session_id=loop.session_id)
                 if row.get('step_id') == 'formal_hypothesis']
        projection = manager._task_delivery_projection(task)
    assert (current['id'] == previous['id']) is (change != 'formal_plan')
    assert current['plan_sha256'] != previous['plan_sha256']
    if change == 'append':
        assert current['method_plan'][:-1] == previous['method_plan']
        assert all(projection[key]['gap'] is None for key in task['required_delivery_ids'])
    else:
        assert any(key not in projection or projection[key]['gap'] is not None for key in task['required_delivery_ids'])
    phrase = '继续按当前正式计划交付原窗口命题，不增加测量。'
    main = ContinueMain()
    main.terminal_content = []
    reviewer = (RemainingReview(originals=[inputs['original'], phrase], proposals=[inputs['declaration']])
                if change == 'append' else WindowReview(inputs['original'], inputs['declaration'], inputs['statement']))
    if change != 'append':
        declare_review_original(reviewer.guard, original=phrase)
    sdk = []
    loop.client, loop.auxiliary_llm_client = main, fixed_client(reviewer, sdk)
    receipts = deepcopy(state.tool_receipts)
    observed_turn(loop, phrase)
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    wires = reviewer.wire if change == 'append' else reviewer.requests
    assert len(wires) == 1 and sum(row['purpose'] == 'publication_review' for row in sdk) == 1
    assert sum(part['kind'] == 'hypothesis' for part in wires[0]['parts'].values()) == (0 if change == 'append' else 1)
    assert [row['tool_name'] for row in state.tool_receipts[len(receipts):]] == ['continue_analysis']
    if change == 'append':
        assert any(part['kind'] == 'hypothesis' for req in answer['source_snapshot']['requirements']
                   for prior in req.get('prior_deliveries', ()) for part in prior.get('text_parts', ()))
    else:
        formal, = [part for part in answer['render_trace'] if part['kind'] == 'hypothesis']
        assert formal['disposition'] == 'accepted' and formal['semantic_reviewed'] is True
        assert formal['relation'] == 'supported'
    assert read_answer(loop.session_id, reference) == original and original_path.read_bytes() == original_bytes
