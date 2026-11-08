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
            'broad': not limited and keyword_group_state(text.replace('描述性', ''), _BROAD) == 'affirmative',
            'all_results': keyword_group_state(text, ('全部结果','all results')) == 'affirmative',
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
    # A comparison table is the structured view of its measured quantities.
    # Broad comparison requests can name several quantities (amounts, changes,
    # counts); that must not hide the table merely because its container's
    # catalogue quantity is "value". Explicit limits/exclusions still win.
    if (scope['broad'] and not scope['excluded'] and row['kind'] == 'table'
            and row.get('parameters', {}).get('comparison_output') == 'comparison'):
        return True
    return (row['kind'] == 'chart' and scope['charts']
            or row['kind'] != 'chart' and (quantity in scope['quantities']
                or scope['broad'] and (not scope['quantities'] or scope.get('all_results'))))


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
        context_only = any(r.get('tool_name') in {'preview_data', 'read_file', 'list_files'} for r in owners)
        same_request = all(r.get('request_requirement_id') == root['id'] for r in owners)
        if exact or (same_request and allowed_here and not full_scope and not context_only and not row.get('requires_execution_binding')
                     and row_allowed(scope, row)):
            direct.extend(refs)
    return list(dict.fromkeys(allowed)), list(dict.fromkeys(direct))


def complete_comparison_metrics(claim, claims, observations=None):
    """Read an ungrouped comparison, or prove one group covers both whole windows."""
    value = claim['value']
    basis, = claim['basis_refs']
    product = claim['target']['business_product']
    parameters = product['parameters']
    dimensions = parameters.get('comparison_dimensions')
    if parameters.get('filters'):
        return {}
    if not dimensions:
        return value if basis['result_path'] == ['metrics'] and isinstance(value, dict) else {}
    if (parameters.get('comparison_formulas') or basis['result_path'] != ['comparisons']
            or not isinstance(value, list) or len(value) != 1):
        return {}
    row = value[0]
    if set(row.get('dimension_values', {})) != set(dimensions):
        return {}
    if observations is None:
        observations = comparison_observations(claims)
    total = observations.get(basis['receipt_id'])
    if total is None or total[0] != basis['data_identities']:
        return {}
    totals = total[1]
    result = {}
    for metric in product['metrics']:
        item = row.get(metric, {})
        groups = item.get('observation', {})
        if any(type(groups.get(group, {}).get('source_rows')) is not int
               or groups[group]['source_rows'] != totals.get(window + '_rows')
               for group, window in (('a', 'period_a'), ('b', 'period_b'))):
            continue
        result[metric] = {**item, 'period_a': item.get('a'), 'period_b': item.get('b'),
                          'observation': {'period_a': groups['a'], 'period_b': groups['b']}}
    return result


def comparison_observations(claims):
    observations = {}
    for claim in claims:
        target = claim['target']
        if (target.get('tool') != 'compare_periods' or target.get('completion_gap')
                or target.get('business_product', {}).get('parameters', {}).get('comparison_output') != 'observation'
                or not isinstance(claim['value'], dict) or len(claim['basis_refs']) != 1):
            continue
        basis, = claim['basis_refs']
        if basis['result_path'] == ['observation']:
            observations[basis['receipt_id']] = (basis['data_identities'], claim['value'])
    return observations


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
    observations = comparison_observations(claims)
    for claim in claims:
        row = rows.get(claim['id'], {})
        source = claim.get('scope', {}).get('dataset')
        parameters = row.get('parameters', {})
        if (claim['id'] not in selected or source not in identities or row.get('kind') != 'table'
                or row.get('data_identities') != {source: identities[source]}
                or parameters.get('comparison_output') != 'comparison'
                or claim['target'].get('tool') != 'compare_periods'
                or any(parameters.get(k) != v for k, v in windows.items())):
            continue
        value = complete_comparison_metrics(claim, claims, observations).get(metric, {})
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


_WINDOW_COLUMNS = {'金额': 'amount', '活动成本': 'campaign_cost', '净贡献': 'net_contribution',
                   '订单数': 'orders'}
