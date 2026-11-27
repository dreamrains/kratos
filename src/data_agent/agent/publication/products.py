"""Sealed product view carried by the original successful tool receipt.

Only contracts whose verification can be reused without losing proof are
sealed. Other native families use the existing original verifier on read;
available products never require a mandatory-delivery or accepted-body label.
"""
import data_agent.agent.publication.facts as _owned_facts
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from typing import NamedTuple

from data_agent.agent.publication.contracts import ContractError, digest, encode
from data_agent.tools.result_reference import structured_result_digest

CONTRACT = "receipt_products.v2"
SEALABLE_TOOLS = frozenset({"describe_dataset", "compare_periods"})


class NativeProductRead(NamedTuple):
    receipt_digest: str
    dependencies: tuple
    claims: list
    gaps: list


def complete_product_groups(claims):
    """Producer-defined complete objects, using exact receipt/path identity.

    These are choices in the existing product slots, not new author syntax or
    permission. Callers intersect every member with the current eligible set.
    Scalar references remain available for focused explanation or narrow scope.
    """
    receipts = {}
    for claim in claims:
        basis = claim.get('basis_refs', ())
        if len(basis) == 1:
            proof = basis[0]
            key = encode({k: v for k, v in proof.items() if k != 'result_path'})
            receipts.setdefault(key, []).append(claim)
    groups = {}
    for rows in receipts.values():
        paths = {tuple(c['basis_refs'][0]['result_path']): c for c in rows}
        for path, anchor in paths.items():
            tool = anchor.get('target', {}).get('tool')
            if tool == 'compare_periods' and path in {('metrics',), ('comparisons',)}:
                # The canonical complete comparison already renders both
                # windows, deltas, percentages and record/calendar coverage.
                groups[anchor['id']] = [anchor['id']]
            elif tool == 'curve_fitting' and path == ('points',):
                members = [('points',), ('fits',), ('scenarios',), ('sensitivity',), ('effective_n',)]
                groups[anchor['id']] = [paths[p]['id'] for p in members if p in paths]
    return groups


def public_product_contracts(names=None):
    """Describe produced values. Actual tool parameters are offered by the SDK."""
    from data_agent.tools.registry import registry
    return [{"method_ref": name, "early_sealable": name in SEALABLE_TOOLS,
             **{key: deepcopy(contract[key]) for key in ("kinds", "statistics", "parameters", "business_parameters", "dataset_count", "quantities") if key in contract}}
            for name in sorted(registry.tool_names)
            if (tool := registry.get(name)) is not None and tool.capability is not None
            and (contract := tool.capability.output_contract) and (names is None or name in names)]


def _implementation():
    # Changing a verifier invalidates reuse; no model-provided verified label.
    package = Path(__file__).parents[2]
    files = [Path(__file__).with_name(n) for n in
             ("native.py", "facts.py", "source_units.py", "products.py")]
    files += [package / n for n in ("session/workspace.py", "tools/eda.py",
                                   "tools/data_understand.py", "tools/_utils.py")]
    return digest("".join(hashlib.sha256(path.read_bytes()).hexdigest() for path in files))


def seal_products(loop, receipt):
    if receipt.get("tool_name") not in SEALABLE_TOOLS or not receipt.get("required_delivery_ids"):
        return False
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.publication.source_units import source_unit_binding
    from data_agent.tools._utils import persist_detail
    claims, gaps = resolve_native_products(session_id=loop.session_id, receipt_id=receipt['id'])
    if not claims and not gaps:
        return False
    payload = {'schema': CONTRACT, 'implementation': _implementation(), 'session_id': loop.session_id,
        'receipt': deepcopy(receipt), 'claims': claims, 'gaps': gaps,
        'source_unit_binding': source_unit_binding(loop.context.analysis_state, receipt),
        'input_binding': _owned_facts._input_binding(loop.context, receipt)}
    path = persist_detail(loop.session_id, "receipt_" + receipt["id"], payload)
    receipt["product_ref"] = {"path": "tool_outputs/" + path.name,
        "sha256": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()}
    return True


