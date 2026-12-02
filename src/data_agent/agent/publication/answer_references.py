"""Typed answer references over a caller-owned, current publication snapshot.

This module performs no I/O, grants no source access and caches no proof.  The
caller supplies already admitted claims and still owns the final fresh fence.
Natural text is preserved, not certified, by the same compiler.
"""
from copy import deepcopy
from datetime import date
from decimal import localcontext
import re

from data_agent.agent.publication.contracts import ContractError, digest, encode, public_claim_target, fields
from data_agent.agent.publication.answer_expressions import assertion_schema, check_assertion, evaluate, expression_schema, verified_scale
from data_agent.agent.publication.numeric_literals import literal_spec


_FILE = re.compile(r'(?<![\w.\-])[\w\-]+(?:\.[\w\-]+)*\.(?:csv|tsv|xlsx?|json|parquet)(?![A-Za-z0-9_.])', re.I)
_DATE = re.compile(r'(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)')
_VERSION = re.compile(r'(?<![A-Za-z0-9_])v\d+(?:\.\d+){0,3}(?![A-Za-z0-9_.])')
_DAY = re.compile(r'(?<![A-Za-z0-9_])D\d+(?![A-Za-z0-9_])')
_MARKER = re.compile(r'(?m)(?:^|(?<=[。；;：:]))[ \t]*(?:(\d+)(?=[、)）]|\. )|[（(](\d+)[）)])')


def _fail(code, reason):
    raise ContractError('answer_reference_' + code, reason)


def _handle(kind, identity):
    prefix = kind[0]
    return prefix + '_' + digest(encode(identity)).split(':', 1)[1][:24]


def _curve_value_group(claim):
    bases=claim.get('basis_refs',())
    if (bases and bases[0].get('tool_name')=='curve_fitting'
            and all(isinstance(bases[0].get(key),str) and bases[0][key] for key in ('session_id','receipt_id','result_sha256'))
            and isinstance(bases[0].get('data_identities'),dict) and bases[0]['data_identities']):
        basis=bases[0]
        role='scenario' if claim.get('target',{}).get('business_product',{}).get('kind')=='scenario' else 'observed'
        return _handle('curve_axis',[role,*(basis.get(key) for key in
            ('session_id','receipt_id','result_sha256','data_identities'))])
    return claim['id']+':curve_value'


def _producer_role(claim, path, coordinate, curve):
    target = claim.get('target', {})
    kind = target.get('business_product', {}).get('kind')
    if curve:
        return {'kind': 'scenario_value' if kind == 'scenario' else 'observed_curve_value',
                'producer': 'curve_fitting', 'product_kind': kind,
                'validation': 'none' if kind == 'scenario' else 'observed_only'}
    if target.get('tool') == 'curve_fitting' and kind == 'fit' and len(path) >= 2:
        rows = claim.get('value')
        if isinstance(rows, list) and type(path[0]) is int and 0 <= path[0] < len(rows):
            row = rows[path[0]]
            if isinstance(row, dict):
                role = {'kind': 'fit_value', 'producer': 'curve_fitting',
                        'family': row.get('family'), 'formula': row.get('formula'),
                        'fit_path': [path[0]], 'x_coordinate': 'original_fit_coordinate',
                        'validation': 'none'}
                if (path[1:] == ['parameters', 'b'] and row.get('family') == 'exponential'
                        and row.get('formula') == 'y = a*exp(b*x)'):
                    role['kind'] = 'exponential_rate_parameter'
                elif len(path) == 3 and path[1] == 'parameters':
                    role.update(kind='fit_parameter', parameter=path[2])
                elif len(path) == 2 and path[1] in {'r_squared', 'sse', 'max_abs_residual', 'mean_residual'}:
                    role.update(kind='fit_statistic', statistic=path[1])
                return role
    return {'kind': 'producer_value', 'producer': target.get('tool')}


def _public_claim(claim):
    # Freshness uses the complete host object outside this compiler.  This
    # identity is deliberately reproducible in the narrower semantic view.
    return {key: public_claim_target(value) if key == 'target' else deepcopy(value)
            for key, value in claim.items()
            if key in {'id', 'label', 'value', 'unit', 'scope', 'limitations', 'target', 'derivation'}}


def source_version_labels(claim):
    return {identity['version_id'] for basis in claim.get('basis_refs', [])
            for identity in basis.get('data_identities', {}).values()
            if isinstance(identity.get('version_id'), str) and identity['version_id']}


def execution_text_catalog(texts):
    """Caller-owned exact inputs; their contents never acquire quantity rights."""
    catalog = {}
    for source in texts:
        fields(source, {'text', 'origin'})
        origin = source['origin']
        fields(origin, {'product_kind', 'product_ref', 'product_sha256', 'session_id',
                        'receipt_id', 'method', 'parameter_path', 'execution_binding_ref', 'result_sha256'})
        path = origin['parameter_path']
        if (origin['product_kind'] not in {'claim', 'artifact', 'effect'}
                or any(not isinstance(origin[key], str) or not origin[key] for key in
                       ('product_ref', 'product_sha256', 'session_id', 'receipt_id', 'method', 'result_sha256'))
                or not isinstance(source['text'], str) or not source['text']
                or not isinstance(path, list) or not 1 <= len(path) <= 16
                or any(type(key) not in (str, int) or type(key) is int and key < 0 for key in path)
                or not isinstance(origin['execution_binding_ref'], dict)
                or set(origin['execution_binding_ref']) != {'path', 'sha256'}
                or not isinstance(origin['execution_binding_ref']['path'], str)
                or not origin['execution_binding_ref']['path']
                or any(not isinstance(sha,str) or re.fullmatch(r'sha256:[0-9a-f]{64}',sha) is None
                       for sha in (origin['product_sha256'],origin['result_sha256'],origin['execution_binding_ref']['sha256']))):
            _fail('execution_text', '执行文本须绑定准确产品、派发原件及真实参数路径。')
        row = {'kind': 'execution_text', **deepcopy(source),
               'authority': 'execution_parameter_literal_only_not_result_or_execution_coverage'}
        key = _handle('execution_text', [origin, digest(source['text'])])
        if key in catalog and catalog[key] != row:
            _fail('execution_text', '执行文本的准确来源身份冲突。')
        catalog[key] = row
    return catalog