_DATE = r'\d{4}-\d{2}-\d{2}'
_WINDOW_RESULT = re.compile(
    r'\s*(?:请\s*)?比较\s*(?P<a0>' + _DATE + r')\s*(?:至|到)\s*(?P<a1>' + _DATE + r')\s*(?:与|和)\s*'
    r'(?P<b0>' + _DATE + r')\s*(?:至|到)\s*(?P<b1>' + _DATE + r')'
    r'\s*(?:两个(?:七日|日期)?窗口)?的(?P<metrics>[^，,。；;\n]+)[，,]\s*'
    r'(?=(?:并)?(?:给出|说明|解释)(?:描述性)?(?:结论|解释|建议))')


def _window_results(text, rows, by_id, sources):
    match = _WINDOW_RESULT.match(text)
    if not match or len(sources) != 1:
        return [], None
    terms = re.split(r'[、，,]|和|与|及', match['metrics'])
    metrics = [_WINDOW_COLUMNS.get(term.strip(), term.strip()) for term in terms]
    if not metrics or any(not re.fullmatch(r'[A-Za-z_]\w*', field) for field in metrics):
        return [], None
    windows = {'period_a': match['a0'] + '~' + match['a1'], 'period_b': match['b0'] + '~' + match['b1']}
    support = []
    for row in rows:
        claim = by_id[row['id']]
        parameters = row['parameters']
        if (set(row['data_identities']) != sources or claim['target'].get('tool') != 'compare_periods'
                or parameters.get('comparison_output') != 'comparison'
                or any(parameters.get(key) != window for key, window in windows.items())):
            continue
        value = complete_comparison_metrics(claim, by_id.values())
        if all(isinstance(item := value.get(metric), dict)
               and item.get('aggregation', {}).get('operator') == 'sum' and not item.get('completion_gaps')
               and all(type(item.get(window)) in (int, float) for window in windows)
               for metric in metrics):
            support.append(row['id'])
    return (support, match.end()) if len(support) == 1 else ([], None)


def _curve_scenario_products(rows, claims, horizon):
    """A scenario table proves model names, fit scores and validation status."""
    matching = []
    for row in rows:
        claim = claims[row['id']]
        if (claim['target'].get('tool') != 'curve_fitting'
                or claim['basis_refs'][0]['result_path'] != ['scenarios']):
            continue
        scenarios = claim['value']
        if (not isinstance(scenarios, list) or not scenarios
                or any(not isinstance(s, dict) or not s.get('family')
                       or type(s.get('r_squared')) not in (int, float)
                       or s.get('status') != 'unvalidated' or s.get('validation') != 'none'
                       or type(s.get('value')) not in (int, float) for s in scenarios)):
            continue
        proof = claim['basis_refs'][0]
        fits = [claims[item['id']]['value'] for item in rows
                if claims[item['id']]['basis_refs'][0]['receipt_id'] == proof['receipt_id']
                and claims[item['id']]['basis_refs'][0]['result_path'] == ['fits']]
        projected = {s['family']: s['r_squared'] for s in scenarios if s.get('x') == horizon}
        if (len(fits) == 1 and len(projected) > 1
                and projected == {fit['family']: fit['r_squared'] for fit in fits[0]}):
            matching.append(row['id'])
    return matching if len(matching) == 1 else []