def read_products(state, receipt, *, previous=None, for_display=False, implementation=None, method_members=None):
    """Check original bytes, ownership, current source and verifier; never execute."""
    from data_agent.config import get_config
    from data_agent.session.workspace import persisted_receipt_identity_matches
    method_members = {} if method_members is None else method_members
    if sum(r.get("id") == receipt.get("id") for r in state.tool_receipts) != 1:
        raise ContractError("product_receipt_identity", "当前产品必须属于唯一原工具回执。")
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.context import AgentContext, get_current_context, use_agent_context
    current = get_current_context()
    if current is None or current.session_id != state.session_id:
        # These live session/process states cannot be reconstructed from an
        # owned dataset namespace. Preserve unknown rather than fabricate empty.
        # A cold product read has no live turn. Rehydrate only this receipt's
        # owned persisted inputs into an isolated existing context, then use the
        # same verifier. The supplied session state is read-only here; only
        # this context's private workspace is rehydrated. No tools, task
        # changes, saves or additional grants justify a whole-state clone.
        context = AgentContext(session_id=state.session_id, project_name=state.project_name,
                               analysis_state=state,
                               turn_requirement_ids=list(receipt.get('requirement_ids', ())))
        with use_agent_context(context):
            if receipt.get('tool_name') == 'list_data':
                # This is the existing cold-reader owner, reconstructed from
                # actual owned snapshots and the same producer-owned asset.
                # Captured scope is replayed only by the original verifier;
                # it is never installed as a raw-read permission or new turn.
                from data_agent.agent.publication.source_scope import validate_catalog_binding
                captured = validate_catalog_binding(receipt.get('catalog_binding'), state.session_id)
                if not captured.allowed_datasets:
                    # This exact scope exposes no data or history, regardless
                    # of hidden namespace contents. The normal verifier still
                    # checks its actual dispatch, result and scope originals.
                    claims,gaps=resolve_native_products(session_id=state.session_id, receipt_id=receipt['id'])
                    return public_product_view(context,receipt,claims,gaps,method_members=method_members) if for_display else (claims,gaps)
                from data_agent.session.workspace_metadata import decode_workspace_metadata
                sessions = get_config().sessions_resolved.resolve()
                own = (sessions / state.session_id).resolve()
                path = (own / 'workspace_meta.json').resolve()
                if own == sessions or not own.is_relative_to(sessions) or not path.is_relative_to(own):
                    raise ContractError('product_original', '目录元数据不属于原会话。')
                raw = path.read_bytes()
                datasets, namespace = decode_workspace_metadata(json.loads(raw))
                if namespace is None or not namespace['lineage_known']:
                    raise ContractError('product_currentness_unknown', '旧格式或部分目录没有已持久化的完整血缘，不能假作空目录。')
                for name in sorted(datasets):
                    if not context.workspace._restore_persisted_snapshot(name):
                        raise ContractError('product_source_stale', '目录来源的实际持久快照或身份不可核。')
                if not context.workspace._restore_persisted_namespace_metadata():
                    raise ContractError('product_source_stale', '完整目录身份、帧或血缘快照不一致。')
                result = resolve_native_products(session_id=state.session_id, receipt_id=receipt['id'])
                if (path.read_bytes() != raw or any(not persisted_receipt_identity_matches(
                        state.session_id, name, info['data_identity']) for name, info in datasets.items())):
                    raise ContractError('product_source_stale', '目录持久来源在读取期间变化。')
                return public_product_view(context,receipt,*result,method_members=method_members) if for_display else result
            needed=dict(receipt.get('data_identities', {}))
            ancestors={version for identity in needed.values()
                       for version in identity.get('ancestor_version_ids', ())}
            # Disclosure of a derived member needs the actual parent schemas
            # and rows, just as the warm path does. Restore only recorded
            # ancestors; an absent parent must never become unrestricted scope.
            for prior in state.tool_receipts:
                for name,identity in prior.get('input_data_identities', {}).items():
                    if identity.get('version_id') not in ancestors:
                        continue
                    if name in needed and needed[name]!=identity:
                        raise ContractError('product_source_stale','派生来源的原父版本存在冲突。')
                    needed[name]=identity
            for name, identity in needed.items():
                if (not context.workspace._restore_persisted_snapshot(name)
                        or not context.workspace._receipt_identity_matches(name, identity)):
                    raise ContractError('product_source_stale', '原计算来源版本或原件不可核，不能冷读为当前产品。')
            return read_products(context.analysis_state, receipt, previous=previous,for_display=for_display,
                                 implementation=implementation,method_members=method_members)
    from data_agent.agent.publication.facts import load_receipt_result
    original=load_receipt_result(session_id=state.session_id, receipt_id=receipt['id'])
    claims,gaps=_read_current_products(receipt,original,previous=previous,implementation=implementation,method_members=method_members)
    return public_product_view(original[0],receipt,claims,gaps,method_members=method_members) if for_display else (claims,gaps)


