from tests.support.rendered_text import span_text
from data_agent.agent.publication.answer_references import expand_reference_tables
"""D: source delivery and execution are distinct; real guards remain owners."""
from tests.support.component_drafts import model_product_slots
from data_agent.agent.publication.renderer import expand_presentation_slots
from copy import deepcopy
import hashlib
import json
from types import SimpleNamespace

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_completed_business_continuation import completed_original, ExactContinuationRewrite
from tests.support.review_observation import observed_turn
from tests.test_n2_history_context_repair import _ContextAuthor


def test_unprovided_large_batch_survives_then_closed_request_is_recoverable(tmp_path, monkeypatch):
    """27 actual outputs, not a larger KEEP_RECENT or a smaller author batch."""
    from data_agent.agent.compact import micro_compact
    from data_agent.agent.publication.answer_source import complete_reads, record_provided, provided_outputs
    from data_agent.agent.publication import facts
    from data_agent.config import get_config
    cfg = get_config()
    monkeypatch.setattr(cfg, 'sessions_dir', tmp_path / 'sessions')
    text = '原文' * 27000
    sha = hashlib.sha256(text.encode()).hexdigest()
    results, receipts, messages = {}, [], []
    for i, offset in enumerate(range(0, len(text), 2000)):
        call, rid = f'call_{i}', f'receipt_{i}'
        page = {'schema_version': 'file_page.v1', 'path': 'analyses/exact.json', 'sha256': sha,
                'offset': offset, 'end_offset': offset + 2000, 'total_chars': len(text),
                'content': text[offset:offset + 2000]}
        results[rid] = page
        receipts.append({'id': rid, 'tool_call_id': call, 'tool_name': 'read_file',
                         'request_requirement_id': 'root', 'method_parameters': {'expected_sha256': sha}})
        messages.append({'role': 'tool', 'tool_call_id': call, 'name': 'read_file', 'content': json.dumps(page, ensure_ascii=False)})
    # Only the delivery calculus is isolated here. Real receipt/path/source
    # qualification is exercised through the normal four-turn integration.
    monkeypatch.setattr(facts, 'load_receipt_result', lambda *, session_id, receipt_id, **kwargs: (None, None, results[receipt_id], None))
    state = SimpleNamespace(answer_requirements=[{'id': 'root', 'source_message_ref': 'request'}], tool_receipts=receipts)
    outgoing = []
    from threading import RLock
    loop = SimpleNamespace(session_id='delivery', context=SimpleNamespace(analysis_state=state), _tool_lock=RLock(),
                           messages=messages, _provider_messages=lambda: outgoing)
    original = deepcopy(messages)
    assert complete_reads(loop, 'request') == set()  # executed does not mean supplied
    micro_compact('delivery', messages, provided=provided_outputs(loop, 'request'))
    assert messages == original  # all 27 unseen pages survive
    outgoing[:] = deepcopy(messages)
    expected = {('analyses/exact.json', sha, 'raw', '')}
    assert complete_reads(loop, 'request') == expected
    frame = SimpleNamespace(request_id='request', turn_id='turn', history_digest='history', sources_json='{}')
    record_provided(loop, frame, {'messages': deepcopy(outgoing), 'tools': [], 'system': 'source delivery'})
    assert messages == original  # journaling cannot mutate canonical message identity
    micro_compact('delivery', messages, provided=provided_outputs(loop, 'request'))
    assert sum(m['content'].startswith('[Compacted:') for m in messages) == 19
    outgoing[:] = deepcopy(messages[-8:])
    assert complete_reads(loop, 'request') == expected  # full closed request survives cold representation
    cold = SimpleNamespace(session_id='delivery', context=loop.context, messages=messages,
                           _provider_messages=lambda: outgoing)
    assert complete_reads(cold, 'request') == expected  # original proof is read from meta/disk
    assert all('_source_provided' not in message and '_provided_content_sha256' not in message for message in messages)
    marker, = loop._source_delivery['requests']
    proof = cfg.sessions_resolved / 'delivery' / marker['path']
    proof.write_bytes(proof.read_bytes() + b' ')
    assert complete_reads(loop, 'request') == set()  # corrupt proof cannot fill 19 missing pages
    assert complete_reads(loop, 'different_request') == set()


@pytest.mark.parametrize('fault', ['gap', 'mixed_scope', 'mixed_digest', 'wrong_page', 'no_dispatch'])
def test_view_coverage_does_not_grant_partial_or_mixed_source(fault, monkeypatch):
    from data_agent.agent.publication.answer_source import complete_reads, PAGE
    from data_agent.agent.publication import facts
    pages = [{'schema_version': PAGE, 'path': 'analyses/a.json', 'sha256': 'a' * 64,
              'view_sha256': 'sha256:' + 'b' * 64, 'scope': 'turn',
              'offset': n, 'end_offset': n + 2, 'total_chars': 4, 'content': '原文'} for n in (0, 2)]
    if fault == 'gap': pages[1]['offset'] = 3
    if fault == 'mixed_scope': pages[1]['scope'] = 'session'
    if fault == 'mixed_digest': pages[1]['view_sha256'] = 'sha256:' + 'c' * 64
    results = {str(i): p for i, p in enumerate(pages)}
    receipts = [{'id': str(i), 'tool_call_id': str(i), 'tool_name': 'read_file',
                 'request_requirement_id': 'root', 'method_parameters': {'expected_sha256': 'a' * 64}} for i in range(2)]
    messages = [{'role': 'tool', 'tool_call_id': str(i), 'content': json.dumps(p)} for i, p in enumerate(pages)]
    if fault == 'wrong_page': messages[1]['content'] = '{}'
    state = SimpleNamespace(answer_requirements=[{'id': 'root', 'source_message_ref': 'request'}], tool_receipts=receipts)
    loop = SimpleNamespace(session_id='delivery', context=SimpleNamespace(analysis_state=state),
                           messages=messages, _provider_messages=lambda: [] if fault == 'no_dispatch' else messages)
    monkeypatch.setattr(facts, 'load_receipt_result', lambda *, session_id, receipt_id, **kwargs: (None, None, results[receipt_id], None))
    assert complete_reads(loop, 'request') == set()


class InvalidSourceAuthor(_ContextAuthor):
    def __init__(self, answer, fault, *, authorization_permissions='none'):
        super().__init__(answer,'原答来源读取尚未完成，本轮不新增分析。',continued=False, authorization_permissions=authorization_permissions)
        self.fault = fault
        self.expected_result_available = False  # independent missing-source coverage oracle
        self.expected_root_kind='result'
        self.expected_root_outcome='missing'
        if fault == 'denied': self.authorization_permissions = ()

    def chat(self, messages, system='', tools=None, **kwargs):
        if '</accepted_answer_contract>\n' in system and any(m.get('role')=='tool'
                and '"error"' in m.get('content','') and 'read_original_' in m.get('tool_call_id','') for m in messages):
            from data_agent.llm.client import Response,ToolCall
            return Response(tool_calls=[ToolCall('source_read_refusal','submit_answer',
                {'content':[{'purpose':'limitation','text':'原答来源读取尚未完成，本轮不新增分析。'}],'products':[]})])
        response = super().chat(messages, system=system, tools=tools, **kwargs)
        for call in response.tool_calls:
            if call.name != 'read_file': continue
            if self.fault == 'foreign_slot': call.arguments['source_answer'] = 'answer_999'
            if self.fault == 'wrong_sha': call.arguments['expected_sha256'] = '0' * 64
            if self.fault == 'wrong_path': call.arguments['path'] = 'analyses/not_the_offered_answer.json'
            if self.fault == 'wrong_scope': call.arguments['scope'] = 'business'
            call.raw_arguments = json.dumps(call.arguments, ensure_ascii=False)
        return response


