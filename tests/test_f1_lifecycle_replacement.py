"""F1 targeted lifecycle replacement; native computation, no Provider calls.

The full first answer and exact cold rewrite retain all seven public tables.
Versioned per-product native consumers carry the changed profile matrix; this
same-session lifecycle retains income replacement and all historical bytes.
"""
from tests.support.rendered_text import span_text
from tests.support.rewrite_author import rewrite_response
import json
import pandas as pd
import pytest
from data_agent.tools.registry import registry
from tests.test_trusted_publication_semantics import engine
from tests.support.slice3_original_inputs import (
    _f1_card_case, _native_accounting_actions, _native_payment_profile_actions,
)

def test_f1_native_full_answer_cold_rewrite_and_short_accounting_replacement(engine,tmp_path,monkeypatch):
    return _f1_native_lifecycle(engine,tmp_path,monkeypatch)


def _f1_native_lifecycle(engine,tmp_path,monkeypatch):
    """One original-scenario chain per family; fixed proposals do not sign natural semantics."""
    import io, hashlib, math
    from copy import deepcopy
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import encode
    from data_agent.llm.client import Response, ToolCall, StreamTextDelta, StreamComplete
    from data_agent.agent.context import use_agent_context
    from data_agent.tools.report import export_assistant_reply
    from scripts.testing.run_p7_browser_rehearsal import _write_fixtures, P4_REQUESTS, P4_CARD_METRICS, ScriptedClient
    _, cfg = engine
    _, names, frames, code, specs = _f1_card_case(cfg, 'coupon')
    specs = specs[:len(P4_CARD_METRICS)]
    original = P4_REQUESTS['INTENT-04'][0]
    content = '加载附件，' + '和'.join(('将其命名为' + n for n in names)) + '；' + original + '；本次全期仅限已提供记录，成本明确为coupon_cost。'
    tools = []
    replace_name = 'card_after'
    method_text = P4_REQUESTS['INTENT-04'][2]
    from tests.support.native_publication_cases import card_method_part
    def method_part():
        return card_method_part(method_text)
    from tests.support.publication_runtime import _NativeProductModel, is_publication_review

    class Model:

        def __init__(self):
            self.phase = 'initial'
            self.content = content
            self.authored_originals={content}
            self.tickets = {}
            self.step = 0
            self.calls = []
            self.proposals = []
            self.audits = []
            self.original_id = None
            self.delegate = None
            self.delegate_phase = None
            self.products = {}
            self.summaries = {}
            self.offers = []
            self.proof_selections = []
            self.proof_challenges = []

        def _card_public_proofs(self, request):
            phase = 'initial' if self.phase == 'followup' else self.phase
            products = self.products[phase]
            total = 100 if phase == 'initial' else 110
            selectors = {'money': self.summaries[phase]}
            if phase == 'initial':
                selectors.update({'repeat': products['repeat'], 'preference': products['preference'],
                    'frequency': products['frequency'], 'payment': products['payment_summary'],
                    'daily': products['day_mean'], 'bands': products['bands']})
            expected = {'money': [{'all_group': 1, 'amount_sum': total, 'card_amount_sum': 30, 'coupon_cost_sum': 6, '最终收益': total + 24}], 'repeat': [{'all_group': 1, 'repeat_flag_mean': 2 / 3, 'repeat_flag_size': 3, 'repeat_flag_sum': 2}], 'preference': [{'category': 'A', 'amount_sum': 50 if phase == 'initial' else 60}, {'category': 'B', 'amount_sum': 50}], 'frequency': [{'user_id': 'u1', 'order_id_size': 2}, {'user_id': 'u2', 'order_id_size': 1}, {'user_id': 'u3', 'order_id_size': 2}], 'payment': [{'amount_mean': total / 5, 'amount_sum': total, 'profile_group': 1, 'user_id_nunique': 3, '人均付费金额': total / 3}], 'daily': [{'all_group': 1, 'amount_mean': total / 3}], 'bands': [{'all_group': 1, 'high_band_sum': 3 if phase == 'initial' else 4, 'low_band_sum': 2 if phase == 'initial' else 1}]}
            businesses = [r['business_context'] for r in request['requirements'] if r.get('business_context')]
            assert businesses and len({b['owner_id'] for b in businesses}) == 1, 'p6_card_proof_business'
            for business in businesses:
                sources = business['source_data_identities']
                assert set(sources) == set(names), 'p6_card_proof_sources'
                for identity in sources.values():
                    assert isinstance(identity['version_id'], str) and identity['version_id'], 'p6_card_proof_source_version'
                    origin, = identity['source_origins']
                    assert origin['kind'] == 'uploaded_file' and origin['session_id'] == sid, 'p6_card_proof_source_owner'
            found = {}
            for label, dataset in selectors.items():
                matches = [c for c in request['claims'] if c['target'].get('tool') == 'preview_data' and c['target'].get('dataset') == dataset and (c['target'].get('deliverable') is True) and (c['target'].get('business_product') == {'kind': 'table', 'metrics': [], 'parameters': {'preview_n': 1 if label == 'money' else 50, 'preview_output': 'data'}, 'quantity': 'value'})]
                assert len(matches) == 1, 'p6_card_proof_unique:' + label
                current = matches[0]
                assert current['scope']['dataset'] == dataset, 'p6_card_proof_scope:' + label
                assert current['target']['parameters'] == {'name': dataset, 'n': 1 if label == 'money' else 50}, 'p6_card_proof_parameters:' + label
                assert not current['target'].get('completion_gap'), 'p6_card_proof_gap:' + label
                rows = current['value']
                if label in {'preference', 'frequency'}:
                    key = 'category' if label == 'preference' else 'user_id'
                    indexed = {r[key]: r for r in rows}
                    assert len(indexed) == len(rows) == len(expected[label]), 'p6_card_proof_value:' + label
                    assert indexed == {r[key]: r for r in expected[label]}, 'p6_card_proof_value:' + label
                else:
                    assert rows == expected[label], 'p6_card_proof_value:' + label
                assert all((type(value) is not bool for row in rows for value in row.values())), 'p6_card_proof_typed_value:' + label
                found[label] = current['id']
            before = [c for c in request['claims'] if c['target'].get('tool') == 'describe_dataset' and c['target'].get('dataset') == names[2] and (c['target'].get('statistic') == 'rows')]
            assert before and all((c['value'] == 3 and type(c['value']) is not bool and (c['scope']['dataset'] == names[2]) and (c['target']['parameters'] == {'name': names[2], 'record_count': True, 'sum_columns': []}) for c in before)), 'p6_card_proof_before'
            return (found, [c['id'] for c in before])

        def observe_host_review(self, request):
            self.audits.append(deepcopy(request))
            from data_agent.agent.publication.review_sources import review_evidence_refs
            core, before = self._card_public_proofs(request)
            original_parts = [('knowledge', method_text), ('limitation', '付费ARPU缺少全体有效用户分母，保持未知；连续付费前后次数不证明刺激效果，对照及因果仍未完成。')]
            texts = [p for p in request['parts'] if p.get('kind') == 'text']
            assert [(p['purpose'], p['text']) for p in texts] == original_parts, 'p6_card_proof_original_open_parts'
            proofs = list(core.values()) + before
            # Assertions observe actual host bindings; no proof selection is
            # delegated to, or added to the response of, the semantic author.
            for part in request['parts']:
                allowed=set(review_evidence_refs(request,part))
                selected=[ref for ref in proofs if ref in allowed]
                if part['kind']=='text':
                    assert set(core.values())<=allowed and set(before)<=allowed,'p6_card_proof_text_complete'
                if selected:
                    assert len(selected)<=128,'p6_card_proof_selected_bound'
                    self.proof_selections.append(dict(phase=self.phase,part_id=part['part_id'],kind=part['kind'],
                        seven_complete_tables=core,before_record_proofs=before,selected_refs=selected))
            original = next((c for c in request['claims'] if c['id'] == core['money']))
            for fault, guard in [('missing', 'unique'), ('duplicate', 'unique'), ('value', 'value'), ('parameters', 'parameters'), ('scope', 'scope')]:
                altered = deepcopy(request)
                row = next((c for c in altered['claims'] if c['id'] == original['id']))
                if fault == 'missing':
                    altered['claims'].remove(row)
                elif fault == 'duplicate':
                    altered['claims'].append(dict(deepcopy(row), id=row['id'] + '_duplicate'))
                elif fault == 'value':
                    row['value'][0]['最终收益'] += 1
                elif fault == 'parameters':
                    row['target']['parameters']['n'] = 50
                else:
                    row['scope']['dataset'] = 'foreign_scope'
                try:
                    self._card_public_proofs(altered)
                except AssertionError as error:
                    actual_guard = str(error).splitlines()[0]
                    assert actual_guard == 'p6_card_proof_' + guard + ':money', (fault, str(error))
                    self.proof_challenges.append(dict(phase=self.phase, fault=fault, guard=actual_guard, assertion_detail=str(error)))
                else:
                    raise AssertionError('Invalid public proof was accepted: ' + fault)

        def chat(self, messages, system='', **kw):
            self.authored_originals.add(self.content)
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request, authorization_response
            if is_authorization_request(kw.get('tools')):
                request = json.loads(messages[-1]['content'])
                assert request['current_request']['text'] == self.content
                self.authorization_requests = getattr(self, 'authorization_requests', []) + [deepcopy(request)]
                return authorization_response(request, permitted='none' if self.phase == 'followup' else 'all',
                    answer_id=self.original_id if self.phase=='followup' else None)
            if self.phase == 'followup':
                if is_publication_review(system):
                    self.delegate.expected_root_kind = 'presentation'
                    self.delegate.review_originals.update(self.authored_originals)
                    before = len(self.delegate.audit_requests)
                    response = self.delegate.chat(messages, system=system, **kw)
                    return response
                view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
                slot = next((k for k, v in view['answer_slots'].items() if v == self.original_id))
                content = [{'purpose': 'knowledge', 'text': method_text}, {'purpose': 'limitation', 'text': '付费ARPU缺少全体有效用户分母，保持未知；连续付费前后次数不证明刺激效果，对照及因果仍未完成。'}]
                from tests.support.rewrite_author import supplied_material
                material=supplied_material(view,messages,slot)
                assert material['answer_id']==self.original_id and all(part['text'] in material['body'] for part in content)
                baseline,=[b for b in view['reusable_answers'] if b['answer_id']==material['answer_id']]
                self.followup_content_witness = dict(source_answer=slot, answer_id=material['answer_id'], public_content_sha256=baseline['content_sha256'], selected_content=deepcopy(content))
                return rewrite_response(view, source_answer=slot, audience='analyst', scope='turn', content=[method_part(),content[1]], call_id='p6_exact_rewrite_' + str(len(messages)))
            if self.delegate_phase != self.phase:
                copies = []
                calculation_names = list(names)
                if self.phase == 'changed':
                    for index in (0, 1, 3):
                        source = names[index]
                        target = 'p6_changed_source_' + source
                        copies.append(('transform_data', {'name': source, 'operation': 'select', 'columns': [str(c) for c in frames[index].columns], 'save_as': target}))
                        calculation_names[index] = target
                accounting, summary = _native_accounting_actions(calculation_names, ['coupon_cost'], 'p6_' + self.phase)
                profile, products = (_native_payment_profile_actions(calculation_names, 'p6_' + self.phase)
                    if self.phase == 'initial' else
                    ([('describe_dataset', {'name': names[2], 'record_count': True, 'sum_columns': []})], {}))
                self.products[self.phase] = products
                self.summaries[self.phase] = summary
                actions = accounting + profile
                terminal = [method_part(), {'purpose': 'limitation', 'text': '付费ARPU缺少全体有效用户分母，保持未知；连续付费前后次数不证明刺激效果，对照及因果仍未完成。'}]
                if self.phase == 'changed':
                    current_view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                    source=_NativeProductModel.current_upload_source(current_view,self.tickets[replace_name])
                    actions = [('reload_data',{'source':source,'name':replace_name}),
                        ('replace_current_analysis_source', {'data': replace_name, 'replacement': replace_name})] + copies + actions
                self.delegate = _NativeProductModel(self.content, None, actions[-1][0], actions[-1][1], [], actions[:-1],  expected_result_available=False, terminal_content=terminal, batch_actions=True, reload_targets=[replace_name] if self.phase == 'changed' else [])
                self.delegate.review_texts.add(method_text)
                self.delegate.review_originals.update(self.authored_originals)
                self.delegate.tickets = {} if self.phase=='changed' else dict(self.tickets)
                self.delegate_phase = self.phase
                self.proposals.append({'phase': self.phase, 'actions': deepcopy(actions), 'original_request': self.content})
            audit_before = len(self.delegate.audit_requests)
            calls_before = len(self.delegate.calls)
            response = self.delegate.chat(messages, system=system, **kw)
            offered = {(t['function'] if 'function' in t else t)['name'] for t in kw.get('tools') or []}
            proposed = [dict(id=call.id, name=call.name, arguments=deepcopy(call.arguments)) for call in response.tool_calls or []]
            assert all((call['name'] in offered for call in proposed if call['name'] != 'submit_answer'))
            self.offers.append(dict(phase=self.phase, offered=sorted(offered), proposed=proposed))
            self.calls.extend(({'phase': self.phase, 'name': name} for name in self.delegate.calls[calls_before:]))
            return response

        def chat_once(self, messages, system='', response_format=None, **kw):
            assert is_publication_review(system) and response_format == {'type': 'json_object'}
            return self.chat(messages, system=system, **kw)

        def stream_chat_structured(self, *args, **kw):
            response = self.chat(*args, **kw)
            if response.text:
                yield StreamTextDelta(response.text)
            yield StreamComplete(response)
    model = Model()
    factory = lambda: AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    sid = 'original_p6_full_' + 'F1'
    root = cfg.sessions_resolved / sid
    captures = []
    old_files = {}
    old_refs = []
    copy_observations = []
    copy_inputs = {}
    from data_agent.agent.loop import AgentLoop
    import data_agent.agent.loop as loop_module
    original_detail=loop_module._provider_failure_detail
    def observed_exception(exc,limit=300):
        import traceback
        detail=original_detail(exc,limit)
        trace=[{'file':f.filename,'function':f.name,'line':f.lineno} for f in traceback.extract_tb(exc.__traceback__)]
        with (tmp_path/'actual-admission-exceptions.jsonl').open('a',encoding='utf-8') as output:
            output.write(json.dumps({'sanitized_detail':detail,'frames':trace},ensure_ascii=False)+'\n')
        return detail
    monkeypatch.setattr(loop_module,'_provider_failure_detail',observed_exception)
    from data_agent.agent.context import get_current_context
    original_execute = registry.execute

    def observe_execute(name, params):
        result = original_execute(name, params)
        context = get_current_context()
        if context is not None and context.session_id == sid and (name == 'transform_data') and (params.get('operation') == 'select') and str(params.get('save_as', '')).startswith('p6_changed_source_') and (not result.is_error):
            assert context.workspace_scope.phase == 'execution'
            source = params['name']
            target = params['save_as']
            parent = context.workspace.get(source)
            assert context.workspace.get(target) is None  # No successful receipt grants this new child yet.
            from tests.support.publication_inputs import read_original_frame
            child = read_original_frame(context,target)
            assert parent is not None and child is not None
            assert parent.equals(child) and list(parent.columns) == list(child.columns)
            assert [str(d) for d in parent.dtypes] == [str(d) for d in child.dtypes]
            parent_id = context.workspace._publication_data_identity(source)
            child_id = context.workspace._publication_data_identity(target)
            assert child_id['parent_version_ids'] == [parent_id['version_id']]
            assert child_id['source_fingerprint'] == parent_id['fingerprint']
            assert child_id['source_origins'] == parent_id['source_origins']
            assert target not in copy_inputs
            copy_inputs[target] = dict(arguments=deepcopy(params), parent_identity=deepcopy(parent_id), child_identity=deepcopy(child_id), parent=json.loads(parent.to_json(orient='split', date_format='iso', double_precision=15)), child=json.loads(child.to_json(orient='split', date_format='iso', double_precision=15)), dtypes=[str(d) for d in parent.dtypes], phase=context.workspace_scope.phase, allowed_datasets=sorted(context.workspace_scope.allowed_datasets), parent_facade_read=True,child_independent_original_read=True,child_facade_read_before_receipt=False)
        return result
    monkeypatch.setattr(registry, 'execute', observe_execute)
    original_record = AgentLoop._record_turn_tool_result

    def observe_copy(self, tool_name, tool_msg_content, tool_args=None, tool_call_id='', structured_data=None, *, execution_binding=None):
        receipt_id = original_record(self, tool_name, tool_msg_content, tool_args, tool_call_id, structured_data, execution_binding=execution_binding)
        args = tool_args or {}
        if self.session_id == sid and receipt_id and (tool_name == 'transform_data') and (args.get('operation') == 'select') and str(args.get('save_as', '')).startswith('p6_changed_source_'):
            target = args['save_as']
            source = args['name']
            assert target in copy_inputs
            item = deepcopy(copy_inputs.pop(target))
            item['receipt_id'] = receipt_id
            receipt = next((r for r in self.context.analysis_state.tool_receipts if r['id'] == receipt_id))
            assert receipt['arguments'] == item['arguments'] == args
            assert receipt['data_identities'][source] == item['parent_identity']
            from data_agent.agent.operation_effects import resolve_operation_effect
            effect=resolve_operation_effect(session_id=self.session_id,receipt_id=receipt_id)
            assert effect['object']['name']==target and effect['object']['identity']==item['child_identity']
            assert self.context.workspace._publication_data_identity(source) == item['parent_identity']
            assert self.context.workspace._publication_data_identity(target) == item['child_identity']
            copy_observations.append(item)
            with (tmp_path / 'p6-copy-equivalence.jsonl').open('a', encoding='utf-8') as handle:
                handle.write(json.dumps(item, ensure_ascii=False) + '\n')
        return receipt_id
    monkeypatch.setattr(AgentLoop, '_record_turn_tool_result', observe_copy)

    def events(response):
        return [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]

    def verify(http, rows, phase):
        ends = [v for k, v in rows if k == 'turn_end']
        saved = load_session(sid)
        owner = next((m for m in reversed(saved['messages']) if m.get('answer_ref')), None)
        answer = read_answer(sid, owner['answer_ref']) if owner else None
        capture = dict(phase=phase, events=rows, saved=saved, answer=answer, calls=deepcopy(model.calls))
        prior_audits = sum((len(c.get('publication_audits', [])) for c in captures))
        capture['publication_audits'] = deepcopy(model.audits[prior_audits:])
        capture['public_proof_selections'] = deepcopy([r for r in model.proof_selections if r['phase'] == phase])
        capture['proof_selector_challenges'] = deepcopy([r for r in model.proof_challenges if r['phase'] == phase])
        if phase == 'followup' and True:
            capture['public_followup_content'] = deepcopy(model.followup_content_witness)
        captures.append(capture)
        (tmp_path / 'p6-full-progress.json').write_text(json.dumps(dict(family='F1', original_prompt=original, proposals=model.proposals, captures=captures, Provider=0), ensure_ascii=False, indent=2), encoding='utf-8')
        assert len(ends) == 1 and ends[0]['status'] == 'completed' and answer, rows
        assert not any((k == 'confirmation_required' for k, v in rows))
        assert answer['body'] == owner['content'] == ends[0]['reply_content'] == ''.join((v['text'] for k, v in rows if k == 'text_delta'))
        assert len(capture['publication_audits']) == 1, 'Original one-review contract, including empty-text rewrites.'
        assert len(capture['proof_selector_challenges']) == 5
        assert {r['fault'] for r in capture['proof_selector_challenges']} == {'missing', 'duplicate', 'value', 'parameters', 'scope'}
        assert capture['public_proof_selections']
        assert all((len(r['seven_complete_tables']) == (1 if phase == 'changed' else 7) and r['before_record_proofs'] and (len(r['selected_refs']) <= 128) for r in capture['public_proof_selections']))
        assert all((len(r['selected_refs']) < 128 for r in capture['public_proof_selections']))
        if phase == 'followup' and True:
            expected_parts = capture['public_followup_content']['selected_content']
            request = capture['publication_audits'][0]
            actual_parts = [p for p in request['parts'] if p.get('kind') == 'text']
            assert [(p['purpose'], p['text']) for p in actual_parts] == [(p['purpose'], p['text']) for p in expected_parts]
            retained = [t for t in answer['render_trace'] if t['kind'] == 'text' and t['disposition'] == 'accepted']
            assert [(t['purpose'], span_text(answer, t)) for t in retained] == [(p['purpose'], p['text']) for p in expected_parts]
            assert all((t['semantic_reviewed'] for t in retained))
            assert all((answer['body'].count(p['text']) == 1 for p in expected_parts))
        from data_agent.agent.execution_control import _META_TOOLS
        actual_turn = app.config['agent_manager'].get(sid).context.turn_state
        counted = [v for k, v in rows if k == 'tool_call' and v['name'] not in _META_TOOLS]
        budget_witness = dict(phase=phase, profile=actual_turn.budget.profile, max_tool_calls=actual_turn.budget.max_tool_calls, tool_calls=actual_turn.tool_calls, actual_counted_tool_events=len(counted), tool_names=[v['name'] for v in counted])
        capture['actual_budget'] = budget_witness
        with (tmp_path / 'p6-actual-budget.jsonl').open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(budget_witness, ensure_ascii=False) + '\n')
        assert actual_turn.budget.profile == 'analysis' and actual_turn.budget.max_tool_calls == 130
        assert actual_turn.tool_calls == len(counted) and actual_turn.tool_calls <= actual_turn.budget.max_tool_calls
        capture['refresh'] = http.get('/api/sessions/' + sid).get_json()
        assert any((m.get('answer_ref') == owner['answer_ref'] and m['content'] == answer['body'] for m in capture['refresh']['messages']))
        for path, raw in old_files.items():
            assert (root / path).read_bytes() == raw
        old_files[owner['answer_ref']['path']] = (root / owner['answer_ref']['path']).read_bytes()
        old_refs.append(owner)
        return (answer, owner)
    app.config['agent_manager'] = factory()
    input_sha = {}
    from tests.support.review_observation import observe_review
    with observe_review(model),app.test_client() as http:
        for n, f in zip(names, frames):
            raw = f.to_csv(index=False).encode()
            ticket = http.post('/api/upload', data=dict(file=(io.BytesIO(raw), n + '.csv')), content_type='multipart/form-data').get_json()
            assert ticket['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
            model.tickets[n] = ticket
            input_sha[n] = ticket['sha256']
        first, owner = verify(http, events(http.post('/api/chat', json=dict(session_id=sid, message=content, uploads=list(model.tickets.values())))), 'initial')
    model.original_id = first['answer_id']
    before_calls = deepcopy(model.calls)
    model.phase = 'followup'
    model.tickets = {}
    model.content = '继续展示原答案' + first['answer_id'] + '的全部原结果、拟合范围与误差及未决缺口；不重新计算，不作因果或未来外推。'
    app.config['agent_manager'] = factory()
    with observe_review(model),app.test_client() as http:
        cold = http.get('/api/sessions/' + sid).get_json()
        assert any((m.get('answer_ref') == owner['answer_ref'] for m in cold['messages']))
        follow, _ = verify(http, events(http.post('/api/chat', json=dict(session_id=sid, message=model.content))), 'followup')
        assert model.calls == before_calls
    changed = frames[names.index(replace_name)].copy()
    changed.loc[0, 'amount'] += 10.0
    model.phase = 'changed'
    model.step = 0
    model.content = '同一' + replace_name + '业务改用本次附件；' + original + '；其余来源不变，口径仍按原明确范围，不承接旧版结果。'
    app.config['agent_manager'] = factory()
    with observe_review(model),app.test_client() as http:
        raw = changed.to_csv(index=False).encode()
        ticket = http.post('/api/upload', data=dict(file=(io.BytesIO(raw), replace_name + '_v2.csv')), content_type='multipart/form-data').get_json()
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
        model.tickets = {replace_name: ticket}
        latest, _ = verify(http, events(http.post('/api/chat', json=dict(session_id=sid, message=model.content, uploads=[ticket]))), 'changed')
    final_state = app.config['agent_manager'].get(sid).context.analysis_state
    results = []
    for phase, answer in [('initial', first), ('changed', latest)]:
        tables = {c['target']['dataset']: c['value'] for c in answer['source_snapshot']['claims']
                  if c['basis_refs'][0]['tool_name'] == 'preview_data' and c['basis_refs'][0]['result_path'] == ['data']}
        money = tables[model.summaries[phase]][0]
        assert money['amount_sum'] == (100.0 if phase == 'initial' else 110.0)
        assert money['card_amount_sum'] == 30.0 and money['coupon_cost_sum'] == 6.0
        assert money['最终收益'] == (124.0 if phase == 'initial' else 134.0)
        if phase == 'initial':
            products = model.products[phase]
            payment = tables[products['payment_summary']][0]
            bands = tables[products['bands']][0]
            assert payment['amount_mean'] == 20.0 and payment['人均付费金额'] == 100 / 3
            assert tables[products['day_mean']][0]['amount_mean'] == 100 / 3
            assert {r['category']: r['amount_sum'] for r in tables[products['preference']]} == {'A': 50.0, 'B': 50.0}
            assert {r['user_id']: r['order_id_size'] for r in tables[products['frequency']]} == {'u1': 2, 'u2': 1, 'u3': 2}
            repeated = tables[products['repeat']][0]
            assert (repeated['repeat_flag_sum'], repeated['repeat_flag_size'], repeated['repeat_flag_mean']) == (2, 3, 2 / 3)
            assert (bands['low_band_sum'], bands['high_band_sum']) == (2, 3)
            assert all('付费ARPU' not in row for rows in tables.values() for row in rows)
        results.append({'phase': phase, 'money': money, 'tables': tables})
    assert len(results) == 2
    assert final_state.answer_requirements[0]['id'] == final_state.active_business_requirement_id
    assert sum((c['name'] == 'start_analysis' for c in model.calls)) == 0 and sum((c['name'] == 'replace_current_analysis_source' for c in model.calls)) == 1
    for reference in old_refs:
        assert read_answer(sid, reference['answer_ref'])['body'] == reference['content']
    assert model.calls == before_calls + [q for q in model.calls if q['phase'] == 'changed']
    for answer in [first, follow, latest]:
        assert any(o['status'] == 'partial' for o in answer['requirement_outcomes'])
        assert '付费ARPU' in answer['body'] and '未知' in answer['body'] and '因果仍未完成' in answer['body']
        assert method_text in answer['body']
    assert len(frames[3]) == 5 and all('control_group' not in frame.columns for frame in frames)
    assert all(3 in [c['value'] for c in answer['source_snapshot']['claims']
                    if c['target'].get('dataset') == names[2] and c['label'] == '记录数']
               for answer in [first, latest])
    assert len(model.audits) == len(model.authorization_requests) == 3
    assert not any(r['tool_name'] == 'causal_analysis' for r in final_state.tool_receipts)
    method_gap = dict(remaining='AC17 original per-metric method explanations are incomplete; fixed text is not natural acceptance', signed=False)
    accepted = lambda a: {t['ref'] for t in a['render_trace'] if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
    assert accepted(first) <= accepted(follow)
    old_source = next((r for r in first['source_snapshot']['requirements'] if r.get('business_context')))['business_context']['source_data_identities'][replace_name]
    new_source = next((r for r in latest['source_snapshot']['requirements'] if r.get('business_context')))['business_context']['source_data_identities'][replace_name]
    old_version, new_version = (old_source['version_id'], new_source['version_id'])
    assert old_version != new_version
    changed_proofs = {c['id'] for c in first['source_snapshot']['claims'] if old_version in json.dumps(c['basis_refs'], ensure_ascii=False)}
    assert changed_proofs.isdisjoint(accepted(latest))
    assert 'record_analysis_plan' not in [c['name'] for c in model.calls] and 'run_python' not in [c['name'] for c in model.calls]
    app.config['agent_manager'] = factory()
    with app.test_client() as http:
        final_cold = http.get('/api/sessions/' + sid).get_json()
    assert all((any((m.get('answer_ref') == owner['answer_ref'] and m['content'] == owner['content'] for m in final_cold['messages'])) for owner in old_refs))
    calls_before_restore = deepcopy(model.calls)
    restored = app.config['agent_manager'].get_or_create(sid)
    assert model.calls == calls_before_restore
    assert len(copy_observations) == 3
    assert not copy_inputs
    assert {v['arguments']['name'] for v in copy_observations} == {names[i] for i in (0, 1, 3)}
    with use_agent_context(restored.context):
        for item in copy_observations:
            source = item['arguments']['name']
            target = item['arguments']['save_as']
            assert item['parent'] == item['child']
            assert restored.context.workspace._publication_data_identity(source) == item['parent_identity']
            assert restored.context.workspace._publication_data_identity(target) == item['child_identity']
            assert restored.context.workspace._publication_persisted_identity_matches(source, item['parent_identity'])
            assert restored.context.workspace._publication_persisted_identity_matches(target, item['child_identity'])
    assert model.calls == calls_before_restore
    with use_agent_context(app.config['agent_manager'].get(sid).context):
        final_exports = []
        for prior in old_refs:
            for fmt in ['md', 'html']:
                out = export_assistant_reply(sid, prior['content'], fmt, reply_id=prior['reply_id'])
                assert out['status'] == 'exported'
                physical = root / 'reports' / out['artifact_path'].split('/')[-1]
                assert prior['content'] in physical.read_text(encoding='utf-8') if fmt == 'md' else 'DOCTYPE' in physical.read_text(encoding='utf-8').upper()
                final_exports.append(dict(reply_id=prior['reply_id'], format=fmt, path=out['artifact_path'], sha256=hashlib.sha256(physical.read_bytes()).hexdigest()))
    assert len(final_exports) == 6
    assert {(item['reply_id'], item['format']) for item in final_exports} == {(prior['reply_id'], fmt) for prior in old_refs for fmt in ['md', 'html']}
    for path, original_bytes in old_files.items():
        assert (root / path).read_bytes() == original_bytes
    captures[-1]['final_exports'] = final_exports
    (tmp_path / 'p6-copy-and-sdk-qualification.json').write_text(json.dumps(dict(copies=copy_observations, actual_offers=model.offers, budgets=[c['actual_budget'] for c in captures], scope='Actual native producer/facade/full-row and durable metadata witnesses;no additional business/model/tool calls'), ensure_ascii=False, indent=2), encoding='utf-8')
    (tmp_path / 'p6-original-full-continuity.json').write_text(json.dumps(dict(family='F1', original_prompt=original, input_sha=input_sha, captures=captures, final_cold=final_cold, results=results, proposals=model.proposals, calls=model.calls, old_originals_sha256={p: hashlib.sha256(b).hexdigest() for p, b in old_files.items()}, versions=[old_version, new_version], method_gap=method_gap, Provider=0, remote_MCP=0, browser='unassessed', natural_semantics='unassessed'), ensure_ascii=False, indent=2), encoding='utf-8')