def _private_execution_claims(claims):
    """Keep unselected program/compound context out of provisional displays."""
    from data_agent.session.artifact_paths import is_private_session_original
    from data_agent.agent.publication.accepted_answers import is_answer_original
    from data_agent.config import get_config
    sessions=get_config().sessions_resolved
    excluded=set()
    for claim in claims:
        tool=claim.get('target',{}).get('tool')
        if tool=='run_python':excluded.add(claim['id'])
        elif tool in {'read_file','list_files'}:
            binding=claim['basis_refs'][0]['file_binding']
            paths=([binding['canonical_path']] if tool=='read_file' else
                   [entry['canonical_path'] for entry in claim['value']])
            if any(is_answer_original(Path(path)) or is_private_session_original(Path(path),sessions=sessions) for path in paths):
                excluded.add(claim['id'])
    return excluded


def public_product_view(context, receipt, claims, gaps, *, method_members=None):
    """Apply the same original disclosure projection to current result cards."""
    from data_agent.agent.execution_authorization import receipt_output_scope
    from .deliveries import catalogue
    from .presentation_scope import disclosure_exclusions,product_detail_paths
    scope,grants,authorization=receipt_output_scope(context,receipt)
    excluded=disclosure_exclusions(scope,grants,authorization,catalogue(claims,state=context.analysis_state),claims,[],[])
    excluded.update(_private_execution_claims(claims))
    detail_paths=product_detail_paths((scope,grants,authorization),claims,[],method_members=method_members)
    if not excluded:
        return claims,gaps,detail_paths
    # The private originals keep all diagnostics. A display cannot reintroduce
    # restricted values through a diagnostic side panel or companion context.
    public_gaps=[{key:value for key,value in gap.items() if key!='public_context'} for gap in gaps]
    return [claim for claim in claims if claim['id'] not in excluded],public_gaps,detail_paths


def tool_display_projection(context, receipt, public_result):
    """Project actual products; a tool's complete execution context is private."""
    from data_agent.agent.execution_authorization import receipt_output_scope
    from .presentation_scope import disclosure_exclusions,product_detail_paths
    from .renderer import Renderer
    if receipt['tool_name']=='tool_search':
        # Discovery metadata is owned by Registry. Its actual keyword is not
        # another public grant for arbitrary text in a proposed tool argument.
        from data_agent.tools.registry import registry
        names=[]
        data=public_result.get('data')
        for row in data.get('tools',()) if isinstance(data,dict) else ():
            name=row.get('name') if isinstance(row,dict) else None
            if isinstance(name,str) and registry.get(name) is not None and name not in names:names.append(name)
        return {'summary':f'匹配工具：共{len(names)}项，已全部显示；'+'、'.join(names) if names else '未找到匹配工具；可调整搜索关键词。'}
    scope,grants,authorization=receipt_output_scope(context,receipt)
    # No output is selected by a program's pre-publication event. Its complete
    # original remains available to the existing author/review consumers.
    if receipt['tool_name']=='run_python':
        return {'summary':'程序执行返回已保存；正式结果以本轮答复及其证据详情为准。'}
    links=[]
    if (receipt['tool_name'] in {'read_file','list_files','load_data','reload_data'}
            and isinstance(public_result.get('summary'),str) and isinstance(public_result.get('data'),dict)):
        from data_agent.tools.file_ops import file_delivery_links
        if structured_result_digest(public_result['data'])==receipt.get('structured_result_sha256'):
            links=file_delivery_links(context,receipt,public_result['data'],scope,grants,authorization)
    method_members={}
    claims,artifacts,gaps,_,effects,rows,_=collect_products(context.analysis_state,context.session_id,
        receipt_ids={receipt['id']},_with_rows=True,method_members=method_members)
    excluded=disclosure_exclusions(scope,grants,authorization,rows,claims,artifacts,effects)
    excluded.update(_private_execution_claims(claims))
    # With disclosure limits, open graph text stays in its original file until
    # the once chart review accepts it. Mechanically eligible model products
    # and the existing unrestricted exploratory-artifact role are unchanged.
    if scope['output_limits']:
        excluded.update(artifact['id'] for artifact in artifacts if artifact.get('type')=='chart')
    excluded.update(effect['id'] for effect in effects if effect.get('action')=='propose_hypotheses')
    selected=[claim for claim in claims if claim['id'] not in excluded]
    renderer=Renderer(product_detail_paths=product_detail_paths((scope,grants,authorization),claims,effects,
        method_members=method_members),method_members=method_members)
    renderer.bind_products(selected)
    for kind,products in (('claim',selected),('artifact',artifacts),('effect',effects)):
        for product in products:
            if product['id'] not in excluded:
                if kind=='effect' and product['action'] not in {'record_data_requirement','record_analysis_spec',
                        'record_evidence_record','start_analysis','continue_analysis','withdraw_current_analysis',
                        'replace_current_analysis_source'}:
                    renderer.add('操作返回已保存：'+product['action']+'；正式内容以本轮答复为准。',
                        part_id=product['id'],kind='effect',ref=product['id'])
                else:renderer.add_product(kind,product,context=selected,part_id=product['id'],requirement_ids=())
    if not scope['output_limits']:
        for effect in effects:
            if effect['action']=='propose_hypotheses':
                # The existing unrestricted pending-data contract remains;
                # this is registration, never a verified semantic relation.
                renderer.add('未审核候选（仅登记）：'+encode(effect['details']['candidates']),
                    part_id=effect['id'],kind='effect',ref=effect['id'])
    # Project actual product values/links rather than echoing the complete
    # native response, replay program or diagnostics. Originals remain full.
    body=renderer.body or ('工具原件已保存；受限内容未公开。' if scope['output_limits'] else
                          '工具原件已保存；公开内容以本轮正式答复为准。')
    return {'summary':'\n\n'.join([body,*links])}


