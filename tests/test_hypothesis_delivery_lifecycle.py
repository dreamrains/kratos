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
    def __init__(self, original, declaration, statement, *, missing_chart=False, wrong_window=False, chart_declaration=None):
        from tests.support.publication_runtime import _NativeProductModel
        self.guard = _NativeProductModel('', None, None, None, [], review_original=original,
                                         review_proposals=[declaration, *([chart_declaration] if chart_declaration else [])])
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
                '”并交付当前证据，不把子表均值当成全表均值。' + ('还需交付原窗口图。' if missing_chart else
                '另交付当前分析数据的独立图，图件不作为命题的证据依赖。' if lose_optional_chart else ''))
    declaration = dict(kind='hypothesis', scope=dict(datasets=['original'], metrics=['amount'], parameters=requested))
    chart_declaration = (dict(kind='chart', scope=dict(datasets=['original'], metrics=['amount']))
                         if missing_chart or lose_optional_chart else None)
    chart_evidence_id = 'windowplot'
    chart_arguments = dict(data='native_child', chart_type='line', x_col='day', y_col='amount',
        purpose='evidence', scale_mode='raw', title='原窗口必需图' if missing_chart else '独立可选原窗口图',
        evidence_ids=chart_evidence_id)
    actions = [
        ('load_data', dict(source=str(path), name='original')),
        ('start_analysis', dict(datasets=['original'], obligations=[dict(item, source_text=original)
            for item in [declaration, *([chart_declaration] if chart_declaration else [])]])),
        ('propose_hypotheses', dict(data='original', candidates=[dict(statement=statement,
            claim_type='descriptive', target_metrics=['amount'])])),
        ('transform_data', dict(name='original', operation='filter', condition=CONDITION, save_as='native_child')),
        ('describe_dataset', dict(name='native_child', record_count=True, sum_columns=['amount'])),
    ]
    if missing_chart or lose_optional_chart:
        # Existing research-record mode binds the actual describe receipt.
        # It supplies chart provenance, never a formal H relation or task vote.
        actions.append(('record_evidence_record', dict(record_json=dict(id=chart_evidence_id,
            claim='实际筛选后的六行amount均值为30，仅描述该窗口。', dataset='native_child',
            method='describe_dataset', tool_calls=['describe_dataset'],
            result_summary='实际六行amount均值30；不代替全表均值。',
            limitations=['只说明实际筛选窗口，不证明全表或因果。'], confidence='medium'))))
    if lose_optional_chart:
        # The same original response/C14 owns the actual chart producer and
        # its canonical request binding, just as for the preceding measurement.
        actions.append(('create_chart', chart_arguments))
    root, results = _run_filter_actions(loop, original, actions)
    state = loop.context.analysis_state
    plan = deepcopy(state.analysis_plan)
    assert plan and plan['id']
    measured = next((step for step in plan['method_plan'] if step.get('method') == 'describe_dataset'), None)
    if measured is None:
        # Native chart admission may retire the already completed measurement
        # step. Register its exact original immutable step as the H dependency.
        from data_agent.agent.publication.facts import load_execution_plan
        receipt = next(row for row in state.tool_receipts if row['id'] == results[4][0])
        original_plan = load_execution_plan(loop.context, receipt)
        measured, = [step for step in original_plan['method_plan'] if step['step_id'] == receipt['step_id']]
        plan['method_plan'].append(deepcopy(measured))
    assert measured['dataset_inputs'] == ['native_child']
    dependencies = [measured['step_id']]
    chart_step_id = 'required_window_chart'
    if missing_chart:
        # The actual declared hard dependency intentionally stays unexecuted.
        plan['method_plan'].append(dict(step_id=chart_step_id, combination_mode='independent',
            goal='交付原窗口图', expected_output='原窗口的真实图件', dataset_inputs=['native_child'],
            method='create_chart', method_parameters=chart_arguments,
            required_evidence_step_ids=[measured['step_id']], evidence_requirements=['原筛选及原测量回执'],
            required_deliveries=[dict(requirement_id=root['id'], kind='chart', label='原窗口图',
                scope=dict(datasets=['native_child'], metrics=['amount']))]))
        dependencies.append(chart_step_id)
    if lose_optional_chart:
        chart_receipt, = [row for row in state.tool_receipts if row['tool_name'] == 'create_chart']
        assert chart_receipt['request_requirement_id'] == root['id']
        assert len(list((cfg.sessions_resolved / loop.session_id / 'request_execution_authorization').glob('*/request.json'))) == 1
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
    reviewer = WindowReview(original, declaration, statement, missing_chart=missing_chart, wrong_window=wrong_window,
                            chart_declaration=chart_declaration)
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
            (tmp_path / 'chart-before-loss.html').write_bytes(target.read_bytes())
            (tmp_path / 'chart-before-loss-ref.json').write_text(
                json.dumps(artifact, ensure_ascii=False, indent=2), encoding='utf-8')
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
    if case == 'complete':
        # Read-only diagnosis of the exact current task catalogue. These
        # observations supply no review vote and do not change the oracle.
        from data_agent.agent.publication.products import collect_products
        inputs = manager._task_delivery_inputs(current)
        assert inputs is not None
        state, sid, requirements, originals = inputs
        limited = collect_products(state, sid, receipt_originals=originals, hypothesis_refs=state.hypothesis_sets)
        complete = collect_products(state, sid, hypothesis_refs=state.hypothesis_sets)
        complete_projection = collect_products(state, sid, hypothesis_refs=state.hypothesis_sets,
                                                _task_requirements=requirements)
        observed = dict(task=current, original_receipt_ids=list(originals),
            limited_claim_ids=[claim['id'] for claim in limited[0]],
            complete_claim_ids=[claim['id'] for claim in complete[0]],
            reviewed_claim_ids=answer['source_snapshot']['hypotheses'][0]['claim_refs'],
            task_projection=manager._task_delivery_projection(current), complete_projection=complete_projection)
        (tmp_path / 'task-measurements-diagnostic.json').write_text(
            json.dumps(observed, ensure_ascii=False, indent=2), encoding='utf-8')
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
        if case == 'complete':
            # Registered-reader negative: H needs the earlier filter receipt,
            # but its operation effect cannot complete this task's own output.
            from data_agent.agent.publication.facts import load_execution_plan
            prior = next(r for r in state.tool_receipts if r['tool_name'] == 'transform_data')
            prior_plan = load_execution_plan(loop.context, prior)
            foreign = next(d for step in prior_plan['method_plan'] if step['step_id'] == prior['step_id']
                           for d in step['required_deliveries'] if d['kind'] == 'operation')
            assert any(effect['receipt_id'] == prior['id'] for effect in complete[4])
            mixed = deepcopy(requirements)
            next(req for req in mixed if req['id'] == foreign['requirement_id'])['necessary_deliveries'].append(foreign)
            projection = collect_products(state, sid, receipt_originals=originals,
                hypothesis_refs=state.hypothesis_sets, _task_requirements=mixed)
            assert all(projection[key]['gap'] is None for key in task['required_delivery_ids'])
            assert projection[foreign['id']]['gap'] is not None
        if case in {'receipt_bytes', 'new_version'}:
            assert manager.update(task['id'], status='in_progress')['status'] == 'in_progress'
            if case == 'receipt_bytes':
                receipt = next(row for row in loop.context.analysis_state.tool_receipts if row['id'] == receipt_id)
                detail = cfg.sessions_resolved / loop.session_id / receipt['detail_ref']['path']
                detail.write_bytes(detail.read_bytes() + b'changed')
            else:
                # The hot synthesis owner correctly rejects raw mutation.
                # An independent real storage writer changes only this source
                # version; the complete persisted namespace remains available.
                assert loop.context.workspace.add('original', _frame().assign(amount=[99] * 12)).startswith('Error:')
                from data_agent.session.workspace import Workspace
                directory = cfg.sessions_resolved / loop.session_id
                metadata = (directory / 'workspace_meta.json').read_bytes()
                (tmp_path / 'workspace-before-version.json').write_bytes(metadata)
                source_file = next(path for path in [directory / 'data/original.parquet', directory / 'data/original.pkl']
                                   if path.exists())
                (tmp_path / ('original-before-version' + source_file.suffix)).write_bytes(source_file.read_bytes())
                writer = Workspace()  # Independent real storage producer, not an Agent scope override.
                names = set(json.loads(metadata)['datasets'])
                assert all(writer.restore_persisted_snapshot(loop.session_id, name) for name in names)
                assert writer.restore_persisted_namespace_metadata(loop.session_id)
                before = {name: writer.get_data_identity(name) for name in names}
                writer.add('original', _frame().assign(amount=[99] * 12))
                assert writer.get_data_identity('original') != before['original']
                assert all(writer.get_data_identity(name) == before[name] for name in names - {'original'})
                assert writer.persist_dataset(loop.session_id, 'original')
                writer.save_meta(loop.session_id)
            with use_agent_context(loop.context):
                assert manager.update(task['id'], status='completed') is None
            assert manager.get(task['id'])['status'] == 'in_progress'
    cold = TaskManager(tasks_dir=manager.dir)
    assert cold.get(task['id']) == manager.get(task['id'])
    from data_agent.web.agent_manager import AgentManager
    from contextvars import Context
    def cold_read():
        restored = AgentManager(client_factory=lambda **_: object(), auxiliary_client_factory=lambda: object()).get_or_create(loop.session_id)
        with use_agent_context(restored.context):
            return cold._task_delivery_projection(cold.get(task['id']))
    projection = Context().run(cold_read)
    if case=='complete':
        assert all(projection[key]['gap'] is None for key in task['required_delivery_ids'])
    else:
        assert any(key not in projection or projection[key]['gap'] is not None for key in task['required_delivery_ids'])
    assert read_answer(loop.session_id, reference) == answer
    assert answer_path.read_bytes() == original_answer


