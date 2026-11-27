"""Exact completed delivery survives a real content-only continuation.

The normal AgentLoop, native tools, audit, save and cold read are exercised.
Fixed reviewers supply semantics; these tests do not claim Provider evidence.
"""
from tests.support.rendered_text import span_text
from data_agent.agent.confirmation import runtime as confirmation_runtime
from tests.support.publication_runtime import expand_answer_references as _current_answer_references
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
from data_agent.agent.publication.snapshots import freeze_host_snapshot
from tests.support.component_drafts import component_snapshot, model_product_slots
from data_agent.agent.publication import runtime as _publication_owner
from copy import deepcopy
import json

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_native_business_contracts import run, seed
from tests.support.publication_runtime import _NativeProductModel
from tests.support.review_observation import observed_turn, read_selected_answer


MISSING_MEDIAN = '新增中位数尚未计算。'
UNSUPPORTED_METHOD = '原合计已经按业务实体去重。'
PARTIAL_REQUEST = '同时报告记录数和 amount 合计，两项缺一不可。'


def original_completion_slot(view):
    """Finite author selects the original anchor through public identities."""
    anchors = {row['answer_id'] for row in view['reusable_answers']
               if row['original_requests'] == ['请报告 orders 的 amount 合计，并保留原来源。']}
    slots = [slot for slot, aid in view['answer_slots'].items() if aid in anchors]
    assert len(slots) == 1, 'Original completion must have one explicit current public anchor.'
    return slots[0]


