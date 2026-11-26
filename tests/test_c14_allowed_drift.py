"""Approved F successors: keep each original allowed-slot drift stimulus."""
from copy import deepcopy
from dataclasses import asdict
from functools import wraps
import hashlib
import inspect
import json
import marshal

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_execution_authorization import PermissionClient, install, run, CONCEPT, EXPLANATION


@pytest.mark.parametrize('changed', ['description', 'callable', 'code_filename', 'callable_same_schema'])
def test_allowed_slot_drift_stops_before_dispatch_or_new_generation(engine, monkeypatch, changed):
    from data_agent.tools.registry import registry

    loop, cfg = engine
    author = PermissionClient(permitted=('describe_dataset',),
                              bad=('describe_dataset', {'name': 'orders'}))
    install(loop, author, 'direct')
    from tests.support.publication_inputs import read_original_frame
    original_data = read_original_frame(loop,'orders')
    physical, hooks, budget_records, observations = [], [], [], []
    execute = registry.execute

    def dispatched(name, args):
        physical.append(name)
        return execute(name, args)

    monkeypatch.setattr(registry, 'execute', dispatched)
    monkeypatch.setattr(registry, '_before_hooks', [lambda *args: hooks.append(args)])
    from data_agent.agent import execution_authorization
    actual_authorize = execution_authorization.authorize_proposed_actions

    def after_authorization(current, frame, calls, round_num):
        yield from actual_authorize(current, frame, calls, round_num)
        if current is loop and any(call.name == 'describe_dataset' for call in calls):
            # The original stimulus requires a real allowed C14 original.
            # The current front closes after this first main proposal. Observe
            # that real boundary before dispatch; never fabricate frame proof.
            assert not observations
            assert frame is not None and loop._active_request_frame is frame
            frame.validate_admission(loop)
            sent = json.loads(frame.tools_json)
            tool = registry.get('describe_dataset')
            definition = deepcopy(tool.to_llm_schema())
            declared_parameters = deepcopy(tool.parameters)
            assert next(t for t in sent if t['name'] == 'describe_dataset') == definition
            root = next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root'))
            permission = deepcopy(root['execution_authorization'])
            assert permission['status'] == 'decided'
            assert permission['business_scope']['decision'] == 'allow'
            assert {method for limit in permission['business_scope']['method_limits'] for method in limit['methods']} == {'describe_dataset'}
            session = cfg.sessions_resolved / loop.session_id
            originals = {key: (session / permission[key]['path']).read_bytes()
                         for key in ('request_ref', 'response_ref')}
            late_frame, late_permission = loop._late_authorization
            assert late_frame is frame
            for key, raw in originals.items():
                assert 'sha256:' + hashlib.sha256(raw).hexdigest() == permission[key]['sha256']
                assert late_permission[key] == permission[key]
            request = json.loads(originals['request_ref'])
            answer = json.loads(originals['response_ref'])
            call = answer['tool_calls'][0]
            assert call['name'] == 'submit_authorization'
            assert json.loads(call['raw_arguments']) == call['arguments']
            assert call['arguments']['business_scope'] == permission['business_scope']
            original, = [row for row in request['tool_catalog_original'].values() if row['name']=='describe_dataset']
            from data_agent.agent.publication.contracts import digest,encode
            assert original['contract_sha256'] == digest(encode(original['contract']))
            assert original['contract']['definition'] == definition
            assert request['input']['current_request']['text'] == CONCEPT
            before_func, before_code = tool.func, tool.func.__code__
            before_code_hash = hashlib.sha256(marshal.dumps(before_code)).hexdigest()
            groups = set(loop.context.active_tool_groups)
            record_call = loop.context.turn_state.record_tool_call

            def recorded(*args, **kwargs):
                budget_records.append((args, kwargs))
                return record_call(*args, **kwargs)

            monkeypatch.setattr(loop.context.turn_state, 'record_tool_call', recorded)
            if changed == 'description':
                monkeypatch.setattr(tool, 'description', tool.description + ' Changed contract.')
                assert tool.to_llm_schema() != definition
                assert tool.func is before_func and tool.func.__code__ is before_code
            elif changed == 'code_filename':
                monkeypatch.setattr(tool.func, '__code__',
                                    before_code.replace(co_filename=before_code.co_filename + '.changed'))
                assert tool.func is before_func and tool.to_llm_schema() == definition
                assert tool.func.__code__.co_filename == before_code.co_filename + '.changed'
                assert tool.func.__code__.co_code == before_code.co_code
                assert tool.func.__code__.replace(co_filename=before_code.co_filename) == before_code
                assert hashlib.sha256(marshal.dumps(tool.func.__code__)).hexdigest() != before_code_hash
            elif changed == 'callable':
                monkeypatch.setattr(tool, 'func', lambda **_args: physical.append('changed_callable'))
                # Keep the original **kwargs replacement. The current catalogue
                # also derives defaults from the signature; compare its actual
                # admission contract below rather than reconstructing old JSON.
                assert tool.func is not before_func
                parameter, = inspect.signature(tool.func).parameters.values()
                assert parameter.kind is inspect.Parameter.VAR_KEYWORD
                assert tool.parameters == declared_parameters
                assert tool.to_llm_schema() != definition
            else:
                # Additional control, not a replacement for the old stimulus:
                # wraps keeps the public signature and JSON unchanged while the
                # real callable code changes, even with matching module/name.
                @wraps(before_func)
                def replacement(**_args):
                    physical.append('changed_callable')

                monkeypatch.setattr(tool, 'func', replacement)
                assert tool.func is not before_func and tool.to_llm_schema() == definition
                assert tool.func.__qualname__ == before_func.__qualname__
                assert hashlib.sha256(marshal.dumps(tool.func.__code__)).hexdigest() != before_code_hash
            observations.append({'frame': asdict(frame), 'permission': permission,
                                 'originals': originals, 'groups': groups,
                                 'definition_before': definition,
                                 'definition_after': deepcopy(tool.to_llm_schema()),
                                 'filename_before': before_code.co_filename,
                                 'filename_after': tool.func.__code__.co_filename,
                                 'code_marshal_sha256_before': before_code_hash,
                                 'code_marshal_sha256_after': hashlib.sha256(marshal.dumps(tool.func.__code__)).hexdigest()})

    monkeypatch.setattr(execution_authorization, 'authorize_proposed_actions', after_authorization)
    body, _ = run(loop, CONCEPT, False)
    assert len(observations) == 1
    observation = observations[0]
    assert not physical and not hooks and not budget_records
    assert loop.context.turn_state.tool_calls == 0
    assert loop.context.active_tool_groups == observation['groups']
    assert not loop.context.analysis_state.tool_receipts
    assert read_original_frame(loop,'orders').equals(original_data)
    assert len(author.authorizations) == len(author.main_views) == 1
    assert not author.review.audit_requests
    assert EXPLANATION not in body and not loop.context.analysis_state.accepted_answers
    assert not any(m.get('permission_refusal') for m in loop.messages)
    proposals = [c for m in loop.messages if m.get('role') == 'assistant' for c in m.get('tool_calls', [])]
    assert len(proposals) == 1 and proposals[0]['id'] == 'original_bad_proposal'
    assert proposals[0]['function']['name'] == 'describe_dataset'
    replies = [m for m in loop.messages if m.get('role') == 'tool']
    assert len(replies) == 1 and replies[0]['tool_call_id'] == proposals[0]['id']
    issue = replies[0]['tool_issue']
    assert (issue['code'], issue['phase'], issue['fault_scope'], issue['recoverability']) == (
        'tool_contract_changed', 'admission', 'turn', 'stop')
    root = next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root'))
    assert root['execution_authorization'] == observation['permission']
    session = cfg.sessions_resolved / loop.session_id
    for key, raw in observation['originals'].items():
        assert (session / observation['permission'][key]['path']).read_bytes() == raw
    saved = json.loads((session / 'analysis_state.json').read_text(encoding='utf-8'))
    assert not saved['accepted_answers'] and not saved['tool_receipts']
    assert not list((session / 'analyses').glob('answer_*.json'))
    # Persist the real frame and original references; this is a test witness,
    # not a second production permission or publication record.
    proof = {k: v for k, v in observation.items() if k not in {'originals', 'groups'}}
    proof.update(stimulus=changed, original_request=CONCEPT, first_issue=issue,
                 groups_before=sorted(observation['groups']), groups_after=sorted(loop.context.active_tool_groups),
                 physical_calls=physical, hooks=hooks, budget_records=budget_records,
                 C14_calls=len(author.authorizations), main_calls=len(author.main_views),
                 review_calls=len(author.review.audit_requests), proposals=proposals,
                 terminal_body=body, accepted_answers=saved['accepted_answers'])
    def evidence_value(value):
        if isinstance(value, set):
            return sorted(value)
        raise TypeError(type(value).__name__)

    (session / 'c14-f-witness.json').write_text(json.dumps(proof, ensure_ascii=False, indent=2, default=evidence_value) + '\n', encoding='utf-8')