def build_reference_catalog(claims, product_slots=None, requirements=(), source_labels=(),
                            execution_texts=()):
    """Build stable handles; never infer a measurement from labels or prose.

    Product slots annotate existing ownership only.  Selection remains explicit,
    and an individual series leaf never selects its entire product.
    """
    from data_agent.agent.publication.source_units import comparison_leaf_unit
    if not isinstance(claims, (list, tuple)):
        _fail('catalog', '产品目录必须来自当前宿主快照。')
    ids = [c.get('id') for c in claims if isinstance(c, dict)]
    if len(ids) != len(claims) or any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
        _fail('catalog', '产品身份须非空且唯一。')
    slots = product_slots or {}
    catalog = execution_text_catalog(execution_texts)
    claim_digests = {}

    def add_quantity(claim, path, value, *, coordinate=None, curve_group=None):
        curve = curve_group is not None
        if value is None or type(value) not in (int, float):
            return
        _owned_numeric_literals._number(value)
        if claim['id'] not in claim_digests:
            try:
                claim_digests[claim['id']] = digest(encode(claim))
            except (TypeError, ValueError):
                _fail('catalog', '原产品含不可序列化或非有限值。')
        sha = claim_digests[claim['id']]
        key = _handle('quantity', [claim['id'], path, sha])
        catalog[key] = {'kind': 'quantity', 'claim_id': claim['id'], 'path': deepcopy(path),
            'value': value, 'unit': comparison_leaf_unit(claim, path), 'claim_sha256': sha,
            'scope': deepcopy(claim.get('scope', {})), 'curve_operand': curve,
            'coordinate': deepcopy(coordinate), '_claim': claim,
            'product_slots': sorted(k for k, v in slots.items()
                if isinstance(v, dict) and v.get('kind') == 'claim' and v.get('ref') == claim['id'])}
        catalog[key]['producer_role'] = _producer_role(claim, path, coordinate, curve)
        catalog[key]['arithmetic_group'] = curve_group
        # The row carries the scale it can prove on its own: a curve's declared
        # binding unit. The public catalogue keeps this field so the arithmetic
        # owner never needs the private claim to decide an actual scale.
        curve_scale = (claim.get('target') or {}).get('curve_scale_binding') or {}
        if isinstance(curve_scale, dict) and curve_scale.get('unit') in {'proportion', 'percent'}:
            catalog[key]['curve_scale_unit'] = curve_scale['unit']
        if coordinate is not None and type(coordinate.get('x')) in (int, float):
            _owned_numeric_literals._number(coordinate['x'])
            xkey = _handle('coordinate', [claim['id'], path, sha])
            catalog[xkey] = dict(catalog[key], kind='coordinate', value=coordinate['x'])

    def scalars(claim, value, path, curve_group):
        if len(path) > 16:
            _fail('path', '原产品值路径超过原合同范围。')
        if isinstance(value, dict):
            if (claim.get('target', {}).get('tool') == 'compare_periods'
                    and {'aggregation', 'observation', 'period_a', 'period_b'}.issubset(value)
                    and isinstance(value.get('aggregation'), dict)
                    and value['aggregation'].get('operator') == 'sum'):
                sha = digest(encode(claim))
                handle = _handle('window_record', [claim['id'], path, sha])
                catalog[handle] = {'kind': 'window_record', 'claim_id': claim['id'],
                    'path': deepcopy(path), 'value': deepcopy(value), 'claim_sha256': sha,
                    'scope': deepcopy(claim.get('scope', {})), '_claim': claim}
            for key in sorted(value):
                scalars(claim, value[key], path + [key], curve_group)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                scalars(claim, child, path + [index], curve_group)
        else:
            add_quantity(claim, path, value, curve_group=curve_group)

    labels = {('identifier', value) for value in source_labels}
    date_sources = {}
    identifier_sources = {}
    def add_dates(value, claim_id=None):
        for match in _DATE.finditer(value):
            try:
                date.fromisoformat(match.group())
            except ValueError:
                continue
            labels.add(('date', match.group()))
            if claim_id:
                date_sources.setdefault(match.group(), set()).add(claim_id)

    for original_claim in sorted(claims, key=lambda c: c['id']):
        if not _owned_numeric_literals.literal_source_available(original_claim):
            continue
        claim = _public_claim(original_claim)
        target = claim.get('target', {})
        dataset = claim.get('scope', {}).get('dataset')
        if isinstance(dataset, str) and dataset:
            labels.add(('identifier', dataset))
            identifier_sources.setdefault(dataset,set()).add(claim['id'])
        for value in source_version_labels(original_claim):
            labels.add(('identifier', value))
            identifier_sources.setdefault(value,set()).add(claim['id'])
        add_dates(claim.get('scope', {}).get('time_scope', ''), claim['id'])
        kind = target.get('business_product', {}).get('kind')
        if target.get('tool') == 'curve_fitting' and kind in {'series', 'scenario'}:
            field = 'y' if kind == 'series' else 'value'
            for index, row in enumerate(claim.get('value', [])):
                if not isinstance(row, dict):
                    continue
                # A scenario remains unvalidated; it is never an observation.
                if kind == 'scenario' and (row.get('status') != 'unvalidated' or row.get('validation') != 'none'):
                    continue
                add_quantity(claim, [index, field], row.get(field), coordinate={'x':row.get('x')}, curve_group=_curve_value_group(original_claim))
        else:
            original_path = (original_claim.get('basis_refs') or [{}])[0].get('result_path')
            point_leaf = (target.get('tool') == 'curve_fitting' and isinstance(original_path, list)
                          and len(original_path) == 3 and original_path[0] == 'points' and original_path[-1] == 'y')
            scalars(claim, claim.get('value'), [], _curve_value_group(original_claim) if point_leaf else None)
    for requirement in requirements:
        original = requirement if isinstance(requirement, str) else requirement.get('source_request', requirement.get('original_text', ''))
        if not isinstance(original, str):
            _fail('catalog', '原请求标签来源不是文本。')
        if isinstance(requirement, dict):
            from data_agent.agent.publication.numeric_literals import numeric_atoms
            for atom in numeric_atoms(original):
                if atom.get('parse_error'):
                    continue
                identity = [requirement['id'], digest(original), atom['source']]
                catalog[_handle('request_literal', identity)] = {
                    'kind': 'request_literal', 'requirement_id': requirement['id'],
                    'source_turn': requirement.get('source_turn'), 'source': atom['source'],
                    'text': atom['literal'], 'source_text': original,
                    'source_sha256': digest(original),
                    'authority': 'original_user_literal_only_not_result_or_data_unit'}
        labels.update(('identifier', m.group()) for m in _FILE.finditer(original))
        labels.update(('version', m.group()) for m in _VERSION.finditer(original))
        add_dates(original)
        # Original identifier syntax grants label identity only, not a
        # measured value or proof that the named object exists. Scan the full
        # lexeme so decimals/scientific notation/file fragments stay distinct.
        known={label for _,label in labels}
        for match in re.finditer(r'(?<![A-Za-z0-9_.-])[A-Za-z_][A-Za-z0-9_.-]*', original):
            label=match.group()
            if (re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',label)
                    and any(c.isdigit() for c in label) and label not in known):
                labels.add(('identifier',label))
    for kind, label in sorted(labels):
        catalog[_handle(kind, [kind, label])] = {'kind': kind, 'text': label,
            'authority': 'label_only', 'text_sha256': digest(label)}
        origins = date_sources if kind=='date' else identifier_sources if kind=='identifier' else {}
        if label in origins:
            catalog[_handle(kind, [kind, label])]['source_claim_refs'] = sorted(origins[label])
    from data_agent.agent.publication.review_rules import rule_catalog
    for key, rule in rule_catalog().items():
        identity = {'rule_id': key, 'rule': rule}
        catalog[_handle('rule', identity)] = {'kind': 'rule', 'rule_id': key,
            'value': rule['value'], 'unit': rule['unit'], 'rule': deepcopy(rule),
            'rule_sha256': digest(encode(rule)), 'authority': rule['authority']}
    return catalog


def public_reference_catalog(catalog):
    """Do not repeat complete claims, basis or source proofs in model input."""
    keys = {'kind', 'claim_id', 'path', 'value', 'unit', 'coordinate', 'text', 'product_slots',
            'producer_role', 'requirement_id', 'source_turn', 'scope_sha256', 'rule_id', 'authority', 'source',
            'source_claim_refs', 'curve_operand', 'curve_scale_unit'}
    result = {key: {k: deepcopy(v) for k, v in row.items() if k in keys}
              for key, row in catalog.items()}
    for key, row in catalog.items():
        if row['kind'] == 'execution_text':
            origin = row['origin']
            # The author selects a source, rather than copying the program into
            # the catalogue and then into the answer again. The compiler and
            # the original once review receive its complete literal text.
            result[key] = {'kind': row['kind'], 'authority': row['authority'],
                'source_product': {'kind': origin['product_kind'], 'ref': origin['product_ref']},
                'method': origin['method'], 'parameter_path': deepcopy(origin['parameter_path']),
                'display_styles': ['raw']}
        if row['kind'] in {'identifier', 'date', 'version', 'coordinate'}:
            result[key]['display_styles'] = ['coordinate' if row['kind'] == 'coordinate' else 'label']
        if row['kind'] != 'quantity':
            continue
        unit = verified_scale(row)
        result[key]['display_styles'] = ['raw'] + (['percent'] if row.get('unit') == 'percent'
            or unit in {'proportion', 'percent'} else [])
        if row.get('curve_operand'):
            result[key]['expression_operations'] = ['raw', 'difference', 'ratio', 'percent_change', 'negate', 'abs'] + (
                ['percentage_display', 'percentage_point_change'] if unit in {'proportion', 'percent'} else [])
            result[key]['hypothetical_scales'] = ['assume_fraction', 'assume_percentage_points']
        else:
            result[key]['expression_operations'] = ['raw', 'negate', 'abs']
            if unit in {'proportion', 'percent'}:
                result[key]['expression_operations'].append('percentage_display')
        if row.get('producer_role', {}).get('kind') == 'exponential_rate_parameter' or row.get('unit') in {'dimensionless', 'ratio', 'proportion'}:
            result[key]['expression_operations'].append('exp')
    return result