def test_current_hypothesis_new_actual_measurement_reaudits_and_unchanged_continuation_reuses(engine, tmp_path):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import _NativeProductModel, declare_review_original
    from tests.support.review_observation import observed_turn, observe_review
    from tests.test_n2_multiturn_context import fixed_client
    loop, cfg, manager, original_task, old, _, inputs = _window_subject(engine, tmp_path)
    original_ref = deepcopy(loop.context.analysis_state.accepted_answers[-1])
    original_path = cfg.sessions_resolved / loop.session_id / original_ref['path']
    raw = original_path.read_bytes()
    from data_agent.agent.context import use_agent_context
    with use_agent_context(loop.context):
        task = manager.get(original_task['id'])
        before = manager._task_delivery_projection(task)
        assert task['status'] == 'completed' and task['required_delivery_ids']
        assert all(key in before and before[key]['gap'] is None for key in task['required_delivery_ids'])
        # A real unfinished dependent keeps the completed H in the current
        # plan even when continue's operation receipt reconciles completion.
        # Its rows output differs from the upcoming record_count=False mean.
        from data_agent.tools.analysis_flow import commit_analysis_plan
        plan = deepcopy(loop.context.analysis_state.analysis_plan)
        owner = old['source_snapshot']['hypotheses'][0]['business_requirement_id']
        plan['method_plan'].append(dict(step_id='after_hypothesis_count', combination_mode='independent',
            goal='原假设之后的原表记录数核对', expected_output='单独原表计数回执', dataset_inputs=['original'],
            method='describe_dataset', method_parameters=dict(name='original', record_count=True, sum_columns=[]),
            required_evidence_step_ids=[task['step_id']], evidence_requirements=['原正式假设及独立计数回执'],
            required_deliveries=[dict(requirement_id=owner, kind='measurement', label='后续原表记录数',
                scope=dict(datasets=['original'], quantity='rows'))]))
        for key in ('plan_sha256', 'created_at', 'review_status', 'workflow_id'):
            plan.pop(key, None)
        plan['requirement_revision'] = loop.context.analysis_state.requirement_revision
        committed = commit_analysis_plan(plan)['plan']
        task = manager.get(original_task['id'])
        dependent, = [row for row in manager.list_active_for_scope(session_id=loop.session_id)
                      if row.get('step_id') == 'after_hypothesis_count']
        assert dependent['status'] in {'pending', 'in_progress'}
        assert dependent['required_evidence_step_ids'] == [task['step_id']]
        assert manager._task_delivery_projection(dependent) == {}  # No actual own count receipt.
        assert task['status'] == 'completed' and task['plan_sha256'] == committed['plan_sha256']
        before = manager._task_delivery_projection(task)
        assert all(key in before and before[key]['gap'] is None for key in task['required_delivery_ids'])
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
        from data_agent.agent.request_context import current_request_root
        root = current_request_root(state, loop.messages)
        assert root['id'] != original_owner and root['business_requirement_id'] == original_owner
        latest = next(row for row in reversed(state.tool_receipts)
                      if row['tool_name'] == 'describe_dataset' and row['arguments']['name'] == 'original')
        assert root['id'] in latest['requirement_ids']
        producer, = [step for step in state.analysis_plan['method_plan'] if step['step_id'] == latest['step_id']]
        assert set(producer['requirement_ids']) <= set(latest['requirement_ids'])
        task, = [row for row in manager.list_active_for_scope(session_id=loop.session_id)
                 if row.get('step_id') == 'formal_hypothesis']
        assert task['analysis_plan_id'] == state.analysis_plan['id'] == latest['plan_id']
        assert task['plan_sha256'] == state.analysis_plan['plan_sha256']
        assert any(step['step_id'] == task['step_id'] for step in state.analysis_plan['method_plan'])
        dependent_step, = [step for step in state.analysis_plan['method_plan']
                           if step['step_id'] == 'after_hypothesis_count']
        assert dependent_step['required_evidence_step_ids'] == [task['step_id']]
        dependent, = [row for row in manager.list_active_for_scope(session_id=loop.session_id)
                      if row.get('step_id') == dependent_step['step_id']]
        assert dependent['status'] in {'pending', 'in_progress'}
        assert latest['step_id'] != dependent_step['step_id'] and latest['arguments']['record_count'] is False
        assert not any(row.get('step_id') == dependent_step['step_id'] for row in state.tool_receipts)
        projection = manager._task_delivery_projection(task)
        assert task['required_delivery_ids'] and all(key in projection for key in task['required_delivery_ids'])
        assert all(projection[key]['gap'] is not None for key in task['required_delivery_ids'])
        task_reads.append(deepcopy(projection))
    reviewer.observe_host_review = before_review
    sdk = []
    loop.client, loop.auxiliary_llm_client = main, fixed_client(reviewer, sdk)
    with observe_review(reviewer):
        result = observed_turn(loop, prompt)
    from dataclasses import asdict
    (tmp_path / 'actual-continuation.json').write_text(
        json.dumps(asdict(result), ensure_ascii=False, indent=2, default=str), encoding='utf-8')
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
        plan['id'] = 'replacement_' + previous['id']
    for key in ('plan_sha256', 'created_at', 'review_status', 'workflow_id'):
        plan.pop(key, None)
    plan['requirement_revision'] = state.requirement_revision
    with use_agent_context(loop.context):
        if change == 'whole_step':
            from data_agent.agent.publication.contracts import ContractError
            fields = ('answer_requirements', 'requirement_revision', 'analysis_plan', 'analysis_spec', 'goal', 'stage')
            prior_state = {key: deepcopy(getattr(state, key)) for key in fields}
            prior_files = {path.relative_to(manager.dir): path.read_bytes() for path in manager.dir.rglob('*.json')}
            with pytest.raises(ContractError) as refused:
                commit_analysis_plan(deepcopy(plan))
            assert refused.value.code == 'workflow_completion_binding'
            assert {key: getattr(state, key) for key in fields} == prior_state
            assert {path.relative_to(manager.dir): path.read_bytes() for path in manager.dir.rglob('*.json')} == prior_files
            task, = [row for row in manager.list_active_for_scope(session_id=loop.session_id)
                     if row.get('step_id') == 'formal_hypothesis']
            assert task['status'] == 'completed'
            assert manager.update(task['id'], status='in_progress')['status'] == 'in_progress'
        current = commit_analysis_plan(plan)['plan']
        task, = [row for row in manager.list_active_for_scope(session_id=loop.session_id)
                 if row.get('step_id') == 'formal_hypothesis']
        projection = manager._task_delivery_projection(task)
    assert (current['id'] == previous['id']) is (change != 'formal_plan')
    assert (current['plan_sha256'] == previous['plan_sha256']) is (change == 'formal_plan')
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


