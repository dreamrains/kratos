"""Exact public old-answer reads, with private proofs owned by the host.

No new fact store or execution permission. Views are deterministic projections
of the existing canonical answer; delivery evidence lives on original messages.
"""
from copy import deepcopy
import json

from data_agent.agent.publication.contracts import ContractError, digest, encode
from data_agent.agent.publication.renderer import accepted_render_rows, rendered_text

MODE = 'accepted_answer'
PAGE = 'accepted_answer_source_page.v1'
VIEW = 'accepted_answer_source_view.v1'
REWRITE_CHOICE = 'rewrite_answer_choice.v1'


def _rewrite_choice_rows(context, original, answer_ids):
    """Verify the proposed canonical reply identities without opening their bodies."""
    from data_agent.config import get_config
    from data_agent.session.history import load_canonical_history
    from data_agent.session.public_messages import _expanded_public_history
    from data_agent.agent.publication.history_origins import CanonicalAnswerOrigins
    from data_agent.agent.publication.accepted_answers import read_answer

    history = load_canonical_history(context.session_id)
    messages = _expanded_public_history(history.messages, context.session_id, strict=True)
    requests = [m for m in messages if m.get('role') == 'user' and m.get('request_id') == original]
    if len(requests) != 1:
        return None, []
    origins = CanonicalAnswerOrigins(context.analysis_state, lambda ref: read_answer(context.session_id, ref),
                                     sessions_root=get_config().sessions_resolved)
    rows = []
    for root, _, reply, _ in origins.headers(messages, before_request=original):
        if root.get('lifecycle_status') == 'active' and reply['answer_ref']['answer_id'] in answer_ids:
            rows.append({'answer_ref': deepcopy(reply['answer_ref']), 'reply_id': reply['reply_id'],
                         'request_text': root['original_text'], 'request_id': root['source_message_ref']})
    return requests[0]['content'], rows


def _rewrite_options(rows):
    from data_agent.agent.confirmation.models import ConfirmationOption

    return tuple(ConfirmationOption(value=row['answer_ref']['answer_id'],
        label=f"第 {index} 份：{row['request_text'][:160]}", description='对应已保存的准确原答')
        for index, row in enumerate(rows, 1))


def build_rewrite_choice(loop, frame, arguments, view, products):
    from data_agent.agent.confirmation.models import AnswerMode, QuestionCandidate

    frame.validate(loop)
    ids = {view.get('answer_slots', {}).get(slot) for slot in arguments['source_answers']}
    baselines = products.get('baseline_views', {})
    if None in ids or len(ids) < 2 or len(ids) != len(arguments['source_answers']):
        raise ContractError('execution_reference_unresolved', '请提供本轮不同的原答候选。')
    original, rows = _rewrite_choice_rows(loop.context, frame.request_id, ids)
    if (original is None or any(aid in original for aid in ids) or len(rows) != len(ids)
            or {row['answer_ref']['answer_id'] for row in rows} != ids
            or any(baselines.get(row['answer_ref']['answer_id'], {}).get('answer_ref') != row['answer_ref'] for row in rows)):
        raise ContractError('execution_reference_unresolved', '本次候选及准确原答身份不可核。')
    binding = {'request_id': frame.request_id, 'request_sha256': digest(original), 'answers': rows,
               'scope': arguments['scope'], 'audience': arguments['audience']}
    version = digest(encode(binding))
    return QuestionCandidate(confirmation_id='rewrite_'+version[-24:], session_id=loop.session_id,
        turn_id=frame.turn_id, decision_key=loop.session_id+':rewrite:'+version,
        source=REWRITE_CHOICE, operation='rewrite_answer', question='请选择要改写的原答。',
        decision_impact='选择决定本轮要保留的准确结果与口径。', answer_mode=AnswerMode.SINGLE_SELECT,
        options=_rewrite_options(rows), blocking_surfaces=('publication',), skippable=False,
        resolution_action='record_confirmation_answer', data_version=version, spec_version=REWRITE_CHOICE,
        resolution_params={'decision_kind':'goal_choice', 'missing_value':'确切原答',
                           'affected_operations':['rewrite_answer'], 'rewrite_choice': binding})


def rewrite_choice_is_current(context, record):
    try:
        binding = record.resolution_params['rewrite_choice']
        answer_ids = {row['answer_ref']['answer_id'] for row in binding['answers']}
        original, rows = _rewrite_choice_rows(context, binding['request_id'], answer_ids)
        return (record.session_id == context.session_id and record.spec_version == REWRITE_CHOICE
                and original is not None and digest(original) == binding['request_sha256']
                and len(answer_ids) >= 2 and len(rows) == len(answer_ids)
                and rows == binding['answers'] and record.options == _rewrite_options(rows)
                and record.data_version == digest(encode(binding)))
    except (OSError, ValueError, KeyError, TypeError):
        return False


def selected_rewrite_is_current(loop, record, selected):
    from data_agent.agent.publication.accepted_answers import answer_sources_current, read_answer

    refs = [row['answer_ref'] for row in record.resolution_params['rewrite_choice']['answers']
            if row['answer_ref']['answer_id'] == selected]
    if len(refs) != 1:
        return False
    try:
        return answer_sources_current(loop, read_answer(loop.session_id, refs[0])['source_snapshot'])
    except (OSError, ValueError, KeyError, TypeError):
        return False




def _required_method_paths(product, kind, members, *, method_members):
    """Finite producer method members for this published value, not its proof."""
    from .presentation_scope import product_detail_paths
    from .native import method_members as producer_members
    target=product.get('target',{})
    tool=target.get('tool',product.get('action'))
    effect=kind=='effect'
    prefix=['details' if effect else 'target']
    if kind=='artifact':return None
    if tool=='run_python':return None  # execution output is no professional method proof
    if effect and tool in {'start_analysis','continue_analysis','record_analysis_spec',
            'record_data_requirement','record_evidence_record','withdraw_current_analysis',
            'replace_current_analysis_source','export_data'}:return []
    paths=None
    methods=product.get('details',{}) if effect else target
    if tool=='curve_fitting' and methods.get('curve_observation'):
        from data_agent.tools.curve_fitting import curve_point_method_items
        method=methods['curve_observation'];point=target.get('curve_point')
        if point is not None or members:
            paths=[['target','curve_observation',*row[0]] for row in producer_members(tool,method,members=method_members) if row[6]]
            selected=members or [{'kind':'quantity','path':[]}]
            for member in selected:
                path=member['path'];actual=point
                if actual is None:
                    if len(path)!=2 or type(path[0]) is not int:return None
                    actual=product['value'][path[0]]
                base=['target','curve_point'] if point is not None else ['value',path[0]]
                paths.extend([*base,*row[0]] for row in curve_point_method_items(actual,target['parameters'],member['kind'],members=method_members))
    elif tool=='synthesize_time_series' and methods.get('synthesis_method'):
        from data_agent.tools.multifile import synthesis_contribution_items
        base=[*prefix,'synthesis_method'];items=producer_members(tool,methods['synthesis_method'],members=method_members)
        if members:
            paths=[[*base,*row[0]] for row in items if row[5] is None]
            for member in members:
                path=member['path']
                if len(path)!=2 or member['kind']!='quantity':return None
                detail=target.get('synthesis_contributions',())[path[0]][path[1]]
                paths.extend(['target','synthesis_contributions',*path,*row[0]] for row in synthesis_contribution_items(detail,members=method_members))
        else:paths=[[*base,*row[0]] for row in items if row[6]]
    elif tool in {'forecast','contribute_decomposition'}:
        if tool=='forecast':
            key='forecast_method'
        else:
            key='contribution_method'
        if key not in methods:return None
        paths=[[*prefix,key,*row[0]] for row in producer_members(tool,methods[key],members=method_members) if row[6]]
        if tool=='forecast':
            indices=sorted({row['path'][0] for row in members if len(row['path'])==2}) if members else range(len(product['value'])) if product['basis_refs'][0]['result_path']==['forecast'] else ()
            paths.extend(['value',index,'date'] for index in indices)
    if paths is None:
        paths=product_detail_paths([] if effect else [product],[product] if effect else [],
            method_members=method_members).get(product['id'])
    return None if paths is None else [path for path in paths if path!=['label'] and path[1:2]!=['input_views']]


def _method_detail_status(answer, products, rendered, quantities, parts, product_traces, context_members, *, spans=None, method_members=None):
    _render_spans = {} if spans is None else spans
    method_cache = {} if method_members is None else method_members
    statuses=[]
    selected={(row['kind'],row['ref']) for row in parts if row['kind'] in products}
    selected.update(('claim',cid) for cid,_,_ in quantities)
    quantity_by_claim={}
    for cid,path,role in sorted(quantities):
        quantity_by_claim.setdefault(cid,[]).append({'kind':role,'claim_id':cid,'path':strict_loads(path)})
    for kind,ref in sorted(selected):
        product=products[kind][ref]
        members=quantity_by_claim.get(ref,[]) if kind=='claim' and ref not in rendered else []
        try:
            expected=_required_method_paths(product,kind,members,method_members=method_cache)
        except (KeyError,IndexError,TypeError,ValueError,AssertionError):
            expected=None  # old producer metadata cannot certify new coverage
        if expected is None:
            statuses.append('unknown');continue
        if not expected:
            statuses.append('not_applicable' if kind=='effect' else 'complete');continue
        traces=product_traces.get((kind,ref),())
        actual=accepted_product_detail_paths(answer,kind,ref,members=members or None,
            traces=traces,context_members=context_members, spans=_render_spans)
        recorded=any('product_detail_paths' in row for row in traces)
        statuses.append('complete' if all(path in actual for path in expected) else 'partial' if recorded else 'unknown')
    if any(row['kind']=='hypothesis' for row in parts):statuses.append('unknown')
    return next((status for status in ('partial','unknown','complete') if status in statuses),'not_applicable')