def terminal_reference_catalog(catalog):
    """Only operands the author can render; keep proof identities private."""
    return compact_terminal_reference_view(public_reference_catalog(catalog))


def reference_slots(catalog):
    """Use short, typed wire slots without changing the underlying identities.

    Unlike positional indexes, a slot cannot move to an unrelated operand when
    the catalog changes. Extend the digest when two offered slots collide.
    """
    prefixes = {'quantity': 'q', 'coordinate': 'x', 'date': 'd',
                'identifier': 'i', 'window_record': 'w', 'rule': 'r',
                'request_literal': 'u', 'version': 'v', 'execution_text': 't'}
    slots = {}
    for ref, row in sorted(catalog.items()):
        prefix = prefixes[row['kind']]
        token = digest(ref).split(':', 1)[1]
        length = 8
        while prefix + token[:length] in slots:
            length += 1
            if length > len(token):
                _fail('catalog', '本次引用槽冲突。')
        slots[prefix + token[:length]] = ref
    return slots


def resolve_run_slots(run, slots):
    """Decode only an actual wire reference; persisted runs use stable refs.

    A ``declared`` ref names this draft's own calculation result. The declaration
    owner registers that result in the same catalogue, so the name resolves to
    its evaluated ref here; the internal marker itself is dropped and never
    reaches the compiled schema.
    """
    if 'program_arithmetic' in run:
        return {**run,'program_arithmetic':{'runs':[
            resolve_run_slots(item,slots) for item in run['program_arithmetic']['runs']]}}
    if 'calculation' in run:
        node=run['calculation']
        return {**run,'calculation':{**node,'inputs':[resolve_run_slots(item,slots) for item in node['inputs']],
            'result':resolve_run_slots(node['result'],slots)}}
    if 'ref' in run:
        declared = run.get('declared')
        key = run['ref']
        if not isinstance(key, str) or (key not in slots and not declared):
            _fail('foreign', '引用不在本次允许的宿主目录。')
        resolved = slots.get(key, key) if declared else slots[key]
        # ``declared`` marks this draft's own one-layer arithmetic result. It is
        # carried through so the compiler can attribute the value to the claims
        # it consumed instead of looking for a catalogue row that may have been
        # rebuilt for a later compile of the same draft.
        return {'ref': resolved, 'declared': True} if declared else {**run, 'ref': resolved}
    if 'expression' in run:
        return {**run, 'expression': resolve_run_slots(run['expression'], slots)}
    if 'inputs' in run:
        return {**run, 'inputs': [resolve_run_slots(node, slots) for node in run['inputs']]}
    return run


def compact_terminal_reference_view(view):
    """Share representation defaults without renaming or changing any operands."""
    return {
        key: {field: value for field, value in row.items()
              if value is not None
              and (field != 'producer_role' or value.get('kind') != 'producer_value')
              and (field != 'product_slots' or row.get('path') == [] and value)
              and (field != 'display_styles' or value != ['raw'])
              and (field != 'expression_operations' or value != ['raw', 'negate', 'abs'])}
        for key, row in view.items()
        if row['kind'] in {'quantity', 'coordinate', 'date', 'identifier', 'version', 'rule', 'request_literal', 'execution_text'}
    }


def compact_reference_roles(context):
    """Intern repeated method descriptors in this one public request only."""
    references = context.get('answer_references', {})
    table, indexes, compact = [], {}, {}
    for slot, original in references.items():
        row = deepcopy(original)
        if 'producer_role' in row:
            role = row.pop('producer_role')
            identity = encode(role)
            if identity not in indexes:
                indexes[identity] = len(table)
                table.append(role)
            row['role_ref'] = indexes[identity]
        compact[slot] = row
    before = {'answer_references': references}
    after = {'answer_references': compact, 'reference_roles': table}
    if table and len(encode(after).encode('utf-8')) < len(encode(before).encode('utf-8')):
        context.update(after)