@pytest.mark.parametrize('fault', ['foreign_slot', 'wrong_sha', 'wrong_path', 'wrong_scope'])
def test_normal_entry_source_mismatch_never_reads_or_rebinds_old_answer(engine, fault):
    loop, cfg = engine
    _, owner, ref, old, raw = completed_original(loop, cfg)
    before = deepcopy(loop.context.analysis_state.tool_receipts)
    model = InvalidSourceAuthor(old, fault, authorization_permissions='all')
    loop.client = loop.auxiliary_llm_client = model
    observed_turn(loop, '仅将原答按原口径重新表述，不新增计算。')
    assert loop.context.analysis_state.tool_receipts == before
    issues=[m['tool_issue'] for m in loop.messages if m.get('name')=='read_file' and m.get('tool_issue')]
    assert len(issues)==1 and issues[0]['code']==('answer_baseline' if fault=='foreign_slot' else 'answer_source_identity')
    current_ref = loop.context.analysis_state.accepted_answers[-1]
    if current_ref != ref:
        # A local correct_proposal refusal can still close with an honest
        # partial answer. Saving a partial is distinct from accepting a source.
        from data_agent.agent.publication.accepted_answers import read_answer
        current = read_answer(loop.session_id, current_ref)
        assert any(o['status'] != 'answered' for o in current['requirement_outcomes'])
    assert (cfg.sessions_resolved / loop.session_id / ref['path']).read_bytes() == raw
    from data_agent.agent.publication.answer_source import complete_reads
    root = next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root')
        and r.get('source_message_ref')==loop._active_request_frame.request_id)
    assert root.get('source_answer_id') in {None,old['answer_id']} and not root.get('necessary_deliveries')
    assert complete_reads(loop,root['source_message_ref'])==set()
    assert all(r.get('source_answer_id')==old['answer_id'] for r in loop.context.analysis_state.answer_requirements
        if r.get('presentation_role')=='style' and r.get('source_message_ref')==root['source_message_ref'])


def test_source_view_uses_saved_quantity_identity_and_never_internal_read_claims(engine):
    from data_agent.agent.publication.answer_source import build_view
    loop, cfg = engine
    from tests.test_native_business_contracts import seed,run
    from data_agent.agent.publication.accepted_answers import read_answer
    seed(loop)
    run(loop,'报告 orders 的 amount 均值和中位数，并保留原来源。',
        [('describe_dataset',{'name':'orders','record_count':False,'sum_columns':None})],
        product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','metric':'amount','statistic':statistic} for statistic in ('mean','50%')], authorization_permissions='all')
    old=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    view, catalog = build_view(old, 'turn')
    assert view['body'] == old['body'] and view['content_sha256'] == old['content_sha256']
    mean, = [c for c in view['claims'] if c['target'].get('statistic') == 'mean']
    median, = [c for c in view['claims'] if c['target'].get('statistic') == '50%']
    assert mean['value'] == median['value'] == 15 and mean['id'] != median['id']
    mean_refs = {ref for ref, row in catalog.items() if row.get('claim_id') == mean['id']}
    median_refs = {ref for ref, row in catalog.items() if row.get('claim_id') == median['id']}
    assert mean_refs and median_refs and mean_refs.isdisjoint(median_refs)
    assert all(c['target'].get('tool') != 'read_file' for c in view['claims'])


@pytest.mark.parametrize('inline',[True,False])
def test_method_membership_is_not_inferred_from_an_inline_value_span(inline):
    from data_agent.agent.publication.answer_source import accepted_product_detail_paths
    from data_agent.agent.publication.contracts import encode,digest
    body='10' if inline else 'Actual method details from the accepted whole product.'
    paths=[['target','forecast_method','backtest_split','validation_points']]
    original={'body':body,'render_trace':[{'kind':'claim','ref':'original_value','inline':inline,
        'disposition':'accepted','requirement_ids':['r'],'part_id':'original_part',
        'start':0,'end':len(body),'rendered_text':body,'product_detail_paths':paths}]}
    raw=encode(original);sha=digest(raw)
    assert accepted_product_detail_paths(original,'claim','original_value')==([] if inline else paths)
    assert encode(original)==raw and digest(encode(original))==sha


def test_normal_source_batch_over_eight_pages_reaches_the_author_before_compaction(engine,tmp_path,monkeypatch):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.test_publication_runtime_files import _file_spec
    from tests.test_n2_multiturn_context import fixed_client
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine;monkeypatch.setattr(cfg,'project_dir',tmp_path/'project')
    cfg.project_resolved.mkdir(parents=True,exist_ok=True)
    text='来源原文。'*2700;raw=text.encode();sha=hashlib.sha256(raw).hexdigest()
    path=cfg.project_resolved/'large.txt';path.write_bytes(raw)
    actions=[('read_file',{'path':'large.txt','expected_sha256':sha,'offset':offset,'max_chars':500})
        for offset in range(0,len(text),500)]
    class PagedAuthor(_NativeProductModel):
        def chat(self,messages,system='',**kwargs):
            if '</accepted_answer_contract>\n' in system:
                pages=[]
                for message in messages:
                    if message.get('role')!='tool':continue
                    try:page=json.JSONDecoder().raw_decode(message.get('content',''))[0]
                    except (ValueError,TypeError):continue
                    if page.get('schema_version')=='file_page.v1' and page.get('sha256')==sha:pages.append(page)
                self.batch_page_counts.append(len(pages))
                if len(pages)==27:
                    ordered=sorted(pages,key=lambda p:p['offset'])
                    assert [p['offset'] for p in ordered]==list(range(0,len(text),500))
                    assert ''.join(p['content'] for p in ordered)==text
            return super().chat(messages,system=system,**kwargs)
    model=PagedAuthor('',None,'read_file',actions[-1][1],[_file_spec(tool,**args) for tool,args in actions],
        actions[:-1],authorization_permissions=('read_file','tool_search'),product_filters=[{'kind':'claim','tool':'read_file'}])
    model.authorization_files=[{'path':str(path),'sha256':'sha256:'+sha}]
    model.batch_page_counts=[];sdk=[]
    loop.client=fixed_client(model,sdk);loop.auxiliary_llm_client=fixed_client(model,sdk)
    result=observed_turn(loop,'读取large.txt全部原文，保留完整原文及来源。')
    assert max(model.batch_page_counts)==27, model.batch_page_counts
    latest = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert all(o['status']=='answered' for o in latest['requirement_outcomes']),result
    receipts=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='read_file']
    assert len(receipts)==27 and len(model.authorization_requests)==1
    assert path.read_bytes()==raw and sdk


