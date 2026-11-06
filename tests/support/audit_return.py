"""Fixed semantic decisions use the same typed return as the real client.

This helper supplies no semantic oracle. Explicit v7 component diagnostics keep
their historical envelope; only the current contract reaches current admission.
"""
from data_agent.agent.publication.audit import review_frame, AUDIT_REQUEST_SCHEMA
from data_agent.agent.publication.historical_audit import LEGACY_PROFESSIONAL_SCHEMA
from data_agent.agent.publication.contracts import encode
from data_agent.llm.client import Response,ToolCall


def response(document):
    return Response(text=encode(document))


def document(request, decisions):
    """Construct current fixture output explicitly; bind never migrates responses."""
    from copy import deepcopy
    from data_agent.agent.publication.audit import coverage_slots,decision_slots,reference_slots
    from tests.support.review_contract_author import live_verdict, segment_verdict
    requests = {p['part_id']:slot for slot,p in coverage_slots(request).items()}
    parts = {p['part_id']:slot for slot,p in decision_slots(request).items()}
    if live_verdict(request):
        return {'command': 'submit_review', 'decisions': {
            parts[row['part_id']]: segment_verdict(row) for row in decisions if row['part_id'] in parts}}
    references={ref:slot for slot,ref in reference_slots(request).items()}
    originals={p['part_id']:p for p in request['parts']}
    def selected(refs):return {references.get(ref,ref):True for ref in refs}
    coverage, fragments = {}, {}
    for value in decisions:
        row = deepcopy(value)
        pid=row.pop('part_id')
        current_text = request.get('schema')==AUDIT_REQUEST_SCHEMA and originals.get(pid,{}).get('kind')=='text'
        if request.get('schema') in {LEGACY_PROFESSIONAL_SCHEMA,AUDIT_REQUEST_SCHEMA} and originals.get(pid,{}).get('kind')=='text':
            # Current fixed authors default to ordinary semantic wiring only.
            # This is not a numerical premise oracle or professional proof.
            # Explicit professional witnesses supply their own authored rows.
            authored_rows = row.get('units') if current_text and 'units' in row else [row]
            for authored in authored_rows if isinstance(authored_rows,list) else []:
                if not isinstance(authored,dict):continue
                authored.setdefault('professional_checks',[] if current_text else [
                    {'source':{'start':0,'end':len(originals[pid]['text'])},
                     'kind':'other_content','verdict':'semantic_only'}])
                checks=authored['professional_checks']
                for check in checks if isinstance(checks,list) else []:
                    basis=check.get('basis',{}) if isinstance(check,dict) else {}
                    if isinstance(basis,dict) and isinstance(basis.get('ref'),str):
                        basis['ref']=references.get(basis['ref'],basis['ref'])
                    nested=([check.get('rule_origin',{})]+(check.get('inputs',[]) if isinstance(check.get('inputs',[]),list) else [])) if isinstance(check,dict) else []
                    for ref in nested if isinstance(nested,list) else []:
                        if isinstance(ref,dict) and isinstance(ref.get('ref'),str):ref['ref']=references.get(ref['ref'],ref['ref'])
        if current_text:
            from tests.support.review_contract_author import author_current_text,current_text_wire
            row=author_current_text(request,originals[pid],row)
            row=current_text_wire(request,originals[pid],row)
        else:
            row['evidence_refs']=selected(row['evidence_refs'])
        for check in row.get('obligation_checks',[]):
            check['support_refs']=selected(check['support_refs'])
        if request.get('schema')==AUDIT_REQUEST_SCHEMA and pid in requests:
            from tests.support.review_contract_author import current_coverage_wire
            row=current_coverage_wire(originals[pid],row)

        if pid in requests:
            coverage[requests[pid]] = row
        else:
            fragments[parts.get(pid,pid)]=row
    value={'decisions':fragments,'coverage':coverage}
    if request.get('schema')==AUDIT_REQUEST_SCHEMA:
        for slot,row in coverage.items():
            if coverage_slots(request)[slot].get('request_root'):row.pop('evidence_refs',None)
    value['command']='submit_review'
    if request.get('schema')!=AUDIT_REQUEST_SCHEMA:
        # An explicit historical fixture stays a historical five-field tuple;
        # only the separately named v7 diagnostic bind may read it.
        from data_agent.agent.publication.contracts import digest
        from data_agent.agent.publication.historical_review_contract import return_schema
        expected=request.get('response_contract',{}).get('properties',{}).get('request_digest',{}).get('const',digest(encode(request)))
        value.update(schema=return_schema(request),request_digest=expected)
    return value