def build_view(answer, scope, *, spans=None, method_members=None, reads=None):
    """Project saved render identities, never match prose to equal numbers."""
    views = reads.setdefault('views', {}) if reads is not None else {}
    read_key = (id(answer), scope)
    if read_key in views and views[read_key][0] is answer:
        return views[read_key][1:]
    _render_spans = {} if spans is None else spans
    from data_agent.agent.publication.answer_references import build_reference_catalog, terminal_reference_catalog, reference_slots, execution_text_catalog
    if scope not in {'turn', 'session'}:
        raise ContractError('answer_source_scope', '原答读取范围须为turn或session。')
    from .renderer import product_label
    claims = {c['id']: c for c in answer['source_snapshot']['claims']}
    rendered = set()
    quantities = set()
    parts = []
    execution_catalog = {}
    product_digests = {}
    products = {kind:{row['id']:row for row in answer['source_snapshot'].get(key, ())}
                for kind,key in (('claim','claims'),('artifact','artifacts'),('effect','effects'))}
    traces=tuple(accepted_render_rows(answer,visible=True, spans=_render_spans))
    text_parts={}
    for trace in traces:
        if trace['kind']=='text':text_parts.setdefault(trace['part_id'],[]).append(trace)
    context_members={}
    context_parts=set()
    for trace in traces:
        if 'scope_bindings' in trace:
            context_members[id(trace)]=method_context_members(answer,trace,text_parts=text_parts, spans=_render_spans)
            context_parts.update(binding['part_id'] for binding in trace['scope_bindings'])
    product_traces={}
    for trace in traces:
        owners=([(trace['kind'],trace['ref'])] if trace['kind'] in products else [])
        if trace['kind']=='limitation':
            owners.extend((kind,trace['ref']) for kind,table in products.items() if trace.get('ref') in table)
        owners.extend(('claim',cid) for cid in dict.fromkeys(
            row['claim_id'] for row in context_members.get(id(trace),())))
        for owner in dict.fromkeys(owners):product_traces.setdefault(owner,[]).append(trace)
    for trace in traces:
        if trace['kind'] == 'claim':
            rendered.add(trace['ref'])
        bindings = trace.get('host_bindings', [])
        for binding in bindings:
            proof = binding.get('proof', {})
            if binding.get('kind') == 'execution_text':
                origin = proof.get('origin', {})
                product = products.get(origin.get('product_kind'), {}).get(origin.get('product_ref'))
                if product is not None:
                    key=(origin['product_kind'],origin['product_ref'])
                    if key not in product_digests:product_digests[key]=digest(encode(product))
                if product is None or origin.get('product_sha256') != product_digests[key]:
                    raise ContractError('answer_source_execution_text', '已发表执行文本的准确产品原件不一致。')
                exact = execution_text_catalog([{key:deepcopy(proof[key]) for key in ('text','origin')}])
                span, text = binding['source'], rendered_text(answer, trace, spans=_render_spans)
                text_sha256 = _render_spans[(id(answer['body']), trace['start'], trace['end'])][2]
                if (binding.get('text_sha256') != text_sha256
                        or not 0 <= span['start'] < span['end'] <= len(text)
                        or text[span['start']:span['end']] != binding['literal']):
                    raise ContractError('answer_source_execution_text', '执行文本不是原答实际接受的准确文字。')
                execution_catalog.update(exact)
            for operand in [proof,*proof.get('bindings',())]:
                path=operand.get('path',operand.get('value_path'))
                if operand.get('claim_id') in claims and path is not None:
                    kind=operand.get('kind','quantity' if 'value_path' in operand else binding.get('kind'))
                    if kind in {'quantity','coordinate'}:quantities.add((operand['claim_id'],encode(path),kind))
        part={k:deepcopy(trace[k]) for k in ('kind','ref','start','end','claim_refs') if k in trace}
        if trace.get('scope_bindings') or trace['part_id'] in context_parts:part['part_id']=trace['part_id']
        if trace.get('scope_bindings'):
            part.update({key:deepcopy(trace[key]) for key in ('scope_bindings','product_detail_paths') if key in trace})
        parts.append(part)
    ids = rendered | {cid for cid, _, _ in quantities}
    # A rendered leaf offers that exact operand, not the rest of its private
    # table/series. Whole scalar bindings already select their complete value.
    public_claims=rendered | {cid for cid,path,kind in quantities if path==encode([]) and kind=='quantity'}
    catalog = build_reference_catalog([claims[cid] for cid in sorted(ids)])
    catalog = {ref: row for ref, row in catalog.items() if row.get('claim_id') in rendered
               or (row.get('claim_id'),encode(row.get('path')),row['kind']) in quantities}
    for row in catalog.values():
        if row['kind']=='quantity' and row['claim_id'] not in rendered:
            row['coordinate']=None
    catalog.update(execution_catalog)
    operands = terminal_reference_catalog(catalog)
    # A selected string does not publish arbitrary keys elsewhere in its
    # parameter tree. Exact paths remain in the private source binding and
    # current author catalogue, not automatic public method metadata.
    for row in operands.values():
        if row['kind']=='execution_text':
            row.pop('parameter_path', None)
    slots = reference_slots(operands)
    source_versions={}
    evidence_refs={ref for trace in traces for ref in trace.get('evidence_refs',())}
    text_products={row['origin']['product_ref'] for row in execution_catalog.values()}
    selected_products={row['ref'] for row in parts if row['kind'] in {'artifact','effect'}} | evidence_refs | text_products
    for product in [*(claims[cid] for cid in sorted(ids | ((evidence_refs | text_products) & claims.keys()))),
                    *(row for key in ('artifacts','effects') for row in answer['source_snapshot'].get(key,())
                      if row['id'] in selected_products)]:
        versions={(name,identity['version_id']) for basis in product.get('basis_refs',())
                  for name,identity in basis['data_identities'].items() if identity.get('version_id')}
        for identities in (product.get('data_identities',{}),product.get('target',{}).get('data_identities',{})):
            versions.update((name,identity['version_id']) for name,identity in identities.items() if identity.get('version_id'))
        if versions:source_versions[product['id']]=[{'dataset':name,'version_id':version} for name,version in sorted(versions)]
    selected_hypotheses={row['ref'] for row in parts if row['kind']=='hypothesis'}
    for part in answer['source_snapshot'].get('hypotheses',()):
        identity=part.get('source_data_identity',{})
        if part['hypothesis_id'] in selected_hypotheses and identity.get('version_id'):
            source_versions[part['hypothesis_id']]=[{'dataset':part['dataset'],'version_id':identity['version_id']}]
    def published_label(claim):
        if claim.get('target',{}).get('tool')!='curve_fitting':return claim['label']
        if claim['id'] not in rendered:return '观测值'
        return product_label(claim,allowed_paths=accepted_product_detail_paths(answer,'claim',claim['id'],
            traces=product_traces.get(('claim',claim['id']),()),context_members=context_members, spans=_render_spans))
    view = {'schema': VIEW, 'answer_id': answer['answer_id'], 'scope': scope,
            'content_sha256': answer['content_sha256'], 'body': answer['body'],
            'parts': parts, 'answer_references': {slot: operands[ref] for slot, ref in slots.items()},
            # A selected result is not a public grant for its entire execution
            # context. Internal SDK/review consumers retain the complete target.
            # Method/field identities are closed producer facts; public method
            # prose remains the exact retained body, including its limitations.
            'claims': [dict({k:deepcopy(c[k]) for k in ('id','value','unit')},
                            label=published_label(c),
                           target={k:deepcopy(c['target'][k]) for k in ('dataset','tool','statistic','metric') if k in c['target']})
                       for cid, c in claims.items() if cid in public_claims],
            'source_versions':source_versions,
            'method_detail_status':_method_detail_status(answer,products,rendered,quantities,parts,product_traces,context_members,
                spans=_render_spans,method_members=method_members),
            'products': [{k: row[k] for k in ('kind', 'ref')} for row in parts
                         if row['kind'] in {'claim', 'artifact', 'effect'}]}
    views[read_key] = (answer, view, catalog)
    return view, catalog


def _encoded_view(answer, scope, *, reads=None, spans=None, method_members=None):
    """Serialize the existing public projection once per immutable read segment."""
    texts = reads.setdefault('source_texts', {}) if reads is not None else {}
    key = (id(answer), scope)
    if key not in texts or texts[key][0] is not answer:
        view, catalog = build_view(answer, scope, reads=reads, spans=spans, method_members=method_members)
        text = encode(view)
        texts[key] = (answer, view, catalog, text, digest(text), len(text.encode('utf-8')))
    return texts[key][1:]