def expand_reference_tables(context):
    """Resolve only explicitly offered cells of the current public catalogue."""
    references = context.get('answer_references', {})
    tables = context.get('answer_reference_tables', [])
    if not isinstance(references, dict) or not isinstance(tables, list):
        _fail('catalog', '当前引用目录须为对象，引用表须为数组。')
    roles = context.get('reference_roles', [])
    if not isinstance(roles, list):
        _fail('catalog', '方法描述须为本次目录数组。')
    def validate_role(row):
        if not isinstance(row, dict):
            _fail('catalog', '当前引用须为对象。')
        if 'role_ref' in row and (type(row['role_ref']) is not int
                or not 0 <= row['role_ref'] < len(roles) or 'producer_role' in row):
            _fail('catalog', '方法描述索引不属于当前完整请求。')
    for row in references.values():
        validate_role(row)
    result = deepcopy(references)
    claim_rows=context.get('claims',[])
    claim_fields=context.get('claim_fields',[])
    def claim_identity(index):
        if (type(index) is not int or not 0<=index<len(claim_rows) or 'id' not in claim_fields
                or not isinstance(claim_rows[index],list) or len(claim_rows[index])!=len(claim_fields)):
            _fail('catalog','原产品行索引不属于本次完整目录。')
        return claim_rows[index][claim_fields.index('id')]
    for row in result.values():
        if 'source_claim_rows' in row:
            if 'source_claim_refs' in row or not isinstance(row['source_claim_rows'],list):
                _fail('catalog','原产品引用没有唯一准确表示。')
            row['source_claim_refs']=[claim_identity(index) for index in row.pop('source_claim_rows')]
    for table in context.get('answer_execution_text_tables', []):
        for slot, product in table['rows']:
            if slot in result:_fail('catalog', '执行原文引用槽重复。')
            if table.get('product_rows'):
                if table['product_kind']!='claim':_fail('catalog','原产品行只能指向当前claim。')
                product=claim_identity(product)
            result[slot]={**deepcopy(table['reference']),
                'source_product':{'kind':table['product_kind'],'ref':product}}
    if not tables:
        return result
    fields = context.get('claim_fields', [])
    rows = context.get('claims', [])
    if (not isinstance(fields, list) or not all(isinstance(key, str) for key in fields)
            or len(fields) != len(set(fields))
            or 'id' not in fields or 'value' not in fields or not isinstance(rows, list)):
        _fail('catalog', '引用表没有当前完整产品列。')
    claims = {}
    for row in rows:
        if not isinstance(row, list) or len(row) != len(fields):
            _fail('catalog', '当前产品行与列不一致。')
        claim = dict(zip(fields, row))
        identity = claim['id']
        if not isinstance(identity, str) or not identity or identity in claims:
            _fail('catalog', '当前产品身份为空或重复。')
        claims[identity] = claim['value']
    seen = set()
    allowed = {'kind', 'unit', 'coordinate', 'text', 'product_slots', 'producer_role',
        'requirement_id', 'source_turn', 'scope_sha256', 'rule_id', 'authority', 'source',
        'source_claim_refs', 'display_styles', 'expression_operations', 'hypothetical_scales', 'role_ref',
        'curve_operand', 'curve_scale_unit'}
    for family in tables:
        if (not isinstance(family, dict)
                or not {'claim_id', 'path', 'columns', 'row_slots'} <= set(family)
                or set(family)-{'claim_id', 'path', 'columns', 'row_slots', 'slot_products'}):
            _fail('catalog', '引用表字段不属于当前合同。')
        identity = family['claim_id']
        path=family['path']
        if (not isinstance(path,list) or len(path)>16 or any(
                type(key) not in (str,int) or type(key) is int and key<0 for key in path)):
            _fail('catalog', '引用表原值路径无效。')
        address=(identity,encode(path)) if isinstance(identity,str) else None
        if not isinstance(identity, str) or identity not in claims or address in seen:
            _fail('catalog', '引用表产品不属于当前目录或重复。')
        seen.add(address)
        value=claims[identity]
        try:
            for key in path:value=value[key]
        except (KeyError,IndexError,TypeError):
            _fail('catalog', '引用表原值路径不存在。')
        columns, slots = family['columns'], family['row_slots']
        slot_products=family.get('slot_products',{})
        if (not isinstance(slot_products,dict) or any(
                not isinstance(slot,str) or not isinstance(products,list)
                or any(not isinstance(product,str) for product in products)
                for slot,products in slot_products.items())):
            _fail('catalog','逐点产品连接须属于原引用槽。')
        remaining_products=set(slot_products)
        if (not isinstance(value, list) or not value
                or not isinstance(columns, list) or not columns or not isinstance(slots, list)
                or len(slots) != len(value)):
            _fail('catalog', '引用表与原产品的行列不一致。')
        keys = set()
        for column in columns:
            if (not isinstance(column, dict) or set(column) != {'key', 'reference', 'coordinate_from_row'}
                    or column['key'] is not None and not isinstance(column['key'], str)
                    or type(column['coordinate_from_row']) is not bool
                    or not isinstance(column['reference'], dict)
                    or not set(column['reference']) <= allowed
                    or column['reference'].get('kind') not in {'quantity','coordinate'}):
                _fail('catalog', '引用表列或数量描述无效。')
            identity_key=(column['key'],column['reference']['kind'])
            if (identity_key in keys
                    or column['coordinate_from_row'] and 'coordinate' in column['reference']
                    or column['reference']['kind']=='coordinate' and not column['coordinate_from_row']):
                _fail('catalog', '引用表坐标或列身份无效。')
            keys.add(identity_key)
            validate_role(column['reference'])
        for index, row in enumerate(slots):
            if not isinstance(row, list) or len(row) != len(columns):
                _fail('catalog', '引用表槽位的行列不完整。')
            for column, slot in zip(columns, row):
                if slot is None:
                    continue  # An unoffered or unknown cell grants no reference.
                key = column['key']
                descriptor=deepcopy(column['reference'])
                original=value[index]
                if key is not None:
                    if not isinstance(original,dict) or key not in original:
                        _fail('catalog', '引用表列不属于原行。')
                    cell=original[key]
                else:cell=original
                if (not isinstance(slot, str) or not 1 <= len(slot) <= 128 or slot in result
                        or type(cell) not in (int,float)):
                    _fail('catalog', '引用槽重复、缺失或不指向原数值。')
                if slot in slot_products:
                    if 'product_slots' in descriptor:
                        _fail('catalog','逐点产品连接不能覆盖共享列连接。')
                    descriptor['product_slots']=deepcopy(slot_products[slot])
                    remaining_products.remove(slot)
                if column['coordinate_from_row']:
                    if not isinstance(original,dict) or type(original.get('x')) not in (int,float):
                        _fail('catalog', '曲线引用坐标不指向原数值。')
                    descriptor['coordinate']={'x':deepcopy(original['x'])}
                    if descriptor['kind']=='coordinate':cell=original['x']
                _owned_numeric_literals._number(cell)
                result[slot] = {**descriptor, 'claim_id': identity,
                    'path': [*path,index,*([key] if key is not None else [])], 'value': deepcopy(cell)}
        if remaining_products:
            _fail('catalog','逐点产品连接包含未提供的引用槽。')
    return result


def compact_reference_tables(context):
    """Share repeated cell descriptors, retaining every original opaque slot."""
    references = context.get('answer_references', {})
    fields = context.get('claim_fields', [])
    if 'id' not in fields or 'value' not in fields:
        return
    claims = {row[fields.index('id')]: row[fields.index('value')] for row in context['claims']}
    claim_indices={row[fields.index('id')]:index for index,row in enumerate(context['claims'])}
    remaining, families = deepcopy(references), []
    for row in remaining.values():
        refs=row.get('source_claim_refs')
        if isinstance(refs,list) and refs and all(ref in claim_indices for ref in refs):
            row['source_claim_rows']=[claim_indices[ref] for ref in row.pop('source_claim_refs')]
    text_tables={}
    for slot,row in references.items():
        if row.get('kind')!='execution_text':continue
        descriptor={key:deepcopy(value) for key,value in row.items() if key!='source_product'}
        product=row['source_product']
        packed=product['kind']=='claim' and product['ref'] in claim_indices
        key=encode([descriptor,product['kind'],packed])
        table=text_tables.setdefault(key,{'reference':descriptor,'product_kind':product['kind'],
            **({'product_rows':True} if packed else {}),'rows':[]})
        table['rows'].append([slot,claim_indices[product['ref']] if packed else product['ref']])
        remaining.pop(slot)
    groups={}
    for slot,row in references.items():
        path=row.get('path',[])
        identity=row.get('claim_id')
        if identity not in claims or row.get('kind') not in {'quantity','coordinate'} or not path:
            continue
        if len(path)>=2 and type(path[-2]) is int and isinstance(path[-1],str):
            prefix,index,key=path[:-2],path[-2],path[-1]
        elif type(path[-1]) is int:
            prefix,index,key=path[:-1],path[-1],None
        else:continue
        groups.setdefault((identity,encode(prefix)),(prefix,{}))[1][slot]=(row,index,key)
    for (identity,_),(prefix,cells) in groups.items():
        if len(cells)<16:continue
        value=claims[identity]
        try:
            for key in prefix:value=value[key]
        except (KeyError,IndexError,TypeError):continue
        if not isinstance(value,list) or not value:continue
        columns = {}
        slot_products={}
        column_products={}
        for row,index,key in cells.values():
            if not 0<=index<len(value):break
            original=value[index]
            if key is not None and (not isinstance(original,dict) or key not in original):break
            metadata = {field: deepcopy(item) for field, item in row.items()
                        if field not in {'claim_id', 'path', 'value'}}
            # Scalar aliases connect individual points to different products;
            # their exact links vary by cell, while the column method is shared.
            metadata.pop('product_slots',None)
            from_row=('coordinate' in metadata and isinstance(original,dict)
                and encode(metadata['coordinate'])==encode({'x':original.get('x')})
                and type(original.get('x')) in (int,float))
            cell=original[key] if key is not None else original
            if row['kind']=='coordinate' and from_row:cell=original['x']
            if from_row:metadata.pop('coordinate')
            column={'key':key,'reference':metadata,'coordinate_from_row':from_row}
            identity_key=(key,row['kind'])
            if (row['kind']=='coordinate' and not from_row
                    or encode(cell) != encode(row['value'])
                    or identity_key in columns and encode(columns[identity_key]) != encode(column)):
                break
            columns[identity_key] = column
            links=column_products.setdefault(identity_key,{})
            links[encode(row['product_slots']) if 'product_slots' in row else None]=row.get('product_slots')
        else:
            for column_key,links in column_products.items():
                if len(links)==1 and None not in links:
                    columns[column_key]['reference']['product_slots']=deepcopy(next(iter(links.values())))
            keys = sorted(columns,key=lambda key:encode(key))
            slots = [[None for _ in keys] for _ in value]
            for slot,(row,index,key) in cells.items():
                position = keys.index((key,row['kind']))
                if slots[index][position] is not None:break
                slots[index][position] = slot
                if 'product_slots' in row and 'product_slots' not in columns[key,row['kind']]['reference']:
                    slot_products[slot]=deepcopy(row['product_slots'])
            else:
                families.append({'claim_id': identity,'path':prefix,
                    'columns': [columns[key] for key in keys], 'row_slots': slots,
                    **({'slot_products':slot_products} if slot_products else {})})
                for slot in cells:remaining.pop(slot)
    if not families and not text_tables:
        return
    candidate = {**context, 'answer_references': remaining, 'answer_reference_tables': families,
        'answer_execution_text_tables':list(text_tables.values())}
    if encode(expand_reference_tables(candidate)) != encode(references):
        _fail('catalog', '引用表不能精确还原当前目录。')
    before = {'answer_references': references}
    after = {'answer_references': remaining, 'answer_reference_tables': families,
        'answer_execution_text_tables':list(text_tables.values())}
    if len(encode(after)) < len(encode(before)):
        context.update(after)


