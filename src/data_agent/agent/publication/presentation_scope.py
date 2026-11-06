"""Request-owned presentation, independent of a producer's output contract.

This is a bounded reading of explicit presentation instructions, not a planner
or a completion classifier. Unrecognized wording remains a semantic obligation.
The same reading filters live results, terminal choices and formal publication.
"""
import re

from data_agent.agent.request_language import keyword_group_state


# Public quantity meanings, not tool names, result values or scenario identities.
QUANTITY_WORDS = {
    'rows': ('记录数', '记录条数', '行数', 'record count', 'row count'),
    'sum': ('合计', '总额', '总和', 'sum', 'total'),
    'mean': ('均值', '平均值', 'mean', 'average'),
    'std': ('标准差', 'standard deviation'),
    'min': ('最小值', 'minimum'), 'max': ('最大值', 'maximum'),
    'difference': ('差值', '绝对变化', 'absolute change', 'difference'),
    'relative_change': ('相对变化', '变化率', 'relative change'),
    'calendar_days': ('观测天数', '日历天数', 'calendar days'),
}
_LIMIT = re.compile(r'(?:只|仅)(?:需|要)?(?:报告|展示|显示|给出|输出|保留)|'
                    r'\b(?:only (?:report|show|display)|(?:report|show|display) only)\b', re.I)
_FORBID = re.compile(r'不(?:要|得|再)?(?:报告|展示|显示|输出|计算)|无需|禁止|'
                     r'\b(?:do not|don\'t|without|no)\b', re.I)
_CLAUSE = re.compile(r'[^，,。；;！？!?\n]+')
_BROAD = ('分析', '描述', '比较', '关键业务事实', '全部结果', '全部来源',
          '计算并解释', '拟合', 'curve fitting', 'analyze', 'analyse', 'describe', 'compare', 'all results')
_CHART = ('图表', '绘图', '画图', 'chart', 'plot')


def request_scope(root):
    """Read only canonical original text; selected scope amendments are separate."""
    text = root.get('original_text', root.get('source_request', root.get('text', '')))
    # Attachment labels locate input; they are not a request to publish every output.
    text = re.sub(r'(?m)^分析文件:.*$', '', text)
    quantities, excluded = set(), set()
    limited = False
    for match in _CLAUSE.finditer(text):
        clause = match.group()
        limited = limited or bool(_LIMIT.search(clause))
        for quantity, words in QUANTITY_WORDS.items():
            if keyword_group_state(clause, words) == 'absent':
                continue
            # Display negation is broader than the execution-language guard.
            (excluded if _FORBID.search(clause) else quantities).add(quantity)
    return {'text': text, 'quantities': quantities - excluded, 'excluded': excluded,
            'limited': limited,
            'broad': not limited and keyword_group_state(text, _BROAD) == 'affirmative',
            'charts': keyword_group_state(text, _CHART) == 'affirmative'}


def row_quantity(row):
    quantity = row.get('quantity')
    # Count is a representation shared by dataset and returned-record products.
    if quantity == 'count':
        return 'rows'
    return quantity


def row_allowed(scope, row, *, selected=False):
    quantity = row_quantity(row)
    if quantity in scope['excluded']:
        return False
    if scope['limited']:
        return (quantity in scope['quantities'] and row['kind'] == 'measurement'
                or row['kind'] == 'chart' and scope['charts'])
    if selected:
        return True  # Existing explicit optional choices still require review.
    return (row['kind'] == 'chart' and scope['charts']
            or row['kind'] != 'chart' and (scope['broad'] or quantity in scope['quantities']))