@pytest.mark.parametrize('read_scope', ['turn', 'session'])
def test_current_sdk_rewrite_material_keeps_exact_original_and_selected_scope(engine, read_scope):
    from tests.support.publication_runtime import NativeRewriteModel
    from tests.test_n2_multiturn_context import fixed_client
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg = engine
    _, _, ref, old, raw = completed_original(loop, cfg)
    model=NativeRewriteModel(scope=read_scope);sdk=[]
    loop.client=fixed_client(model,sdk);loop.auxiliary_llm_client=fixed_client(model,sdk)
    result = observed_turn(loop, '保留原口径与结果，将会话答复改写为简述，不新增计算。')
    latest_ref = loop.context.analysis_state.accepted_answers[-1]
    latest = read_answer(loop.session_id, latest_ref)
    assert latest_ref != ref and all(o['status'] == 'answered' for o in latest['requirement_outcomes']), result
    assert any(r.get('answer_style',{}).get('scope')==read_scope for r in latest['source_snapshot']['requirements'])
    assert sum(r['purpose']=='execution_authorization' for r in sdk)==1
    assert not any(r['tool_name']=='read_file' for r in loop.context.analysis_state.tool_receipts)
    views=[json.loads(m['content'].split('</accepted_answer_contract>\n',1)[1]) for r in sdk
        for m in r.get('messages',[]) if m.get('role')=='system' and '</accepted_answer_contract>\n' in m.get('content','')]
    from tests.support.rewrite_author import supplied_material
    requests=[r for r in sdk if any(m.get('role')=='system' and '</accepted_answer_contract>\n' in m.get('content','') for m in r.get('messages',[]))]
    assert len(requests)==len(views)==1
    slot,=views[0]['answer_slots']
    material=supplied_material(views[0],requests[0]['messages'],slot)
    assert material['answer_id']==old['answer_id'] and material['body']==old['body']
    assert material['outcomes']==old['requirement_outcomes']
    from data_agent.agent.publication.contracts import public_claim_target
    from data_agent.agent.publication.answer_source import build_view
    public,_=build_view(old,'turn');selected={c['id'] for c in public['claims']}
    assert selected=={c['id'] for c in old['source_snapshot']['claims']
                     if c['target'].get('statistic')=='sum' and c['value']==180}
    expected=[]
    for claim in old['source_snapshot']['claims']:
        if claim['id'] not in selected:continue
        row={key:deepcopy(claim[key]) for key in ('id','label','unit','scope','limitations')}
        row['target']=public_claim_target(claim['target'])
        row['target'].pop('observed_date_columns',None)
        expected.append(row)
    assert material['claims']==expected
    style=[r['answer_style'] for r in latest['source_snapshot']['requirements'] if r.get('answer_style')]
    assert any(s['scope']==read_scope and s['style']=='plain' for s in style)
    assert (cfg.sessions_resolved / loop.session_id / ref['path']).read_bytes() == raw


def test_late_local_refusal_leaves_no_persisted_or_live_rewrite_relationship(engine, monkeypatch):
    from data_agent.agent.publication import turns
    from data_agent.agent.publication.contracts import ContractError
    loop, cfg = engine
    _, _, ref, old, raw = completed_original(loop, cfg)
    observed = []
    original = turns._request_part_repair
    def refuse(loop, frame, raw, channel, arguments, issues, *, prepared=None):
        if channel == 'submit_answer' and prepared is not None and loop._terminal_rewrite_staged:
            disk = json.loads((cfg.sessions_resolved / loop.session_id / 'analysis_state.json').read_text('utf-8'))
            root = next(r for r in disk['answer_requirements'] if r.get('source_message_ref') == frame.request_id)
            assert not root.get('source_answer_id')
            observed.append(True)
            raise ContractError('injected_local_refusal', '具名局部准入失败，不能提交暂存关系。')
        return original(loop, frame, raw, channel, arguments, issues, prepared=prepared)
    monkeypatch.setattr(turns, '_request_part_repair', refuse)
    from tests.support.publication_runtime import NativeRewriteModel
    model = NativeRewriteModel()
    loop.client = loop.auxiliary_llm_client = model
    observed_turn(loop, '仅将原答按原口径简述，不新增计算。')
    assert observed == [True]
    root = next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root')
                and r.get('source_message_ref') == loop._active_request_frame.request_id)
    assert not root.get('source_answer_id')
    assert not any(r.get('presentation_role') == 'style' and r.get('source_message_ref') == root['source_message_ref']
                   for r in loop.context.analysis_state.answer_requirements)
    assert loop.context.analysis_state.accepted_answers[-1] == ref
    assert (cfg.sessions_resolved / loop.session_id / ref['path']).read_bytes() == raw


def test_host_only_original_product_representation_keeps_the_existing_no_new_prose_path(engine):
    from tests.support.publication_runtime import NativeRewriteModel
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, cfg = engine
    _, _, ref, old, raw = completed_original(loop, cfg)
    receipts = deepcopy(loop.context.analysis_state.tool_receipts)
    model = NativeRewriteModel('plain')
    loop.client = loop.auxiliary_llm_client = model
    result = observed_turn(loop, '仅重述刚才原答的既有产品，不新增正文或计算。')
    latest = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert latest['answer_id'] != old['answer_id'] and '180' in latest['body'], result
    assert all(o['status'] == 'answered' for o in latest['requirement_outcomes'])
    assert loop.context.analysis_state.tool_receipts == receipts
    assert (cfg.sessions_resolved / loop.session_id / ref['path']).read_bytes() == raw