def run_schema():
    from data_agent.agent.publication.illustrations import schema as example_schema
    from data_agent.agent.publication.program_arithmetic import schema as program_schema
    ref = {'type': 'string', 'minLength': 1, 'maxLength': 128}
    display = {'oneOf': [{'enum': ['raw', 'label', 'coordinate']},
        {'type': 'object', 'additionalProperties': False, 'required': ['style', 'decimals'],
         'properties': {'style': {'enum': ['raw', 'percent', 'percentage_points']},
                        'decimals': {'type': 'integer', 'minimum': 0, 'maximum': 8}}}]}
    return {'type': 'array', 'minItems': 1, 'maxItems': 256,
        'description': 'runs始终是数组，例如[{"text":"原值为"},{"ref":"本次answer_references中的q槽"}]。'
            '产品选择使用content的product字段，product_N不能写入runs.ref。'
            'program_arithmetic是数组中的单个节点，仅引用同一run_python产品，不能包装曲线/比较结果或整段普通解释。',
        'items': {'oneOf': [
        {'type':'object','additionalProperties':False,'required':['program_arithmetic'],
         'properties':{'program_arithmetic':program_schema()}},
        {'type': 'object', 'additionalProperties': False, 'required': ['coordinate_label'],
         'properties': {'coordinate_label': {'type':'string','pattern':'^D[0-9]{1,6}$'}}},
        {'type': 'object', 'additionalProperties': False, 'required': ['example'],
         'properties': {'example': example_schema()}},
        {'type': 'object', 'additionalProperties': False, 'required': ['text'],
         'properties': {'text': {'type': 'string', 'minLength': 0, 'maxLength': 128000}}},
        {'type': 'object', 'additionalProperties': False, 'required': ['ref'],
         'description':'数值ref可用decimals指定raw显示精度；不改变原值、单位或证明，且不与display并用。',
         'properties': {'ref': ref, 'display': display,
                        'declared': {'const': True},
                        'decimals':{'type':'integer','minimum':0,'maximum':8}},
         'not':{'required':['display','decimals']}},
        {'type': 'object', 'additionalProperties': False, 'required': ['expression', 'display'],
         'properties': {'expression': expression_schema(),
                        'display': display,
                        'asserted_as': {'enum': ['factual', 'hypothetical']},
                        'scale_binding': {'enum': ['current', 'assume_fraction', 'assume_percentage_points']},
                        'assumption': {'type': 'string', 'minLength': 1, 'maxLength': 500}}}]}}


def quantity_run_schema(catalog=None):
    """Review selects source/expression; precision and unit come from the body."""
    ref = ({'enum': [key for key, row in catalog.items() if row['kind'] in {'quantity', 'coordinate'}]}
           if catalog is not None else {'type': 'string', 'minLength': 1, 'maxLength': 128})
    if catalog is not None and not ref['enum']:
        ref = {'not': {}}
    return {'oneOf': [
        {'type': 'object', 'additionalProperties': False, 'required': ['ref'],
         'properties': {'ref': ref}},
        {'type': 'object', 'additionalProperties': False, 'required': ['expression'],
         'properties': {'expression': expression_schema(catalog), 'assertion': assertion_schema(),
             'asserted_as': {'enum': ['factual', 'hypothetical']},
             'scale_binding': {'enum': ['current', 'assume_fraction', 'assume_percentage_points']},
             'assumption': {'type': 'string', 'minLength': 1, 'maxLength': 500}}}]}


def _display(raw, default='raw'):
    if raw is None:
        return default, None
    if isinstance(raw, str) and raw in {'raw', 'label', 'coordinate'}:
        return raw, None
    if (not isinstance(raw, dict) or set(raw) != {'style', 'decimals'}
            or raw['style'] not in {'raw', 'percent', 'percentage_points'}
            or type(raw['decimals']) is not int or not 0 <= raw['decimals'] <= 8):
        _fail('display', '显示单位或精度不符合原合同。')
    return raw['style'], raw['decimals']


def _lookup(catalog, ref):
    if not isinstance(ref, str) or ref not in catalog:
        _fail('foreign', '引用不在本次允许的宿主目录。')
    return catalog[ref]


def _evaluate_run(run, catalog):
    expression = run.get('expression', {'ref': run.get('ref')})
    return evaluate(expression, catalog, asserted_as=run.get('asserted_as', 'factual'),
                    scale_binding=run.get('scale_binding', 'current'), assumption=run.get('assumption'))


def _expression_proof(run, evaluated, assertion):
    hypothetical = evaluated['asserted_as'] == 'hypothetical'
    return {'status': 'illustrative' if hypothetical else 'arithmetic_supported',
        'bindings': deepcopy(evaluated['bindings']), 'expression': deepcopy(evaluated['expression']),
        'operation': evaluated['expression'].get('op', 'raw'),
        'source_roles': deepcopy(evaluated['roles']),
        'method_limits': [deepcopy(row['method_limits']) for row in evaluated['bindings']],
        'asserted_as': evaluated['asserted_as'], 'scale_binding': evaluated['scale_binding'],
        'actual_scale_verified': evaluated['actual_scale_verified'],
        'authority': 'hypothetical_only' if hypothetical else 'current_arithmetic_only',
        'assertion': deepcopy(assertion), **assertion,
        'result_unit': 'ratio' if evaluated['unit'] == 'ratio' and assertion['literal_unit'] == 'raw' else assertion['literal_unit'],
        'mathematical_unit': evaluated['unit'], 'scenario_is_observed': False
            if any(role.get('kind') == 'scenario_value' for role in evaluated['roles']) else None}


def _exact_decimals(exact):
    """The shortest exact decimal precision of a saved declared value."""
    from decimal import Decimal, InvalidOperation
    try:
        value = Decimal(str(exact))
    except (InvalidOperation, ValueError, TypeError):
        return 0
    if value.is_zero():
        return 0
    exponent = value.normalize().as_tuple().exponent
    return max(0, -exponent) if isinstance(exponent, int) else 0


def _render_evaluated_from_row(row, style, decimals):
    """Format a declared result row with the bounded numeric literal owner.

    The row keeps the exact decimal beside its plain number, so rendering is a
    read of the saved value - no second evaluation.
    """
    from decimal import Decimal
    exact = row.get('declared_exact_value')
    try:
        value = Decimal(str(exact)) if exact is not None else _owned_numeric_literals._number(row['value'])
    except (ArithmeticError, ValueError, TypeError):
        _fail('number', '派生结果的准确值不可读。')
    literal, _ = _owned_numeric_literals._format(value, decimals, style)
    return literal, None


def _render_evaluated(evaluated, style, decimals):
    value = evaluated['exact_value']
    if style == 'percent' and evaluated['unit'] == 'ratio':
        with localcontext() as context:
            context.prec = 90
            value *= 100
    literal, _ = _owned_numeric_literals._format(value, decimals, style)
    assertion = check_assertion(evaluated, {'relation': 'eq'}, literal_spec(literal))
    return literal, assertion