class ContentOnlyContinuation(_NativeProductModel):
    def __init__(self, content, *, missing_result=False, reject_text=False, deliver_median=False,
                 pending_original=False):
        continuation = ({'obligations':[{'kind':'measurement','source_ref':'$original_message',
            'scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'50%'}}]}
            if deliver_median else {})
        super().__init__('', None, None, None, [], [('continue_analysis', continuation)],
            terminal_content=[{'purpose':'interpretation', 'text':content}], product_filters=[],
            expected_root_kind='result' if missing_result else 'explanation',
            expected_root_outcome='missing' if missing_result else 'satisfied',
            expected_result_available=False if missing_result else None,
            authorization_permissions=('continue_analysis','read_file','tool_search'),
            review_proposals=continuation.get('obligations',()))
        self.submissions = []
        self.repairs = []
        self.main_views = []
        self.main_messages = []
        self.reject_text = reject_text
        self.deliver_median = deliver_median
        self.pending_original = pending_original
        self.review_originals.add(PARTIAL_REQUEST if pending_original else '请报告 orders 的 amount 合计，并保留原来源。')
        self.review_texts.update({content,content.replace(MISSING_MEDIAN,''),MISSING_MEDIAN,UNSUPPORTED_METHOD})

    def chat(self, *args, **kwargs):
        system = kwargs.get('system', args[1] if len(args)>1 else '')
        if '</accepted_answer_contract>\n' in system:
            self.main_views.append(json.loads(system.split('</accepted_answer_contract>\n',1)[1]))
            self.main_messages.append(deepcopy(args[0] if args else kwargs['messages']))
            for tool in kwargs.get('tools', []):
                properties = tool.get('function', tool)['parameters'].get('properties', {})
                if 'repair_of' not in properties:
                    continue
                from data_agent.llm.client import Response, ToolCall
                assert self.reject_text and not self.repairs
                messages = kwargs.get('messages', args[0] if args else None)
                assert any('unbound_text_quantity' in str(message['content']) for message in messages)
                repair = {'repair_of': properties['repair_of']['const'],
                          'replacements': [{'part_id': 'content:0',
                                            'content': {'purpose': 'interpretation', 'text': UNSUPPORTED_METHOD}}]}
                self.repairs.append(deepcopy(repair))
                return Response(tool_calls=[ToolCall('repair_continuation', 'submit_answer', repair)])
        if '</accepted_answer_contract>\n' in system and not self.actions and any(value in self.terminal_content[0]['text'] for value in ('180','999')):
            view=self.main_views[-1]
            slot = original_completion_slot(view)
            messages=kwargs.get('messages',args[0] if args else None)
            response,original=read_selected_answer(self,messages,view,slot,kwargs.get('tools'),source_view=True)
            if response:return response
            assert any(c['target'].get('statistic')=='sum' and c['target'].get('metric')=='amount' and c['value']==180
                       for c in original['claims'])
            self.read_original=original
        response = super().chat(*args, **kwargs)
        for call in response.tool_calls:
            if call.name == 'submit_answer':
                # The real failed journey submitted ONLY content. Do not let
                # the shared fixture's product selection hide this seam.
                content=deepcopy(self.terminal_content)
                prose=content[0]['text']
                extra = []
                if prose.endswith(MISSING_MEDIAN):
                    prose = prose.removesuffix(MISSING_MEDIAN)
                    extra = [{'purpose':'interpretation','text':MISSING_MEDIAN}]
                if '180' in prose:
                    view=self.main_views[-1]
                    ids={row['id'] for row in self.read_original['claims']
                        if row.get('target',{}).get('statistic')=='sum' and row['target'].get('metric')=='amount'}
                    ref,=[ref for ref,row in _current_answer_references(view).items() if row.get('claim_id') in ids and row.get('path')==[]]
                    assert _current_answer_references(view)[ref]['value']==180
                    before,after=prose.split('180')
                    runs=[{'text':before},{'ref':ref},{'text':after}]
                    if self.deliver_median:
                        # The new obligation may offer the actual existing
                        # median; the old published sum opens no private field.
                        median_ids={row['ref'] for row in model_product_slots(view).values()
                            if row['kind']=='claim' and row.get('target',{}).get('statistic')=='50%'
                            and row['target'].get('metric')=='amount'}
                        median_ref,=[key for key,row in _current_answer_references(view).items() if row.get('claim_id') in median_ids and row.get('path')==[]]
                        assert _current_answer_references(view)[median_ref]['value']==15
                        prefix,suffix=after.split('15')
                        runs=[{'text':before},{'ref':ref},{'text':prefix},{'ref':median_ref,'display':{'style':'raw','decimals':0}},{'text':suffix}]
                    content=[{'purpose':'interpretation','runs':runs}, *extra]
                call.arguments = {'content': content}
                call.raw_arguments = json.dumps(call.arguments, ensure_ascii=False)
                self.submissions.append(deepcopy(call.arguments))
        return response

    def review_live(self, view):
        response=super().review_live(view)
        doc=json.loads(response.text)
        if self.deliver_median:
            assert any(c['label']=='amount：50%' and c['value']==15 for c in view['claims'])
            assert any(c['label']=='amount：sum' and c['value']==180 for c in view['claims'])
        for slot,part in view['parts'].items():
            if part['kind']=='text' and part['text']==MISSING_MEDIAN:
                # Independent original oracle: source_page exposes only the
                # published sum. The positive follow-up below separately proves
                # that a new median obligation offers and reviews the real 15.
                assert self.withheld_median['target']['statistic']=='50%'
                assert self.withheld_median['target']['metric']=='amount' and self.withheld_median['value']==15
                doc['decisions'][slot]={'disposition':'gap','reason':'原回执已有中位数，尚未交付不能说成尚未计算。'}
            if self.reject_text and part['kind']=='text':
                assert part['text']==UNSUPPORTED_METHOD
                doc['decisions'][slot]={'disposition':'gap','reason':'原回执没有业务实体去重，不能改变统计口径。'}
            if self.reject_text and part['kind']=='request':
                doc['decisions'][slot]={'disposition':'gap','reason':'去重说明被拒，本轮仍缺可交付的解释。'}
            if self.pending_original and part['kind']=='request' and part['text']==PARTIAL_REQUEST:
                history, = view['historical_delivery']
                assert history['outcome']['status']=='partial'
                labels = {c['id']:c['label'] for c in view['claims']}
                historical_labels = {labels[view['products'][p]['source']] for p in history['products']}
                assert '记录数' in historical_labels and 'amount：sum' not in historical_labels
                assert not any(view['products'][p].get('source') in labels and
                    labels[view['products'][p]['source']]=='amount：sum' for p in part['products'])
                doc['decisions'][slot]={'disposition':'gap','reason':'原答只交付记录数，本轮仍未交付必要的 amount 合计。'}
        response.text=json.dumps(doc,ensure_ascii=False)
        return response


def latest_prose(submission,view):
    return ''.join(part['text'] if 'text' in part else ''.join(
        run['text'] if 'text' in run else str(int(_current_answer_references(view)[run['ref']]['value']))
        for run in part['runs']) for part in submission['content'])


def completed_original(loop, cfg):
    from data_agent.agent.publication.accepted_answers import read_answer
    seed(loop)
    original = '请报告 orders 的 amount 合计，并保留原来源。'
    run(loop, original, [('start_analysis', {'datasets': ['orders']}),
                         ('describe_dataset', {'name':'orders','record_count':False,'sum_columns':['amount']})],
        batch_actions=True,product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'sum','metric':'amount'}], authorization_permissions='all')
    reference = deepcopy(loop.context.analysis_state.accepted_answers[-1])
    answer = read_answer(loop.session_id, reference)
    owner = loop.context.analysis_state.active_business_requirement_id
    outcome = next(o for o in answer['requirement_outcomes'] if o['requirement_id'] == owner)
    assert outcome['status'] == 'answered' and answer['audit_status'] == 'reviewed'
    products = [t for t in answer['render_trace'] if owner in t['requirement_ids']
                and t['kind'] == 'claim' and t['disposition'] == 'accepted']
    assert products and any(c['id'] == t['ref'] and c['value'] == 180
        for t in products for c in answer['source_snapshot']['claims'])
    path = cfg.sessions_resolved / loop.session_id / reference['path']
    return original, owner, reference, answer, path.read_bytes()


@pytest.mark.parametrize('followup', ['same_completed', 'new_missing_result', 'rejected_prose'])
def test_content_only_continue_preserves_exact_old_completion_and_reviews_new_request(engine, followup, tmp_path, monkeypatch):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    loop, cfg = engine
    original, owner, reference, old, old_bytes = completed_original(loop, cfg)
    current = '继续，并报告尚未计算的 amount 中位数。' if followup == 'new_missing_result' else '好的，继续。'
    prose = '原合计为180；新增中位数尚未计算。' if followup == 'new_missing_result' else '原合计为999。' if followup == 'rejected_prose' else '原合计为180；上一轮原请求已完成，本轮没有新增计算。'
    model = ContentOnlyContinuation(prose, missing_result=followup == 'new_missing_result', reject_text=followup == 'rejected_prose')
    if followup == 'new_missing_result':
        model.withheld_median = deepcopy(next((c for c in old['source_snapshot']['claims'] if c['target'].get('statistic') == '50%' and c['target'].get('metric') == 'amount')))
    loop.client = loop.auxiliary_llm_client = model
    # Count actual parser work through the normal batch/capture/receipt path,
    # independently of the local codec witness. Keep segments alive so Python
    # object IDs cannot be recycled into a false duplicate observation.
    from contextvars import ContextVar
    from data_agent.agent.publication import accepted_answers as answer_owner
    from data_agent.agent.publication.contracts import encode
    parse_scope=ContextVar('test_actual_aa_read_segment',default=None)
    held=[];parse_counts={}
    actual_read=answer_owner.read_answer;actual_parse=answer_owner._parse_accepted_answer
    def read_original(sid,ref,**kwargs):
        reads=kwargs.pop('reads',None)
        if reads is None:reads=answer_owner._answer_read_scope(sid)
        if reads is not None and not any(reads is prior for prior in held):held.append(reads)
        key=(id(reads),sid,encode(ref)) if reads is not None else None
        token=parse_scope.set(key)
        try:return actual_read(sid,ref,reads=reads,**kwargs)
        finally:parse_scope.reset(token)
    def parse_original(*args,**kwargs):
        key=parse_scope.get()
        if key is not None:parse_counts[key]=parse_counts.get(key,0)+1
        return actual_parse(*args,**kwargs)
    monkeypatch.setattr(answer_owner,'read_answer',read_original)
    monkeypatch.setattr(answer_owner,'_parse_accepted_answer',parse_original)
    from tests.support.sdk_metrics import measured_native_calls
    with measured_native_calls('complete_aa_read_'+followup):
        result = observed_turn(loop, current)
    assert parse_counts and all(count==1 for count in parse_counts.values()),parse_counts
    (tmp_path/'aa-read-segment-counts.json').write_text(json.dumps({
        'segments':len(held),'decoded_originals':len(parse_counts),'max_decodes_per_exact_original_segment':max(parse_counts.values()),
        'read_calls':model.calls.count('read_file'),'body_bytes':len(old['body'].encode('utf-8')),
        'snapshot_bytes':len(encode(old['source_snapshot']).encode('utf-8')),
        'trace_bytes':len(encode(old['render_trace']).encode('utf-8')),
        'note':'Same full original and oracle; raw boundary reads retained; counts are not a latency or natural Provider claim.'},ensure_ascii=False,indent=2),'utf-8')
    state = loop.context.analysis_state
    assert len(model.submissions) == 1 and set(model.submissions[0]) == {'content'}, result
    assert latest_prose(model.submissions[0], model.main_views[-1]) == prose
    assert [c for c in model.calls if c not in {'read_file', 'tool_search'}] == ['continue_analysis'], result
    assert model.calls.count('read_file') > 0 and model.read_original['answer_id'] == old['answer_id']
    assert len(model.audit_requests) == 1
    assert len(model.repairs) == (1 if followup == 'rejected_prose' else 0)
    from data_agent.agent.request_context import answer_request_text
    assert answer_request_text(model.main_views[-1], model.main_messages[-1]) == current
    saved_now = read_answer(loop.session_id, state.accepted_answers[-1])
    owner_row = next((r for r in saved_now['source_snapshot']['requirements'] if r['id'] == owner))
    assert any((row['answer_ref']['answer_id'] == old['answer_id'] for row in owner_row.get('prior_deliveries') or ())), owner_row
    assert next((o for o in saved_now['requirement_outcomes'] if o['requirement_id'] == owner))['status'] == 'answered'
    latest = read_answer(loop.session_id, state.accepted_answers[-1])
    (tmp_path / 'continuation-original.json').write_text(json.dumps({'original': old, 'current': current, 'main_views': model.main_views, 'host_reviews': model.host_review_requests, 'model_reviews': model.audit_requests, 'answer': latest}, ensure_ascii=False, indent=2), encoding='utf-8')
    assert latest['answer_id'] != old['answer_id']
    old_outcome = next((o for o in old['requirement_outcomes'] if o['requirement_id'] == owner))
    assert next((o for o in latest['requirement_outcomes'] if o['requirement_id'] == owner)) == old_outcome
    carried, = next((r for r in latest['source_snapshot']['requirements'] if r['id'] == owner))['prior_deliveries']
    assert carried['answer_ref'] == reference
    assert carried['answer_id'] == old['answer_id']
    assert carried['obligation_checks'] and carried.get('products')
    assert next((o for o in latest['requirement_outcomes'] if o['requirement_id'] == owner)) == old_outcome
    carried_refs = {ref for kind in ('claim', 'artifact', 'effect') for ref in carried['products'].get(kind, ())}
    assert carried_refs
    assert carried_refs <= {t['ref'] for t in old['render_trace'] if t['kind'] in {'claim', 'artifact', 'effect'} and t['disposition'] == 'accepted' and (owner in t['requirement_ids'])}
    audit = model.host_review_requests[0]
    assert all((owner not in p['requirement_ids'] for p in audit['parts'] if p['kind'] == 'request'))
    assert any((p['kind'] == 'request' and p['text'] == current for p in audit['parts']))
    history, = model.audit_requests[0]['historical_delivery']
    assert history['answer_id'] == old['answer_id'] and history['products']
    assert history['requirement_id'] == owner and history.get('text') is not None
    selected = {t['ref'] for t in latest['render_trace'] if t['kind'] in {'claim', 'artifact', 'effect'} and t['disposition'] == 'accepted'}
    sum_ids = {c['id'] for c in old['source_snapshot']['claims'] if c['target'].get('statistic') == 'sum' and c['target'].get('metric') == 'amount'}
    assert len(sum_ids) == 1
    assert selected <= (sum_ids if '180' in prose else set())
    assert len(old['source_snapshot']['claims']) > len(selected)
    if followup == 'same_completed':
        assert selected == sum_ids
    if followup == 'new_missing_result':
        median, = [c for c in old['source_snapshot']['claims'] if c['target'].get('statistic') == '50%' and c['target'].get('metric') == 'amount']
        assert median['value'] == 15
        assert median['id'] not in selected and '新增中位数尚未计算' not in latest['body']
        from tests.support.rendered_text import visible_text
        assert selected == sum_ids and '原合计为180' in visible_text(latest['body'])
    assert latest['artifact_refs'] == []
    new_outcomes = [o for o in latest['requirement_outcomes'] if o['requirement_id'] != owner]
    assert new_outcomes and all(((o['status'] == 'answered') == (followup == 'same_completed') for o in new_outcomes))
    from data_agent.agent.publication.answer_source import business_task_binding
    unfinished = business_task_binding(loop.context, unfinished=True)
    assert (owner in unfinished['task_ids']) == (followup != 'same_completed')
    if followup == 'rejected_prose':
        assert '999' not in latest['body'] and UNSUPPORTED_METHOD not in latest['body']
        assert all(('999' not in part['text'] for part in model.audit_requests[0]['parts'].values()))
        assert any((t['kind'] == 'text' and t['disposition'] == 'reject' for t in latest['render_trace']))
    assert read_answer(loop.session_id, reference) == old
    assert (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes() == old_bytes
    saved = load_session(loop.session_id)
    old_message = next((m for m in saved['messages'] if m.get('answer_id') == old['answer_id']))
    current_message = next((m for m in saved['messages'] if m.get('answer_id') == latest['answer_id']))
    assert old_message['content'] == old['body'] and old_message['answer_ref'] == reference
    assert current_message['content'] == latest['body']
    assert current_message['reply_id'] != old_message['reply_id'] == carried['reply_id']
    assert read_answer(loop.session_id, reference) == old


def test_completed_continuation_does_not_reuse_changed_source(engine, monkeypatch):
    from contextvars import Context
    from hashlib import sha256
    from data_agent.agent import loop as loop_module
    import pandas as pd
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import get_current_context, use_agent_context
    from data_agent.session.workspace import persisted_receipt_identity_matches
    from data_agent.web.agent_manager import AgentManager
    loop, cfg = engine
    monkeypatch.setattr(loop_module, '_interaction_mode', loop_module._interaction_mode)
    _, owner, reference, old, old_bytes = completed_original(loop, cfg)
    model = ContentOnlyContinuation('原合计为180；原请求已完成。')
    loop.client = loop.auxiliary_llm_client = model
    observed_turn(loop,'好的，继续。')
    before = _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop)
    assert next(r for r in before.as_dict()['requirements'] if r['id'] == owner).get('prior_deliveries')
    session = cfg.sessions_resolved / loop.session_id
    backups = [path for path in (session/'data/orders.parquet', session/'data/orders.pkl') if path.is_file()]
    assert len(backups)==1
    backup, = backups
    original_sha = sha256(backup.read_bytes()).hexdigest()
    identity = loop.context.workspace._publication_data_identity('orders')
    # Synthesis task phases have exited. A content-only continuation still
    # grants no model input/write action; exercise that real dispatch boundary
    # rather than treating the host's storage facade as a model tool.
    from tests.support.publication_runtime import native_tool_receipt
    unapproved=cfg.workspace_resolved/'unapproved-replacement.csv'
    unapproved.parent.mkdir(parents=True,exist_ok=True)
    pd.DataFrame({'amount':[900]}).to_csv(unapproved,index=False)
    receipts_before=deepcopy(loop.context.analysis_state.tool_receipts)
    for tool,args in [
        ('load_data',{'source':str(unapproved),'name':'orders'}),
        ('reload_data',{'source':str(unapproved),'name':'orders'}),
        ('export_data',{'name':'orders','path':str(cfg.workspace_resolved/'unapproved-output.csv'),'fmt':'csv'}),
    ]:
        receipt,result=native_tool_receipt(loop,'registry',tool,args)
        assert not receipt and result['error_type']=='execution_not_authorized',result
    assert loop.context.analysis_state.tool_receipts==receipts_before
    assert not (cfg.workspace_resolved/'unapproved-output.csv').exists()
    assert loop.context.workspace._publication_data_identity('orders') == identity
    assert sha256(backup.read_bytes()).hexdigest()==original_sha
    assert persisted_receipt_identity_matches(loop.session_id, 'orders', identity)

    # An external fault changes the actual persisted original. Recovery must
    # reject the invalid backing file without granting the synthesis write.
    read = pd.read_parquet if backup.suffix=='.parquet' else pd.read_pickle
    tampered = read(backup)
    assert tampered['amount'].sum()==180
    tampered.loc[tampered.index[0], 'amount'] = 900
    if backup.suffix=='.parquet':
        tampered.to_parquet(backup)
    else:
        tampered.to_pickle(backup)
    assert sha256(backup.read_bytes()).hexdigest()!=original_sha and read(backup).iloc[0]['amount']==900
    assert not persisted_receipt_identity_matches(loop.session_id, 'orders', identity)
    active_context = get_current_context()
    assert active_context is loop.context

    def cold_read():
        manager = AgentManager(client_factory=lambda **_: object(), auxiliary_client_factory=object)
        cold = manager.get_or_create(loop.session_id)
        with use_agent_context(cold.context):
            assert not cold.context.workspace._publication_dataset_exists('orders')
            snapshot = _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(cold)
            assert not cold._publication_runtime.read_sources and not cold._publication_runtime.source_catalog
            return snapshot

    after = Context().run(cold_read)
    assert get_current_context() is active_context
    changed = next(r for r in after.as_dict()['requirements'] if r['id'] == owner)
    assert 'inherited_answer' not in changed and changed['gap']['status'] == 'evidence_insufficient'
    assert after.digest != before.digest
    assert {c['id'] for c in after.as_dict()['claims']}.isdisjoint(
        c['id'] for c in old['source_snapshot']['claims'])
    assert read_answer(loop.session_id, reference) == old
    assert (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes() == old_bytes


def test_partial_original_cannot_be_completed_by_content_only_continue(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    seed(loop)
    first = _NativeProductModel('', 'orders', 'describe_dataset',
        {'name':'orders','record_count':True,'sum_columns':[]}, [],
        expected_result_available=False, expected_root_kind='result', expected_root_outcome='missing', authorization_permissions='all')
    loop.client = loop.auxiliary_llm_client = first
    observed_turn(loop,PARTIAL_REQUEST)
    state = loop.context.analysis_state
    old = read_answer(loop.session_id,state.accepted_answers[-1])
    owner = state.active_business_requirement_id
    assert next(o for o in old['requirement_outcomes'] if o['requirement_id']==owner)['status'] != 'answered'
    follow = ContentOnlyContinuation('本轮没有补算原缺少的合计。', pending_original=True)
    loop.client = loop.auxiliary_llm_client = follow
    observed_turn(loop,'好的，继续。')
    answer = read_answer(loop.session_id,state.accepted_answers[-1])
    assert answer['answer_id'] != old['answer_id'] and len(follow.audit_requests)==1
    assert any(owner in p['requirement_ids'] for p in follow.host_review_requests[0]['parts'] if p['kind']=='request')
    assert 'inherited_answer' not in next(r for r in answer['source_snapshot']['requirements'] if r['id']==owner)
    assert next(o for o in answer['requirement_outcomes'] if o['requirement_id']==owner)['status'] != 'answered'


class ExactContinuationRewrite(_NativeProductModel):
    def __init__(self, answer, *, paragraph):
        super().__init__('', None, None, None, [], expected_root_kind='presentation',
            authorization_permissions=('tool_search','read_file'))
        self.answer = answer
        self.paragraph = paragraph
        self.review_originals.update({'请报告 orders 的 amount 合计，并保留原来源。',
            '好的，继续。', '继续查看原结果。', '仅将刚才的复述按原口径重新表述，不新增计算。'})
        self.review_texts.add(paragraph)

    def chat(self, messages, system='', tools=None, **kwargs):
        from tests.support.execution_authorization import authorization_response, is_authorization_request

        if is_authorization_request(tools):
            request = json.loads(messages[-1]['content'])
            return authorization_response(request, permitted=('tool_search','read_file'),
                answer_id=self.answer['answer_id'] if request.get('history_selection') else None)
        marker = '</accepted_answer_contract>\n'
        if marker not in system:
            return super().chat(messages, system=system, tools=tools, **kwargs)
        from data_agent.llm.client import Response, ToolCall
        view = json.loads(system.split(marker,1)[1])
        slots = [slot for slot, aid in view['answer_slots'].items() if aid == self.answer['answer_id']]
        assert len(slots) == 1
        from tests.support.rewrite_author import supplied_material
        material = supplied_material(view, messages, slots[0])
        sum_ids = {c['id'] for c in material['claims']
                   if c['target'].get('statistic')=='sum' and c['target'].get('metric')=='amount'}
        refs = [key for key, row in _current_answer_references(view).items()
                if row.get('claim_id') in sum_ids and row.get('path') == []]
        if not refs:
            response, original = read_selected_answer(self, messages, view, slots[0], tools, source_view=True)
            if response:
                return response
            assert any(c['id'] in sum_ids and c['value'] == 180 for c in original['claims'])
            # The next normal author request must offer the source's exact quantity.
            refs = [key for key, row in _current_answer_references(view).items()
                    if row.get('claim_id') in sum_ids and row.get('path') == []]
        ref, = refs
        assert _current_answer_references(view)[ref]['value'] == 180
        from tests.support.rendered_text import visible_text
        assert visible_text(material['body']).count('180') == 1
        # Submit the actual open paragraph; the existing host owns historical
        # navigation. The complete original material remains unchanged.
        self.source_material = deepcopy(material)
        text = self.paragraph
        self.submitted_text = text
        start = text.index('180')
        return Response(tool_calls=[ToolCall('rewrite_exact_continuation','submit_answer',{
            'source_answer':slots[0], 'scope':'turn', 'audience':'plain',
            'content':[{'purpose':'interpretation','text':text,
                        'literal_references':[{'start':start,'end':start+3,'value':{'ref':ref}}]}]
        })])


def test_repeated_continue_and_exact_rewrite_keep_the_original_completion_anchor(engine, monkeypatch):
    from data_agent.agent.publication.history_origins import CanonicalAnswerOrigins
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_canonical_history
    from data_agent.session import public_messages
    from types import SimpleNamespace
    import uuid
    # Valid opaque reply identities deliberately contain the business value.
    # The real host still creates, saves and links every reply normally.
    monkeypatch.setattr(public_messages, 'uuid', SimpleNamespace(
        uuid4=lambda: uuid.UUID(hex='180' + uuid.uuid4().hex[3:])))
    loop, cfg = engine
    _, owner, reference, old, old_bytes = completed_original(loop, cfg)
    anchors = []
    for prompt in ('好的，继续。','继续查看原结果。'):
        model = ContentOnlyContinuation('原合计为180；本轮只复述原结果，不新增计算。')
        loop.client = loop.auxiliary_llm_client = model
        observed_turn(loop,prompt)
        answer = read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
        assert '?session_id=' in answer['body'] and 'reply_id=reply_180' in answer['body']
        row = next(r for r in answer['source_snapshot']['requirements'] if r['id']==owner)
        carried = row.get('prior_deliveries') or []
        assert carried, row
        anchors.append({'answer_ref': carried[0]['answer_ref']})
        assert next(o for o in answer['requirement_outcomes'] if o['requirement_id']==owner)['status']=='answered'
    model = ExactContinuationRewrite(answer,
        paragraph='原合计为180；本轮只复述原结果，不新增计算。')
    loop.client = loop.auxiliary_llm_client = model
    message_count = len(loop.messages)
    receipts_before = deepcopy(loop.context.analysis_state.tool_receipts)
    result = observed_turn(loop,'仅将刚才的复述按原口径重新表述，不新增计算。')
    rewritten = read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert rewritten['answer_id'] != answer['answer_id'] and len(model.audit_requests)==1, result
    assert model.source_material['body'].startswith(model.paragraph)
    assert model.submitted_text in rewritten['body']
    assert any(part['kind']=='text' and part['disposition']=='accepted'
               and span_text(rewritten, part)==model.submitted_text for part in rewritten['render_trace'])
    assert 'unbound_text_quantity' not in json.dumps(loop.messages[message_count:],ensure_ascii=False)
    assert not any(r['tool_name'] in {'describe_dataset','transform_data','run_python','compare_periods'}
                   for r in loop.context.analysis_state.tool_receipts[len(receipts_before):])
    rewritten_row = next(r for r in rewritten['source_snapshot']['requirements'] if r['id']==owner)
    assert rewritten_row.get('prior_deliveries'), rewritten_row
    anchors.append({'answer_ref': rewritten_row['prior_deliveries'][0]['answer_ref']})
    assert all(anchor == anchors[0] and anchor['answer_ref']==reference for anchor in anchors)
    assert all(o['status']=='answered' for o in rewritten['requirement_outcomes']), rewritten['requirement_outcomes']
    assert read_answer(loop.session_id,reference)==old
    assert (cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()==old_bytes

    messages = list(load_canonical_history(loop.session_id).messages)
    query = CanonicalAnswerOrigins(loop.context.analysis_state,
        lambda ref: read_answer(loop.session_id, ref), sessions_root=cfg.sessions_resolved)
    original_reply = next(i for i, m in enumerate(messages) if m.get('answer_ref') == reference)
    assert '/?session_id='+loop.session_id+'&reply_id='+messages[original_reply]['reply_id'] in rewritten['body']
    later_reply = next(i for i, m in enumerate(messages)
                       if m.get('answer_id') == answer['answer_id'] and m.get('answer_ref'))
    assert any(origin.message == messages[later_reply] for origin in query.scan(messages))
    original_source = next(r['source_turn'] for r in old['source_snapshot']['requirements'] if r['id'] == owner)
    assert any(r['id'] == owner for r in answer['source_snapshot']['requirements'])
    displaced = messages[:original_reply] + [messages[later_reply]] + messages[original_reply+1:later_reply] + messages[later_reply+1:]
    assert not list(query.scan(displaced, request_sources={original_source}))


def test_continuation_identity_separates_original_duties_from_execution_progress():
    from data_agent.agent.publication.contracts import continuation_requirement_identity
    original = {'id':'original', 'text':'报告原 amount 合计。', 'source_turn':'request1',
        'source_request':'报告原 amount 合计。', 'withdrawn':False, 'request_root':True,
        'claim_ids':['sum1'], 'artifact_ids':[], 'effect_ids':[], 'open_purposes':[],
        'execution_boundary':{'source_message_ref':'request1','status':'rejected','error_code':'sdk_rejected'},
        'required_delivery_contracts':[{'id':'need1','requirement_id':'original','kind':'measurement',
            'label':'原 amount 合计', 'scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}}],
        'required_delivery_refs':['need_owned_by_another_original'],
        'business_context':{'owner_id':'original','original_request':'报告原 amount 合计。',
            'source_data_identities':{'orders':{'version_id':'original_version'}},
            'effective_changes':[], 'source_changes':[], 'hypothesis_sets':[]}}
    progressed = deepcopy(original)
    progressed.update(claim_ids=['sum1','sum2'], artifact_ids=['optional_chart'], effect_ids=['read2'],
        open_purposes=['interpretation'], gap={'status':'not_computed','reason':'Optional later producer'},
        pending_deliveries=[{'id':'optional_candidate'}])
    progressed.pop('execution_boundary')
    assert continuation_requirement_identity(progressed) == continuation_requirement_identity(original)
    for field in ('required_delivery_contracts','required_delivery_refs'):
        empty = deepcopy(original); empty[field] = []
        absent = deepcopy(empty); absent.pop(field)
        assert continuation_requirement_identity(empty) == continuation_requirement_identity(absent)
        assert continuation_requirement_identity(absent) != continuation_requirement_identity(original)
    for field in ('id','requirement_id','kind','label','scope'):
        changed = deepcopy(original)
        changed['required_delivery_contracts'][0][field] = (
            {'datasets':['orders'],'metrics':['amount'],'quantity':'mean'} if field == 'scope' else 'changed')
        assert continuation_requirement_identity(changed) != continuation_requirement_identity(original), field
    changed = deepcopy(original)
    changed['business_context']['source_data_identities']['orders']['version_id'] = 'replacement_version'
    assert continuation_requirement_identity(changed) != continuation_requirement_identity(original)


@pytest.mark.parametrize('fault', ['owner','duplicate','producer_id','refs_overlap'])
def test_required_delivery_projection_is_strictly_an_original_contract(fault):
    from data_agent.agent.publication.contracts import HostSnapshot, ContractError
    delivery = {'id':'need1','requirement_id':'original','kind':'measurement','label':'原 amount 合计',
        'scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}}
    requirement = {'id':'original','text':'报告原 amount 合计。','source_turn':'request1',
        'source_request':'报告原 amount 合计。','request_root':True,
        'claim_ids':[],'artifact_ids':[],'open_purposes':[],'gap':None,'withdrawn':False,
        'required_delivery_contracts':[deepcopy(delivery)]}
    arguments = dict(session_id='original_session',turn_id='request1',history_revision=1,
        requirement_revision=1,mode='analysis',requirements=[requirement],claims=[],artifacts=[],data_identities={})
    # A definition exists before any produced claim; a producer ID cannot be
    # smuggled into it or substituted for the original owning requirement.
    assert freeze_host_snapshot(**arguments).as_dict()['requirements'][0]['required_delivery_contracts']==[delivery]
    if fault=='owner':requirement['required_delivery_contracts'][0]['requirement_id']='another_original'
    elif fault=='duplicate':requirement['required_delivery_contracts'].append(deepcopy(delivery))
    elif fault=='producer_id':requirement['required_delivery_contracts'][0]['claim_ids']=['later_product']
    else:requirement['required_delivery_refs']=['need1']
    with pytest.raises(ContractError):
        freeze_host_snapshot(**arguments)


def completed_confirmed_original(engine, monkeypatch):
    """The required result is selected durably before the first producer runs."""
    from data_agent.agent import loop as loop_module
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_native_business_contracts import PublicModel
    loop, cfg = engine
    seed(loop)
    monkeypatch.setattr(loop_module, '_interaction_mode', 'web')
    original = '报告 orders 全表 amount 合计；先确认此必要口径，再执行。'
    scope = {'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}
    model = PublicModel([('start_analysis',{'datasets':['orders']}),
        ('ask_user_question',{'question':'确认原 amount 合计口径后执行。'}),
        ('describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})], authorization_permissions='all')
    model.content = original
    model.necessary_scope_proposal = {'results':[{'source_ref':'$original_message',
        'meaning':'orders 全表 amount 合计','scope':deepcopy(scope)}],
        'explicit_limit_refs':['$original_message']}
    loop.client = loop.auxiliary_llm_client = model
    suspended = observed_turn(loop,original)
    assert isinstance(suspended, SuspendedForConfirmation), suspended
    assert 'describe_dataset' not in model.calls
    record = confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)
    result = loop.resume_turn(record.confirmation_id, 'confirm_scope', expected_version=record.version,
        idempotency_key='complete_original_sum_scope')
    state = loop.context.analysis_state
    reference = deepcopy(state.accepted_answers[-1])
    answer = read_answer(loop.session_id, reference)
    owner = state.active_business_requirement_id
    requirement = next(r for r in answer['source_snapshot']['requirements'] if r['id']==owner)
    assert next(o for o in answer['requirement_outcomes'] if o['requirement_id']==owner)['status']=='answered', result
    assert requirement['required_delivery_contracts'] == [{'id':requirement['necessary_scope']['results'][0]['need_id'],
        'requirement_id':owner,'kind':'measurement','label':'orders 全表 amount 合计','scope':scope}]
    assert requirement['claim_ids']
    actual={c['id']:c for c in answer['source_snapshot']['claims']}
    assert all(actual[cid]['target']['statistic']=='sum' and actual[cid]['value']==180
        for cid in requirement['claim_ids'])
    # The confirmed sum is a closed actual delivery. The approved whole-request
    # policy still reviews the original wording once; it does not re-author a
    # business-obligation proposal or let a scope card waive unmentioned work.
    assert answer['audit_status']=='reviewed' and len(model.audit_requests)==1
    review_parts=list(model.audit_requests[0]['parts'].values())
    assert len(review_parts)==1 and review_parts[0]['purpose']=='request_coverage'
    assert review_parts[0]['text']==original
    original_bytes = (cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()
    return owner, reference, answer, original_bytes, record


class ContentOnlyContinuationWithProducer(ContentOnlyContinuation):
    def __init__(self):
        super().__init__('本轮另一次同口径读取不改变原已完成交付。', missing_result=True)
        self.batch_actions = True
        self.actions.extend([
            ('describe_dataset', {'name':'orders','record_count':False,'sum_columns':['amount']}),
            ('describe_dataset', {'name':'orders','record_count':True,'sum_columns':[]}),
        ])
        self.authorization_permissions = ('continue_analysis','describe_dataset')


def test_completed_original_survives_another_real_same_scope_producer(engine, monkeypatch):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import continuation_requirement_identity
    from data_agent.agent.publication.history_origins import CanonicalAnswerOrigins
    from data_agent.session.history import load_canonical_history
    loop, cfg = engine
    owner, reference, old, original_bytes, suspended_record = completed_confirmed_original(engine, monkeypatch)
    prior = next(r for r in old['source_snapshot']['requirements'] if r['id']==owner)
    model = ContentOnlyContinuationWithProducer()
    loop.client = loop.auxiliary_llm_client = model
    old_receipts = {r['id'] for r in loop.context.analysis_state.tool_receipts}
    result = observed_turn(loop,'继续核对 amount 合计，并补充记录数。')
    latest = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    current = next(r for r in latest['source_snapshot']['requirements'] if r['id']==owner)
    assert model.calls == ['continue_analysis','describe_dataset','describe_dataset'], result
    assert any('calculation_already_delivered' in str(m.get('content', '')) for m in loop.messages if m['role']=='tool')
    receipts = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset'
                and r['id'] not in old_receipts]
    assert len(receipts) == 1, [m['tool_issue'] for m in loop.messages if m.get('tool_issue')]
    produced = receipts[0]
    assert produced['arguments']['record_count'] is True and not produced['arguments']['sum_columns']
    assert len(model.audit_requests)==1 and len(model.submissions)==1
    assert current['claim_ids'] == prior['claim_ids']
    old_products = {c['id']:c for c in old['source_snapshot']['claims']}
    current_products = {c['id']:c for c in latest['source_snapshot']['claims']}
    original_sum, = [old_products[c] for c in prior['claim_ids'] if old_products[c]['target']['statistic']=='sum']
    assert original_sum['value'] == 180
    assert current_products[original_sum['id']] == original_sum
    added_count, = [c for c in current_products.values() if c['target'].get('statistic')=='rows']
    assert added_count['value'] == 12
    assert added_count['basis_refs'][0]['data_identities'] == original_sum['basis_refs'][0]['data_identities']
    assert added_count['basis_refs'][0]['receipt_id'] == produced['id']
    assert current['required_delivery_contracts']==prior['required_delivery_contracts']
    assert continuation_requirement_identity(current)==continuation_requirement_identity(prior)
    carried_current, = current['prior_deliveries']
    assert carried_current['answer_ref']==reference
    assert next(o for o in latest['requirement_outcomes']
                if o['requirement_id']==owner)==next(o for o in old['requirement_outcomes']
                                                    if o['requirement_id']==owner)
    assert next(o for o in latest['requirement_outcomes'] if o['requirement_id']==owner)['status']=='answered'
    assert all(owner not in p['requirement_ids'] for p in model.host_review_requests[0]['parts'] if p['kind']=='request')
    assert not any(t['kind'] in {'claim','artifact','effect'} and t['disposition']=='accepted' for t in latest['render_trace'])
    assert read_answer(loop.session_id,reference)==old
    assert (cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()==original_bytes

    messages = list(load_canonical_history(loop.session_id).messages)
    query = CanonicalAnswerOrigins(loop.context.analysis_state,
        lambda ref: read_answer(loop.session_id, ref), sessions_root=cfg.sessions_resolved)
    source = {prior['source_turn']}
    origin, = query.scan(messages, request_sources=source)
    assert origin.message['answer_ref']==reference and origin.message['reply_id']==carried_current['reply_id']
    index, = [i for i, message in enumerate(messages) if message.get('role')=='user'
        and not message.get('request_id') and message.get('confirmation_display')]
    raw = messages[index]['content']
    confirmation, = [ref for ref in old['source_snapshot']['confirmation_refs']
        if ref['confirmation_id']==suspended_record.confirmation_id]
    terminal_header = f'<confirmation_response confirmation_id="{suspended_record.confirmation_id}" suspension_id="{suspended_record.confirmation_id}" version="{confirmation["record_version"]}">'
    assert raw.startswith(terminal_header)
    for header in (terminal_header.replace(f'version="{confirmation["record_version"]}"', f'version="{suspended_record.version}"'),
            f'<confirmation_response suspension_id="{suspended_record.confirmation_id}">'):
        compatible = deepcopy(messages)
        compatible[index]['content'] = header + raw[len(terminal_header):]
        recovered, = query.scan(compatible, request_sources=source)
        assert recovered.message['answer_ref']==reference
    for replacement in ('另一条没有规范请求身份的消息。', raw.replace('User answered: confirm_scope', 'User answered: revise_scope')):
        invalid = deepcopy(messages)
        invalid[index]['content'] = replacement
        assert not list(query.scan(invalid, request_sources=source))
    assert not list(query.scan(messages[:index]+[messages[index]]+messages[index:], request_sources=source))


def test_confirmed_replacement_of_original_necessary_scope_blocks_inheritance(engine, monkeypatch):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import continuation_requirement_identity
    from tests.test_necessary_scope import answer as select_scope
    from tests.test_necessary_scope_replacement import change_scope
    loop, cfg = engine
    owner, reference, old, original_bytes, record = completed_confirmed_original(engine, monkeypatch)
    prior = next(r for r in old['source_snapshot']['requirements'] if r['id']==owner)
    before_scope = prior['required_delivery_contracts'][0]['scope']
    active, _, _ = change_scope(loop, record.confirmation_id, before_scope,
        {'datasets':['orders'],'metrics':['amount'],'quantity':'mean'},
        '把原 amount 合计必要项替换为 amount 均值，尚未补算。', turn_id='replace_completed_original_scope')
    select_scope(loop,active,'confirm_scope')
    current = next(r for r in _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict()['requirements'] if r['id']==owner)
    assert current['required_delivery_contracts'][0]['id']==prior['required_delivery_contracts'][0]['id']
    assert current['required_delivery_contracts'][0]['scope']['quantity']=='mean'
    assert continuation_requirement_identity(current)!=continuation_requirement_identity(prior)
    assert 'inherited_answer' not in current
    assert read_answer(loop.session_id,reference)==old
    assert (cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()==original_bytes



def test_original_median_followup_explicitly_delivers_existing_field_without_recalculation(engine,tmp_path):
    from statistics import median
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_shared_contract_normal_chains import _cold_refresh_answer
    loop,cfg=engine
    original,owner,reference,old,old_bytes=completed_original(loop,cfg)
    request='继续，并报告尚未计算的 amount 中位数。'
    prose='原合计为180；原回执也已计算amount中位数为15，本轮复述该原值，不新增计算。'
    measured,=[c for c in old['source_snapshot']['claims'] if c['target'].get('statistic')=='50%' and c['target'].get('metric')=='amount']
    assert measured['value']==median([10]*6+[20]*6)==15
    computations=[r['id'] for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset']
    assert len(computations)==1
    model=ContentOnlyContinuation(prose,deliver_median=True)
    loop.client=loop.auxiliary_llm_client=model
    result=observed_turn(loop,request)
    state=loop.context.analysis_state;answer=read_answer(loop.session_id,state.accepted_answers[-1])
    (tmp_path/'original-median-positive.json').write_text(json.dumps({'original':old,'request':request,'main_views':model.main_views,
        'host_reviews':model.host_review_requests,'wire_reviews':model.audit_requests,'answer':answer},ensure_ascii=False,indent=2),encoding='utf-8')
    assert [r['id'] for r in state.tool_receipts if r['tool_name']=='describe_dataset']==computations
    assert [call for call in model.calls if call not in {'read_file','tool_search'}]==['continue_analysis']
    assert len(model.submissions)==len(model.audit_requests)==1
    assert latest_prose(model.submissions[0],model.main_views[-1])==prose
    assert prose in answer['body']==result.content and '尚未计算' not in answer['body']
    assert all(o['status']=='answered' for o in answer['requirement_outcomes']),answer['issues']
    accepted={t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    sum_ids={c['id'] for c in old['source_snapshot']['claims'] if c['target'].get('statistic')=='sum' and c['target'].get('metric')=='amount'}
    assert accepted==sum_ids|{measured['id']} and len(accepted)==2
    assert len(old['source_snapshot']['claims'])>len(accepted)
    assert read_answer(loop.session_id,reference)==old and (cfg.sessions_resolved/loop.session_id/reference['path']).read_bytes()==old_bytes
    saved=next(m for m in reversed(load_session(loop.session_id)['messages']) if m.get('answer_id')==answer['answer_id'])
    cold=_cold_refresh_answer(cfg,loop.session_id,saved,answer)
    (tmp_path/'original-median-cold.json').write_text(json.dumps(cold,ensure_ascii=False,indent=2),encoding='utf-8')