def source_page(context, path, *, expected_sha256, source_answer, scope, offset, max_chars, limit, reads=None):
    """Rebuild exact public bytes, also used by historical receipt verification.

    Actual dispatch separately qualifies its offered slot through RequestFrame;
    a historical read receipt itself grants neither data access nor fact trust.
    """
    from data_agent.agent.publication.accepted_answers import read_answer
    refs = [r for r in context.analysis_state.accepted_answers
            if r['path'] == path and r['sha256'].removeprefix('sha256:') == expected_sha256.removeprefix('sha256:')]
    if len(refs) != 1 or not source_answer:
        raise ContractError('answer_source_identity', '来源视图须绑定准确登记原答、原SHA及已提供槽。')
    from .accepted_answers import _answer_read_scope
    if reads is None:
        reads = _answer_read_scope(context.session_id)
    answer = read_answer(context.session_id, refs[0], reads=reads)
    _, _, text, view_sha, byte_count = _encoded_view(answer, scope, reads=reads)
    if type(offset) is not int or not 0 <= offset <= len(text):
        raise ValueError('offset exceeds source view')
    if type(max_chars) is not int or not 1 <= max_chars <= 2000:
        raise ValueError('max_chars must be 1 to 2000')
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError('limit must be a positive integer or null')
    content = text[offset:offset + max_chars]
    if limit is not None:
        content = ''.join(content.splitlines(keepends=True)[:limit])
    end = offset + len(content)
    return {'schema_version': PAGE, 'path': path, 'sha256': refs[0]['sha256'].removeprefix('sha256:'),
            'answer_id': answer['answer_id'], 'scope': scope, 'view_sha256': view_sha,
            'content_sha256': answer['content_sha256'], 'offset': offset, 'end_offset': end,
            'next_offset': end if end < len(text) else None, 'total_chars': len(text),
            'total_bytes': byte_count, 'returned_chars': len(content),
            'content': content, 'limit': limit, 'max_chars': max_chars,
            'text_view': '准确公开来源视图；SHA绑定私有原件，view_sha256另绑定完整视图；offset按Unicode字符计算。'}


def _page(content):
    try:
        row = json.JSONDecoder().raw_decode(content)[0]
        return row if isinstance(row, dict) and row.get('schema_version') in {PAGE, 'file_page.v1'} else None
    except (ValueError, TypeError):
        return None


def _request_id(loop):
    from data_agent.agent.request_context import current_request_message
    return current_request_message(loop.session_id, loop.messages).get('request_id', '')


def source_delivery_checkpoint(loop, request_id=None):
    """Index original closed requests in the existing meta checkpoint only."""
    from data_agent.session.history import _read_meta_file, _session_dir
    request_id = _request_id(loop) if request_id is None else request_id
    cached = getattr(loop, '_source_delivery', None)
    if not isinstance(cached, dict) or cached.get('request_id') != request_id:
        value = _read_meta_file(_session_dir(loop.session_id)).get('source_delivery', {})
        if (not isinstance(value, dict) or set(value) != {'schema', 'request_id', 'requests'}
                or value.get('schema') != 'source_delivery_checkpoint.v1'
                or value.get('request_id') != request_id or not isinstance(value.get('requests'), list)):
            value = {'schema': 'source_delivery_checkpoint.v1', 'request_id': request_id, 'requests': []}
        loop._source_delivery = deepcopy(value)
    return deepcopy(loop._source_delivery)


def _closed_requests(loop, request_id):
    from data_agent.config import get_config
    state = source_delivery_checkpoint(loop, request_id)
    root = get_config().sessions_resolved / loop.session_id
    for reference in state['requests']:
        try:
            if not isinstance(reference, dict) or set(reference) != {'path', 'sha256'}:
                continue
            sha = reference['sha256']
            expected = 'tool_outputs/provided_source_' + sha.removeprefix('sha256:') + '.json'
            if reference['path'] != expected or len(sha) != 71 or not sha.startswith('sha256:'):
                continue
            path = root / expected
            if not path.resolve().is_relative_to((root / 'tool_outputs').resolve()):
                continue
            raw = path.read_bytes()
            if digest(raw.decode('utf-8')) != sha:
                continue
            proof = json.loads(raw)
            if (proof.get('schema') == 'provided_source_request.v1' and proof.get('request_id') == request_id
                    and proof.get('response_closed') is True and isinstance(proof.get('request', {}).get('messages'), list)):
                yield proof['request']
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue  # no original request proof, no provided-page authority


def provided_outputs(loop, request_id=None):
    """Current-request transport frontier, reconstructed from original proof."""
    request_id = _request_id(loop) if request_id is None else request_id
    cached = getattr(loop, '_provided_tool_outputs', {})
    outputs = set(cached.get('outputs', ())) if cached.get('request_id') == request_id else set()
    for request in _closed_requests(loop, request_id):
        outputs.update(_provided_output_keys(request))
    return outputs


def _provided_output_keys(request):
    return {(m.get('tool_call_id'), digest(m['content']).removeprefix('sha256:'))
            for m in request['messages'] if m.get('role') == 'tool' and isinstance(m.get('content'), str)}


def record_provided(loop, frame, request):
    """After full response/frame closure; never edit canonical messages."""
    from data_agent.config import get_config
    from data_agent.session.history import _read_meta_file
    from data_agent.utils.atomic_files import write_bytes_atomic
    cached = getattr(loop, '_provided_tool_outputs', {})
    if cached.get('request_id') != frame.request_id:
        cached = loop._provided_tool_outputs = {'request_id': frame.request_id, 'outputs': set()}
    cached['outputs'].update(_provided_output_keys(request))
    if not any(m.get('role') == 'tool' and _page(m.get('content')) for m in request['messages']):
        return
    proof = {'schema': 'provided_source_request.v1', 'request_id': frame.request_id,
             'turn_id': frame.turn_id, 'history_digest': frame.history_digest,
             'sources_json': frame.sources_json, 'response_closed': True, 'request': request}
    raw = encode(proof).encode('utf-8')
    sha = digest(raw.decode('utf-8'))
    relative = 'tool_outputs/provided_source_' + sha.removeprefix('sha256:') + '.json'
    root = get_config().sessions_resolved / loop.session_id
    state = source_delivery_checkpoint(loop, frame.request_id)
    reference = {'path': relative, 'sha256': sha}
    if reference not in state['requests']:
        state['requests'].append(reference)
    try:
        with loop._tool_lock:
            (root / 'tool_outputs').mkdir(parents=True, exist_ok=True)
            write_bytes_atomic(root / relative, raw)
            meta = _read_meta_file(root)
            if not meta and (root / 'meta.json').exists():
                raise ValueError('Existing session metadata is unavailable')
            write_bytes_atomic(root / 'meta.json', encode(dict(meta, source_delivery=state)).encode('utf-8'))
            loop._source_delivery = state
    except (OSError, ValueError, TypeError) as exc:
        raise ContractError('source_delivery_checkpoint', '闭合请求的读取证明未能可靠保存。') from exc


def complete_reads(loop, request_id, *, answer_reads=None):
    """Receipt pages intersect actual outgoing or exact closed request pages.

    Pending pages belong to the outgoing frame; only that frame's validated
    response can use them. The meta index never proves a page by itself.
    """
    from data_agent.agent.publication.facts import load_receipt_result
    roots = {r['id'] for r in loop.context.analysis_state.answer_requirements
             if r.get('source_message_ref') == request_id}
    receipts = [r for r in loop.context.analysis_state.tool_receipts
                if r['tool_name'] == 'read_file' and r.get('request_requirement_id') in roots]
    if not receipts:
        return set()
    pages = {}
    requests = list(_closed_requests(loop, request_id))
    requests.append({'messages': loop._provider_messages() or []})
    for request in requests:
        for message in request['messages']:
            page = _page(message.get('content')) if message.get('role') == 'tool' else None
            if page is not None:
                pages.setdefault(message.get('tool_call_id'), set()).add(encode(page))
    spans = {}
    for receipt in receipts:
        try:
            candidates = pages.get(receipt['tool_call_id'], ())
            if not candidates or not receipt['method_parameters'].get('expected_sha256'):
                continue
            _, _, result, _ = load_receipt_result(session_id=loop.session_id, receipt_id=receipt['id'],answer_reads=answer_reads)
            if encode(result) not in candidates:
                continue
            if result.get('schema_version') == PAGE:
                key = (result['path'], result['sha256'], result['scope'], result['view_sha256'])
            elif result.get('schema_version') == 'file_page.v1':
                key = (result['path'], result['sha256'], 'raw', '')
            else:
                continue
            spans.setdefault(key, []).append((result['offset'], result['end_offset'], result['total_chars']))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    complete = set()
    for key, ranges in spans.items():
        totals = {r[2] for r in ranges}
        if len(totals) != 1:
            continue
        end = 0
        for start, stop, _ in sorted(ranges):
            if start > end:
                break
            end = max(end, stop)
        if end == next(iter(totals)):
            complete.add(key)
    return complete