def _compile_run(run, catalog):
    if 'program_arithmetic' in run:
        from data_agent.agent.publication.program_arithmetic import compile_program_arithmetic
        literal,proof,claims=compile_program_arithmetic(run['program_arithmetic'],catalog)
        return literal,'program_arithmetic',proof,claims,[]
    if 'coordinate_label' in run:
        literal=run['coordinate_label']
        if re.fullmatch(r'D[0-9]{1,6}',literal) is None:
            _fail('label','坐标标签只能声明有界 D 标签，不表示存在观测。')
        return literal,'coordinate_label',{'text_sha256':digest(literal),
            'authority':'coordinate_label_only_not_observed'},[],[]
    if 'example' in run:
        from data_agent.agent.publication.illustrations import compile_example
        literal, proof = compile_example(run['example'])
        return literal, 'example', proof, [], []
    if 'expression' in run:
        style, decimals = _display(run.get('display'))
        if decimals is None or style not in {'raw', 'percent', 'percentage_points'}:
            _fail('display', '生成派生数量必须明确有界显示精度。')
        evaluated = _evaluate_run(run, catalog)
        literal, assertion = _render_evaluated(evaluated, style, decimals)
        return literal, 'expression', _expression_proof(run, evaluated, assertion), [r['claim_id'] for r in evaluated['bindings']], []
    row = _lookup(catalog, run['ref'])
    if row.get('kind') == 'quantity' and (row.get('producer_role') or {}).get('kind') == 'declared_arithmetic_result':
        # A declared result is this draft's own one-layer arithmetic over real
        # claims. Its evidence is those claims, never the declaration name.
        display = {'style':'raw','decimals':run['decimals']} if 'decimals' in run else run.get('display')
        style, decimals = _display(display, 'raw')
        if decimals is None:
            # The result carries its own exact value; its displayed precision is
            # the shortest exact decimal, never an invented rounding.
            decimals = _exact_decimals(row.get('declared_exact_value'))
        literal, _assertion = _render_evaluated_from_row(row, style, decimals)
        proof = {k: deepcopy(v) for k, v in row.items() if k != '_claim'}
        proof['coordinate'] = None
        proof['authority'] = 'declared_arithmetic_only'
        return literal, 'quantity', proof, list(row.get('source_claim_refs') or ()), []
    display = {'style':'raw','decimals':run['decimals']} if 'decimals' in run else run.get('display')
    style, decimals = _display(display, 'label' if row['kind'] in {'identifier', 'date', 'version'} else 'raw')
    if row['kind'] == 'execution_text':
        if style != 'raw' or decimals is not None:
            _fail('kind', '执行参数文字只保准确原文，不能变换数值、精度或取得事实权威。')
        # Preserve the exact string inside an inert Markdown code block. Even
        # embedded fences/HTML/links remain text in Web and original exports.
        longest = max((len(m.group()) for m in re.finditer(r'`+', row['text'])), default=0)
        fence = '`' * max(3, longest + 1)
        literal = '\n' + fence + '\n' + row['text'] + ('' if row['text'].endswith('\n') else '\n') + fence + '\n'
        return literal, 'execution_text', deepcopy(row), [], []
    if row['kind'] == 'request_literal':
        if style != 'raw' or decimals is not None:
            _fail('kind', '原用户数量只能保原字面；不能授予数据尺度或改写为新规则。')
        return row['text'], 'request_literal', deepcopy(row), [], []
    if row['kind'] == 'rule':
        from data_agent.agent.publication.review_rules import verify_rule_literal
        from data_agent.agent.publication.numeric_literals import numeric_atoms
        if style not in {'raw', 'percent'}:
            _fail('kind', '规范不能充当来源标签、数据尺度或坐标。')
        value = _owned_numeric_literals._number(row['value'])
        if style == 'percent' and row['unit'] in {'alpha', 'probability', 'proportion', 'fraction', 'ratio'}:
            value *= 100
        literal, _ = _owned_numeric_literals._format(value, decimals, style)
        verify_rule_literal(row['rule'], numeric_atoms(literal)[0])
        return literal, 'rule', deepcopy(row), [], []
    if row['kind'] in {'identifier', 'date', 'version'}:
        if style != 'label' or decimals is not None:
            _fail('kind', '来源标签不能作为数量或单位使用。')
        return row['text'], row['kind'], deepcopy(row), [], []
    if row['kind'] == 'coordinate':
        if style not in {'raw', 'coordinate'}:
            _fail('kind', '坐标引用不能作为测量值或变换单位。')
        value = _owned_numeric_literals._number(row['value'])
        literal, rounded = _owned_numeric_literals._format(value, decimals, 'raw')
        if rounded != value:
            _fail('precision', '坐标显示不能改变原坐标。')
        return literal, 'coordinate', {k: deepcopy(v) for k, v in row.items() if k != '_claim'}, [row['claim_id']], []
    if row['kind'] != 'quantity' or style not in {'raw', 'percent'}:
        _fail('kind', '数量显示类型不符。')
    if style == 'percent' and row.get('unit') != 'percent':
        if verified_scale(row) is None:
            _fail('unit', '原数量没有该显示单位，不能授予换算。')
        converted = {'expression': {'op': 'percentage_display', 'inputs': [{'ref': run['ref']}]}, 'display': run['display']}
        evaluated = _evaluate_run(converted, catalog)
        literal, assertion = _render_evaluated(evaluated, style, decimals)
        proof = _expression_proof(converted, evaluated, assertion)
    else:
        literal, _ = _owned_numeric_literals._format(_owned_numeric_literals._number(row['value']), decimals, style)
        check_assertion(_evaluate_run(run, catalog), {'relation': 'eq'}, literal_spec(literal))
        proof = {k: deepcopy(v) for k, v in row.items() if k != '_claim'}
        proof['coordinate'] = None
        proof['authority'] = 'original_producer_value_only'
    if (row.get('producer_role') or {}).get('kind') == 'declared_arithmetic_result':
        # A declared result is this draft's own one-layer arithmetic. Its
        # evidence is the original claims it consumed, never the declaration
        # name; that name is a local handle, not a new claim.
        proof = {k: deepcopy(v) for k, v in row.items() if k != '_claim'}
        proof['coordinate'] = None
        proof['authority'] = 'declared_arithmetic_only'
        return literal, 'quantity', proof, list(row.get('source_claim_refs') or ()), []
    selected = [row['claim_id']] if row['path'] == [] and proof.get('authority') == 'original_producer_value_only' else []
    return literal, 'quantity', proof, [row['claim_id']], selected


def compile_runs(runs, catalog, *, context_text=None, retained=None):
    from jsonschema import Draft7Validator
    schema = run_schema()
    if retained:
        schema['items']['oneOf'].append({
            'type': 'object', 'additionalProperties': False, 'required': ['keep'],
            'properties': {'keep': {'enum': list(retained)}}})
    errors = list(Draft7Validator(schema).iter_errors(runs))
    if errors:
        _fail('schema', '答案片段不符合本次有类型引用合同。')
    pieces, bindings, claims, selected = [], [], [], []
    length = 0
    for run in runs:
        if 'text' in run:
            literal = run['text']
        elif 'keep' in run:
            binding = deepcopy(retained[run['keep']])
            literal = binding['literal']
            binding['source'] = {'start': length, 'end': length + len(literal)}
            bindings.append(binding)
            selected.extend(selected_inline_claim_refs([binding]))
        else:
            literal, kind, proof, used, chosen = _compile_run(run, catalog)
            claims.extend(used)
            selected.extend(chosen)
            bindings.append({'source': {'start': length, 'end': length + len(literal)},
                'literal': literal, 'kind': kind, 'run': deepcopy(run), 'proof': proof})
        pieces.append(literal)
        length += len(literal)
    text = ''.join(pieces)
    if len(text.encode('utf-8')) > 128000:
        _fail('size', '答案片段超过原草案字节边界。')
    for binding in bindings:
        assumption = binding['run'].get('assumption')
        if assumption is not None:
            context = text if context_text is None else context_text
            if not isinstance(context, str) or context.count(assumption) != 1:
                _fail('assumption', '假设须精确且唯一地出现在同段原文中。')
        binding['text_sha256'] = digest(text)
    return {'text': text, 'host_bindings': bindings,
            'claim_refs': list(dict.fromkeys(claims)), 'selected_claim_refs': list(dict.fromkeys(selected))}