def current_request_products(context, request):
    """Read only this live request's selected products through the existing Renderer."""
    if context is None:
        return []
    from types import SimpleNamespace
    from data_agent.session.history import load_canonical_history
    from . import snapshots
    from .accepted_answers import _revalidate_filter_scopes
    from .facts import _filter_historical_producer_receipts, verify_publication_artifacts
    from .renderer import Renderer, artifact_text, verified_limit_text
    from .source_archives import verify_publication_source_trust
    from .source_scope import retained_use_claims

    state, read = context.analysis_state, context.publication_read
    if (not request or not read or state.session_id != context.session_id
            or request not in state.answer_requirements or not request.get('request_root')
            or any(ref.get('snapshot_digest') == read.snapshot.digest for ref in state.accepted_answers)):
        return []
    if (read.active_requirements != encode([r for r in state.answer_requirements
                                           if r.get('lifecycle_status') == 'active'])
            or read.receipt_ids != tuple(r['id'] for r in state.tool_receipts)
            or read.receipt_digests != {r['id']: digest(encode(r)) for r in state.tool_receipts
                                       if r['id'] in read.receipt_digests}):
        return []
    host = read.snapshot.as_dict()
    refs = {ref for (kind, ref), owners in read.default_owners.items()
            if kind in ('claim', 'artifact') and request['id'] in owners}
    refs.difference_update(ref for req in host['requirements'] if req['id'] == request['id']
                           for ref in req.get('disclosure_excluded_refs', ()))
    claims = [c for c in host['claims'] if c['id'] in refs]
    artifacts = [a for a in host['artifacts'] if a['id'] in refs]
    if not claims and not artifacts:
        return []
    try:
        uses = [use for use in host.get('current_use_views', ()) if use['ref'] in refs]
        _revalidate_filter_scopes([*claims, *retained_use_claims(claims, uses)])
        verify_product_receipts(context, read,
            receipt_ids={p['receipt_id'] for c in claims for p in c['basis_refs']},
            historical=_filter_historical_producer_receipts(claims))
        loop = SimpleNamespace(session_id=context.session_id, context=context)
        def selection_current():
            return snapshots._same_metadata_scope(read.metadata_selection,
                snapshots._metadata_scope_for_request(loop, load_canonical_history(state.session_id)))
        if not selection_current():
            return []
        verify_publication_source_trust(state, (row for row in read.rows if row['id'] in refs),
                                        metadata_selection=read.metadata_selection)
        if not selection_current():
            return []
        rows = []
        for receipt in state.tool_receipts:
            selected = [c for c in claims if c['basis_refs'][0]['receipt_id'] == receipt['id']]
            if not selected or receipt.get('request_requirement_id') != request['id']:
                continue
            selected, gaps, paths = public_product_view(context, receipt, selected,
                [g for g in read.gaps if g.get('receipt_id') == receipt['id']],
                method_members=read.snapshot._method_members)
            renderer = Renderer(product_detail_paths=paths, method_members=read.snapshot._method_members)
            renderer.bind_products(selected)
            for claim in selected:
                renderer.add_product('claim', claim, context=selected,
                                     part_id=claim['id'], requirement_ids=())
            content = '\n\n'.join([renderer.body, *(verified_limit_text(g['public_context'])
                for g in gaps if g.get('public_context'))]).strip()
            if content:
                rows.append({'receipt_id': receipt['id'], 'reply_content': content})
        from data_agent.session.public_messages import public_chart_artifacts
        charts = [a for a in artifacts if a.get('type') == 'chart']
        visible = {a['path'] for a in public_chart_artifacts(state.session_id, context=context)} if charts else set()
        for chart in charts:
            path = f"sessions/{state.session_id}/{chart['path']}"
            if path not in visible or chart['target'].get('completion_gap'):
                continue
            verify_publication_artifacts(state.session_id, [chart])
            rows.append({'receipt_id': chart['target']['receipt_id'], 'reply_content': artifact_text(chart),
                'reply_artifacts': [dict({k: chart[k] for k in ('id', 'type', 'description', 'sha256')}, path=path)]})
        return rows
    except (ValueError, OSError, KeyError, TypeError):
        return []