def test_exact_original_rewrite_excludes_a_later_unpublished_python_result(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_completed_business_continuation import ContentOnlyContinuation, ExactContinuationRewrite
    from tests.support.publication_runtime import published_refs
    loop,cfg=engine
    _,owner,ref,old,raw=completed_original(loop,cfg)
    original_receipts={b['receipt_id'] for c in old['source_snapshot']['claims'] for b in c['basis_refs']}
    main=ContentOnlyContinuation('本轮程序结果不写入正式答复。',missing_result=True)
    main.actions=[('continue_analysis',{}),('run_python',{
        'code':"result={'mean':float(get_dataset('orders')['amount'].mean())}",
        'inputs':['orders'],'outputs':[{'key':'mean','kind':'measurement'}]})]
    main.batch_actions=True
    main.authorization_permissions=('continue_analysis','run_python','tool_search')
    loop.client=loop.auxiliary_llm_client=main
    observed_turn(loop,'继续核对 amount 合计，并执行Python计算mean；程序mean不要写入答复。')
    produced,=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='run_python']
    assert produced['id'] not in original_receipts
    assert owner in produced['requirement_ids']
    assert loop.context.analysis_state.active_business_requirement_id==owner
    detail=json.loads((cfg.sessions_resolved/loop.session_id/produced['detail_ref']['path']).read_bytes())
    assert detail['result_data']=={'mean':15.0}
    intermediate=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert produced['id'] not in {b['receipt_id'] for c in intermediate['source_snapshot']['claims']
        if c['id'] in published_refs(intermediate,'claim') for b in c['basis_refs']}
    before=[r['id'] for r in loop.context.analysis_state.tool_receipts if r['tool_name']!='read_file']
    author=ExactContinuationRewrite(old,paragraph='原amount合计为180；按原口径保留原结果与来源。')
    loop.client=loop.auxiliary_llm_client=author
    message_count=len(loop.messages)
    result=observed_turn(loop,'按原口径简述原答，保留原结果与来源，不新增计算。')
    latest=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert all(o['status']=='answered' for o in latest['requirement_outcomes']),result
    assert author.source_material['body']==old['body']
    assert author.submitted_text in latest['body']
    assert any(part['kind']=='text' and part['disposition']=='accepted'
               and span_text(latest, part)==author.submitted_text for part in latest['render_trace'])
    assert 'unbound_text_quantity' not in json.dumps(loop.messages[message_count:],ensure_ascii=False)
    assert set(published_refs(latest,'claim'))==set(published_refs(old,'claim'))
    assert produced['id'] not in {b['receipt_id'] for c in latest['source_snapshot']['claims'] for b in c['basis_refs']}
    assert [r['id'] for r in loop.context.analysis_state.tool_receipts if r['tool_name']!='read_file']==before
    assert (cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes()==raw


@pytest.mark.parametrize('mode', ['leaf', 'negated', 'whole_product', 'guidance'])
def test_saved_leaf_source_view_does_not_expand_to_other_unselected_original_rows(engine, mode):
    import pandas as pd
    from uuid import uuid4
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.answer_source import build_view, source_page
    from data_agent.agent.publication.answer_references import build_reference_catalog
    from data_agent.agent.publication.service import PublicationService
    from data_agent.agent.publication.runtime import commit
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.request_context import current_request_root
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt
    from tests.support.publication_inputs import persist_original_data
    from tests.support.component_drafts import component_snapshot, compose_component
    from tests.support.audit_return import bind, document
    loop, cfg = engine
    whole_product = mode == 'whole_product'
    marker = 'UNSELECTED_ROW_Alice'
    persist_original_data(loop, 'leaf_source', pd.DataFrame({'amount': [10, 20, 30], 'person': ['first', marker, 'Carol']}))
    native_operation_request(loop, 'Quote only the negation of the first observed amount; retain the exact receipt without other rows.' if mode == 'negated' else 'Quote the complete observed table.' if whole_product else 'Quote only the first observed amount, give a next analysis of that observation and a separate source-free experimental design; do not execute the proposed steps or disclose other rows.' if mode == 'guidance' else 'Quote only the first observed amount; retain the exact receipt without other rows.', ['preview_data'])
    rid, result = native_tool_receipt(loop, 'registry', 'preview_data', {'name': 'leaf_source', 'n': 3})
    assert rid and [row['amount'] for row in result['data']] == [10, 20, 30]
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    claim, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['data']]
    original_claim = deepcopy(claim)
    catalog = build_reference_catalog([claim])
    operand, = [key for key, row in catalog.items() if row['kind'] == 'quantity' and row['claim_id'] == claim['id'] and (row['path'] == [0, 'amount'])]
    assert catalog[operand]['value'] == 10
    snapshot = component_snapshot(loop)
    owner = current_request_root(loop.context.analysis_state, loop.messages)['id']
    quantity_run = {'expression': {'op': 'negate', 'inputs': [{'ref': operand}]}, 'display': {'style': 'raw', 'decimals': 0}} if mode == 'negated' else {'ref': operand, 'display': {'style': 'raw', 'decimals': 0}}
    part = {'kind': 'claim', 'ref': claim['id']} if whole_product else {'kind': 'text', 'purpose': 'interpretation', 'claim_refs': [claim['id']], 'runs': [{'text': 'Selected amount: '}, quantity_run]}
    dependent_advice = 'Next inspect the selected observation with a comparable dated baseline and verify the amount definition before a descriptive comparison; this analysis is not executed and cannot establish causality.'
    independent_advice = 'For any future experiment, define the population, assignment, control, prospective observation window and stopping conditions before execution; this general design has not been performed and guarantees no benefit.'
    parts = [part]
    if mode == 'guidance':
        parts.extend([{'kind': 'text', 'purpose': 'conditional_action', 'claim_refs': [claim['id']], 'text': dependent_advice}, {'kind': 'text', 'purpose': 'conditional_action', 'claim_refs': [], 'text': independent_advice}])
    reviewed = []

    def review(view):
        reviewed.append(view)
        if not whole_product:
            assert any((part.get('text') == ('Selected amount: -10' if mode == 'negated' else 'Selected amount: 10') for part in view['parts']))
        return bind(view, document(view, [{'part_id': part['part_id'], 'disposition': 'accept', 'reason': 'Original fixture permits this exact selected member; a leaf does not publish other rows.'} for part in view['parts']]))
    service = PublicationService(snapshot, auditor=review,
        prior_context=loop.context.publication_read.review_context)
    answer = compose_component(service, sections=[{'requirement_ids': [owner], 'parts': parts}], selected={('claim', claim['id']): [owner]} if whole_product else {}).as_dict()
    assert len(reviewed) == 1
    assert any((row.get('kind') == 'claim' and row.get('ref') == claim['id'] and span_text(answer, row) for row in answer['render_trace'])) is whole_product
    loop._publication_service = service
    loop._accepted_answer = answer
    assert commit(loop, {'role': 'assistant', 'reply_id': uuid4().hex}, answer['body']) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    path = cfg.sessions_resolved / loop.session_id / reference['path']
    raw = path.read_bytes()
    assert marker in raw.decode('utf-8') and read_answer(loop.session_id, reference) == answer
    view, original_catalog = build_view(answer, 'turn')
    expected_version = original_claim['basis_refs'][0]['data_identities']['leaf_source']['version_id']
    assert view['source_versions'][claim['id']] == [{'dataset': 'leaf_source', 'version_id': expected_version}]
    assert all((row['dataset'] != 'orders' for rows in view['source_versions'].values() for row in rows))
    assert view['method_detail_status'] == 'unknown'
    if whole_product:
        assert 'parameters' not in next((row for row in view['claims'] if row['id'] == claim['id']))['target']
    if whole_product:
        assert next((row for row in view['claims'] if row['id'] == claim['id']))['value'] == original_claim['value']
        assert marker in json.dumps(view)
    else:
        assert all((row['id'] != claim['id'] for row in view['claims']))
        assert marker not in json.dumps(view) and 'Carol' not in json.dumps(view)
        quantities = [row for row in expand_reference_tables(view).values() if row['kind'] == 'quantity']
        assert len(quantities) == 1 and quantities[0]['value'] == 10 and (quantities[0]['path'] == [0, 'amount'])
        assert not any((row.get('value') in (20, 30) for row in original_catalog.values()))
    pages = []
    offset = 0
    while True:
        page = source_page(loop.context, reference['path'], expected_sha256=reference['sha256'], source_answer=reference['answer_id'], scope='turn', offset=offset, max_chars=2000, limit=None)
        pages.append(page)
        if page['next_offset'] is None:
            break
        offset = page['next_offset']
    text = ''.join((page['content'] for page in pages))
    assert json.loads(text) == view
    assert (marker in text) is whole_product
    assert all((page['sha256'] == reference['sha256'].removeprefix('sha256:') for page in pages))
    assert pages[0]['view_sha256'] == 'sha256:' + hashlib.sha256(text.encode()).hexdigest()
    if mode == 'guidance':
        from data_agent.agent.context import use_agent_context
        from tests.test_recommendation_delivery import _guidance
        from contextvars import Context
        warm,rows=_guidance(loop)
        cold=Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn')[0])
        assert warm==cold and {row['text'] for row in rows}=={dependent_advice,independent_advice}
        assert all(answer['body'][row['start']:row['end']]==row['text'] for row in rows)
        assert claim['id'] not in {row['id'] for row in warm['claims']}
        assert marker not in json.dumps(rows)
        detail = cfg.sessions_resolved / loop.session_id / receipt['detail_ref']['path']
        detail_raw = detail.read_bytes()
        try:
            detail.write_bytes(detail_raw + b'changed')
            _,broken=_guidance(loop)
            assert {row['text'] for row in broken}=={independent_advice}
            assert Context().run(read_answer,loop.session_id,reference)==answer
        finally:
            detail.write_bytes(detail_raw)
        assert detail.read_bytes() == detail_raw and path.read_bytes() == raw
    from data_agent.session.history import load_session
    from data_agent.web.app import create_app
    from data_agent.agent.publication.contracts import digest, encode
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == reference))
    endpoint = '/api/sessions/' + loop.session_id + '/replies/' + reply['reply_id'] + '/evidence'
    with create_app().test_client() as http:
        response = http.get(endpoint)
        assert response.status_code == 200 and response.get_json() == view
        assert response.headers['X-Accepted-Answer-SHA256'] == reference['sha256']
        assert response.headers['X-Accepted-View-SHA256'] == digest(encode(view))
        assert response.headers['Cache-Control'] == 'no-store'
        assert (marker in response.get_data(as_text=True)) is whole_product
        assert http.get('/api/sessions/other/replies/' + reply['reply_id'] + '/evidence').status_code == 404
        assert http.get(endpoint.replace(reply['reply_id'], 'unprovided_reply')).status_code == 404
        try:
            path.write_bytes(raw + b'\n')
            failure = http.get(endpoint)
            assert failure.status_code == 409 and marker not in failure.get_data(as_text=True)
        finally:
            path.write_bytes(raw)
        assert http.get(endpoint).get_json() == view
        from tests.support.source_units import external_source_write
        from data_agent.agent.publication.accepted_answers import answer_sources_current
        before_receipts = deepcopy(loop.context.analysis_state.tool_receipts)
        external_source_write(loop, 'leaf_source', pd.DataFrame({'amount': [999, 999, 999], 'person': ['new'] * 3}))
        if mode == 'guidance':
            _,after=_guidance(loop)
            assert {row['text'] for row in after}=={independent_advice}
            assert Context().run(read_answer,loop.session_id,reference)==answer
        assert not answer_sources_current(loop, answer['source_snapshot'])
        assert http.get(endpoint).get_json() == view
        assert loop.context.analysis_state.tool_receipts == before_receipts
        if mode == 'guidance':
            exported_raw = answer['body'].encode('utf-8')
            assert marker.encode() not in exported_raw
            assert b'Selected amount: 10' in exported_raw
            assert dependent_advice.encode() in exported_raw and independent_advice.encode() in exported_raw
    assert path.read_bytes() == raw and next((row for row in answer['source_snapshot']['claims'] if row['id'] == claim['id'])) == original_claim