def _settle_mixed_results(spans, identities, rows, by_id, selected):
    """Bind independent product obligations without settling adjacent prose.

    A split is made only after the left-hand result can be verified. The
    remainder retains its exact original span and may still fail review.
    """
    eligible = [row for row in rows if row['id'] in selected and not row['completion_gap']
                and by_id[row['id']]['value'] is not None and row['data_identities']
                and all(identities.get(name) == identity
                        for name, identity in row['data_identities'].items())]
    checks, remaining = [], []
    attachment = re.compile(r'\s*(?:分析文件\s*:\s*|(?:请)?分析(?:本次|新|当前)?上传的\s+)'
                            r'(?P<name>[^/\\\r\n]+?)\s*[。；;]?\s*')
    declaration = re.compile(r'每行[^，。；]*?\b(\w+)\s+已按\s+(\w+)\s+减\s+(\w+)\s+计算[。；;]?')
    facts = re.compile(
        r'(?:请\s*)?分析(?:当前|本次|新)?上传的(?:销售订单|销售|订单|交易|经营|业务|明细)?(?:数据表|数据|表|文件)[，,]\s*'
        r'(?:并)?(?:给出|提供|报告|展示)(?:已验证的|可核的|已核的)?(?:关键)?(?:业务)?事实\s*'
        r'(?P<join>和|与|以及)\s*(?=(?:有条件的|有条件|条件性|可验证的)?(?:行动)?建议)')
    source_details = re.compile(
        r'\s*(?:请\s*)?(?:明确|说明|报告)(?:数据|读取)范围[、，,]\s*单位[、，,]\s*来源[、，,]\s*(?=限制|建议|方法)')
    curve = re.compile(
        r'\s*(?:请\s*)?计算(?P<join>并|和)(?=解释\s*[Dd]\s*\d+\s*(?:至|到|–|—|-)\s*[Dd]\s*\d+)')
    coordinates = re.compile(r'解释\s*[Dd]\s*(\d+)\s*(?:至|到|–|—|-)\s*[Dd]\s*(\d+)\s*(?:留存|retention)', re.I)
    curve_scenario = re.compile(
        r'\s*如果使用\s*curve fitting\s*外推[，,]\s*只能作为拟合情景[，,]\s*'
        r'必须逐一命名模型族[、，,]\s*报告拟合度\s*R²[、，,]\s*'
        r'明确说明未做留出验证/回测/外部验证[，,]\s*(?=并展示)', re.I)
    horizon = next((int(match[1]) for span in spans if (match := re.search(
        r'判断当前证据对\s*[Dd]\s*(\d+)\s*能支持', span['text']))), None)
    full_source = set(identities)
    for span in spans:
        text = span['text']
        proof, split = _window_results(text, eligible, by_id, full_source)
        purposes = ['interpretation', 'conditional_action'] if split is not None else []
        match = facts.match(text)
        if match and len(identities) == 1:
            complete = [row for row in eligible if set(row['data_identities']) == full_source
                        and by_id[row['id']]['target'].get('tool') == 'describe_dataset'
                        and not any(row['parameters'].get(k) not in (None, '', [], {})
                                    for k in ('start_date','end_date','filters','period_a','period_b'))]
            counts = [row for row in complete if row_quantity(row) == 'rows']
            measurements = [row for row in complete if row['metrics'] and row_quantity(row) == 'sum']
            if counts and measurements:
                proof = [row['id'] for row in counts + measurements]
                split = match.end('join')
                purposes = ['conditional_action']
        if not proof and checks and (match := source_details.match(text)):
            proven = {ref for check in checks for ref in check['support_refs']}
            proof = [row['id'] for row in eligible if row['id'] in proven
                     and by_id[row['id']].get('scope') and 'unit' in by_id[row['id']]]
            if proof:
                split = match.end()
                purposes = []
        if not proof and (match := curve.match(text)) and len(identities) == 1:
            bounds = coordinates.match(text, match.end())
            if bounds:
                first, last = map(int, bounds.groups())
                if 0 <= first <= last and last - first <= 366:
                    for row in eligible:
                        claim = by_id[row['id']]
                        value = claim['value']
                        if (set(row['data_identities']) == full_source
                                and claim['target'].get('tool') == 'curve_fitting'
                                and claim['basis_refs'][0]['result_path'] == ['points']
                                and isinstance(value, list)
                                and all(isinstance(point, dict) for point in value)
                                and set(range(first, last + 1)) <= {point.get('x') for point in value
                                    if type(point.get('x')) in (int, float)
                                    and type(point.get('y')) in (int, float)}):
                            proof.append(row['id'])
                    if len(proof) == 1:
                        split = match.end('join')
                        purposes = ['interpretation']
                    else:
                        proof = []
        if not proof and horizon is not None and len(identities) == 1 and (match := curve_scenario.match(text)):
            proof = _curve_scenario_products(
                [row for row in eligible if set(row['data_identities']) == full_source], by_id, horizon)
            if proof:
                split = match.end()
                purposes = ['interpretation', 'limitation']
        if not proof and len(identities) == 1:
            if (match := attachment.fullmatch(text)):
                from pathlib import PurePath
                stem = PurePath(match['name']).stem
                if identities.get(stem, {}).get('source_origins'):
                    proof = [row['id'] for row in eligible if stem in row['data_identities']]
            elif (match := declaration.fullmatch(text.strip())):
                proof = [row['id'] for row in eligible if set(match.groups()) <= set(row['metrics'])]
        if not proof:
            remaining.append(span)
            continue
        source = dict(span['source'])
        if split is not None:
            source['end'] = source['start'] + split
            remaining.append({**span, 'text': text[split:],
                              'source': {**span['source'], 'start': source['end']},
                              'kind': 'explanation', 'purposes': purposes})
        checks.append({'source': source, 'kind': ('presentation' if split is None or source_details.match(text) else 'result'),
                       'outcome': 'satisfied', 'support_refs': list(dict.fromkeys(proof)),
                       'reason': ('宿主仅核对原文声明的同源字段，未验证逐行关系。'
                                  if declaration.fullmatch(text.strip()) else '宿主按原文区间及同来源实际交付结算。')})
    return checks, remaining