def presentation_products(root, rows, receipts, *, business=None):
    """Return allowed and default references, from request meaning then proof.

    Receipts establish who produced the current object. They never contribute
    execution_deliveries to the presentation decision. Confirmed original
    obligations/amendments retain their exact source/parameter matching.
    """
    from .deliveries import matches

    scope = request_scope(root)
    business = business or root
    if (root.get('business_request', {}).get('action') == 'replace_current_analysis_source'
            and not scope['limited']):
        # The actual same-business replacement retains the original duties.
        # The transition, not a phrase such as 'update', establishes continuity.
        scope = request_scope(business)
    current = {r['id']: r for r in receipts if not r.get('exploration_only')}
    expected = business.get('source_data_identities', {})
    obligations = root.get('necessary_deliveries', [])
    withdrawn = [change['scope'] for change in business.get('business_changes', [])
                 if change.get('operation') == 'withdraw' and change.get('scope')
                 and not change.get('source_request')]
    amended = root.get('recorded_scope_amendments', [])
    # Literal field names constrain the subject too, independent of producer
    # choices. A prose business alias still needs the existing method binding.
    named_metrics = {metric for row in rows for metric in row['metrics']
                     if re.search(r'(?<![a-zA-Z0-9_])' + re.escape(metric) + r'(?![a-zA-Z0-9_])', scope['text'])}
    allowed, direct = [], []
    for row in rows:
        if row['kind'] in {'hypothesis', 'operation'}:
            continue
        owners = [current.get(rid) for rid in row['receipt_ids']]
        if not owners or any(owner is None for owner in owners):
            continue
        if any(matches({'id': '', 'kind': row['kind'], 'scope': item}, row, expected, explicit=True)
               for item in withdrawn):
            continue
        # A named revision replaces that original subject, not its siblings.
        # Compare the subject without the old range before checking the exact
        # effective ranges; otherwise an obsolete unbounded result can leak.
        changed = [entry for entry in amended
                   if entry['before'].get('quantity') == row_quantity(row)
                   and set(entry['before'].get('metrics', [])) == set(row['metrics'])
                   and set(entry['before'].get('datasets', [])) == set(row['data_identities'])]
        if changed and not any(matches({'id': '', 'kind': row['kind'], 'scope': item['scope']},
                                       row, expected, explicit=True)
                               for entry in changed for item in entry['effective_after']):
            continue
        refs = row['claim_ids'] + row['artifact_ids']
        exact = any(matches(delivery, row, expected, explicit=True) for delivery in obligations)
        subject_allowed = not (scope['limited'] and named_metrics and row['metrics']
                               and not set(row['metrics']).issubset(named_metrics))
        if scope['limited'] and len(named_metrics) > 1 and len(scope['quantities']) > 1 and row['metrics']:
            # Preserve metric/quantity pairs, never their Cartesian product.
            # Ambiguous coordinated subjects stay optional/unresolved instead
            # of turning one column's sum into another column's requested mean.
            phrases = re.split(r'[，,。；;、]|和|及|与|\band\b', scope['text'])
            subject_allowed = any(all(re.search(r'(?<![a-zA-Z0-9_])' + re.escape(m) + r'(?![a-zA-Z0-9_])', phrase)
                                      for m in row['metrics'])
                                  and keyword_group_state(phrase, QUANTITY_WORDS.get(row_quantity(row), ())) == 'affirmative'
                                  for phrase in phrases)
        # A durable full-scope choice is authoritative. The original broad
        # wording cannot silently reintroduce a different confirmed quantity.
        full_scope = bool(root.get('confirmed_necessary_scope'))
        allowed_here = exact or subject_allowed and row_allowed(scope, row, selected=True)
        if allowed_here:
            allowed.extend(refs)
        # A preview/metadata read or arbitrary code is available as context,
        # not automatically a requested formal result.
        preview = any(r.get('tool_name') == 'preview_data' for r in owners)
        same_request = all(r.get('request_requirement_id') == root['id'] for r in owners)
        if exact or (same_request and allowed_here and not full_scope and not preview and not row.get('requires_execution_binding')
                     and row_allowed(scope, row)):
            direct.extend(refs)
    return list(dict.fromkeys(allowed)), list(dict.fromkeys(direct))


