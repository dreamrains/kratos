"""Request-local source selection and projection of already validated proofs.

This module does not validate arithmetic, grant publication or decide coverage.
Mechanical inputs must be the original validators' canonical outputs, never
model-returned checks, offers or arbitrary dictionaries with source-like keys.
"""
from .contracts import ContractError, digest, encode


def _fail(message):
    raise ContractError('audit_source', message)


def _indexed(rows):
    result = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id'] or row['id'] in result:
            _fail('来源目录身份必须非空且唯一。')
        result[row['id']] = row
    return result


def _allowed(request, part):
    from .audit import review_evidence_refs
    allowed = set(review_evidence_refs(request, part))
    claims = {key: row for key, row in _indexed(request['claims']).items() if key in allowed}
    requirements = {key: row for key, row in _indexed(request['requirements']).items()
                    if key in part['requirement_ids'] and not row.get('withdrawn')}
    if set(claims) & set(requirements):
        _fail('产品与需求不能共用来源身份。')
    return claims, requirements


def semantic_source_catalog(request, part):
    """Filter the one review reference dictionary to this part's sources."""
    from .audit import reference_slots
    claims, requirements = _allowed(request, part)
    return {slot: {'ref': ref, 'kind': 'claim' if ref in claims else 'requirement'}
            for slot, ref in reference_slots(request).items() if ref in claims or ref in requirements}


def semantic_source_schema(request, part):
    catalog = semantic_source_catalog(request, part)
    return {'type': 'array', 'minItems': 0, 'maxItems': 128, 'uniqueItems': True,
            'items': {'type': 'string', 'enum': list(catalog)} if catalog else {'not': {}}}


def select_semantic_sources(request, part, selection):
    """An explicit empty choice stays empty; no requirement/all-claim defaults."""
    if (not isinstance(selection, list) or len(selection) > 128
            or any(not isinstance(item, str) for item in selection)
            or len(set(selection)) != len(selection)):
        _fail('额外语义来源必须为本片段唯一有界的显式选择。')
    catalog = semantic_source_catalog(request, part)
    if any(item not in catalog for item in selection):
        _fail('额外语义来源不属于该片段允许的来源目录。')
    return [catalog[item]['ref'] for item in selection]


def _span(part, source, expected_digest):
    if (not isinstance(source, dict) or set(source) != {'start', 'end'}
            or type(source['start']) is not int or type(source['end']) is not int
            or not 0 <= source['start'] < source['end'] <= len(part['text'])):
        _fail('已核来源证明没有定位本片段的原文。')
    literal = part['text'][source['start']:source['end']]
    if expected_digest != digest(literal):
        _fail('已核来源证明与本片段原文身份不一致。')
    return literal


def _value(value, path):
    if not isinstance(path, list) or len(path) > 16:
        _fail('已核来源值路径无效。')
    for key in path:
        if isinstance(value, dict) and isinstance(key, str) and key in value:
            value = value[key]
        elif isinstance(value, list) and type(key) is int and 0 <= key < len(value):
            value = value[key]
        else:
            _fail('已核来源路径不属于当前原对象。')
    return value