def part_reference_catalog(request, part):
    from data_agent.agent.publication.review_sources import review_evidence_refs
    allowed = set(review_evidence_refs(request, part))
    claims = request['claims']
    requirements = [r for r in request['requirements'] if r['id'] in part['requirement_ids'] and not r.get('withdrawn')]
    versions = {value for claim in claims
                for value in request.get('claim_source_labels', {}).get(claim['id'], [])}
    catalog = build_reference_catalog(claims, requirements=requirements, source_labels=versions,
                                      execution_texts=request.get('execution_texts', ()))
    # Source labels retain the host snapshot's origins across a lean semantic
    # view. Only quantity/product operands are narrowed by segment evidence;
    # dropping other label origins would change an already compiled proof.
    catalog = {key:row for key,row in catalog.items()
               if 'claim_id' not in row or row['claim_id'] in allowed}
    if request.get('_quantity_refs') is not None:
        qualified=set(request['_quantity_refs'])
        catalog={key:row for key,row in catalog.items()
            if row['kind'] not in {'quantity','coordinate','window_record'} or key in qualified}
    # The lean review omits basis_refs, but the host has retained their exact
    # claim-to-version mapping. Flattening it to a label set loses provenance
    # and changes an otherwise identical binding's proof. These are the same
    # host-owned current claims, not extra semantic evidence or quantities.
    for row in catalog.values():
        if row['kind'] != 'identifier':
            continue
        origins = set(row.get('source_claim_refs', ()))
        origins.update(claim['id'] for claim in claims
            if row['text'] in request.get('claim_source_labels', {}).get(claim['id'], ()))
        if origins:
            row['source_claim_refs'] = sorted(origins)
    for key,row in request.get('reference_labels', {}).items():
        if (row.get('kind') not in {'identifier','date','version'}
                or set(row) - {'kind','text','authority','text_sha256','source_claim_refs'}
                or row.get('authority') != 'label_only' or row.get('text_sha256') != digest(row.get('text', ''))
                or key != _handle(row['kind'], [row['kind'],row['text']])
                or not set(row.get('source_claim_refs', ())) <= set(request.get('claim_source_labels', {}))):
            _fail('catalog', '宿主来源标签不属于本次完整快照。')
        catalog[key] = deepcopy(row)
    return catalog


def validate_host_bindings(request, part):
    """Recompile each bound run against allowed current claims, never its flags."""
    bindings = part.get('host_bindings', [])
    if not isinstance(bindings, list) or len(bindings) > 256:
        _fail('bindings', '宿主绑定清单无效。')
    if not bindings:
        return []
    catalog, text = part_reference_catalog(request, part), part['text']
    cursor, proofs = 0, []
    for binding in bindings:
        if not isinstance(binding, dict) or set(binding) != {'source', 'literal', 'kind', 'run', 'proof', 'text_sha256'}:
            _fail('bindings', '宿主绑定字段不完整。')
        span = binding['source']
        if (not isinstance(span, dict) or set(span) != {'start', 'end'}
                or type(span['start']) is not int or type(span['end']) is not int
                or not cursor <= span['start'] < span['end'] <= len(text)):
            _fail('span', '宿主绑定位置越界或重叠。')
        if text[span['start']:span['end']] != binding['literal'] or binding['text_sha256'] != digest(text):
            _fail('identity', '宿主绑定不是当前完整原文。')
        run = binding['run']
        proof = binding.get('proof') or {}
        if (proof.get('authority') == 'declared_arithmetic_only'
                and isinstance(proof.get('declared_expression'), dict)
                and isinstance(proof.get('declared_exact_value'), str)):
            # A declared result is this draft's own one-layer arithmetic. The
            # exact expression and its exact value travel with the proof, so the
            # audit recomputes the same arithmetic over the current claims
            # instead of looking for a declaration row in this narrower view.
            from .answer_expressions import evaluate as _evaluate_expression
            evaluated = _evaluate_expression(deepcopy(proof['declared_expression']), catalog)
            if str(evaluated['exact_value']) != proof['declared_exact_value']:
                _fail('identity', '声明的派生值与其原表达式不一致。')
            literals = set()
            for decimals in range(0, 9):
                try:
                    literals.add(_render_evaluated_from_row(
                        {'declared_exact_value': proof['declared_exact_value']},
                        'raw', decimals)[0])
                except Exception:
                    break
            if binding['literal'] not in literals:
                _fail('identity', '声明的派生值未按准确值显示。')
            expected = {'kind': 'quantity', 'literal': binding['literal'],
                        'run': deepcopy(run), 'proof': deepcopy(proof),
                        'source': deepcopy(span), 'text_sha256': digest(text)}
        elif 'expression' in run or 'ref' in run and _lookup(catalog, run['ref'])['kind'] in {'quantity', 'coordinate'}:
            # A free-text quantity has the same numeric authority while retaining
            # its original Unicode/decimal spelling.  Recheck that spelling with
            # the shared numeric/unit/precision contract, never a model flag.
            expected = verify_literal(run, catalog, binding['literal'], context_text=text)
        else:
            compiled = compile_runs([run], catalog, context_text=text)
            if len(compiled['host_bindings']) != 1:
                _fail('bindings', '自然文字不能伪装成宿主证明。')
            expected = compiled['host_bindings'][0]
        expected['source'] = deepcopy(span)
        expected['text_sha256'] = digest(text)
        # Product-slot display aliases are not proof authority and may be absent
        # from a narrower audit view.  All actual product fields remain exact.
        actual = deepcopy(binding)
        for candidate in (actual, expected):
            candidate['proof'].pop('product_slots', None)
        # A label issued in a smaller view carries only the origins seen there.
        # Recheck every issued origin against this snapshot without adding any.
        if expected['kind'] in {'identifier', 'date', 'version'}:
            origins = actual['proof'].get('source_claim_refs')
            current_origins = expected['proof'].get('source_claim_refs', ())
            if (isinstance(origins, list) and origins and all(isinstance(ref, str) for ref in origins)
                    and origins == sorted(set(origins)) and set(origins).issubset(current_origins)):
                expected['proof']['source_claim_refs'] = origins
        if encode(actual) != encode(expected):
            _fail('identity', '宿主绑定与当前真实引用或运算不一致。')
        proofs.append(deepcopy(binding))
        cursor = span['end']
    return proofs


def selected_inline_claim_refs(bindings):
    """Use only independently validated bindings; a leaf is not a whole table."""
    selected = []
    for binding in bindings:
        proof = binding.get('proof', {})
        if (binding.get('kind') == 'quantity' and 'ref' in binding.get('run', {})
                and proof.get('kind') == 'quantity' and proof.get('path') == []
                and proof.get('authority') == 'original_producer_value_only'):
            selected.append(proof['claim_id'])
    return list(dict.fromkeys(selected))


def quantity_members(bindings):
    """Exact operands already compiled by the host, including expressions."""
    result=[]
    for binding in bindings:
        proof=binding.get('proof',{})
        for operand in [proof,*proof.get('bindings',())]:
            kind=operand.get('kind', 'quantity' if 'value_path' in operand else binding.get('kind'))
            path=operand.get('path',operand.get('value_path'))
            if kind not in {'quantity','coordinate'} or not isinstance(path,list) or not operand.get('claim_id'):continue
            row={'kind':kind,'claim_id':operand['claim_id'],'path':deepcopy(path)}
            if row not in result:result.append(row)
    return result