def _comparison_checks(spans, identities, claims, artifacts, selected):
    """Settle explicit per-source comparison presentation from published tables."""
    from .deliveries import catalogue

    def clause(span):
        return span['text'].strip().rstrip('。；;').strip()

    pattern = (r'(?:请\s*)?(?:分别)?比较(?:当前)?(?:(?P<count>[一二三四五六七八九十]|[1-9]\d?)个)?来源在\s*'
               r'(?P<before>\d{4}-\d{2}-\d{2})\s*(?:与|和)\s*(?P<after>\d{4}-\d{2}-\d{2})\s*'
               r'的(?P<metric>金额|[A-Za-z_]\w*)变化(?:[，,]\s*(?:并)?保留全部来源)?')
    declarations = [(span, re.fullmatch(pattern, clause(span))) for span in spans]
    declarations = [(span, match) for span, match in declarations if match]
    if len(declarations) != 1:
        return {}
    original, match = declarations[0]
    count = match['count']
    if count is not None:
        expected = int(count) if count.isascii() else '一二三四五六七八九十'.index(count) + 1
        if expected != len(identities):
            return {}
    metric = 'amount' if match['metric'] == '金额' else match['metric']
    windows = {key: match[which] + '~' + match[which]
               for key, which in (('period_a', 'before'), ('period_b', 'after'))}
    rows = {row['id']: row for row in catalogue(claims)}
    by_source = {}
    date_fields = {}
    for claim in claims:
        row = rows.get(claim['id'], {})
        source = claim.get('scope', {}).get('dataset')
        parameters = row.get('parameters', {})
        if (claim['id'] not in selected or source not in identities or row.get('kind') != 'table'
                or row.get('data_identities') != {source: identities[source]}
                or parameters.get('comparison_output') != 'comparison'
                or parameters.get('comparison_dimensions') or parameters.get('comparison_formulas')
                or any(parameters.get(k) != v for k, v in windows.items())):
            continue
        value = claim['value'].get(metric, {}) if isinstance(claim['value'], dict) else {}
        if (value.get('aggregation', {}).get('operator') != 'sum' or value.get('completion_gaps')
                or any(type(value.get(key)) not in (int, float)
                       for key in ('period_a', 'period_b', 'diff', 'change_pct'))
                or any(type(value.get('observation', {}).get(key, {}).get('source_rows')) is not int
                       for key in windows)):
            continue
        by_source.setdefault(source, []).append(claim['id'])
        date_fields[source] = parameters.get('comparison_date_col')
    if set(by_source) != set(identities) or any(len(refs) != 1 for refs in by_source.values()):
        return {}

    tables = [by_source[source][0] for source in sorted(by_source)]
    figures = {}
    for artifact in artifacts:
        target = artifact.get('target', {})
        parameters = target.get('parameters', {})
        source = target.get('dataset')
        if (artifact['id'] in selected and artifact['type'] == 'chart' and source in identities
                and not target.get('completion_gap')
                and target.get('data_identities') == {source: identities[source]}
                and parameters.get('x_col') == date_fields[source]
                and parameters.get('y_col') == metric):
            figures.setdefault(source, artifact['id'])
    checks = {original['id']: ('result', tables)}
    for span in spans:
        body = clause(span)
        if re.fullmatch(r'正文逐来源给出两日(?:金额|[A-Za-z_]\w*)[、,，]绝对变化[、,，]相对变化和记录数', body):
            field = re.fullmatch(r'正文逐来源给出两日(.*?)[、,，].*', body)[1]
            if field == match['metric']:
                checks[span['id']] = ('presentation', tables)
        elif body == '如内容需要折叠，请明确列出未展开项并保证导出可访问完整事实':
            # The comparison tables are retained in full in the actual body.
            checks[span['id']] = ('presentation', tables)
        elif body.startswith('分析文件:'):
            from pathlib import PurePath
            source = PurePath(body.partition(':')[2].strip()).stem
            if source in by_source:
                checks[span['id']] = ('result', by_source[source])
        elif (set(figures) == set(identities)
              and re.fullmatch(r'请(?:同时)?展示(?:当前)?(?:(?P<count>[一二三四五六七八九十]|[1-9]\d?)个)?'
                               r'来源各自的图表(?:[，,]\s*保留原单位与来源身份)?', body) is not None):
            chart_count = re.fullmatch(r'请(?:同时)?展示(?:当前)?([一二三四五六七八九十]|[1-9]\d?)?个?来源.*', body)[1]
            if chart_count is None or chart_count == count:
                checks[span['id']] = ('presentation', [figures[source] for source in sorted(figures)])
    return checks