def source_context(loop, complete, canonical_claims, read, *, rewrite=None, baseline_views=None,
                   metadata_selection=None,detail_paths=None,answer_reads=None):
    """Use verified presentation operands from exact reads or a confirmed rewrite.

    baseline_views is the current-snapshot owner's product settlement. The
    source side decides which historical members are readable; it never decides
    whether those products are currently trustworthy.
    """
    _render_spans = {}
    from data_agent.agent.publication.accepted_answers import answer_sources_current
    expected_views, product_views = baseline_views
    claims, catalogs, selections, read_paths = {}, {}, [], set()
    sources = [(*source, False) for source in sorted(complete)]
    material = None
    method_cache = {}
    if rewrite:
        ref = rewrite['answer_ref']
        sources.append((ref['path'], ref['sha256'].removeprefix('sha256:'), rewrite['scope'], '', True))
    for path, sha, scope, view_sha, selected_rewrite in sources:
        refs = [r for r in loop.context.analysis_state.accepted_answers
                if r['path'] == path and r['sha256'].removeprefix('sha256:') == sha]
        if len(refs) != 1:
            if scope == 'raw':
                read_paths.add((path, sha))
            continue  # ordinary files are not answer-source authority
        answer = read(refs[0])
        if answer is None:
            raise ContractError('answer_source_changed', '完整读取所指的原答当前不可核。')
        projected_scope = 'turn' if scope == 'raw' else scope
        view, catalog, _, actual_sha, _ = _encoded_view(answer, projected_scope, reads=answer_reads,
            spans=_render_spans,method_members=method_cache)
        if not selected_rewrite and scope != 'raw' and actual_sha != view_sha:
            raise ContractError('answer_source_changed', '来源视图与完整读取证明不一致。')
        if not answer_sources_current(loop, answer['source_snapshot']):
            continue  # The closed read is still historical; it offers no current operands.
        ids = {row['claim_id'] for row in catalog.values() if row.get('claim_id')}
        text_claims = {row['origin']['product_ref']:row['origin']['product_sha256'] for row in catalog.values()
                       if row['kind']=='execution_text' and row['origin']['product_kind']=='claim'}
        if any(cid not in canonical_claims or digest(encode(canonical_claims[cid])) != sha
               for cid,sha in text_claims.items()):
            continue  # Historical text remains readable, without current execution authority.
        if selected_rewrite:
            expected = product_views(loop, refs[0], answer=answer,
                members={('claim', cid) for cid in ids},metadata_selection=metadata_selection)['claim']
        else:
            expected = expected_views(loop, refs[0], answer=answer)['claim']
            if any(cid not in expected or canonical_claims.get(cid) != expected[cid] for cid in ids):
                continue  # Qualify the entire read before publishing any of its context.
        if detail_paths is not None:
            for cid in ids:
                detail_paths.setdefault(cid,accepted_product_detail_paths(answer,'claim',cid, spans=_render_spans))
        claims.update((cid, expected[cid]) for cid in ids)
        claims.update((cid, canonical_claims[cid]) for cid in text_claims)
        for ref, operand in catalog.items():
            if ref in catalogs and catalogs[ref] != operand:
                raise ContractError('answer_source_conflict', '所选原答的同一数量身份发生冲突。')
            catalogs[ref] = operand
        selections.append({'answer_id': answer['answer_id'], 'scope': scope,
                           'answer_ref': refs[0], 'view_sha256': actual_sha})
        if selected_rewrite:
            selections[-1]['authorization'] = 'rewrite_selection'
            selections[-1]['audience'] = rewrite['audience']
            material = {'answer_id': answer['answer_id'], 'scope': scope, 'audience': rewrite['audience'],
                        'body': view['body'], 'outcomes': deepcopy(answer['requirement_outcomes'])}
        if scope == 'raw':
            read_paths.add((path, sha))
    return selections, claims, catalogs, read_paths, material


from data_agent.config import get_config
from data_agent.session.history import load_canonical_history
from data_agent.session.public_messages import _expanded_public_history
from data_agent.agent.publication.contracts import ContractError, encode, digest, strict_loads, prior_delivery_records, prior_delivery_products
from data_agent.agent.publication.history_origins import CanonicalAnswerOrigins
from data_agent.agent.publication import accepted_answers
from data_agent.agent.publication.products import _product_manifest_entry, _product_maps, _product_subject, _rebuild_product_view, collect_products
from data_agent.agent.publication.facts import _snapshot_receipt_ids

def _baseline_expected_views(loop, registered_answer_ref, *, answer=None):
    """Read immutable history expectations, never grant current product trust."""
    _render_spans = {}
    registered_answers = loop.context.analysis_state.accepted_answers
    registered = [ref for ref in registered_answers
                  if ref.get('answer_id') == registered_answer_ref.get('answer_id')]
    if registered != [registered_answer_ref]:
        raise ContractError('answer_baseline', '原接受答案没有唯一登记身份。')
    cache = getattr(loop, '_baseline_manifest_cache', None)
    if cache is None:
        cache = loop._baseline_manifest_cache = {}
    key = (registered_answer_ref.get('path'), registered_answer_ref.get('sha256'))
    if key in cache:
        return deepcopy(cache[key])
    if answer is None:
        answer = accepted_answers.read_answer(loop.session_id, registered_answer_ref)
    source = answer['source_snapshot']
    expected = _product_maps(source['claims'], source['artifacts'], source.get('effects', []))
    visible_current = {(trace['kind'], trace['ref'])
                       for trace in accepted_render_rows(answer, expected, visible=True, spans=_render_spans)}
    def current_readback(req):
        selection = req.get('business_request', {})
        return selection.get('action') == 'continue_analysis' and selection.get('arguments', {}).get('readback')
    supported = {('claim', ref) for req in source['requirements'] if not req['withdrawn']
                 for ref in req.get('context_claim_ids', [])
                 if not current_readback(req) or ('claim', ref) in visible_current}
    for trace in accepted_render_rows(answer, spans=_render_spans):
        if trace['kind'] in expected:
            supported.add((trace['kind'], trace['ref']))
        supported.update(('claim', ref) for ref in trace.get('claim_refs', ()))
    previous_deliveries = []
    for req in source['requirements']:
        for prior in prior_delivery_records(req):
            if current_readback(req):
                # Optional offered members are not promoted by saving the
                # candidate snapshot. A later rewrite sees actual publication.
                products = {kind: [ref for ref in refs if (kind, ref) in visible_current]
                            for kind, refs in prior['products'].items()}
                if not any(products.values()):
                    continue
                prior = dict(prior, products=products)
            previous_deliveries.append((req, prior))
    earlier = registered_answers[:registered_answers.index(registered_answer_ref)]
    opened = {}
    for req, previous in previous_deliveries:
        aid = previous['answer_id']
        refs = [ref for ref in earlier if ref['answer_id'] == aid]
        if len(refs) != 1 or previous.get('answer_ref', refs[0]) != refs[0]:
            raise ContractError('prior_delivery', '已交付产品没有准确的较早原答。')
        if aid not in opened:
            opened[aid] = accepted_answers.read_answer(loop.session_id, refs[0])
        origin = opened[aid]
        origin_source = origin['source_snapshot']
        origin_id = previous.get('origin_requirement_id', req['id'])
        visible = list(accepted_render_rows(origin, expected, visible=True, spans=_render_spans))
        declared = {(kind, ref) for kind, ids in previous['products'].items() for ref in ids}
        actual = {(row['kind'], row['ref']) for row in visible if origin_id in row['requirement_ids']}
        owner = req.get('business_context', {}).get('owner_id')
        origin_requirements = {row['id'] for row in origin_source['requirements']
                               if row.get('request_root') and not row['withdrawn'] and owner
                               and row.get('business_context', {}).get('owner_id') == owner}
        if origin_id != req['id'] and origin_id not in origin_requirements:
            raise ContractError('prior_delivery', '续问沿用产品的原义务不属于选中的业务。')
        original_products = _product_maps(origin_source['claims'], origin_source['artifacts'],
                                          origin_source.get('effects', []))
        if not declared <= actual or any(expected[kind][ref] != original_products[kind].get(ref)
                                        for kind, ref in declared):
            raise ContractError('prior_delivery', '较早原答未实际交付本轮沿用的产品。')
        if 'outcome' in previous and not any(
                outcome['requirement_id'] == req['id'] and outcome['source_turn'] == req['source_turn']
                and previous['outcome'] == {key: outcome[key] for key in ('status', 'reason')}
                for outcome in origin['requirement_outcomes']):
            raise ContractError('prior_delivery', '沿用的原义务终态与准确较早原答不符。')
        if any(not original_text_part(origin,part) for part in previous.get('text_parts', ())):
            raise ContractError('prior_delivery', '沿用文字不属于准确较早原答的实际组成。')
        if previous.get('obligation_checks'):
            _verify_carried_checks(origin, origin_id, previous)
        supported.update(declared)
    products = {kind: {ref: product for ref, product in rows.items() if (kind, ref) in supported}
                for kind, rows in expected.items()}
    if not previous_deliveries:
        cache[key] = deepcopy(products)
    return products

def original_text_part(answer, part):
    """Match carried prose to its registered original member and body span."""
    _render_spans = {}
    metadata={key:value for key,value in part.items() if key not in {'text','rendered_text'}}
    candidates=[row for row in answer['render_trace']
        if {key:value for key,value in row.items() if key!='rendered_text'}==metadata]
    return len(candidates)==1 and rendered_text(answer,candidates[0], spans=_render_spans)==part.get('text',rendered_text(answer,part, spans=_render_spans))


