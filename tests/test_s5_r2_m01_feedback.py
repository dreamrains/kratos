"""Closed R2 failures at their existing owners; these are not natural acceptance."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from tests.test_trusted_publication_semantics import engine

FIXTURE = Path('tests/fixtures/s5rf02-m01')


def test_r2_q1_original_wrong_level_is_rejected_and_same_checks_at_owner_are_valid():
    import hashlib
    from data_agent.agent.publication.audit import AUDIT_REQUEST_SCHEMA, review_frame
    from tests.support.audit_return import admit_review, review_parts
    from data_agent.agent.publication.historical_audit import json_review_schema
    from data_agent.agent.publication.contracts import ContractError, encode
    from data_agent.llm.client import Response, ToolCall, bind_request_purpose, bind_request_frame
    from jsonschema import Draft7Validator
    from tests.support.audit_return import document, bind

    request_path, arguments_path = FIXTURE / 'q1-audit-request.json', FIXTURE / 'q1-audit-arguments.json'
    request_bytes, arguments_bytes = request_path.read_bytes(), arguments_path.read_bytes()
    assert hashlib.sha256(request_bytes).hexdigest() == 'd425acd428781c08936b07f7b6fafb1b1813056bae4657b6f8946699e846fdfa'
    assert hashlib.sha256(arguments_bytes).hexdigest() == '22febba92395c0f859327923c1cfcf9c68ca275216eff6f6ddb7aa4feaf225cc'
    frozen_request, original = json.loads(request_bytes), json.loads(arguments_bytes)
    frozen_original = deepcopy(original)
    assert frozen_request['schema'] == 'publication_audit_request.v5'
    historical = Response(tool_calls=[ToolCall('review', 'submit_review', deepcopy(original),
        raw_arguments=json.dumps(original, ensure_ascii=False))])
    with pytest.raises(ContractError) as old_request:
        admit_review(frozen_request, historical)
    assert old_request.value.code == 'audit_request_version'

    # Explicit current fixture author. The four original texts, question,
    # reasons and two original explanation obligations are retained verbatim.
    # This tests field ownership, not the semantic quality of the old verdict.
    request = deepcopy(frozen_request)
    request['schema'] = AUDIT_REQUEST_SCHEMA
    before_review = deepcopy(request)
    root = next(p for p in request['parts'] if p.get('request_root'))
    contents = [p for p in request['parts'] if p['kind'] == 'text']
    assert root['text'] == '什么是 p 值，如何正确解释？' and len(contents) == 4
    assert request['parts'] == frozen_request['parts'] and request['requirements'] == frozen_request['requirements']
    assert request['claims'] == frozen_request['claims'] == []
    frame=review_frame(request)
    with bind_request_purpose('publication_review'), bind_request_frame(frame):
        historical_current=Response(tool_calls=[ToolCall('review', 'submit_review', deepcopy(original),
            raw_arguments=json.dumps(original, ensure_ascii=False))])
    with pytest.raises(ContractError) as old_channel:
        admit_review(request, historical_current, expected_frame=frame)
    assert old_channel.value.code == 'typed_audit_required'

    def original_sources(selection):
        assert all(flag is True for flag in selection.values())
        return [frozen_request['reference_slots'][key] for key in selection]

    authored = []
    for part in contents:
        decision = deepcopy(original['decisions'][part['decision_slot']])
        decision['evidence_refs'] = original_sources(decision['evidence_refs'])
        authored.append(dict(decision, part_id=part['part_id'], professional_checks=[]))
    root_decision = deepcopy(original['coverage']['request'])
    root_decision['evidence_refs'] = original_sources(root_decision['evidence_refs'])
    checks = deepcopy(original['coverage']['obligation_checks'])
    assert len(checks) == 2 and all(c['kind'] == 'explanation' and c['outcome'] == 'satisfied' for c in checks)
    for check in checks:
        check['support_refs'] = original_sources(check['support_refs'])
    authored.append(dict(root_decision, part_id=root['part_id'], obligation_checks=checks))
    corrected = document(request, authored)
    schema = json_review_schema(request)
    Draft7Validator(schema).validate(corrected)
    assert all(check['source'] == {'start': 0, 'end': len(root['text'])}
               for check in corrected['coverage']['request']['obligation_checks'])
    assert [c['reason'] for c in corrected['coverage']['request']['obligation_checks']] == [
        c['reason'] for c in original['coverage']['obligation_checks']]

    # Reproduce the original wrong level on the newly authored current wire.
    # No production admission/helper repairs a received return.
    wrong_level = deepcopy(corrected)
    wrong_level['coverage']['obligation_checks'] = wrong_level['coverage']['request'].pop('obligation_checks')
    errors = list(Draft7Validator(schema).iter_errors(wrong_level))
    assert any(error.validator == 'required' and list(error.absolute_path) == ['coverage', 'request']
               and 'obligation_checks' in error.message for error in errors)
    calls = []
    def review(value):
        def once(actual):
            calls.append(deepcopy(actual))
            return bind(actual, value)
        return review_parts(request, once)

    decisions, status = review(wrong_level)
    assert status == 'incomplete'
    root_issue = decisions[root['part_id']]['issue']
    assert root_issue['code'] == 'audit_return_schema' and root_issue['phase'] == 'audit'
    assert 'obligation_checks' not in root_issue['submitted_decision']
    assert any(issue['code'] == 'audit_coverage_ref' and issue['path'] == ['coverage', 'obligation_checks']
               and issue['submitted_decision'] == wrong_level['coverage']['obligation_checks']
               for decision in decisions.values() for issue in decision.get('issues', []))
    # Count the same four original contents, not their internal unit aliases.
    assert sum(decisions[p['part_id']]['disposition'] == 'accept' for p in request['parts']) == 4
    for part in contents:
        assert ''.join(u['text'] for u in decisions[part['part_id']]['units']) == part['text']
    # Moving only the authored checks to their owner restores the sole oracle.
    moved = deepcopy(wrong_level)
    moved['coverage']['request']['obligation_checks'] = moved['coverage'].pop('obligation_checks')
    assert moved == corrected
    Draft7Validator(schema).validate(moved)
    decisions, status = review(moved)
    assert status == 'reviewed' and all(d['disposition'] == 'accept' for d in decisions.values())
    assert len(calls) == 2 and all(call == before_review for call in calls) and request == before_review
    for part in contents:
        assert ''.join(u['text'] for u in decisions[part['part_id']]['units']) == part['text']
    assert original == frozen_original and request_path.read_bytes() == request_bytes and arguments_path.read_bytes() == arguments_bytes


def test_synthesis_hidden_raw_view_does_not_claim_sources_are_absent(engine):
    from tests.test_s5_typed_terminal import _computed
    loop, _ = engine
    frame = _computed(loop)
    assert loop.context.workspace_scope.phase == 'synthesis'
    assert loop.context.workspace.list_datasets() == {}
    receipts = deepcopy(loop.context.analysis_state.tool_receipts)
    prompt = loop._get_system_prompt()
    assert '<no_data_recovery>' not in prompt
    assert json.loads(frame.view_json)['product_slots']
    assert loop.context.workspace.list_datasets() == {}
    assert loop.context.workspace.get('M01-sales') is None
    assert loop.context.analysis_state.tool_receipts == receipts


def test_real_empty_workspace_keeps_missing_data_recovery(engine):
    loop, _ = engine
    loop.context.workspace.remove('orders')
    loop._reset_turn_tracking()
    original = '请分析上传数据，当前还没有上传。'
    loop.messages.append({'role': 'user', 'content': original, 'request_id': 'missing-source'})
    loop._prepare_analysis_turn(original)
    # Preserve the existing explicit data-analysis/no-source prompt branch;
    # this intent object does not grant any tool or source permission.
    from data_agent.agent.intent import TurnIntent
    loop.context.turn_intent = TurnIntent('directed_analysis', 'clear', 'unknown', 'scope', 'guide_analysis')
    assert not loop.context.workspace.list_datasets()
    assert '<no_data_recovery>' in loop._get_system_prompt()


def test_r2_q4_real_period_products_keep_same_receipt_counts_in_workbench_and_reject_tamper(engine, tmp_path):
    import pandas as pd
    from tests.support.plan_inputs import comparison_goal_deliveries
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute
    from data_agent.agent.publication.products import current_results
    from data_agent.agent.publication.runtime import snapshot_for_turn
    loop, cfg = engine
    data = pd.read_csv(FIXTURE / 'M01-action.csv', parse_dates=['date'])
    loop.context.workspace.add('M01-action', data)
    metrics = ['amount', 'campaign_cost', 'net_contribution', 'orders']
    periods = ['2026-09-07~2026-09-13', '2026-09-14~2026-09-20']
    request(loop, '比较M01-action两个七日窗口的金额、活动成本、净贡献和订单数',
            comparison_goal_deliveries('M01-action', metrics, *periods))
    rid, result = execute(loop, 'compare_periods', {'name': 'M01-action', 'date_col': 'date',
        'metrics': ','.join(metrics), 'period_a': periods[0], 'period_b': periods[1]})
    assert result['period_a']['rows'] == result['period_b']['rows'] == 7
    assert result['period_a']['day_count'] == result['period_b']['day_count'] == 7
    assert {key: (value['period_a'], value['period_b']) for key, value in result['metrics'].items()} == {
        'amount': (700, 770), 'campaign_cost': (140, 175), 'net_contribution': (560, 595), 'orders': (70, 77)}
    snapshot_for_turn(loop)  # Persist the same verified sources used by cold product readers.
    groups = current_results(loop.context.analysis_state)
    group = next(g for g in groups if g['receipt_id'] == rid)
    assert group['status'] == 'ready'
    assert '前期：2026-09-07—2026-09-13（7天；7条）' in group['rendered_content']
    assert '后期：2026-09-14—2026-09-20（7天；7条）' in group['rendered_content']
    assert '未知天' not in group['rendered_content'] and '未知条' not in group['rendered_content']
    assert not loop.context.analysis_state.accepted_answers  # A product view is not task completion.
    (tmp_path / 'q4-workbench-product.json').write_text(json.dumps(group, ensure_ascii=False), 'utf-8')
    receipt = next(r for r in loop.context.analysis_state.tool_receipts if r['id'] == rid)
    path = cfg.sessions_resolved / loop.session_id / receipt['detail_ref']['path']
    path.write_bytes(path.read_bytes() + b' ')
    invalid = next(g for g in current_results(loop.context.analysis_state) if g['id'] == rid)
    assert invalid['status'] == 'unavailable' and invalid['rendered_content'] == ''


@pytest.mark.parametrize('streaming', [False, True])
def test_r2_q4_original_two_prose_responses_exhaust_existing_correction_without_publication(engine, streaming):
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import ONE_SHOT
    from tests.support.execution_authorization import FixedAuthorizationClient
    loop, _ = engine
    before = deepcopy(loop.context.analysis_state.tool_receipts)
    originals = [(FIXTURE / f'q4-call{n}-prose.txt').read_text('utf-8') for n in [18, 19]]
    seen = []

    def transport(**kwargs):
        assert len(seen) < 2, 'No third attempt or audit is allowed.'
        seen.append(kwargs)
        names = {t['function']['name'] for t in kwargs['tools']}
        assert 'submit_answer' in names and 'submit_review' not in names
        assert kwargs['num_retries'] == 0
        prose = originals[len(seen) - 1]
        if not kwargs.get('stream'):
            return NS(choices=[NS(message=NS(content=prose, tool_calls=[]), finish_reason='stop')])
        return iter([NS(choices=[NS(delta=NS(content=prose, tool_calls=None), finish_reason=None)]),
                     NS(choices=[NS(delta=NS(content=None, tool_calls=None), finish_reason='stop')])])

    loop.client = LLMClient(model_id='private/r2-terminal-replay', max_tokens=65536,
                            transport=transport, request_policy=ONE_SHOT)
    loop.auxiliary_llm_client = FixedAuthorizationClient(permitted='none')
    # Only the terminal owner is exercised here; no q4 computation or permission
    # success is inferred from replaying prose in this isolated request.
    prompt = '解释这些已完成计算的限制，不执行新计算。'
    if streaming:
        events = list(loop.stream_turn(prompt))
        assert any(e['type'] == 'error' and e.get('code') == 'typed_terminal_required' for e in events)
        assert not any(e['type'] == 'text_delta' for e in events)
    else:
        result = loop.run_turn_structured(prompt)
        assert originals[-1] not in result.content
    assert len(seen) == 2 and loop._turn_finalization_recovery_used
    correction = [m for m in seen[1]['messages'] if m['role'] == 'system'
                  and 'typed_terminal_required' in (m.get('content') or '')]
    assert len(correction) == 1 and json.loads(correction[0]['content'])['recovery_remaining'] == 0
    assert not loop.context.analysis_state.accepted_answers
    assert loop.context.analysis_state.tool_receipts == before