def _read_current_products(receipt, original, checks=None, checked_frames=None, previous=None, *, effect=None, implementation=None, method_members=None):
    from data_agent.agent.publication.native import _native_products, native_dependencies

    context, actual_receipt, _, _ = original
    if actual_receipt != receipt:
        raise ContractError('product_receipt_identity', 'Current receipt owner changed.')
    sealed = verify_product_seal(context, receipt, implementation=implementation)
    if sealed:
        return sealed["claims"], sealed["gaps"]
    _verify_original_frames(context, receipt, original[3], checked_frames if checked_frames is not None else set())
    effect_options = {"members":method_members, **({"effect": effect} if effect is not None else {})}
    if checks is None and previous is None:
        return _native_products(*original, **effect_options)
    inputs = native_dependencies(*original)
    identity = digest(encode(receipt))
    if previous and previous.receipt_digest == identity and previous.dependencies == inputs:
        claims, gaps = deepcopy(previous.claims), deepcopy(previous.gaps)
    else:
        claims, gaps = _native_products(*original, dependencies=inputs, **effect_options)
    if checks is not None and (claims or gaps):
        checks[receipt['id']] = NativeProductRead(identity, inputs, deepcopy(claims), deepcopy(gaps))
    return claims, gaps


def _verify_original_frames(context, receipt, binding, checked_frames):
    if receipt['tool_name'] == 'list_data':
        return  # load_receipt_result already verifies the complete catalogue.
    for name, identity in binding['data_identities'].items():
        key = name, identity['version_id'], identity['fingerprint']
        if key not in checked_frames:
            if not context.workspace._publication_frame_matches(name, identity):
                raise ContractError('publication_receipt', '原数据内容或版本已变化。')
            checked_frames.add(key)


def verify_product_receipts(context, read, *, receipt_ids=None, originals=None, historical=()):
    """Independently check receipt bytes and live inputs without projecting results."""
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.publication.native import native_dependencies

    expected = read.receipt_digests if receipt_ids is None else {
        rid: read.receipt_digests[rid] for rid in receipt_ids}
    receipts = [r for r in context.analysis_state.tool_receipts if r.get('id') in expected]
    if len(receipts) != len(expected) or {r['id']: digest(encode(r)) for r in receipts} != expected:
        raise ContractError('publication_receipt', '终局生成后原回执的参数、来源或归属已变化。')
    checked_frames = set()
    originals = originals or {}
    implementation = _implementation() if any(receipt.get('product_ref') for receipt in receipts) else None
    for receipt in receipts:
        rid = receipt['id']
        if receipt.get('product_ref') and not verify_product_seal(context, receipt, implementation=implementation) and rid not in read.native_checks:
            raise ContractError('publication_receipt', '原产品封存的核验实现已变化。')
        if rid not in historical and (rid in read.native_checks or receipt_ids is not None):
            original = originals.get(rid) or load_receipt_result(session_id=context.session_id, receipt_id=rid,
                **({'answer_reads':read.answer_reads} if receipt['tool_name']=='read_file' else {}))
            if rid in read.native_checks:
                _verify_original_frames(context, receipt, original[3], checked_frames)
                expected_inputs = read.native_checks[rid].dependencies
                expected_filter = expected_inputs[-1][1]
                # The source fence already verified the historical filter
                # original and actual child. A child-self use never requires
                # the old parent to become a current source again.
                filter_is_historical = bool(expected_filter and expected_filter['producer_receipt_id'] in historical)
                if native_dependencies(*original, check_filter=not filter_is_historical) != (
                        (*expected_inputs[:-1], (False, None)) if filter_is_historical else expected_inputs):
                    raise ContractError('publication_receipt', '终局生成后原生产品的适用条件已变化。')


