"""Explicit fixture-wire migration; never synthesize a semantic verdict."""
from copy import deepcopy


def _authored_range(original, source):
    """Translate a valid old fixture anchor; malformed challenges stay malformed."""
    if isinstance(source, dict) and set(source) == {'quote'}:
        quote = source['quote']
        if isinstance(quote, str) and quote.strip() and original.count(quote) == 1:
            start = original.index(quote)
            return {'start': start, 'end': start + len(quote)}
    return deepcopy(source)


def current_coverage_wire(part, row):
    """Explicitly select the same original obligation, without reclassifying it."""
    from data_agent.agent.publication.review_ranges import obligation_catalog
    current = deepcopy(row)
    checks = current.get('obligation_checks', [])
    if not isinstance(checks, list):
        return current
    catalog = obligation_catalog(part)
    for check in checks:
        if not isinstance(check, dict):
            continue
        if 'source' in check:
            check['source'] = _authored_range(part['text'], check['source'])
        if catalog and 'obligation_id' not in check:
            matches = [key for key, anchor in catalog.items()
                       if anchor.get('source') == check.get('source') and anchor.get('kind') == check.get('kind')]
            if len(matches) == 1:
                check['obligation_id'] = matches[0]
                check.pop('source')
                check.pop('kind')
        # An unmatched/unknown/duplicated obligation stays rejected. Single
        # whole-request checks can keep explicit coordinates on the new wire.
    return current


def _unit_span(request, part, unit, cursor):
    """Resolve only an explicit, exact fixture boundary; never guess an anchor."""
    source = unit.get('source')
    if isinstance(source, dict) and set(source) == {'start', 'end'}:
        start, end = source['start'], source['end']
    elif isinstance(source, dict) and set(source) == {'first', 'last'}:
        from data_agent.agent.publication.review_contract import proposed_units
        offered = {item['id']: item['source'] for item in proposed_units(request, part)}
        if (not isinstance(source['first'], str) or not isinstance(source['last'], str)
                or source['first'] not in offered or source['last'] not in offered):
            return None
        start, end = offered[source['first']]['start'], offered[source['last']]['end']
    elif 'source' in unit or 'end_after' not in unit:
        return None
    else:
        anchor = unit['end_after']
        if anchor is None:
            end = len(part['text'])
        elif isinstance(anchor, str) and anchor.strip() and part['text'].count(anchor) == 1:
            end = part['text'].index(anchor) + len(anchor)
        else:
            return None
        start = cursor
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(part['text']):
        return None
    return {'start': start, 'end': end}


def _quantity_choices(bindings):
    """Represent the author's selection without overwriting duplicate faults."""
    if not isinstance(bindings, list) or any(
            not isinstance(binding, dict) or not isinstance(binding.get('token'), str)
            for binding in bindings):
        return deepcopy(bindings)  # Invalid shape remains invalid on the wire.
    choices = {}
    for binding in bindings:
        token = binding['token']
        choice = {key: deepcopy(value) for key, value in binding.items() if key != 'token'}
        if token in choices:
            # JSON objects cannot retain two equal keys. Keep both submitted
            # values as an invalid value instead of silently choosing one.
            previous = choices[token]
            choices[token] = previous + [choice] if isinstance(previous, list) else [previous, choice]
        else:
            choices[token] = choice
    return choices


def current_text_wire(request, part, row):
    """Author the current units wire; this is never an admission-time repair.

    Legacy fixture decisions explicitly choose their sources. Invalid sources,
    duplicate quantities and unknown fields stay invalid instead of disappearing.
    """
    from data_agent.agent.publication.audit import reference_slots
    from data_agent.agent.publication.review_sources import semantic_source_catalog
    catalog = semantic_source_catalog(request, part)
    by_ref = {item['ref']: handle for handle, item in catalog.items()}
    aliases = reference_slots(request)

    def sources(refs):
        if isinstance(refs, dict):
            if any(value is not True for value in refs.values()):
                return deepcopy(refs)
            refs = list(refs)
        if not isinstance(refs, (list, tuple)):
            return deepcopy(refs)
        selected = []
        for ref in refs:
            original = aliases.get(ref, ref) if isinstance(ref, str) else ref
            if isinstance(original, str) and original in by_ref:
                selected.append(by_ref[original])
            else:
                # Preserve the rejected identity, including an s_* value put
                # in the old evidence field; it must not gain new authority.
                selected.append({'invalid_reference': deepcopy(ref)})
        return selected

    current = deepcopy(row)
    if 'units' in current:
        units = current['units']
        if not isinstance(units, list):
            return current
    else:
        unit = current
        unit.setdefault('source', {'start': 0, 'end': len(part['text'])})
        unit.setdefault('group', 0)
        units = [unit]
        current = {'units': units}
    cursor = 0
    for unit in units:
        if not isinstance(unit, dict):
            continue
        span = _unit_span(request, part, unit, cursor)
        if 'source' not in unit and span is not None:
            unit['source'] = span
            unit.pop('end_after')
        if span is not None:
            cursor = span['end']
        if 'evidence_refs' in unit and 'semantic_sources' not in unit:
            unit['semantic_sources'] = sources(unit.pop('evidence_refs'))
        if 'quantity_bindings' in unit and 'quantity_choices' not in unit:
            unit['quantity_choices'] = _quantity_choices(unit.pop('quantity_bindings'))
    return current