def bind(request, document):
    if request.get('schema') == LEGACY_PROFESSIONAL_SCHEMA:
        # Explicit component diagnosis of the captured v7 professional proof.
        # This never enters current admission or converts a historical body.
        from data_agent.agent.publication.audit import AuditSubmission, AUDIT_CHANNEL, MAX_AUDIT_BYTES
        from data_agent.agent.publication.contracts import ContractError, digest, fields, strict_loads
        from data_agent.agent.publication.historical_review_contract import LEGACY_RETURN_SCHEMA
        raw = encode(document)
        value = strict_loads(raw, max_bytes=MAX_AUDIT_BYTES)
        fields(value, {'schema','command','request_digest','decisions','coverage'})
        if value['schema'] != LEGACY_RETURN_SCHEMA or value['command'] != AUDIT_CHANNEL:
            raise ContractError('invalid_fields', 'Historical diagnostic envelope does not match v7.')
        if value['request_digest'] != digest(encode(request)):
            raise ContractError('audit_identity', 'Historical diagnostic request identity differs.')
        # Deliberately malformed proof rows reach the original review guards;
        # the fixture does not turn a failed professional proof into admission.
        return AuditSubmission(digest(encode(request)), raw)
    # A fixture call constructs its response while the real host frame is bound.
    # Never attach a frame to an already-returned Response or repair raw fields.
    from data_agent.llm.client import bind_request_purpose, bind_request_frame
    frame=review_frame(request)
    with bind_request_purpose('publication_review'), bind_request_frame(frame):
        returned=response(document)
    return admit_review(request,returned,expected_frame=frame)


def sdk_response(request, decisions):
    """Authored JSON-mode SDK body; no manufactured function call."""
    from types import SimpleNamespace as NS
    return NS(choices=[NS(message=NS(content=encode(document(request,decisions)),tool_calls=[],reasoning_content=''),finish_reason='stop')],usage=None)


def review_parts(request, auditor):
    from data_agent.agent.publication import audit, historical_audit
    from tests.support.review_contract_author import live_verdict
    evaluator = audit if live_verdict(request) else historical_audit
    return evaluator.review_parts(request, auditor)


def admit_review(request, response, *, expected_frame=None):
    from data_agent.agent.publication import audit, historical_audit
    from tests.support.review_contract_author import live_verdict
    evaluator = audit if live_verdict(request) else historical_audit
    return evaluator.admit_review(request, response, expected_frame=expected_frame)


from data_agent.agent.publication.service import PublicationService as _LivePublicationService


class HistoricalPublicationService(_LivePublicationService):
    """Offline-only rendering witnesses on the saved historical envelope."""

    def __init__(self, snapshot, **kwargs):
        super().__init__(snapshot, live_review=False, **kwargs)

    def _reviewed_nodes(self, nodes, decisions):
        from copy import deepcopy
        from data_agent.agent.publication.contracts import ContractError, digest
        from data_agent.agent.publication.service import _assembly_origin

        expanded = []
        for node in nodes:
            units = decisions.get(node['part_id'], {}).get('units')
            if not units:
                expanded.append(node)
                continue
            outer = _assembly_origin(node)
            for unit in units:
                decision = unit['decision']
                origin = dict(unit['text_origin'], text=node['text'])
                start, end = origin['start'], origin['end']
                if (origin['parent_part_id'] != node['part_id']
                        or origin['parent_sha256'] != digest(node['text'])
                        or node['text'][start:end] != unit['text']):
                    raise ContractError('text_origin', '审核单元不属于实际父原文。')
                if outer:
                    origin = dict(outer, start=outer['start'] + start, end=outer['start'] + end,
                                  unit_sha256=digest(unit['text']))
                if 'host_bindings' in node and 'host_bindings' not in decision:
                    raise ContractError('inline_partition', '审核分区没有继承实际行内绑定。')
                child = dict(deepcopy(node), part_id=unit['part_id'], text=unit['text'], text_origin=origin)
                decisions[child['part_id']] = decision
                expanded.append(child)
        return expanded

    def _evaluate_review(self, request):
        from data_agent.agent.publication.historical_audit import review_parts
        from data_agent.agent.publication.contracts import ContractError

        from data_agent.agent.publication.audit import coverage_slots

        for slot, part in coverage_slots(request).items():
            part['coverage_slot'] = slot
        active = request['requirements']
        request['answer_context'].update(
            answer_baselines=list({r['answer_baseline']['answer_id']: r['answer_baseline']
                                   for r in active if r.get('answer_baseline')}.values()),
            business_history=list({a['answer_id']: a for r in active
                                  for a in r.get('business_answer_baselines', [])}.values()))
        shared = {}
        for req in request['requirements']:
            if 'source_request' not in req:
                continue
            sid, text = req['source_turn'], req['source_request']
            if shared.setdefault(sid, text) != text:
                raise ContractError('requirement_origin', '同一原用户请求身份存在冲突。')
        request['shared_user_requests'] = [
            {'source_turn': sid, 'text': text} for sid, text in shared.items()]
        return review_parts(request, self.auditor)