def method_context_members(answer, trace, *, text_parts=None, spans=None):
    """Bind saved context to actual accepted operands in the same answer."""
    _render_spans = {} if spans is None else spans
    from .answer_references import quantity_members
    def original_span(row):
        start,end=row.get('start'),row.get('end')
        return (type(start) is int and type(end) is int and 0<=start<end<=len(answer['body'])
            and rendered_text(answer, row, spans=_render_spans) is not None)
    if trace.get('kind')!='limitation' or not original_span(trace):
        raise ContractError('answer_detail_binding','方法上下文没有准确原正文角色或区间。')
    bindings=trace.get('scope_bindings')
    if not isinstance(bindings,list) or not bindings:
        raise ContractError('answer_detail_binding','方法上下文没有准确叶引用。')
    members=[]
    if text_parts is None:
        text_parts={}
        for row in accepted_render_rows(answer,{'text'},visible=True, spans=_render_spans):
            text_parts.setdefault(row['part_id'],[]).append(row)
    for binding in bindings:
        if (not isinstance(binding,dict) or set(binding)!={'part_id','kind','claim_id','path'}
                or binding.get('kind') not in {'quantity','coordinate'}):
            raise ContractError('answer_detail_binding','方法上下文的准确引用结构无效。')
        parents=text_parts.get(binding['part_id'],[])
        if len(parents)!=1 or not original_span(parents[0]):
            raise ContractError('answer_detail_binding','方法上下文不属于同一正式值段。')
        member={key:deepcopy(binding[key]) for key in ('kind','claim_id','path')}
        if member not in quantity_members(parents[0].get('host_bindings',())):
            raise ContractError('answer_detail_binding','方法上下文的叶量未在原段实际保留。')
        if member not in members:members.append(member)
    claims=trace.get('scope_claims')
    if (not isinstance(claims,list) or any(not isinstance(ref,str) or not ref for ref in claims)
            or len(claims)!=len(set(claims)) or set(claims)!={row['claim_id'] for row in members}):
        raise ContractError('answer_detail_binding','方法上下文父项与准确叶关联不一致。')
    paths=trace.get('product_detail_paths',())
    if (not isinstance(paths,list) or any(not isinstance(path,list) or not path
            or any(type(key) not in {str,int} or type(key) is int and key<0 for key in path) for path in paths)):
        raise ContractError('answer_detail_binding','已显示方法详情路径无效。')
    for ref in {row['claim_id'] for row in members}:
        products=[row for row in answer['source_snapshot']['claims'] if row['id']==ref]
        if len(products)!=1:raise ContractError('answer_detail_binding','方法详情没有准确原事实属主。')
        try:
            for path in paths:
                value=products[0]
                for key in path:value=value[key]
        except (KeyError,IndexError,TypeError):
            raise ContractError('answer_detail_binding','已显示方法路径不属于准确原事实。') from None
    return members


def accepted_product_detail_paths(answer, kind, ref, *, members=None, traces=None, context_members=None, spans=None):
    """Read only paths actually published with this exact immutable product.

    An older whole-product identity never opens all its private method members.
    Missing membership leaves the old body readable without inventing details.
    """
    _render_spans = {} if spans is None else spans
    paths=[]
    traces=accepted_render_rows(answer,{kind,'limitation'},visible=True, spans=_render_spans) if traces is None else traces
    for trace in traces:
        if trace['kind'] not in {kind,'limitation'}:continue
        context=trace['kind']=='limitation' and 'scope_bindings' in trace
        if context:
            actual=method_context_members(answer,trace, spans=_render_spans) if context_members is None else context_members[id(trace)]
            selected=[row for row in actual if kind=='claim' and row['claim_id']==ref]
            if not selected or members is not None and not any(row in members for row in selected):continue
        elif trace['kind']!=kind or trace.get('ref')!=ref:continue
        if trace.get('inline'):continue  # its span contains the value, not every method member
        if rendered_text(answer, trace, spans=_render_spans) is None:
            raise ContractError('answer_detail_binding','正式方法详情的原正文区间不一致。')
        values=trace.get('product_detail_paths', [])
        if (not isinstance(values,list) or any(not isinstance(path,list) or not path
                or any(type(item) not in {str,int} for item in path) for path in values)):
            raise ContractError('answer_detail_binding','正式方法详情路径无效。')
        for path in values:
            if path not in paths:paths.append(deepcopy(path))
    return paths


def _baseline_product_views(loop, registered_answer_ref, *, canonical_products=None, answer=None, members=None,metadata_selection=None,detail_paths=None):
    """Fresh qualify one exact sealed expectation after explicit selection."""
    _render_spans = {}
    if answer is None:
        answer = accepted_answers.read_answer(loop.session_id, registered_answer_ref)
    expected = _baseline_expected_views(loop, registered_answer_ref, answer=answer)
    snapshot = answer['source_snapshot']
    if members is not None:
        if any(ref not in expected[kind] for kind, ref in members):
            raise ContractError('stale_answer_baseline', '所选成员未在准确原答中发布。')
        expected = {kind: {ref: value for ref, value in rows.items() if (kind, ref) in members}
                    for kind, rows in expected.items()}
        snapshot = {kind + 's': list(rows.values()) for kind, rows in expected.items()}
        identities = {}
        for claim in snapshot['claims']:
            for basis in claim['basis_refs']: identities.update(basis['data_identities'])
        for product in [*snapshot['artifacts'], *snapshot['effects']]:
            identities.update(product.get('target',product).get('data_identities',{}))
        snapshot.update(requirements=[],current_use_views=[],data_identities=identities)
    if not accepted_answers.answer_sources_current(loop, snapshot):
        raise ContractError('stale_answer_baseline', '所选原答成员的当前来源或必要用途不可核。')
    gaps = None
    if canonical_products is None:
        receipt_ids = _snapshot_receipt_ids(snapshot)
        claims, artifacts, gaps, _, effects = collect_products(
            loop.context.analysis_state, loop.session_id, receipt_ids=receipt_ids,metadata_selection=metadata_selection)
        canonical_products = _product_maps(claims, artifacts, effects)
    products = {kind: {} for kind in expected}
    for kind, rows in expected.items():
        for ref, prior in rows.items():
            subject = _product_subject(prior) if kind == 'claim' else None
            base = canonical_products[kind].get(ref)
            rebuilt = _rebuild_product_view(base, subject) if base is not None and kind == 'claim' else base
            if rebuilt != prior:
                exc = ContractError('stale_answer_baseline', '准确原产品的完整原件、范围或资格不能重新核定。', path=[kind, ref])
                try:
                    scope = loop.context.workspace_scope
                    accepted_answers._archive_product_failure(loop, getattr(loop, '_active_request_frame', None), None, '', exc,
                        kind, ref, prior, rebuilt, selection={'answer_ref': registered_answer_ref,
                        'subject': subject, 'collect_gaps': gaps, 'workspace_scope': vars(scope)}, stage='baseline_rebuild')
                except Exception:
                    pass  # Preserve the first refusal if observation fails.
                raise exc
            products[kind][ref] = rebuilt
            if detail_paths is not None:
                detail_paths.setdefault(ref,accepted_product_detail_paths(answer,kind,ref, spans=_render_spans))
    return products

def rewrite_original_targets(loop, history, ids):
    """Use active canonical original requests for the exact selected answer."""
    from data_agent.agent.request_context import canonical_request_sources

    roots = [r for r in loop.context.analysis_state.answer_requirements if r['id'] in ids
             and r.get('lifecycle_status') == 'active' and r.get('request_root')]
    if not roots or len(roots) != len(ids) or {r['id'] for r in roots} != set(ids):
        raise ContractError('answer_baseline', '准确原接受对象没有唯一可核的活动原目标。')
    originals = canonical_request_sources(history, {r['source_message_ref'] for r in roots}, loop.session_id)
    if any(originals[r['source_message_ref']] != r['original_text'] or r['source_start'] != 0
           or r['source_end'] != len(r['original_text']) for r in roots):
        raise ContractError('answer_baseline', '原答案关联的规范原目标不可核。')
    return roots


def current_rewrite_selection(loop, root, effective_requirements=None, records=None):
    """This request's exact rewrite answer, as the host itself recorded it.

    A rewrite admitted together with its content registers the canonical style
    requirement in the same transaction; that root+style pair is the durable
    identity. A resolved choice card is only the authoring window before that
    call: it supplies the exact material the model must quote. Neither grants a
    separate execution permission.
    """
    if not root:
        return None
    state = loop.context.analysis_state
    answer_id = root.get('source_answer_id')
    if answer_id:
        requirements = state.answer_requirements if effective_requirements is None else effective_requirements
        styles = [row for row in requirements if row.get('lifecycle_status') == 'active'
                  and row.get('presentation_role') == 'style'
                  and row.get('source_answer_id') == answer_id
                  and row['source_message_ref'] == root['source_message_ref']
                  and row.get('context_sources') == root.get('context_sources', ())]
        refs = [ref for ref in state.accepted_answers if ref['answer_id'] == answer_id]
        if len(styles) == 1 and len(refs) == 1:
            return {'answer_ref': deepcopy(refs[0]), 'scope': styles[0].get('presentation_scope', 'session'),
                    'audience': styles[0].get('presentation_style')}
    from data_agent.agent.confirmation.models import ConfirmationStatus

    if records is None:
        from data_agent.config import get_config
        from data_agent.agent.confirmation.store import ConfirmationStore
        records = ConfirmationStore(get_config().sessions_resolved, loop.session_id).read_only()
    if getattr(records, 'integrity_status', 'ok') != 'ok':
        return None
    for record in getattr(records, 'records', records or {}).values():
        binding = record.resolution_params.get('rewrite_choice') if record.source == REWRITE_CHOICE else None
        if (binding is None or record.session_id != loop.session_id
                or record.status != ConfirmationStatus.RESOLVED
                or binding.get('request_id') != root['source_message_ref']
                or not rewrite_choice_is_current(loop.context, record)):
            continue
        refs = [row['answer_ref'] for row in binding['answers'] if row['answer_ref']['answer_id'] == record.response]
        if len(refs) == 1 and selected_rewrite_is_current(loop, record, record.response):
            return {'answer_ref': deepcopy(refs[0]), 'scope': binding['scope'], 'audience': binding['audience']}
    return None