def verify_product_seal(context, receipt, *, implementation=None):
    """Check the original seal and its live inputs without projecting products."""
    from data_agent.config import get_config
    from data_agent.session.workspace import persisted_receipt_identity_matches

    ref = receipt.get('product_ref')
    if not ref:
        return None
    state = context.analysis_state
    root = (get_config().sessions_resolved / state.session_id).resolve()
    if not (root / receipt['detail_ref']['path']).resolve().is_relative_to(root):
        raise ContractError('product_result_original', '原计算结果不属于当前会话。')
    path = (root / ref["path"]).resolve()
    if not path.is_relative_to(root / "tool_outputs") or not path.is_file() or path.stat().st_size > 8_000_000:
        raise ContractError("product_original", "当前产品原回执文件不可核。")
    raw = path.read_bytes()
    if "sha256:" + hashlib.sha256(raw).hexdigest() != ref["sha256"]:
        raise ContractError("product_digest", "当前产品原回执摘要不一致。")
    sealed = json.loads(raw)
    sealed_receipt = {k: v for k, v in receipt.items() if k != "product_ref"}
    if (sealed.get("schema") != CONTRACT or sealed.get("session_id") != state.session_id
            or sealed.get("receipt") != sealed_receipt):
        raise ContractError("product_contract", "原回执、归属或核验合同变化。")
    if sealed.get('implementation') != (implementation if implementation is not None else _implementation()):
        # An old seal no longer reuses verification. Rebuild from its original
        # receipt with today's verifier and source/permission fences; never run
        # a tool or trust the sealed payload's historical admission decision.
        return None
    if not receipt.get("data_identities") or any(not persisted_receipt_identity_matches(state.session_id, n, identity)
                                                for n, identity in receipt["data_identities"].items()):
        raise ContractError("product_source_stale", "原计算来源版本或权限已变化。")
    if sealed.get('input_binding') != _owned_facts._input_binding(context, receipt):
        raise ContractError('product_input_binding', 'Original comparison metadata changed.')
    from data_agent.agent.publication.source_units import source_unit_binding
    if sealed['source_unit_binding'] != source_unit_binding(state, receipt):
        raise ContractError('product_unit_binding', '原单位声明或其业务归属已变化，不能复用旧产品。')
    return sealed




from data_agent.agent.publication.contracts import ContractError, encode, digest
from data_agent.agent.publication.facts import load_receipt_result
from data_agent.agent.publication.native import resolve_hypothesis_claims
from data_agent.agent.publication.facts import _artifact_target, _registered_artifact
from data_agent.agent.publication.source_archives import _product_trust_gaps