@pytest.mark.parametrize('route', ['automatic', 'registry', 'direct'])
def test_exact_program_result_view_does_not_publish_its_private_execution_parameters(engine, route):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import read_products, tool_display_projection
    from data_agent.agent.publication.answer_source import build_view, source_page
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import encode, digest
    from data_agent.session.history import load_session
    from data_agent.web.app import create_app
    from tests.support.publication_inputs import persist_original_data
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt, _NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.component_drafts import component_snapshot, component_candidate, persist_component_answer
    from tests.support.execution_authorization import business_scope as scope
    loop, cfg = engine
    marker = 'UNSELECTED_PROGRAM_Alice_Bob_Carol'
    persist_original_data(loop, 'orders', pd.DataFrame({'amount': [40, 50, 60]}))
    code = '# ' + marker + "\ndf=get_dataset('orders')\nresult={'total':float(df['amount'].sum()),'extra':[{'note':'" + marker + "'}]}"
    args = {'code': code, 'inputs': ['orders'], 'outputs': [{'key': 'total', 'kind': 'measurement'}, {'key': 'extra', 'kind': 'table'}], 'purpose': 'Retain only the selected total raw output.'}
    original = 'Execute the bounded program and retain only its total raw output; comments and other outputs are not part of this answer.'
    root = native_operation_request(loop, original, ['run_python'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'value', 'parameters': {'python_output': 'total'}}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    author = authorize_existing_request(loop, permitted=['run_python'], business_scope=scope(operations=('python',)), proposed=[ToolCall('real_program', 'run_python', args)])
    rid, result = native_tool_receipt(loop, route, 'run_python', args)
    assert rid and result['result_data']['total'] == 150 and (result['result_data']['extra'] == [{'note': marker}])
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    progress = tool_display_projection(loop.context, receipt, {'summary': encode(result), 'data': result})
    assert marker not in encode(progress) and 'code' not in progress and ('data' not in progress)
    if route == 'automatic':
        original_message = next((row for row in loop.messages if row.get('tool_receipt_ref', {}).get('receipt_id') == rid))
        assert marker in original_message['content'] and marker not in original_message['public_summary']
    detail = cfg.sessions_resolved / loop.session_id / receipt['detail_ref']['path']
    detail_raw = detail.read_bytes()
    assert result['replay']['code'] == code and marker in detail_raw.decode('utf-8')
    claims, _ = read_products(loop.context.analysis_state, receipt)
    total, = [claim for claim in claims if claim['basis_refs'][0]['result_path'] == ['result_data', 'total']]
    assert total['value'] == 150 and total['target']['parameters']['code'] == code
    assert read_products(loop.context.analysis_state, receipt, for_display=True)[0] == []
    method_text = 'The selected raw program output is retained; professional validation remains unresolved.'

    class Review(_NativeProductModel):

        def observe_host_review(self, request):
            super().observe_host_review(request)
            assert any((claim['id'] == total['id'] and claim['target']['parameters']['code'] == code for claim in request['claims']))
    reviewer = Review('', None, None, None, [], review_original=original, review_proposals=[declaration], authorization_permissions='all')
    reviewer.review_texts = {method_text}
    reviewer.review_execution_data = {encode({'total': 150.0})}
    loop.auxiliary_llm_client = reviewer
    snapshot = component_snapshot(loop)
    body, error = component_candidate(loop, snapshot=snapshot, sections=[{'requirement_ids': [root['id']], 'parts': [{'kind': 'claim', 'ref': total['id']}, {'kind': 'text', 'purpose': 'interpretation', 'claim_refs': [total['id']], 'text': method_text}]}], selected={('claim', total['id']): [root['id']]})
    assert error is None and '150' in body and (marker not in body) and (method_text in body)
    assert persist_component_answer(loop, {'role': 'assistant'}, body) is None
    ref = loop.context.analysis_state.accepted_answers[-1]
    answer = read_answer(loop.session_id, ref)
    original_path = cfg.sessions_resolved / loop.session_id / ref['path']
    original_raw = original_path.read_bytes()
    assert marker in original_raw.decode('utf-8')
    private = next((claim for claim in answer['source_snapshot']['claims'] if claim['id'] == total['id']))
    assert private['target']['parameters']['code'] == code
    view, _ = build_view(answer, 'turn')
    public, = view['claims']
    assert public['value'] == 150 and public['target']['tool'] == 'run_python' and ('parameters' not in public['target'])
    assert 'scope' not in public and 'limitations' not in public and (marker not in encode(view))
    assert view['method_detail_status'] == 'unknown' and view['body'] == body
    assert any((part['kind'] == 'text' and total['id'] in part.get('claim_refs', []) for part in view['parts']))
    assert view['source_versions'][total['id']] == [{'dataset': 'orders', 'version_id': private['basis_refs'][0]['data_identities']['orders']['version_id']}]
    pages = []
    offset = 0
    while True:
        page = source_page(loop.context, ref['path'], expected_sha256=ref['sha256'], source_answer=ref['answer_id'], scope='turn', offset=offset, max_chars=2000, limit=None)
        pages.append(page)
        if page['next_offset'] is None:
            break
        offset = page['next_offset']
    text = ''.join((page['content'] for page in pages))
    assert json.loads(text) == view and pages[0]['view_sha256'] == digest(text)
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == ref))
    from data_agent.session.public_messages import public_messages
    assert marker not in encode(public_messages(saved['messages'], loop.session_id))
    if route == 'automatic':
        old_projection = deepcopy(saved['messages'])
        for row in old_projection:
            if row.get('tool_receipt_ref', {}).get('receipt_id') == rid:
                row.pop('public_summary', None)
        assert marker in encode(old_projection) and marker not in encode(public_messages(old_projection, loop.session_id))
    with create_app().test_client() as http:
        response = http.get('/api/sessions/' + loop.session_id + '/replies/' + reply['reply_id'] + '/evidence')
        assert response.status_code == 200 and response.get_json() == view
        assert response.headers['X-Accepted-Answer-SHA256'] == ref['sha256']
        assert response.headers['X-Accepted-View-SHA256'] == digest(encode(view))
        assert marker not in response.get_data(as_text=True)
    raw = answer['body'].encode('utf-8')
    assert marker.encode() not in raw and method_text.encode() in raw
    assert original_path.read_bytes() == original_raw and detail.read_bytes() == detail_raw
    assert len(author.requests) == 1 and len(reviewer.audit_requests) == 1