_RANK_REQUEST = re.compile(r'按(.+?)交付(?:指定)?记录排行[，,]保留原值与真实范围')
_SAVE_RANK = re.compile(r'[，,]并按指定参数保存新表[。；;]?\s*$')
_FILE_WRITE = re.compile(r'(?:请)?(?:将|把)(.+)写入([^\s，,。；;]+)', re.S)


def _effect_ranges(spans):
    for span in spans:
        raw = span['text']
        text = raw.strip().rstrip('。；;').strip()
        save = _SAVE_RANK.search(raw)
        rank = _RANK_REQUEST.fullmatch(raw[:save.start()].strip() if save else text)
        if save and rank:
            offset = span['source']['start'] + save.start()
            yield dict(span, text=raw[:save.start()], source=dict(span['source'], end=offset), kind='result')
            yield dict(span, id=span['id']+'_save', text=raw[save.start():],
                       source=dict(span['source'], start=offset), kind='operation', operation_metric=rank[1])
        else:
            kind = 'operation' if _FILE_WRITE.fullmatch(text) else 'result' if rank else None
            yield dict(span, kind=kind) if kind else span


def _operation_spans(spans, identities, claims, effects):
    ranked = {}
    for claim in claims:
        target = claim.get('target', {})
        if target.get('tool') != 'top_n' or target.get('completion_gap') or len(claim['basis_refs']) != 1:
            continue
        basis = claim['basis_refs'][0]
        name = claim['scope'].get('dataset')
        field = target.get('parameters', {}).get('sort_by')
        if name in identities and basis['data_identities'].get(name) == identities[name]:
            ranked.setdefault((name, field, basis['receipt_id']), {})[tuple(basis['result_path'])] = claim['id']
    for span in spans:
        clause = span['text'].strip().rstrip('。；;').strip()
        write = _FILE_WRITE.fullmatch(clause)
        name_clause = re.fullmatch(r'分析(?:本次)?上传数据[，,]将其命名为(.+)', clause)
        rank = _RANK_REQUEST.fullmatch(clause)
        for (name, field, _), products in ranked.items():
            refs = [products.get((key,)) for key in ('records', 'n', 'observation')]
            if not all(refs):
                continue
            if name_clause and name_clause[1] == name and identities[name].get('source_origins'):
                yield span, 'presentation', refs
            if rank and rank[1] == field:
                yield span, 'result', refs
        for effect in effects:
            args = effect['arguments']
            if effect.get('completion_gap'):
                continue
            if write and effect['action'] == 'write_file':
                content = args['content']
                if write[2].strip('`「」“” ') == args['path'] and write[1] in (content, content.replace('\n', '和')):
                    yield span, 'operation', [effect['id']]
            elif span.get('operation_metric') and effect['action'] == 'top_n':
                name = args['name']
                if (args.get('save_as') and args['sort_by'] == span['operation_metric'] and name in identities
                        and effect['before'].get('source_data_identities') == {name: identities[name]}):
                    yield span, 'operation', [effect['id']]