def mechanical_source_refs(request, part, professional_proofs, host_bindings):
    """Project identities after validation; do not rerun scope proofs or maths.

    Local identity/span checks prevent a current part from borrowing another
    part's canonical output. Authority and publication remain with the original
    validators and disposition. Returned lists are dependencies, not deliveries.
    """
    if not isinstance(professional_proofs, list) or not isinstance(host_bindings, list):
        _fail('来源投影只接受宿主已核证明清单。')
    claims, requirements = _allowed(request, part)
    result = {'claims': [], 'requirements': [], 'rules': []}
    rule_cache = None
    identity_hashes = {}
    scope_json = {ref: encode(claim.get('scope', {})) for ref, claim in claims.items()}
    part_sha256 = digest(part['text'])

    def add(kind, ref):
        if ref not in result[kind]:
            result[kind].append(ref)

    def claim_source(binding, *, canonical_host=False, coordinate=False):
        if not isinstance(binding, dict):
            _fail('已核产品来源证明无效。')
        ref = binding.get('claim_id')
        if not isinstance(ref, str):
            _fail('已核产品来源缺少原身份。')
        claim = claims.get(ref)
        if claim is None or claim.get('target', {}).get('completion_gap') or claim.get('value') is None:
            _fail('机械来源不是该片段允许的当前完整产品。')
        identity_key = (ref, canonical_host)
        if identity_key not in identity_hashes:
            if canonical_host:
                from .answer_references import _public_claim
                identity = _public_claim(claim)
            else:
                identity = claim
            identity_hashes[identity_key] = digest(encode(identity))
        hash_key = 'claim_sha256' if 'claim_sha256' in binding else 'public_claim_sha256'
        if (binding.get(hash_key) != identity_hashes[identity_key]
                or encode(binding.get('scope')) != scope_json[ref]):
            _fail('机械来源的当前产品或作用范围身份不一致。')
        path = binding.get('path', binding.get('value_path'))
        value = _value(claim['value'], path)
        if coordinate:
            row = _value(claim['value'], path[:-1])
            if not isinstance(row, dict) or encode(binding.get('coordinate')) != encode(row):
                _fail('坐标来源不属于当前原产品行。')
            value = row.get('x')
        if 'value' in binding and encode(binding['value']) != encode(value):
            _fail('机械来源值不是当前原对象的值。')
        add('claims', ref)

    def rule_source(rule_id, rule):
        nonlocal rule_cache
        if rule_cache is None:
            from .review_rules import rule_catalog
            rule_cache = rule_catalog(request)
        if not isinstance(rule_id, str) or rule_id not in rule_cache or encode(rule) != encode(rule_cache[rule_id]):
            _fail('机械规则来源没有对应本次实际具名规则。')
        add('rules', rule_id)

    def origin_source(origin):
        if not isinstance(origin, dict):
            _fail('已核规则来源无效。')
        if 'rule_id' in origin:
            if origin.get('rule_sha256') != digest(encode(origin.get('rule'))):
                _fail('已核规则来源摘要不一致。')
            rule_source(origin['rule_id'], origin.get('rule'))
            return
        ref = origin.get('requirement_id')
        if not isinstance(ref, str):
            _fail('已核规则来源缺少原需求身份。')
        requirement = requirements.get(ref)
        if requirement is None:
            _fail('机械规则来源不属于本片段的有效原需求。')
        if 'source' in origin:
            original = requirement.get('source_request', '')
            if (origin.get('source_turn') != requirement.get('source_turn')
                    or origin.get('source_sha256') != digest(original)):
                _fail('原需求来源身份不一致。')
            _span({'text': original}, origin['source'], origin.get('original_text_sha256'))
            if 'unit_source' in origin:
                _span({'text': original}, origin['unit_source'], origin.get('unit_source_sha256'))
            for quantity in origin.get('source_quantities', []):
                literal = quantity.get('literal')
                if not isinstance(literal, str):
                    _fail('原规则数量没有精确原文字面。')
                _span({'text': original}, quantity.get('source'), digest(literal))
                if not (origin['source']['start'] <= quantity['source']['start']
                        < quantity['source']['end'] <= origin['source']['end']):
                    _fail('原规则数量不属于其真实原规则范围。')
        elif 'confirmed_scope_path' in origin:
            scope = requirement.get('necessary_scope')
            if (not scope or origin.get('confirmed_scope_sha256') != digest(encode(scope))
                    or encode(_value(scope, origin['confirmed_scope_path'])) != encode(origin.get('value'))):
                _fail('原已确认范围来源身份不一致。')
        else:
            _fail('规则来源没有原文或已确认参数定位。')
        add('requirements', ref)

    cursor = 0
    for binding in host_bindings:
        if not isinstance(binding, dict):
            _fail('宿主引用来源证明无效。')
        kind = binding.get('kind')
        if kind in {'identifier', 'date'}:
            continue  # Literal identity is not a data fact.
        if not isinstance(binding.get('literal'), str) or not isinstance(binding.get('proof'), dict):
            _fail('宿主引用来源缺少规范字面或证明。')
        literal = _span(part, binding.get('source'), digest(binding['literal']))
        if (binding.get('text_sha256') != part_sha256 or literal != binding.get('literal')
                or binding['source']['start'] < cursor):
            _fail('宿主引用不是本片段的有序精确绑定。')
        cursor = binding['source']['end']
        proof = binding.get('proof', {})
        if kind in {'quantity', 'coordinate'} and proof.get('kind') == kind:
            claim_source(proof, canonical_host=True, coordinate=kind == 'coordinate')
        elif kind in {'quantity', 'expression'} and proof.get('status') in {'arithmetic_supported', 'illustrative'}:
            bindings = proof.get('bindings')
            if not isinstance(bindings, list) or not bindings:
                _fail('已核运算没有规范输入来源。')
            for operand in bindings:
                claim_source(operand, canonical_host=True)
        else:
            _fail('宿主引用没有实际通过的数量或坐标证明。')

    for proof in professional_proofs:
        if not isinstance(proof, dict):
            _fail('专业来源证明无效。')
        kind, status = proof.get('kind'), proof.get('status')
        if kind == 'numeric_literal':
            if proof.get('role') == 'rule' and status == 'literal_bound':
                _span(part, proof.get('source'), proof.get('source_text_sha256'))
                rule_source(proof.get('rule_id'), proof.get('binding'))
            continue  # Canonical numerical references were read above once.
        if kind in {'quantity', 'coordinate', 'expression', 'identifier', 'date',
                    'coordinate_label', 'list_marker', 'other_content'}:
            continue
        if kind not in {'window_arithmetic', 'action_threshold'}:
            _fail('未知专业证明不能自动授予机械来源。')
        from .audit import AUDIT_REQUEST_SCHEMA
        if request.get('schema') != AUDIT_REQUEST_SCHEMA and proof.get('review_verdict') != 'supported':
            continue
        if request.get('schema') == AUDIT_REQUEST_SCHEMA and 'review_verdict' in proof:
            _fail('当前专业证明不接受模型重复verdict。')
        if status not in {'arithmetic_supported', 'checked_value', 'source_bound_semantic', 'illustrative'}:
            continue
        _span(part, proof.get('source'), proof.get('source_text_sha256'))
        if status == 'illustrative':
            continue  # An explicit example has no actual product/rule authority.
        if kind == 'window_arithmetic':
            if status != 'arithmetic_supported' or proof.get('conditional_arithmetic', {}).get('status') != 'supported':
                _fail('窗口关系没有原所有者的已支持条件结果。')
            claim_source(proof.get('binding'))
        elif status == 'checked_value':
            claim_source(proof.get('binding'))
            if proof.get('asserted_as') == 'applicable_rule' and 'rule_origin' not in proof:
                _fail('适用门槛不能只凭当前产品数值授予规则来源。')
        elif status == 'source_bound_semantic':
            origin_source(proof.get('binding'))
        else:
            _fail('专业证明状态与原所有者类型不一致。')
        if 'rule_origin' in proof:
            origin_source(proof['rule_origin'])
    return result