@pytest.mark.parametrize('product_kind,accept_code,fault', [('claim', True, None), ('claim', False, None), ('claim', True, 'part_repair'), ('claim', True, 'artifact_write'), ('claim', True, 'session_save'), ('claim', True, 'cancel'), ('claim', True, 'dispatch_sha'), ('effect', True, None), ('claim', True, 'aggregate_only'), ('effect', True, 'part_repair'), ('effect', True, 'artifact_write'), ('effect', True, 'session_save'), ('effect', True, 'cancel'), ('effect', True, 'dispatch_sha')])
def test_exact_execution_text_uses_normal_terminal_once_review_and_saved_answer(engine, product_kind, accept_code, fault, monkeypatch):
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.answer_references import compile_runs, execution_text_catalog
    from data_agent.agent.publication.answer_source import build_view, source_page
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.contracts import encode, digest, ContractError
    from data_agent.session.history import load_session
    from data_agent.web.app import create_app
    from tests.support.publication_inputs import persist_original_data
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt, _NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.native_publication_cases import _operation_spec
    from tests.support.execution_authorization import business_scope as scope
    loop, cfg = engine
    persist_original_data(loop, 'orders', pd.DataFrame({'amount': [40, 50, 60]}))
    marker = 'EXACT_CODE_Alice_1000'
    code = '# ' + marker + ' result=999 ``` <script>unsafe()</script>\n' + ("df=get_dataset('orders')\nresult={'total':float(df['amount'].sum()),'extra':[{'note':'unselected'}]}" if product_kind == 'claim' else "result={'total':40+50+60}")
    args = {'code': code, 'inputs': ['orders'] if product_kind == 'claim' else [], 'outputs': [{'key': 'total', 'kind': 'measurement'}] + ([{'key': 'extra', 'kind': 'table'}] if product_kind == 'claim' else []), 'purpose': 'Compute the total from the original rows.'}
    original = 'Compute the total and show the exact complete program as recorded input; do not present other output products.' if accept_code else 'Compute the total and explain its method; keep program comments and other outputs private.'
    root = native_operation_request(loop, original, ['run_python'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'value', 'parameters': {'python_output': 'total'}}} if product_kind == 'claim' else _operation_spec('run_python', args)
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(datasets=('orders',) if product_kind == 'claim' else (), operations=('python',))
    if product_kind == 'claim':
        permission['output_limits'] = [{'source_ref': 'orders', 'fields': ['amount'], 'row_scope': None, 'granularities': ['aggregate', 'metadata'] if fault == 'aggregate_only' else ['records', 'metadata']}]
    author = authorize_existing_request(loop, permitted=['run_python'], business_scope=permission, proposed=[ToolCall('actual_code', 'run_python', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'run_python', args)
    assert result['result_data']['total'] == 150
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    if product_kind == 'claim':
        claims, _ = read_products(loop.context.analysis_state, receipt)
        total, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['result_data', 'total']]
    else:
        from data_agent.agent.operation_effects import resolve_operation_effect
        total = resolve_operation_effect(session_id=loop.session_id, receipt_id=rid)
        assert total['details']['outputs'] == {'total': 150} and (not total['data_identities'])
    detail = cfg.sessions_resolved / loop.session_id / receipt['detail_ref']['path']
    private_bytes = detail.read_bytes()
    runtime.publication_prompt(loop)
    if product_kind == 'effect':
        assert not loop._publication_runtime.snapshot.as_dict()['claims']
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    if fault == 'aggregate_only':
        assert not any((row['kind'] == 'claim' and row['ref'] == total['id'] for row in model_product_slots(view).values()))
        reviewer = _NativeProductModel('', None, None, None, [], review_original=original, review_proposals=[declaration], expected_result_available=False, authorization_permissions='all')
        loop.auxiliary_llm_client = reviewer
        response = Response(tool_calls=[ToolCall('unproved_raw_aggregate', 'submit_answer', {'products': [], 'content': []})])
        response.request_frame = frame
        body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
        assert error is None and '150' not in body and (marker not in body)
        assert all((row['status'] != 'answered' for row in loop._accepted_answer['requirement_outcomes']))
        assert len(author.requests) == len(reviewer.audit_requests) == 1
        assert json.loads(detail.read_bytes())['result_data']['total'] == 150 and detail.read_bytes() == private_bytes
        assert runtime.commit(loop, {'role': 'assistant'}, body) is None
        reference = loop.context.analysis_state.accepted_answers[-1]
        answer = read_answer(loop.session_id, reference)
        assert next((row for row in answer['source_snapshot']['claims'] if row['id'] == total['id']))['value'] == 150
        public, _ = build_view(answer, 'turn')
        assert '150' not in public['body'] and (not public['claims'])
        assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
        assert len([row for row in loop.context.analysis_state.tool_receipts if row['tool_name'] == 'run_python']) == 1
        return
    slot, = [slot for slot, row in expand_reference_tables(view).items() if row['kind'] == 'execution_text' and row['source_product'] == {'kind': product_kind, 'ref': total['id']} and (row['parameter_path'] == ['code'])]
    product, = [slot for slot, row in model_product_slots(view).items() if row['kind'] == product_kind and row['ref'] == total['id']]
    sources = loop._publication_runtime.execution_texts
    catalog = execution_text_catalog([row for row in sources if row['origin']['product_ref'] == total['id'] and row['origin']['parameter_path'] == ['code']])
    exact_ref, = catalog
    quoted = compile_runs([{'text': 'Recorded program input (not evidence of branch execution):'}, {'ref': exact_ref}], catalog)['text']
    method = 'The sum uses the original amount rows; professional validation remains unresolved.' if product_kind == 'claim' else 'This is the original constant program output; it is not a dataset measurement or method validation.'

    class Review(_NativeProductModel):

        def review_live(self, request):
            disclosure = request['current_disclosure']
            assert disclosure['output_limits'] == permission['output_limits'] and disclosure['decision'] == 'allow'
            assert disclosure['authorization']['response_ref'] == root['execution_authorization']['response_ref']
            assert disclosure['request_id'] == root['source_message_ref']
            parts = [(slot, row) for slot, row in request['parts'].items() if row['kind'] == 'text' and row['text'] == quoted]
            quote_slot, quote = parts[0]
            assert len(parts) == 1 and code in quote['text']
            role, = quote['binding_roles'].values()
            assert role['kind'] == 'execution_text' and role['authority'] == 'execution_parameter_literal_only_not_result_or_execution_coverage'
            assert role['execution_source']['product_ref'] == total['id'] and role['execution_source']['parameter_path'] == ['code']
            response = super().review_live(request)
            if not accept_code:
                returned = json.loads(response.text)
                returned['decisions'][quote_slot] = {'disposition': 'gap', 'reason': 'Original request keeps comments private.'}
                response = Response(text=encode(returned))
            return response
    reviewer = Review('', None, None, None, [], review_original=original, review_proposals=[declaration], authorization_permissions='all')
    reviewer.review_texts = {quoted, method}
    reviewer.review_execution_data = {encode({'total': 150.0 if product_kind == 'claim' else 150})}
    loop.auxiliary_llm_client = reviewer
    response = Response(tool_calls=[ToolCall('exact_terminal', 'submit_answer', {'products': [product], 'content': [{'purpose': 'interpretation', 'text': method}, {'purpose': 'interpretation', 'runs': [{'text': 'Recorded program input (not evidence of branch execution):'}, {'ref': slot}]}]})])
    response.request_frame = frame
    receipts_before = deepcopy(loop.context.analysis_state.tool_receipts)
    if fault == 'part_repair':
        good = deepcopy(response.tool_calls[0].arguments['content'][1])
        response.tool_calls[0].arguments['content'][1]['runs'][-1]['ref'] = 'foreign_execution_text'
        with pytest.raises(ContractError) as error:
            prepare_terminal_draft(loop, response)
        assert error.value.code == 'terminal_parts_repair'
        assert [row['part_id'] for row in error.value.feedback['parts']] == ['content:1']
        repaired_frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
        loop._active_request_frame = repaired_frame
        loop._turn_finalization_recovery_used = True
        replacement = Response(tool_calls=[ToolCall('exact_code_repair', 'submit_answer', {'repair_of': error.value.feedback['repair_of'], 'replacements': [{'part_id': 'content:1', 'content': good}]})])
        replacement.request_frame = repaired_frame
        prepared = prepare_terminal_draft(loop, replacement)
    else:
        prepared = prepare_terminal_draft(loop, response)
    assert loop.context.analysis_state.tool_receipts == receipts_before
    body, error = runtime.publish(loop, prepared)
    assert error is None and '150' in body and ((marker in body) is accept_code) and (method in body)
    assert len(author.requests) == len(reviewer.audit_requests) == 1
    if fault in {'artifact_write', 'session_save', 'cancel', 'dispatch_sha'}:
        import data_agent.session.history as history
        before = history.load_canonical_history(loop.session_id)
        dispatch = cfg.sessions_resolved / loop.session_id / receipt['execution_binding_ref']['path']
        dispatch_bytes = dispatch.read_bytes()
        try:
            with monkeypatch.context() as patch:

                def fail(*args, **kwargs):
                    raise OSError('exact code publication save failure')
                if fault == 'artifact_write':
                    patch.setattr(history, '_write_json_atomic', fail)
                elif fault == 'session_save':
                    patch.setattr(history, 'save_session', fail)
                elif fault == 'cancel':
                    loop._interrupt_event.set()
                else:
                    dispatch.write_bytes(dispatch_bytes + b' ')
                refusal = runtime.commit(loop, {'role': 'assistant'}, body)
                assert refusal and (fault != 'cancel' or refusal == '本轮已停止。')
        finally:
            loop._interrupt_event.clear()
            if fault == 'dispatch_sha':
                dispatch.write_bytes(dispatch_bytes)
        assert history.load_canonical_history(loop.session_id) == before
        assert not loop.context.analysis_state.accepted_answers and (not any((row.get('answer_ref') for row in loop.messages)))
        from data_agent.session.public_messages import public_messages
        assert marker not in encode(public_messages(loop.messages, loop.session_id))
        assert detail.read_bytes() == private_bytes and dispatch.read_bytes() == dispatch_bytes
        assert len(author.requests) == len(reviewer.audit_requests) == 1
        return
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    answer = read_answer(loop.session_id, reference)
    stored = (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes()
    public, catalog = build_view(answer, 'turn')
    assert [row['value'] for row in public['claims']] == ([150] if product_kind == 'claim' else [])
    texts = [row for row in catalog.values() if row['kind'] == 'execution_text']
    assert len(texts) == int(accept_code) and (marker in encode(public)) is accept_code
    if accept_code:
        assert texts[0]['text'] == code and texts[0]['origin']['execution_binding_ref'] == receipt['execution_binding_ref']
        trace, = [row for row in answer['render_trace'] if span_text(answer, row) == quoted]
        assert trace['mechanical_sources']['products'] == [{'kind': product_kind, 'ref': total['id']}]
        assert trace['mechanical_sources']['claims'] == []
    cold = Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))
    assert cold == (public, catalog)
    pages = []
    offset = 0
    while True:
        page = source_page(loop.context, reference['path'], expected_sha256=reference['sha256'], source_answer=reference['answer_id'], scope='turn', offset=offset, max_chars=2000, limit=None)
        pages.append(page)
        if page['next_offset'] is None:
            break
        offset = page['next_offset']
    source = ''.join((page['content'] for page in pages))
    assert json.loads(source) == public and all((page['view_sha256'] == digest(source) for page in pages))
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == reference))
    with create_app().test_client() as http:
        response = http.get('/api/sessions/' + loop.session_id + '/replies/' + reply['reply_id'] + '/evidence')
        assert response.status_code == 200 and response.get_json() == public
        assert response.headers['X-Accepted-Answer-SHA256'] == reference['sha256']
        assert response.headers['X-Accepted-View-SHA256'] == digest(encode(public))
    output = answer['body']
    assert '150' in output and (marker in output) is accept_code
    assert detail.read_bytes() == private_bytes and (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes() == stored


@pytest.mark.parametrize('recovery', ['shell_B', 'part_repair'])
def test_raw_execution_data_survives_real_main_recovery_with_one_review_and_one_execution(engine, recovery):
    import pandas as pd
    from data_agent.llm.client import Response, ToolCall
    from tests.test_native_business_contracts import seed
    from tests.support.publication_runtime import _NativeProductModel, is_publication_review, public_product_slots
    from tests.support.execution_authorization import is_authorization_request
    from tests.support.native_publication_cases import _operation_spec
    from tests.support.execution_authorization import business_scope as scope
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from data_agent.session.history import load_session
    from tests.support.rendered_text import visible_text
    loop, cfg = engine
    seed(loop)
    original = 'Execute the registered program once and publish the exact total as raw program output, preserving its unverified professional-method boundary.'
    method = 'This is actual program execution output; professional-method validation remains unresolved.'
    args = {'code': "df=get_dataset('orders'); result={'total':float(df['amount'].sum())}", 'inputs': ['orders'], 'outputs': [{'key': 'total', 'kind': 'measurement'}], 'purpose': 'original raw execution output'}
    declaration = _operation_spec('run_python', args, ['orders'])
    permission = scope(operations=('python',))
    permission['sources'][0]['fields'] = ['amount']
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': ['amount'], 'row_scope': None, 'granularities': ['records']}]

    class Author(_NativeProductModel):

        def __init__(self):
            super().__init__(original, None, 'run_python', args, [declaration], review_original=original, product_filters=[{'kind': 'effect', 'action': 'run_python'}], authorization_permissions='all')
            self.authorization_scope = permission
            self.review_execution_data = {encode({'total': 180.0})}
            self.review_texts = {method}
            self.terminals = []

        def chat(self, messages, system='', **kwargs):
            if is_authorization_request(kwargs.get('tools')) or is_publication_review(system) or self.actions:
                return super().chat(messages, system=system, **kwargs)
            view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
            assert not any((row.get('readonly') for row in expand_presentation_slots(view)))
            selected = public_product_slots(view, self.product_filters)
            assert len(selected) == 1
            self.terminals.append(recovery)
            if len(self.terminals) == 1:
                if recovery == 'shell_B':
                    return Response(text='{"schema":"forged","schema":"duplicate"}')
                return Response(tool_calls=[ToolCall('bad_original_fragment', 'submit_answer', {'products': selected, 'content': [{'purpose': 'interpretation', 'runs': [{'ref': 'foreign_quantity'}]}]})])
            assert len(self.terminals) == 2
            content = {'purpose': 'interpretation', 'text': method}
            if recovery == 'part_repair':
                tool = next((row.get('function', row) for row in kwargs['tools'] if row.get('function', row)['name'] == 'submit_answer'))
                token = tool['parameters']['properties']['repair_of']['const']
                payload = {'repair_of': token, 'replacements': [{'part_id': 'content:0', 'content': content}]}
            else:
                payload = {'products': selected, 'content': [content]}
            return Response(tool_calls=[ToolCall('bounded_raw_output_recovery', 'submit_answer', payload)])
    author = Author()
    loop.client = loop.auxiliary_llm_client = author
    events = list(loop.stream_turn(original))
    assert not [row for row in events if row['type'] in {'error', 'suspended'}], events
    assert author.terminals == [recovery, recovery] and loop._turn_finalization_recovery_used
    assert len(author.authorization_requests) == len(author.audit_requests) == 1
    receipts = [row for row in loop.context.analysis_state.tool_receipts if row['tool_name'] == 'run_python']
    assert len(receipts) == 1 and len(loop.context.analysis_state.accepted_answers) == 1
    reference = loop.context.analysis_state.accepted_answers[0]
    answer = read_answer(loop.session_id, reference)
    assert 'Python程序输出：{"total":180.0}' in visible_text(answer['body']) and method in answer['body']
    assert not any((row['kind'] == 'claim' and row['disposition'] == 'accepted' for row in answer['render_trace']))
    assert all((row['status'] == 'answered' for row in answer['requirement_outcomes']))
    readonly = [row for row in answer['render_trace'] if row.get('presentation_position', {}).get('readonly')]
    assert len(readonly) == 1 and readonly[0]['disposition'] == 'accepted'
    public, _ = build_view(answer, 'turn')
    assert not public['claims'] and '180.0' in public['body']
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == reference))
    assert '180.0' in answer['body']