def selected_rewrite_basis(loop, history, effective_requirements, read=None):
    """Only the current canonical root/style can select an exact baseline."""
    from data_agent.agent.request_context import current_request_root

    state = loop.context.analysis_state
    root = current_request_root(state, history.messages)
    if not root or not (answer_id := root.get('source_answer_id')):
        return None
    relations = root.get('context_sources', ())
    styles = [r for r in effective_requirements if r.get('lifecycle_status') == 'active'
              and r.get('presentation_role') == 'style' and r['source_message_ref'] == root['source_message_ref']]
    if not styles or any(r.get('source_answer_id') != answer_id or r.get('context_sources') != relations for r in styles):
        raise ContractError('answer_baseline', '当前改写原答案与规范范围登记不一致。')
    roots = rewrite_original_targets(loop, history, [rel['requirement_id'] for rel in relations])
    by_id = {r['id']: r for r in roots}
    if any(any(by_id[rel['requirement_id']].get(k, {}) != rel[k]
               for k in ('source_message_ref','business_scope','source_data_identities')) for rel in relations):
        raise ContractError('answer_baseline', '本次已选原目标来源或范围变化。')
    refs = [ref for ref in state.accepted_answers if ref['answer_id'] == answer_id]
    if len(refs) != 1:
        raise ContractError('answer_baseline', '当前改写没有唯一原接受对象。')
    ref, = refs
    if read is None:
        query = _answer_origins(loop)
        expanded = _expanded_public_history(history.messages, loop.session_id, strict=True)
        headers = [h for h in query.headers(expanded, before_request=root['source_message_ref'])
                   if h[2]['answer_ref'] == ref]
        answer = query.open(headers[0], strict=True).answer if len(headers) == 1 else None
    else:
        answer = read(ref)
    if (answer is None or root.get('source_data_identities') != answer['source_snapshot']['data_identities']
            or not by_id.keys() <= {r['id'] for r in answer['source_snapshot']['requirements'] if not r['withdrawn']}):
        raise ContractError('answer_baseline', '本次所选原接受对象、原目标或来源身份不可核。')
    return ref, answer, roots

def _answer_origins(loop, read=None, *, confirmations=None):
    return CanonicalAnswerOrigins(loop.context.analysis_state, read or (lambda ref: accepted_answers.read_answer(loop.session_id, ref)),
                                  sessions_root=get_config().sessions_resolved, confirmations=confirmations)


def answer_baselines(loop, history=None, *, read=None, answer_id=None, answers=None, settlement=None, reused=None):
    """Project only canonically associated accepted replies as comparison."""
    _render_spans = {}
    state = loop.context.analysis_state
    if answers is None:
        history = history or load_canonical_history(loop.session_id)
        query = _answer_origins(loop, read)
        messages = _expanded_public_history(history.messages, loop.session_id)
        answers = (origin.answer for header in query.headers(messages)
                   if (answer_id is None or header[2]['answer_ref']['answer_id'] == answer_id)
                   and (origin := query.open(header)) is not None)
    goals = {r['id'] for r in state.answer_requirements
             if r.get('lifecycle_status') == 'active' and (r['semantic_kind'] == 'result' or r.get('request_root'))}
    result = []
    settlement = settlement or _host_settlement_current
    for answer in answers:
        try:
            source = answer['source_snapshot']
            ids = [r['id'] for r in source['requirements'] if r['id'] in goals and not r['withdrawn']]
            if not ids:
                continue
            accepted = list(accepted_render_rows(answer, spans=_render_spans))
            from data_agent.agent.hypotheses import candidate_execution_scope
            reviewed = {part['part_id'] for part in accepted if part['kind'] == 'hypothesis'}
            execution_scopes = {part['part_id']: candidate_execution_scope(state, part,
                source.get('hypothesis_execution_contexts', {})) for part in source.get('hypotheses', ())
                if part['part_id'] in reviewed}
            # Reuse exact original bytes, never an earlier currentness verdict.
            if reused and answer['answer_id'] in reused:
                result.append(dict(reused[answer['answer_id']], hypothesis_execution_scopes=execution_scopes))
                continue
            baseline = {'answer_id': answer['answer_id'], 'session_id': loop.session_id,
                        'turn_id': answer['turn_id'], 'content_sha256': answer['content_sha256'],
                        'source_requirement_ids': ids, 'requirement_outcomes': deepcopy(answer['requirement_outcomes']),
                        'data_identities': source['data_identities']}
            baseline['requirements'] = [{k: v for k, v in r.items() if k not in {'answer_baseline', 'business_answer_baselines'}}
                                        for r in source['requirements']]
            products = _product_maps(source['claims'], source['artifacts'], source.get('effects', []))
            published = []
            published_refs = {rid: set() for rid in ids}
            for trace in accepted:
                kind, ref = trace['kind'], trace['ref']
                if kind not in products:
                    continue
                row = _product_manifest_entry(kind, products[kind][ref], digest_key='product_sha256')
                if rendered_text(answer, trace, spans=_render_spans):
                    row['requirement_ids'] = trace['requirement_ids']
                    for rid in trace['requirement_ids']:
                        if rid in published_refs:
                            published_refs[rid].add(ref)
                else:
                    del row['product_sha256']
                published.append(row)
            origins = {}
            source_requirements = {r['id']:r for r in source['requirements']}
            completed = {row['requirement_id'] for row in answer['requirement_outcomes']
                         if row['status'] == 'answered'}
            for trace in answer['render_trace']:
                if trace['kind'] != 'request' or trace.get('semantic_reviewed') is not True and not any(
                        settlement(source_requirements[rid], answer, trace) for rid in trace['requirement_ids']
                        if rid in source_requirements):
                    continue
                for rid in trace['requirement_ids']:
                    original = source_requirements.get(rid, {})
                    if rid not in ids or not original.get('request_root'):
                        continue
                    for check in trace.get('obligation_checks', []):
                        if rid not in completed and check['source'] == {'start':0,'end':len(original.get('source_request', original['text']))}:
                            continue
                        row = {'requirement_id':rid, 'source_turn':original['source_turn'],
                               'source_request': original.get('source_request', original['text']),
                               'source':deepcopy(check['source']), 'kind':check['kind']}
                        refs = [ref for ref in check['support_refs'] if ref in published_refs[rid]]
                        if trace['disposition'] == 'accepted':
                            key = (rid, row['source_turn'], row['source']['start'], row['source']['end'], row['kind'])
                            origin = origins.setdefault(key, row)
                            if refs:
                                origin['products'] = list(dict.fromkeys([*origin.get('products', []), *refs]))
            published_text = [dict({key:deepcopy(value) for key,value in t.items() if key!='rendered_text'},
                                   text=rendered_text(answer,t, spans=_render_spans)) for t in accepted
                              if t['kind'] in {'text','hypothesis'} and rendered_text(answer, t, spans=_render_spans) and t.get('semantic_reviewed') is True]
            published_checks = {
                rid: _published_obligation_checks(answer, source_requirements[rid], refs | {
                    part['part_id'] for part in published_text if rid in part['requirement_ids']},
                    settlement=settlement)
                for rid, refs in published_refs.items() if refs}
            result.append(dict(baseline, body=answer['body'], published_products=published,
                obligation_origins=list(origins.values()), published_checks=published_checks,
                claims=deepcopy(source['claims']),
                published_text=published_text, hypotheses=deepcopy(source.get('hypotheses', ())),
                hypothesis_execution_scopes=execution_scopes))
        except (ValueError, OSError, KeyError, TypeError):
            continue
    return result

def _published_obligation_checks(answer, requirement, visible, *, settlement=None):
    """Historical span checks need original review and actual visible support."""
    completed = any(row['requirement_id'] == requirement['id']
               and row['source_turn'] == requirement['source_turn'] and row['status'] == 'answered'
               for row in answer['requirement_outcomes'])
    settlement = settlement or _host_settlement_current
    checks = []
    for trace in answer['render_trace']:
        if (trace['kind'] == 'request' and requirement['id'] in trace['requirement_ids']
                and (trace.get('semantic_reviewed') is True or settlement(requirement, answer, trace))):
            for check in trace.get('obligation_checks', ()):
                if (check['outcome'] == 'satisfied' and check['support_refs']
                        and set(check['support_refs']) <= visible and check not in checks):
                    checks.append(deepcopy(check))
    from data_agent.agent.publication.continuation_view import remaining_request_ranges
    if not completed and not remaining_request_ranges(requirement.get('source_request', requirement['text']), checks):
        return []  # A semantic accept cannot supersede the host's final gap.
    return checks