def mechanical_settlements(requirement, claims, selected, *, artifacts=()):
    """Prove closed literal count/aggregate clauses, leaving all other text.

    Every word of a settled clause must fit this bounded request grammar. A
    model tag, empty draft, successful execution or a same-valued product is
    insufficient. The selected product must cover the exact current subject,
    quantity and unfiltered scope. Compound/conditional/method wording stays
    with the one semantic review. New grammar needs independent witnesses.
    """
    from .deliveries import catalogue
    from .review_ranges import request_ranges

    original = requirement.get('source_request', '')
    identities = requirement.get('business_context', {}).get('source_data_identities', {})
    if not original or not identities or requirement.get('gap') or requirement.get('answer_style'):
        return [], request_ranges({'text': original}) if original else []
    rows = catalogue(claims)
    by_id = {claim['id']: claim for claim in claims}
    datasets = sorted(identities, key=len, reverse=True)
    metrics = sorted({m for row in rows for m in row['metrics']}, key=len, reverse=True)
    subject = '|'.join(re.escape(n) for n in datasets)
    metric = '|'.join(re.escape(n) for n in metrics) or r'(?!)'
    quantity = {q: '|'.join(re.escape(word) for word in words)
                for q, words in QUANTITY_WORDS.items()
                if q in {'rows', 'sum', 'mean', 'std', 'min', 'max'}}
    patterns = {q: re.compile(
        r'\s*(?:当前|本次)?\s*(?:数据集\s*)?(?:(?P<dataset>' + subject + r')\s*(?:的)?\s*)?'
        + (r'(?P<metric>' + metric + r')\s*(?:的)?\s*' if q != 'rows' else '')
        + r'(?:真实|实际)?(?:' + words + r')\s*', re.I) for q, words in quantity.items()}
    settled, unresolved = [], []
    spans = request_ranges({'text': original})
    comparison = _comparison_checks(spans, identities, claims, artifacts, selected)
    for span in spans:
        if span['id'] in comparison:
            kind, support = comparison[span['id']]
            settled.append({'source': span['source'], 'kind': kind, 'outcome': 'satisfied',
                            'support_refs': support, 'reason': '宿主逐来源核对实际正文表图和原义务。'})
            continue
        text = span['text'].strip().rstrip('。；;\n').strip()
        command = re.fullmatch(r'(?:请\s*)?(?:(?:只|仅)\s*)?(?:报告|统计|计算|给出|输出|展示)\s*(.+)', text)
        if command is None:
            unresolved.append(span)
            continue
        needs, support = [], []
        for item in re.split(r'\s*(?:和|及|、|与|\band\b)\s*', command[1]):
            parsed = [(q, p.fullmatch(item)) for q, p in patterns.items() if p.fullmatch(item)]
            if len(parsed) != 1:
                needs = []
                break
            q, match = parsed[0]
            name = match['dataset'] or (datasets[0] if len(datasets) == 1 else None)
            if name is None:
                needs = []
                break
            field = match.groupdict().get('metric')
            candidates = [row for row in rows if row['kind'] == 'measurement'
                and row_quantity(row) == q and row['id'] in selected
                and row['data_identities'] == {name: identities[name]}
                and (q == 'rows' and not row['metrics'] or field is not None and row['metrics'] == [field])
                and not any(row['parameters'].get(k) not in (None, '', [], {})
                            for k in ('period_a', 'period_b', 'start_date', 'end_date', 'filters', 'topn_output'))
                and not row.get('completion_gap') and by_id[row['id']]['value'] is not None]
            if not candidates:
                needs = []
                break
            needs.append((q, name, field))
            support.extend(row['id'] for row in candidates)
        if not needs:
            unresolved.append(span)
            continue
        settled.append({'source': span['source'], 'kind': 'result', 'outcome': 'satisfied',
                        'support_refs': list(dict.fromkeys(support)),
                        'reason': '宿主以原文、当前来源及正式选定的实际产品核定机械交付。'})
    return settled, unresolved