def test_current_hypothesis_task_reads_distinct_same_business_requirement_actual_receipt(engine, tmp_path):
    """Registered execution/task-reader component, separate from normal SDK replay.

    The original AA really qualifies first. A real R2 plan and method receipt
    then change the current H inventory without removing its own current step.
    No receipt, binding, scope guard or review vote is patched.
    """
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.analysis_flow import commit_analysis_plan
    from tests.test_trusted_publication_semantics import execute
    loop, cfg, manager, original_task, answer, _, _ = _window_subject(engine, tmp_path)
    state = loop.context.analysis_state
    reference = deepcopy(state.accepted_answers[-1])
    path = cfg.sessions_resolved / loop.session_id / reference['path']
    original_bytes = path.read_bytes()
    owner = answer['source_snapshot']['hypotheses'][0]['business_requirement_id']
    with use_agent_context(loop.context):
        task = manager.get(original_task['id'])
        assert task['status'] == 'completed'
        assert manager.update(task['id'], status='in_progress')['status'] == 'in_progress'
    prompt = '继续原窗口命题的同一业务，另计算original全表amount均值；保留窗口与全表的区别。'
    r2, _ = _run_filter_actions(loop, prompt, [('continue_analysis', {})])
    assert r2['id'] != owner and r2['business_requirement_id'] == owner
    plan = deepcopy(state.analysis_plan)
    parameters = dict(name='original', record_count=False, sum_columns=['amount'])
    plan['method_plan'].append(dict(step_id='distinct_r2_mean', combination_mode='independent',
        goal=prompt, expected_output='original真实全表均值', dataset_inputs=['original'],
        method='describe_dataset', method_parameters=parameters,
        required_evidence_step_ids=[], evidence_requirements=['当前原来源与实际测量'],
        required_deliveries=[dict(requirement_id=r2['id'], kind='measurement', label='R2原全表均值',
            scope=dict(datasets=['original'], metrics=['amount'], quantity='mean'))]))
    for key in ('plan_sha256', 'created_at', 'review_status', 'workflow_id'):
        plan.pop(key, None)
    plan['requirement_revision'] = state.requirement_revision
    with use_agent_context(loop.context):
        committed = commit_analysis_plan(plan, dispatch_step_id='distinct_r2_mean')['plan']
        task = manager.get(original_task['id'])
        assert task['analysis_plan_id'] == committed['id'] and task['plan_sha256'] == committed['plan_sha256']
        assert any(step['step_id'] == task['step_id'] for step in committed['method_plan'])
        producer, = [step for step in committed['method_plan'] if step['step_id'] == 'distinct_r2_mean']
        assert producer['requirement_ids'] == [r2['id']]
        assert set(producer['requirement_ids']).isdisjoint(task['requirement_ids'])
        before = manager._task_delivery_projection(task)
        assert task['required_delivery_ids'] and all(key in before and before[key]['gap'] is None
                                                   for key in task['required_delivery_ids'])
        rid, result = execute(loop, 'describe_dataset', parameters)
        assert result['shape']['rows'] == 12
        assert next(field for field in result['field_statistics'] if field['name'] == 'amount')['stats']['mean'] == 20
        receipt, = [row for row in state.tool_receipts if row['id'] == rid]
        assert receipt['plan_id'] == committed['id'] and receipt['plan_sha256'] == committed['plan_sha256']
        assert receipt['step_id'] == producer['step_id'] and r2['id'] in receipt['requirement_ids']
        current = manager.get(task['id'])
        assert current['plan_sha256'] == state.analysis_plan['plan_sha256']
        after = manager._task_delivery_projection(current)
        assert all(key in after and after[key]['gap'] is not None for key in task['required_delivery_ids'])
    assert state.accepted_answers[-1] == reference
    assert read_answer(loop.session_id, reference) == answer and path.read_bytes() == original_bytes
