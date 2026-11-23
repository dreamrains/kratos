"""Approved F successors: keep each original allowed-slot drift stimulus."""
from copy import deepcopy
from dataclasses import asdict
from functools import wraps
import hashlib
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
    actual_chat = author.chat

    def chat(messages, system='', tools=None, **kwargs):
        response = actual_chat(messages, system=system, tools=tools, **kwargs)
        if response.tool_calls and response.tool_calls[0].name == 'describe_dataset':
            # The same event boundary as the original test: mutate only AFTER
            # the actual main response, never grant permission in this callback.
            assert not observations
            frame = response.request_frame
            assert frame is not None and loop._active_request_frame is frame
            sent = [deepcopy(t.get('function', t)) for t in tools]
            assert json.loads(frame.tools_json) == sent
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
            for key, raw in originals.items():
                assert 'sha256:' + hashlib.sha256(raw).hexdigest() == permission[key]['sha256']
                assert json.loads(frame.permission_json)[key] == permission[key]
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
                # Keep the exact old **kwargs stimulus. Its new signature also
                # removes the host-inferred additionalProperties=False field.
                expected = deepcopy(definition)
                expected['parameters'] = declared_parameters
                assert tool.func is not before_func and tool.to_llm_schema() == expected
                assert definition['parameters'] == dict(declared_parameters, additionalProperties=False)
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
        return response

    monkeypatch.setattr(author, 'chat', chat)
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
    (session / 'c14-f-witness.json').write_text(json.dumps(proof, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