def _verify_carried_checks(answer, requirement_id, prior):
    _render_spans = {}
    requirement = next((row for row in answer['source_snapshot']['requirements']
                        if row['id'] == requirement_id), None)
    visible = {row['ref'] for row in accepted_render_rows(answer, {'claim', 'artifact', 'effect'}, visible=True, spans=_render_spans)
               if requirement_id in row['requirement_ids']}
    text_parts = prior.get('text_parts', ())
    if any(not original_text_part(answer,part) for part in text_parts):
        raise ContractError('prior_delivery', '沿用的原文字不属于准确原答。')
    carried = {ref for ids in prior['products'].values() for ref in ids}
    support = (visible & carried) | {part['part_id'] for part in text_parts}
    checks = _published_obligation_checks(answer, requirement, support) if requirement else []
    if any(check not in checks for check in prior['obligation_checks']):
        raise ContractError('prior_delivery', '沿用的结算段在原答中没有相同审核和可见成员。')

def _host_settlement_current(requirement, answer, trace):
    """Read-only validation of the exact stored AA's mechanical proof.

    Never reclassify an old original request with the current prose policy.
    Callers still fresh-check canonical AA identity, sources, methods and
    products. Changed duties cannot inherit this historical-only authority.
    """
    _render_spans = {}
    checks = trace.get('host_obligation_checks')
    if not checks or trace.get('disposition') != 'accepted' or trace.get('kind') != 'request':
        return False
    original = requirement.get('source_request', '')
    selected = {row['ref'] for row in accepted_render_rows(answer, {'claim', 'artifact', 'effect'}, visible=True, spans=_render_spans)
                if requirement['id'] in row['requirement_ids']}
    selected.update(ref for refs in prior_delivery_products(requirement).values() for ref in refs)
    cursor = 0
    for check in sorted(checks, key=lambda row: row['source']['start']):
        start, end = check['source']['start'], check['source']['end']
        if (type(start) is not int or type(end) is not int or not cursor <= start < end <= len(original)
                or original[cursor:start].strip() or check.get('outcome') != 'satisfied'
                or not check.get('support_refs') or not set(check['support_refs']) <= selected):
            return False
        cursor = end
    return not original[cursor:].strip() and checks == trace.get('obligation_checks')

def source_lookups(loop, history, request_id, *, failure=None, messages=None):
    """Project current source existence from original call messages, never prose.

    This is available context for the one review, not another original duty or
    a failure ledger. Publication rechecks storage rather than trusting a reason.
    """
    from data_agent.agent.execution_scope import dataset_arguments_for_tool
    from data_agent.session.history import request_message_owners
    from data_agent.tools.registry import registry
    roots = {r['id']: r for r in loop.context.analysis_state.answer_requirements
             if r.get('request_root') and r.get('source_message_ref') == request_id
             and r.get('lifecycle_status') == 'active'}
    from data_agent.agent.request_requirements import selected_business_owners
    owners = roots.keys() | selected_business_owners(loop.context.analysis_state, roots).keys()
    calls, result = {}, []
    for index, (owner, message) in enumerate(request_message_owners(history.messages if messages is None else messages)):
        if message.get('role') == 'user':
            calls.clear()
        if owner != request_id:
            continue
        if message.get('role') == 'assistant':
            for call in message.get('tool_calls', []):
                if call['id'] in calls:
                    raise ContractError('call_gap_identity', '当前原请求的工具调用身份重复，不能投影缺口。')
                calls[call['id']] = (call.get('function', {}), index)
        issue = message.get('tool_issue', {})
        if message.get('role') != 'tool':continue
        call_id = message.get('tool_call_id')
        original = calls.pop(call_id, None)
        if (issue.get('request_id', request_id) != request_id
                or issue.get('fault_scope') != 'call' or issue.get('recoverability') != 'correct_proposal'
                or not owners.intersection(issue.get('requirement_ids', []))):continue
        call, call_index = original if original is not None else ({}, None)
        if not call or call.get('name') != issue.get('tool_name'):
            raise ContractError('call_gap_identity', '缺口没有本次原工具调用归属。')
        arguments = call.get('arguments', {})
        if isinstance(arguments, str):arguments = strict_loads(arguments)
        gap = issue.get('source_gap')
        matching_roots = roots.keys() & set(issue['requirement_ids'])
        if gap and gap['request_id'] == request_id and matching_roots:
            datasets = gap['datasets']
        else:
            gap = None
            try:
                datasets = dataset_arguments_for_tool(registry, call['name'], arguments)
            except ContractError as exc:
                # The original recoverable refusal is not a successful source
                # resolution. Keep that issue without reopening its bad handle.
                if exc.code != issue.get('code'):raise
                datasets=[]
        presence = {name: loop.context.workspace._publication_dataset_exists(name) for name in datasets}
        if gap and failure is not None and not any(presence.values()):
            if gap.get('next_step'):
                failure['next_step'] = gap['next_step']
            failure['datasets'] = list(dict.fromkeys([*failure.get('datasets', ()), *gap['datasets']]))
        for name, exists in presence.items():
            item = {'kind':'dataset_presence' if exists else 'dataset_absence','dataset':name,'source_request_id':request_id,
                    'tool_call_id':call_id,'tool_name':call['name'],'call_message_index':call_index}
            if item not in result:result.append(item)
    return result

def _completed_source_change_requests(root, owners, scoped, projected, origins):
    """Keep completed, version-bound work in the accepted answer for that version."""
    _render_spans = {}
    owner_id = root.get('business_requirement_id') if root else None
    if owner_id not in owners:
        return set()
    replacements = [c for c in owners[owner_id].get('business_changes', []) if c.get('operation') == 'replace_source']
    consumed = set()
    superseded, active_requests = {}, set()
    for change in reversed(replacements):
        # A later operation must consume the exact object this transition
        # produced. An alias can be reused for a different object.
        request_id = change['source_message_ref']
        output = (change['replacement'], encode(change['new_identity']))
        if output in consumed:
            superseded.setdefault(request_id, []).append(change)
        else:
            active_requests.add(request_id)
        consumed.add((change['data'], encode(change['old_identity'])))
    changes = {rid: rows for rid, rows in superseded.items() if rid not in active_requests}
    current_id = root['source_message_ref']
    continuations = {
        req['id']: sources for req in scoped
        if req.get('business_requirement_id') == owner_id
        and req.get('business_request', {}).get('action') == 'continue_analysis'
        and (sources := req.get('source_data_identities'))
        and all((name, encode(identity)) in consumed for name, identity in sources.items())
    }
    alias_measurement = (root.get('business_request', {}).get('action') == 'replace_current_analysis_source'
                         and bool(root.get('request_obligations')))
    changed_starts = {req['id'] for req in scoped if alias_measurement
                      and req.get('business_requirement_id') == req['id']
                      and req.get('business_requirement_id') == owner_id}
    older = {r['source_turn']: r for r in projected if r.get('request_root') and not r['withdrawn']
             and r['source_turn'] != current_id
             and (r['source_turn'] in changes or r['id'] in continuations or r['id'] in changed_starts)}
    if not older:
        return set()
    closed = set()
    duty_fields = ('text', 'source_request', 'business_request', 'business_continuation', 'required_business_effects',
                   'necessary_scope', 'required_delivery_contracts', 'required_delivery_refs')
    for origin in origins:
        original = older.get(origin.request_id)
        if original is None or origin.business_id != owner_id:
            continue
        answer = origin.answer
        snapshot = answer['source_snapshot']
        prior = next((r for r in snapshot['requirements']
                      if r['id'] == original['id'] and r['source_turn'] == origin.request_id), None)
        if prior is None or any(prior.get(key) != original.get(key) for key in duty_fields):
            continue
        produced = {row['ref'] for row in accepted_render_rows(answer, {'claim', 'artifact', 'effect'}, visible=True, spans=_render_spans)
                    if prior['id'] in row['requirement_ids']}
        closed_parts = [row for row in accepted_render_rows(answer, {'request'}, spans=_render_spans)
                        if prior['id'] in row['requirement_ids']
                        and (row.get('semantic_reviewed') is True or _host_settlement_current(prior, answer, row))]
        checks = [check for row in closed_parts for check in row.get('obligation_checks', ())]
        if (prior.get('gap') or prior.get('pending_deliveries') or not checks
                or any(check['outcome'] != 'satisfied' for check in checks)
                or not any(row['requirement_id'] == prior['id'] and row['status'] == 'answered'
                           for row in answer['requirement_outcomes'])
                or not produced.intersection(ref for check in checks for ref in check['support_refs'])):
            continue
        if original['id'] in changed_starts:
            original_sources = prior.get('business_context', {}).get('source_data_identities', {})
            if original_sources and all((name, encode(identity)) in consumed for name, identity in original_sources.items()):
                closed.add(original['id'])
            continue
        if original['id'] in continuations:
            if prior.get('business_context', {}).get('source_data_identities') == continuations[original['id']]:
                closed.add(original['id'])
            continue
        # The original commit checked that required effects executed even when
        # the answer rendered the measured result without an operation block.
        proved = {e['object']['identity'].get('change_sha256') for e in snapshot['effects']
                  if e.get('action') == 'replace_current_analysis_source'
                  and e.get('object', {}).get('identity', {}).get('business_requirement_id') == owner_id
                  and e.get('details', {}).get('source_message_ref') == origin.request_id}
        if all(digest(encode(change)) in proved for change in changes[origin.request_id]):
            closed.add(original['id'])
    return closed