def verify_literal(run, catalog, literal, *, context_text=None):
    """Use the same compiler for an unchanged, freely authored numeric token."""
    from jsonschema import Draft7Validator
    if (not Draft7Validator(quantity_run_schema()).is_valid(run)
            and not Draft7Validator(run_schema()).is_valid([run])):
        _fail('schema', '数量意图不符合当前引用/表达式合同。')
    spec = literal_spec(literal)
    if 'display' in run:
        style, decimals = _display(run['display'])
        if (style not in {spec['unit'], 'coordinate'}
                or decimals is not None and (spec['notation'] != 'fixed' or decimals != spec['fraction_digits'])):
            _fail('precision', '已生成数量必须保留其明确显示单位与精度。')
    assumption = run.get('assumption')
    if assumption is not None:
        context = literal if context_text is None else context_text
        if not isinstance(context, str) or context.count(assumption) != 1:
            _fail('assumption', '假设须精确且唯一地出现在同段原文中。')
    if 'expression' in run:
        evaluated = _evaluate_run(run, catalog)
        assertion = check_assertion(evaluated, run.get('assertion'), spec)
        kind, proof = 'expression', _expression_proof(run, evaluated, assertion)
    elif 'ref' in run:
        row = _lookup(catalog, run['ref'])
        kind = row['kind']
        if kind == 'coordinate':
            if spec['unit'] != 'raw' or spec['value'] != _owned_numeric_literals._number(row['value']):
                _fail('literal', '坐标只能绑定原坐标值，不能作为测量或变换单位。')
            proof = {key: deepcopy(value) for key, value in row.items() if key != '_claim'}
        elif kind == 'quantity':
            if (run.get('display') and spec['unit'] == 'percent' and row.get('unit') != 'percent'
                    and verified_scale(row) is not None):
                converted = {'expression': {'op': 'percentage_display', 'inputs': [{'ref': run['ref']}]}}
                evaluated = _evaluate_run(converted, catalog)
                assertion = check_assertion(evaluated, None, spec)
                proof = _expression_proof(converted, evaluated, assertion)
            else:
                check_assertion(_evaluate_run(run, catalog), None, spec)
                proof = {key: deepcopy(value) for key, value in row.items() if key != '_claim'}
                proof['coordinate'] = None
                proof['authority'] = 'original_producer_value_only'
        else:
            _fail('kind', '普通数字不能借标签或结构记录取得数量证明。')
    else:
        _fail('kind', '自然文字不能伪装成已核数量。')
    return {'source': {'start': 0, 'end': len(literal)}, 'literal': literal,
            'kind': kind, 'run': deepcopy(run), 'proof': proof, 'text_sha256': digest(literal)}


def compile_literal_references(text, declarations, catalog):
    """Compile explicitly declared original spans; no prose-to-source inference."""
    from data_agent.agent.publication.numeric_literals import numeric_atoms
    if not isinstance(declarations, list) or len(declarations) > 256:
        _fail('bindings', '字面引用声明数量不符合原上限。')
    atom_spans = {(atom['source']['start'], atom['source']['end']) for atom in numeric_atoms(text)}
    cursor, bindings = 0, []
    for declaration in declarations:
        fields(declaration, {'start', 'end', 'value'})
        start, end, run = (declaration[key] for key in ('start', 'end', 'value'))
        if type(start) is not int or type(end) is not int or not cursor <= start < end <= len(text):
            _fail('span', '字面引用须明确指向原文完整、不重叠的Unicode区间。')
        literal = text[start:end]
        kind = _lookup(catalog, run['ref'])['kind'] if 'ref' in run else 'expression'
        if kind in {'quantity', 'coordinate', 'expression'}:
            if (start, end) not in atom_spans:
                _fail('span', '不能把原文字面数量的一部分另授数量证明。')
            binding = verify_literal(run, catalog, literal, context_text=text)
        else:
            compiled = compile_runs([run], catalog, context_text=text)
            if compiled['text'] != literal or len(compiled['host_bindings']) != 1:
                _fail('literal', '原文须精确等于该已提供引用的合法显示。')
            binding = compiled['host_bindings'][0]
        binding.update(source={'start': start, 'end': end}, text_sha256=digest(text))
        bindings.append(binding)
        cursor = end
    return {'text': text, 'host_bindings': bindings,
            'claim_refs': list(dict.fromkeys(ref for binding in bindings for ref in
                ([binding['proof']['claim_id']] if 'claim_id' in binding['proof'] else
                 [row['claim_id'] for row in binding['proof'].get('bindings', ())]))),
            'selected_claim_refs': selected_inline_claim_refs(bindings)}


def slice_host_bindings(text, bindings, start, end):
    """Move already verified whole references into an exact retained substring."""
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
        _fail('span', '分区不是原文非空区间。')
    result = []
    for raw in bindings:
        span = raw['source']
        if span['end'] <= start or span['start'] >= end:
            continue
        if not start <= span['start'] < span['end'] <= end:
            _fail('span', '分区不能切断一个实际引用。')
        if raw['text_sha256'] != digest(text) or text[span['start']:span['end']] != raw['literal']:
            _fail('identity', '分区前绑定不属于当前原文。')
        binding = deepcopy(raw)
        binding['source'] = {'start': span['start'] - start, 'end': span['end'] - start}
        binding['text_sha256'] = digest(text[start:end])
        assumption = binding['run'].get('assumption')
        if assumption is not None and text[start:end].count(assumption) != 1:
            _fail('assumption', '分区不能丢失数量对应的明示假设。')
        result.append(binding)
    return result


def literal_roles(request, part):
    """Locate whole exact labels before scanning their interior digits.

    These roles certify only literal identity or syntax, never measurements or
    request completion.  Semantic use remains with the single review.
    """
    text, catalog = part['text'], part_reference_catalog(request, part)
    candidates = []
    for ref, row in catalog.items():
        if row['kind'] not in {'identifier', 'date', 'version'}:
            continue
        label = row['text']
        for match in re.finditer(re.escape(label), text):
            a, b = match.span()
            boundary = lambda char: char.isascii() and (char.isalnum() or char in '_.-')
            if (a and boundary(text[a - 1])) or (b < len(text) and boundary(text[b])):
                continue
            candidates.append({'source': {'start': a, 'end': b}, 'literal': label,
                'kind': row['kind'], 'proof': {'ref': ref, 'authority': 'label_only', 'text_sha256': digest(label),
                    **({'source_claim_refs':row['source_claim_refs']} if 'source_claim_refs' in row else {})}})
    # Overlapping distinct labels receive no automatic role.  An authored ref
    # can still select the intended complete label explicitly.
    safe = [r for r in candidates if not any(r is not s and r['source']['start'] < s['source']['end']
        and s['source']['start'] < r['source']['end'] for s in candidates)]
    roots = [r.get('source_request', '') for r in request['requirements'] if r['id'] in part['requirement_ids']]
    if any(_DAY.search(original) for original in roots):
        for match in _DAY.finditer(text):
            safe.append({'source': {'start': match.start(), 'end': match.end()}, 'literal': match.group(),
                'kind': 'coordinate_label', 'proof': {'authority': 'coordinate_label_only_not_observed'}})
    markers = list(_MARKER.finditer(text))
    for index, match in enumerate(markers):
        group = 1 if match.group(1) is not None else 2
        if group == 2:
            # A parenthesized measurement is not a list just because a colon
            # precedes it. Only an actual ordered enumeration provides this
            # syntax identity; it still grants no measurement authority.
            value = int(match.group(group))
            previous = markers[index-1] if index else None
            following = markers[index+1] if index+1 < len(markers) else None
            if not ((previous is not None and previous.group(2) is not None
                     and int(previous.group(2))+1 == value)
                    or (following is not None and following.group(2) is not None
                        and value+1 == int(following.group(2)))):
                continue
        a, b = match.span(group)
        if not any(r['source']['start'] < b and a < r['source']['end'] for r in safe):
            safe.append({'source': {'start': a, 'end': b}, 'literal': match.group(group),
                'kind': 'list_marker', 'proof': {'authority': 'syntax_only'}})
    return sorted(safe, key=lambda r: (r['source']['start'], r['source']['end']))

import data_agent.agent.publication.numeric_literals as _owned_numeric_literals