def request_effect_refs(requirement, effects):
    from .review_ranges import request_ranges

    scoped = set(requirement.get('product_effect_ids', ())) | set(requirement.get('effect_ids', ()))
    spans = _effect_ranges(request_ranges({'text': requirement.get('source_request', '')}))
    identities = requirement.get('business_context', {}).get('source_data_identities', {})
    return [ref for _, _, refs in _operation_spans(spans, identities, (),
                [effect for effect in effects if effect['id'] in scoped]) for ref in refs]


def mechanical_settlements(requirement, claims, selected, *, artifacts=(), effects=()):
    """Match closed clauses to selected, current products or operation effects."""
    from .deliveries import catalogue
    from .review_ranges import request_ranges

    original = requirement.get('source_request', '')
    identities = requirement.get('business_context', {}).get('source_data_identities', {})
    spans = list(_effect_ranges(request_ranges({'text': original}))) if original else []
    if not spans or requirement.get('gap') or requirement.get('answer_style'):
        return [], spans
    scoped_effects = set(requirement.get('effect_ids', ())) | set(requirement.get('product_effect_ids', ()))
    settled = [{'source': span['source'], 'kind': kind, 'outcome': 'satisfied',
                'support_refs': refs, 'reason': '宿主核对原文及同回执的实际交付。'}
               for span, kind, refs in _operation_spans(spans, identities, claims,
                   [effect for effect in effects if effect['id'] in selected & scoped_effects])
               if set(refs) <= selected]
    covered = {(c['source']['start'], c['source']['end']) for c in settled}
    if len(covered) < len(settled):
        return [], spans  # No arbitrary winner for multiple matching operations.
    spans = [s for s in spans if (s['source']['start'], s['source']['end']) not in covered]
    if not spans or not identities:
        return settled, spans
    rows = catalogue(claims)
    by_id = {claim['id']: claim for claim in claims}
    datasets = sorted(identities, key=len, reverse=True)
    metrics = sorted({m for row in rows for m in row['metrics']}, key=len, reverse=True)
    subject = '|'.join(re.escape(n) for n in datasets)
    # A literal requested column can be syntactically unambiguous even
    # when no product for it exists. Recognizing that missing obligation
    # grants neither a column nor a value; candidates still need the exact
    # current source/metric/quantity proof below. Do not send this omission
    # to review merely because the available row-count product lacks metrics.
    known_metrics = '|'.join(re.escape(n) for n in metrics)
    metric = '(?:' + (known_metrics+'|' if known_metrics else '') + r'[A-Za-z_][A-Za-z0-9_]*)'
    quantity = {q: '|'.join(re.escape(word) for word in words)
                for q, words in QUANTITY_WORDS.items()
                if q in {'rows', 'sum', 'mean', 'std', 'min', 'max'}}
    patterns = {q: re.compile(
        r'\s*(?:当前|本次)?\s*(?:数据集\s*)?(?:(?P<dataset>' + subject + r')\s*(?:的)?\s*)?'
        + (r'(?P<metric>' + metric + r')\s*(?:的)?\s*' if q != 'rows' else '')
        + r'(?:真实|实际)?(?:' + words + r')\s*', re.I) for q, words in quantity.items()}
    unresolved = []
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
        recognized = False
        for item in re.split(r'\s*(?:和|及|、|与|\band\b)\s*', command[1]):
            parsed = [(q, p.fullmatch(item)) for q, p in patterns.items() if p.fullmatch(item)]
            recognized = len(parsed) == 1
            if not recognized:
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
            unresolved.append(dict(span, kind='result') if recognized else span)
            continue
        settled.append({'source': span['source'], 'kind': 'result', 'outcome': 'satisfied',
                        'support_refs': list(dict.fromkeys(support)),
                        'reason': '宿主以原文、当前来源及正式选定的实际产品核定机械交付。'})
    mixed, unresolved = _settle_mixed_results(unresolved, identities, rows, by_id, selected)
    return sorted(settled + mixed, key=lambda check: check['source']['start']), unresolved