def _rewrite_candidates(session_id, headers, request, recent_requests, *, exact_answers=()):
    """Locate canonical replies without opening unselected accepted objects."""
    from data_agent.agent.request_language import QUOTED_HISTORY_NAME, literal_business_title
    from data_agent.agent.request_context import AUXILIARY_HISTORY_BYTES

    import re
    current = request.casefold()
    labels = {label.casefold() for match in re.findall(QUOTED_HISTORY_NAME, request)
              for label in match if label}
    terms = set(re.findall(r'[a-z0-9_]+|[\u4e00-\u9fff]', current))
    exact_answers = set(exact_answers)
    ranked = []
    for index, (root, _, message, _) in enumerate(headers):
        if root.get('lifecycle_status') != 'active':
            continue
        ref = message['answer_ref']
        aid, source, original = ref['answer_id'], root['source_message_ref'], root['original_text']
        sha = ref.get('content_sha256')
        if not sha or message.get('answer_sha256', sha) != sha:
            continue
        title = literal_business_title(original)
        names = {label.casefold() for match in re.findall(QUOTED_HISTORY_NAME, original)
                 for label in match if label}
        named = bool(labels & names or title and title[1].strip().casefold() in current)
        candidate_terms = set(re.findall(r'[a-z0-9_]+|[\u4e00-\u9fff]', original.casefold()))
        exact = aid in exact_answers or aid in request
        priority = (exact, named, len(terms & candidate_terms), source in recent_requests, index)
        row = {'answer_id': aid, 'session_id': session_id, 'content_sha256': sha,
               'source_requirement_ids': [root['id']],
               'original_requests': [original] if exact or named or source in recent_requests else []}
        ranked.append((priority, row))
    candidates = {}
    remaining = AUXILIARY_HISTORY_BYTES
    omitted, text_omitted = [], []
    for priority, row in sorted(ranked, key=lambda item: item[0], reverse=True):
        size = len(encode(row).encode('utf-8'))
        if priority[0]:
            # A concrete identity uses the existing whole-request capacity
            # policy; optional navigation cannot evict its original question.
            candidates[row['answer_id']] = row
            remaining = max(0, remaining-size)
            continue
        if size > remaining and row['original_requests']:
            text_omitted.append(row['answer_id'])
            row = dict(row, original_requests=[])
            size = len(encode(row).encode('utf-8'))
        if size <= remaining:
            candidates[row['answer_id']] = row
            remaining -= size
        else:
            omitted.append(row['answer_id'])
    coverage = {'candidate_count': len(ranked), 'offered_count': len(candidates),
        'omitted_answer_ids': omitted, 'original_text_omitted_answer_ids': text_omitted,
        'instruction': 'This is navigation, not selection or permission. Omitted material is not nonexistent or ambiguous; do not substitute another answer.'}
    return candidates, coverage

def _review_context(root, headers, prior, read, read_sources, *, readback_origins=()):
    """Use original request context and only exact accepted historical material."""
    if not root:
        return {}
    request_ids = {row['request_id'] for row in prior}
    explicit = {row['answer_id'] for row in read_sources}
    if root.get('source_answer_id'):
        explicit.add(root['source_answer_id'])
    transition=root.get('business_request',root.get('business_continuation',{}))
    if transition.get('action')=='continue_analysis':
        if readback:=transition.get('arguments',{}).get('readback'):
            explicit.add(readback['answer_ref'])
    def reviewed_scales(answer):
        return [deepcopy(trace['source_scale_declaration']) for trace in answer['render_trace']
            if trace.get('purpose') == 'source_scale_declaration'
            and trace.get('disposition') == 'accepted' and trace.get('semantic_reviewed') is True
            and trace.get('source_scale_declaration', {}).get('schema') == 'canonical_source_scale.v2']
    historical = []
    remaining = 12_000
    for aid, (original, _, message, _) in reversed(headers.items()):
        source, ref = original['source_message_ref'], message['answer_ref']
        selected = aid in explicit
        content = message.get('content')
        if not selected and (source not in request_ids or message.get('context_kind') != 'knowledge'
                             or isinstance(content, str) and len(content.encode('utf-8')) > remaining):
            continue
        answer = read(ref)
        if answer is None:
            if selected:
                raise ContractError('stale_answer_baseline', '原审核所用的准确答复当前不可读。')
            continue
        if not selected and (answer['audit_status'] != 'reviewed'
                or any(answer['source_snapshot'].get(key) for key in ('claims','artifacts','effects','data_identities'))
                or not any(row['requirement_id'] == original['id'] and row['status'] == 'answered'
                           for row in answer['requirement_outcomes'])):
            continue
        body = answer['body']
        row = {'answer_id': answer['answer_id'], 'answer_ref': ref,
               'request_id': source}
        scales = reviewed_scales(answer)
        if scales: row['accepted_source_scales'] = scales
        size = len(body.encode('utf-8'))
        # The incidental-history allowance cannot omit the exact source the
        # main author selected. Its full body uses the existing whole-request
        # capacity check; a pointer alone cannot support preservation review.
        if selected or size <= remaining:
            row['accepted_body'] = body
            remaining = max(0, remaining - size)
        else:
            row['body_omitted'] = True
        historical.append(row)
    known = {row['answer_id'] for row in historical}
    for record in readback_origins:
        aid, ref = record['answer_id'], record['answer_ref']
        if aid in known:
            continue
        header = headers.get(aid)
        if not header or header[2]['answer_ref'] != ref or header[2]['reply_id'] != record['reply_id']:
            raise ContractError('stale_answer_baseline', '累计成员的已核声明缺少准确原答出处。')
        answer = read(ref)
        if answer is None:
            raise ContractError('stale_answer_baseline', '累计成员的原尺度声明当前不可读。')
        scales = reviewed_scales(answer)
        known.add(aid)
        if scales:
            # Only the exact saved semantic verdict is reused. Optional product
            # permission does not select its facts or require a second review.
            historical.append({'answer_id': aid, 'answer_ref': deepcopy(ref),
                'request_id': header[0]['source_message_ref'], 'accepted_source_scales': scales, 'body_omitted': True})
    return {'prior_requests': prior, 'accepted_answers': list(reversed(historical))} if prior or historical else {}


from data_agent.agent.publication.contracts import ContractError
from data_agent.agent.request_context import canonical_request_sources
from data_agent.agent.request_requirements import target_datasets

def business_task_binding(context, *, unfinished=False, data=None, history=None, verified_history=None):
    """Fresh original task/versions for host-produced business choice cards."""
    from data_agent.session.history import load_canonical_history
    state=context.analysis_state
    history = history if history is not None else load_canonical_history(context.session_id)
    from data_agent.agent.request_context import current_request_message
    request_id = current_request_message(context.session_id, history.messages).get('request_id', '')
    members = [r for r in state.answer_requirements
               if r.get('request_root') and r.get('lifecycle_status') == 'active']
    outcomes = {}
    if unfinished:
        from data_agent.config import get_config
        from data_agent.session.public_messages import _expanded_public_history
        from data_agent.agent.publication.history_origins import CanonicalAnswerOrigins
        from data_agent.agent.publication.accepted_answers import read_answer

        query = CanonicalAnswerOrigins(state, lambda ref: read_answer(context.session_id, ref),
                                       sessions_root=get_config().sessions_resolved)
        if verified_history is None:
            verified_history = _expanded_public_history(history.messages, context.session_id, strict=True)
        for origin in query.scan(verified_history, request_sources={row['source_message_ref'] for row in members}):
            outcomes.update((row['requirement_id'], row['status']) for row in origin.answer['requirement_outcomes'])
    roots = [r for r in members if r.get('business_requirement_id') == r['id']
             and r['source_message_ref'] != request_id
             and (not unfinished or any(outcomes.get(m['id']) not in {'answered','withdrawn'}
                 for m in members if m.get('business_requirement_id') == r['id']))
             and (data is None or any(data in target_datasets(m)
                 for m in members if m.get('business_requirement_id') == r['id']))]
    originals = canonical_request_sources(history, {r['source_message_ref'] for r in roots},
                                          context.session_id, verified_history=verified_history)
    for root in roots:
        original=originals[root['source_message_ref']]
        if original[root['source_start']:root['source_end']]!=root['original_text']:
            raise ContractError('business_origin','原业务任务的规范原文不可核。')
    from data_agent.agent.request_requirements import load_confirmed_scope_requirements
    effective={row['id']:row for row in load_confirmed_scope_requirements(state,history)} if roots else {}
    return {'session_id':context.session_id,'request_id':request_id,'unfinished':unfinished,**({'data':data} if data is not None else {}),'task_ids':sorted(r['id'] for r in roots),
        'tasks':[{**{k:deepcopy(effective.get(r['id'],r).get(k)) for k in ('id','original_text','source_message_ref','source_data_identities','business_changes')},
            **({'necessary_scope':deepcopy(effective[r['id']]['confirmed_necessary_scope'])}
               if effective.get(r['id'],{}).get('confirmed_necessary_scope') else {})}
            for r in sorted(roots,key=lambda r:r['id'])],
        'sources':{n:context.workspace._publication_data_identity(n) for n in sorted({n for r in roots for n in target_datasets(r)})}}