def collect_products(state, session_id, *, receipt_ids=None, hypothesis_refs=(),
                     receipt_originals=None, _read_attempt=0,
                     _with_rows=False, previous_checks=None, metadata_selection=None, method_members=None,answer_reads=None):
    """Rebuild current products within one complete source read proof."""
    method_members = {} if method_members is None else method_members
    claims, gaps, artifacts, effects, artifact_receipts, artifact_targets = [], [], [], [], [], {}
    measurements, native_checks, checked_frames = {}, {}, set()
    previous_checks = previous_checks or {}
    from data_agent.agent.operation_contracts import OPERATION_TOOLS, operation_requested
    from data_agent.agent.operation_effects import _operation_effect
    from data_agent.agent.delivery_contracts import RESULT_FIELDS
    receipts = (state.tool_receipts if receipt_originals is None else
                (original[1] for original in receipt_originals.values()))
    implementation = None
    for receipt in receipts:
        # Business selection is execution provenance, not an extra public
        # delivery or completion obligation for the original question.
        if receipt.get('tool_name') in {'start_analysis','continue_analysis'}: continue
        rid=receipt.get("id")
        if not rid or receipt_ids is not None and rid not in receipt_ids: continue
        try:
            action = receipt["tool_name"]
            operation = operation_requested(action, receipt.get("method_parameters", {}))
            original = (receipt_originals[rid] if receipt_originals is not None and rid in receipt_originals else
                        load_receipt_result(session_id=session_id, receipt_id=rid, operation=operation,
                            **({'answer_reads':answer_reads} if action=='read_file' else {})))
            effect = None
            if operation:
                effect = _operation_effect(*original)
                if effect is not None:
                    effects.append(effect)
                if action not in {"transform_data", "top_n", "synthesize_time_series", "run_python"} or not receipt['method_parameters'].get('inputs', True):
                    continue
            _, _, result, binding = original
            if isinstance(result, dict) and result.get('artifact_path'):
                if action == 'create_chart':
                    artifact_receipts.append(original)
                else:
                    artifact_targets[result['artifact_path']] = _artifact_target(session_id, receipt, result, binding)
            if action == 'create_chart':
                continue
            if receipt.get('product_ref') and implementation is None:
                implementation = _implementation()
            resolved, missing = _read_current_products(receipt, original, native_checks if _with_rows else None,
                                                        checked_frames, previous_checks.get(rid), effect=effect,
                                                        implementation=implementation,method_members=method_members)
            measurements[rid] = resolved
            claims.extend(resolved)
            gaps.extend(missing)
        except (ValueError,OSError,KeyError,TypeError,OverflowError) as exc:
            if receipt.get("tool_name") in RESULT_FIELDS.keys() | OPERATION_TOOLS | {"describe_dataset","compare_periods","create_chart"}:
                gaps.append({"receipt_id":rid,"reason":str(exc),"code":getattr(exc,"code","receipt_unavailable")})
    for reference in hypothesis_refs:
        try:
            resolved, missing = resolve_hypothesis_claims(session_id=session_id, hypothesis_set_id=reference['id'],
                evidence_records=state.evidence_records, measurements=measurements)
            claims.extend(resolved)
            gaps.extend(missing)
        except (ValueError,OSError,KeyError,TypeError) as exc:
            gaps.append({"hypothesis_id":reference.get("id"),"reason":str(exc)})
    # Actual existing artifact manifest; no model-created path or synthetic chart.
    for _, receipt, result, binding in artifact_receipts:
        try:
            artifact_targets[result['artifact_path']] = _artifact_target(
                session_id, receipt, result, binding, producer_products=measurements)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            gaps.append({'receipt_id': receipt['id'], 'reason': str(exc), 'code': getattr(exc, 'code', 'receipt_unavailable')})
    from data_agent.session.history import list_artifacts
    for reference in list_artifacts(session_id) if artifact_targets else ():
        try:
            path=reference.get("path","")
            if reference.get("source")=="publication": continue
            if path not in artifact_targets:
                continue
            artifact = _registered_artifact(session_id, reference)
            artifact["target"] = artifact_targets[path]
            artifacts.append(artifact)
        except (ValueError,OSError,KeyError,TypeError): continue
    # Technical source trust applies to each actual product, independently of
    # whether a producer's output was an original necessary delivery. Keep the
    # execution receipt/effect; unavailable or blocked source proof cannot be
    # offered as a business fact through the native request-root path.
    from data_agent.agent.publication.source_archives import begin_collect_read_proof
    excluded_claims,excluded_artifacts=set(),set()
    read_proof = begin_collect_read_proof(state, session_id, reuse=_read_attempt == 0,metadata_selection=metadata_selection)
    from data_agent.agent.publication.deliveries import catalogue
    rows = catalogue(claims, artifacts, effects, state=state)
    try:
        for row, gap, scope in _product_trust_gaps(state, rows, read_proof=read_proof):
            excluded_claims.update(row['claim_ids'])
            excluded_artifacts.update(row['artifact_ids'])
            for rid in row['receipt_ids']:
                missing = {'receipt_id': rid, 'code': 'source_trust', 'reason': gap['reason'],
                           'datasets': sorted(row['data_identities']), 'scope': scope, '_source_product': deepcopy(row)}
                if missing not in gaps:
                    gaps.append(missing)
        claims = [c for c in claims if c['id'] not in excluded_claims]
        artifacts = [a for a in artifacts if a['id'] not in excluded_artifacts]
        rows = _restrict_catalogue(rows, claims, artifacts, effects)
        # The final fence covers all groups used by both read-only stages.
        stable = read_proof.finish()
    finally:
        read_proof.close()
    if not stable:
        # Discard ALL first-pass products and gaps. Rebuild the same original
        # interface once with ordinary reads, still followed by a fresh fence.
        # This repeats no tool, Provider call or persistence transaction.
        if _read_attempt == 0:
            return collect_products(state, session_id, receipt_ids=receipt_ids,
                                    hypothesis_refs=hypothesis_refs, _read_attempt=1, _with_rows=_with_rows,
                                    previous_checks=previous_checks,metadata_selection=metadata_selection,method_members=method_members)
        raise ContractError('source_trust_changed', '来源证明在只读快照构造期间持续变化，未交付复用结果。')
    products = claims, artifacts, gaps, _product_identities(claims, artifacts, effects), effects
    return (*products, rows, native_checks) if _with_rows else products