from tests.support.component_drafts import component_snapshot,component_candidate,persist_component_answer
import json as _component_json
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
@pytest.mark.parametrize('original',['  保留开头与结尾  \n','原文后有空格   ', '  Ω𝄞原文\r\n第二行   \r\n'*180])
def test_exact_accepted_answer_evidence_preserves_whitespace_and_source_binding(engine,original,monkeypatch):
    from tests.test_trusted_publication_runtime import request
    from data_agent.agent.publication.contracts import encode
    from data_agent.session.history import load_session
    from data_agent.web.app import create_app
    loop,cfg=engine
    from tests.support.publication_runtime import _NativeProductModel
    loop.auxiliary_llm_client=_NativeProductModel('',None,None,None,[],
        review_original='请解释一般分析方法',terminal_content=[{'purpose':'knowledge','text':original}])
    request(loop,'请解释一般分析方法',kind='knowledge');snap=component_snapshot(loop);rid=snap.as_dict()['requirements'][0]['id'];body,error=component_candidate(loop,snapshot=component_snapshot(loop),sections=_component_json.loads(encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':[rid],'parts':[{'kind':'text','purpose':'knowledge','text':original,'claim_refs':[]}]}]})).get('sections', []));assert error is None and body==original;assert persist_component_answer(loop,{'role':'assistant'},body) is None;message=load_session(loop.session_id)['messages'][-1]
    from data_agent.session.public_messages import read_accepted_reply
    assert read_accepted_reply(message,loop.session_id)['body']==original
    reference=message['answer_ref']
    path=cfg.sessions_resolved/loop.session_id/reference['path'];raw=path.read_bytes()
    with create_app().test_client() as http:
        response=http.get('/api/sessions/'+loop.session_id+'/replies/'+message['reply_id']+'/evidence')
        assert response.status_code==200 and response.get_json()['body']==original
        assert response.headers['X-Accepted-Answer-SHA256']==reference['sha256']
    assert path.read_bytes()==raw and read_accepted_reply(message,loop.session_id)['body']==original
    from data_agent.agent.publication import accepted_answers, answer_source, answer_references
    counts={'parse':0,'catalog':0,'serialize':0}
    parse=accepted_answers._parse_accepted_answer
    catalog=answer_references.build_reference_catalog
    serialize=answer_source.encode
    def parsed(*args,**kwargs):
        counts['parse']+=1
        return parse(*args,**kwargs)
    def referenced(*args,**kwargs):
        counts['catalog']+=1
        return catalog(*args,**kwargs)
    def serialized(value):
        if isinstance(value,dict) and value.get('schema')==answer_source.VIEW:
            counts['serialize']+=1
        return serialize(value)
    monkeypatch.setattr(accepted_answers,'_parse_accepted_answer',parsed)
    monkeypatch.setattr(answer_references,'build_reference_catalog',referenced)
    monkeypatch.setattr(answer_source,'encode',serialized)
    segment={};pages=[];offset=0
    args=dict(path=reference['path'],expected_sha256=reference['sha256'],
        source_answer=reference['answer_id'],scope='turn',max_chars=2000,limit=None)
    while True:
        page=answer_source.source_page(loop.context,**args,offset=offset,reads=segment)
        assert page['offset']==offset and page['returned_chars']<=2000
        assert page['end_offset']==offset+len(page['content'])
        pages.append(page)
        if page['next_offset'] is None:break
        assert page['next_offset']>offset
        offset=page['next_offset']
    text=''.join(page['content'] for page in pages)
    assert json.loads(text)==response.get_json() and json.loads(text)['body']==original
    assert {page['view_sha256'] for page in pages}=={'sha256:'+hashlib.sha256(text.encode('utf-8')).hexdigest()}
    assert all(page['total_chars']==len(text) and page['total_bytes']==len(text.encode('utf-8')) for page in pages)
    assert counts=={'parse':1,'catalog':1,'serialize':1}
    if 'Ω' in original:assert len(pages)>1 and '\r\n' in json.loads(text)['body']
    # Cached decoding cannot hide changed bytes, even on offset zero or a later
    # page. A new immutable read segment parses independently after recovery.
    try:
        path.write_bytes(raw+b' ')
        for changed_offset in {0,offset}:
            with pytest.raises(accepted_answers.ContractError,match='摘要'):
                answer_source.source_page(loop.context,**args,offset=changed_offset,reads=segment)
    finally:path.write_bytes(raw)
    fresh=answer_source.source_page(loop.context,**args,offset=0,reads={})
    assert fresh==pages[0]
    assert counts=={'parse':2+len({0,offset}),'catalog':2,'serialize':2}
    assert path.read_bytes()==raw



@pytest.mark.parametrize("route", ["public", "grouped", "writer"])
def test_s3_r07_historical_reply_collision_is_read_only(route):
    from copy import deepcopy
    from data_agent.session.public_messages import assign_reply_ids, public_messages, assistant_replies
    # Real archived AA/reference bytes qualify the identity preflight. Only
    # the colliding presentation ID/notice is constructed in this grouping
    # witness; protocol read-only behavior has its own session API witness.
    import hashlib
    from pathlib import Path
    root = Path(__file__).parent / 'fixtures' / 'h03_legacy_execution'
    original_bytes = (root / 'original_answer.json').read_bytes()
    state_bytes = (root / 'original_first_snapshot.json').read_bytes()
    assert hashlib.sha256(original_bytes).hexdigest() == 'f8ecb3f176d7e30bdb920082c87a0a44da8bb3a444d1ca5981c5940033bc669f'
    assert hashlib.sha256(state_bytes).hexdigest() == '686b10432a88550c70365b670f0e08be91167832c64d317a29f984708505c182'
    accepted = json.loads(original_bytes)
    state = json.loads(state_bytes)['analysis']['state']
    reference = next(ref for ref in state['accepted_answers'] if ref['answer_id'] == accepted['answer_id'])
    assert reference['sha256'] == 'sha256:' + hashlib.sha256(original_bytes).hexdigest()
    answer = {'role':'assistant', 'content':accepted['body'], 'reply_id':'original_reply',
              'answer_id':accepted['answer_id'], 'answer_ref':deepcopy(reference),
              'answer_sha256':accepted['content_sha256']}
    notice = {"role": "assistant", "content": "执行失败：冲突回答。", "reply_id": "original_reply"}
    messages = [{"role": "user", "content": "计算全表记录数。"}, answer, notice]
    original = deepcopy(messages)
    if route == "writer":
        assign_reply_ids(messages)
        assert messages == original, "Saving legacy history must not migrate persisted reply identities."
        return
    project = public_messages if route == "public" else assistant_replies
    replies = [m for m in project(messages, "historical_collision") if m.get("role", "assistant") == "assistant"]
    assert messages == original
    assert replies == [m for m in project(messages, "historical_collision") if m.get("role", "assistant") == "assistant"]
    assert len(replies) == 2
    assert replies[0]["reply_id"] == answer["reply_id"] and replies[0]["content"] == answer["content"]
    assert replies[0]["answer_ref"] == answer["answer_ref"]
    assert replies[1]["reply_id"].startswith("legacy_") and replies[1]["reply_id"] != answer["reply_id"]
    assert replies[1]["content"] == notice["content"] and not replies[1].get("answer_ref")