def author_current_text(request, part, row):
    """Compile only the fixture's explicitly authored professional witnesses."""
    row = deepcopy(row)
    if 'units' not in row:
        return _author_current_leaf(request, part, row, {'start': 0, 'end': len(part['text'])})
    if not isinstance(row['units'], list):
        return row
    cursor = 0
    for index, unit in enumerate(row['units']):
        if not isinstance(unit, dict):
            continue
        span = _unit_span(request, part, unit, cursor)
        if span is not None:
            row['units'][index] = _author_current_leaf(request, part, unit, span)
            cursor = span['end']
    return row


def _author_current_leaf(request, part, row, source):
    """Keep explicit current checks; never infer a quantity from a matching value.

    Historical v7 authors never call this function. Old curve/value/path fields
    stay present and invalid until their owning fixture explicitly migrates them.
    """
    if 'numeric_bindings' in row:
        raise ValueError('Current fixed authors must explicitly migrate legacy numeric_bindings.')
    checks = row.get('professional_checks', [])
    if not isinstance(checks, list):
        return row
    for check in checks:
        if not isinstance(check, dict):
            continue
        if 'source' in check:
            check['source'] = _authored_range(part['text'], check['source'])
        basis = check.get('basis', {})
        if isinstance(basis, dict) and basis.get('kind') == 'explicit_example' and 'label' in basis:
            basis['label'] = _authored_range(part['text'], basis['label'])
    return row


def selected_reference(request, part, claim_id, path, *, kind='quantity'):
    """Select exactly the fixture's named source/path; preserve invalid choices."""
    from data_agent.agent.publication.answer_references import part_reference_catalog
    from data_agent.agent.publication.contracts import encode
    catalog = part_reference_catalog(request, part)
    matches = [key for key, item in catalog.items()
               if item['kind'] == kind and item.get('claim_id') == claim_id and item.get('path') == path]
    if len(matches) == 1:
        return matches[0]
    return 'invalid_fixture_reference:' + encode({'kind': kind, 'claim_id': claim_id, 'path': path})


def v6_live(request):
    """Whether the request rides the live verdict-protocol wire (v6)."""
    from data_agent.agent.publication import live_review
    return request.get('wire_protocol') == live_review.PROTOCOL


def v6_decision(row):
    """Minimal live verdict row: dispositions only, host owns evidence."""
    keep = ('disposition', 'reason', 'text', 'relation', 'limitations')
    return {key: deepcopy(row[key]) for key in keep if key in row}


def v6_coverage(request, part, row):
    """Convert authored span checks into outcomes over host obligation ids."""
    from copy import deepcopy
    from data_agent.agent.publication import live_review
    duties = live_review._obligations(request, part)
    outcomes = {}
    for check in row.get('obligation_checks', []):
        if not isinstance(check, dict):
            continue
        span, kind, outcome = check.get('source'), check.get('kind'), check.get('outcome')
        key = None
        for oid, duty in duties.items():
            if span is not None and duty.get('source') == span and (duty.get('kind') or kind) == (duty.get('kind') or kind):
                key = oid
                break
        if key is None:
            for oid, duty in duties.items():
                duty_span = duty.get('source') or {}
                if (span is not None and duty_span.get('start') == span.get('start')
                        and duty_span.get('end') == span.get('end')):
                    key = oid
                    break
        assert key is not None, ('authored check has no matching host obligation', check)
        outcomes[key] = {'kind': kind or duties[key].get('kind') or 'explanation',
                         'outcome': outcome}
    return {'outcomes': outcomes, 'reason': row.get('reason', '固定作者按宿主枚举义务作答。')}