def _restrict_catalogue(rows, claims, artifacts, effects):
    claim_ids = {claim['id'] for claim in claims}
    present = claim_ids | {product['id'] for product in (*artifacts, *effects)}
    return [row if claim_ids.issuperset(row['claim_ids']) else
            dict(row, claim_ids=[cid for cid in row['claim_ids'] if cid in claim_ids])
            for row in rows if row['id'] in present]

def _product_identities(claims, artifacts, effects):
    identities = {name: identity for claim in claims for proof in claim['basis_refs']
                  for name, identity in proof['data_identities'].items()}
    for product in (*artifacts, *effects):
        identities.update(product.get('target', product).get('data_identities', {}))
    return identities

def _product_maps(claims, artifacts=(), effects=()):
    return {kind: {p['id']: p for p in products} for kind, products in
            (('claim', claims), ('artifact', artifacts), ('effect', effects))}

def _product_subject(claim):
    """Describe a proved subject, without exposing its private proof graph."""
    from data_agent.agent.publication.source_scope import validate_filter_source_scope, filter_claim_current_identities
    from data_agent.agent.publication.contracts import validate_product_subject
    proof = validate_filter_source_scope(claim)
    if proof is None:
        return None
    filter_claim_current_identities(claim)
    product = claim['target']['business_product']
    return validate_product_subject({
        'kind': 'child_self' if claim['target']['dataset'] == proof['child_dataset'] else 'parent_window',
        'dataset': claim['target']['dataset'], 'parent': proof['source_dataset'], 'child': proof['child_dataset'],
        'metrics': deepcopy(product.get('metrics', [])), 'quantity': product.get('quantity'),
        'parameters': deepcopy(product['parameters'])})

def _rebuild_product_view(base, subject):
    """The one subject constructor: a fresh native base, one proved selection."""
    from data_agent.agent.publication.contracts import validate_product_subject
    from data_agent.agent.publication.source_scope import project_filter_claim_subject, validate_filter_source_scope
    if subject is None:
        return base
    validate_product_subject(subject)
    proof = validate_filter_source_scope(base)
    if (proof is None or subject['parent'] != proof['source_dataset']
            or subject['child'] != proof['child_dataset']):
        raise ContractError('product_subject', '准确原产品的筛选对象已不可核。')
    dataset = subject['dataset']
    identity = proof['child_data_identity'] if subject['kind'] == 'child_self' else proof['source_data_identity']
    rebuilt = project_filter_claim_subject(base, {'datasets': [dataset], 'metrics': subject['metrics'],
        'quantity': subject['quantity'], 'parameters': subject['parameters']}, {dataset: identity})
    if rebuilt is None or _product_subject(rebuilt) != subject:
        raise ContractError('product_subject', '准确原产品的对象、指标或范围不被实际原件支持。')
    return rebuilt

def _product_manifest_entry(kind, product, *, digest_key='view_sha256'):
    row = {'kind': kind, 'ref': product['id'], digest_key: digest(encode(product))}
    if kind == 'claim' and (subject := _product_subject(product)) is not None:
        row['subject'] = subject
    return row
