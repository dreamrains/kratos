"""Render accepted nodes in place and locate them in the single public body."""
from decimal import Decimal
from copy import deepcopy
from html import escape
import json
from urllib.parse import quote
from contextvars import ContextVar
from contextlib import contextmanager

from .contracts import ContractError, digest, encode
from .native import method_members

STATUS_LABELS = {"partial":"部分完成", "not_computed":"未计算", "evidence_insufficient":"证据不足",
                 "needs_confirmation":"需要业务口径确认", "failed":"未完成"}

_presentation = ContextVar('answer_presentation_text', default=None)


def _presentation_key(owner, path, role):
    return encode([owner, list(path), role])


@contextmanager
def _presenting(owner, *, labels=None, collect=None, identity='', detail_paths=None, shown_details=None,
                include_execution_data=True, method_members=None):
    slot_prefix=('ps_'+digest(encode(identity)).removeprefix('sha256:')[:16]+digest(encode(owner)).removeprefix('sha256:')[:16]) if collect is not None else None
    method_members = ((_presentation.get() or {}).get('method_members', {})
                      if method_members is None else method_members)
    token = _presentation.set({'owner':owner, 'labels':labels or {}, 'collect':collect, 'slot_prefix':slot_prefix,
                              'detail_paths':detail_paths,'shown_details':shown_details,
                              'include_execution_data':include_execution_data,'product_digests':{},'method_members':method_members})
    try:
        yield
    finally:
        _presentation.reset(token)


def _present(path, original, role='caption', *, open_default=False, fallback='', source_binding=None):
    """One host-owned text position. Values and source field names bypass it."""
    current = _presentation.get()
    if current is None:
        return fallback if open_default else original
    path = path.split('.') if isinstance(path, str) else list(path)
    if current['collect'] is not None:
        slot = current['slot_prefix']+digest(encode([path,role])).removeprefix('sha256:')[:16]
        row = {'slot':slot, 'owner':current['owner'], 'path':path,
               'original_text':original, 'role':role}
        if open_default:
            row.update(open_default=True, fallback_text=fallback)
        if source_binding is not None:
            row.update(readonly=True,source_binding=deepcopy(source_binding))
        previous = current['collect'].setdefault(slot, row)
        if previous != row:
            raise ContractError('presentation_position', '同一事实文字位置的原文字不一致。')
    chosen = (current['labels'].get(_presentation_key(current['owner'], path, role),
                                  fallback if open_default else original)
              if current['labels'] else fallback if open_default else original)
    return fallback if source_binding is not None and chosen!=original else chosen


def _execution_data(product,path,value):
    """Offer actual execution data to the once reviewer, never to an author."""
    current=_presentation.get()
    if current is not None and current['collect'] is not None and not current['include_execution_data']:
        return '|'  # Slot discovery exposes no mutable execution-data position.
    effect=product.get('action')=='run_python'
    basis=product if effect else product['basis_refs'][0]
    original=encode(value)
    if current is None:
        product_sha=digest(encode(product))
    else:
        hashes=current['product_digests']
        if product['id'] not in hashes:hashes[product['id']]=digest(encode(product))
        product_sha=hashes[product['id']]
    binding={'product_kind':'effect' if effect else 'claim','product_ref':product['id'],
        'receipt_id':basis['receipt_id'],'result_sha256':basis['result_sha256'],
        'product_sha256':product_sha,'path':list(path),'content_sha256':digest(original)}
    shown=_present(path,original,'execution_data',open_default=True,source_binding=binding)
    if shown:_displayed_detail(path,value)
    return _cell(shown) if shown else ''


def compact_presentation_slots(rows):
    """Share positions without repeating each frozen owner or opaque prefix."""
    owners, positions, groups = [], [], []
    owner_index, position_index = {}, {}
    for row in rows:
        prefix, owner_key, position_key = (row['slot'][3:19],row['slot'][19:35],row['slot'][35:51])
        owner = dict(key=owner_key,owner=row['owner'])
        position = dict(key=position_key,**{k:v for k,v in row.items() if k not in {'slot','owner'}})
        for value, table, indexes in ((owner,owners,owner_index),(position,positions,position_index)):
            identity=encode(value)
            if identity not in indexes:
                indexes[identity]=len(table)
                table.append(deepcopy(value))
        oi,pi=owner_index[encode(owner)],position_index[encode(position)]
        if not groups or groups[-1][:2]!=[prefix,oi]:groups.append([prefix,oi,[]])
        groups[-1][2].append(pi)
    shared_groups=[]
    for prefix,owner,indices in groups:
        if shared_groups and shared_groups[-1][0]==prefix and shared_groups[-1][2]==indices:
            shared_groups[-1][1].append(owner)
        else:shared_groups.append([prefix,[owner],indices])
    texts,roles=[],[]
    for row in positions:
        for key,table in (('original_text',texts),('role',roles)):
            if row[key] not in table:table.append(row[key])
            row[key]=table.index(row[key])
    fields=['key','path','original_text','role']
    return {'owners':owners,'position_fields':fields,
        'positions':[[row[field] for field in fields]+[{k:v for k,v in row.items() if k not in fields}]
            for row in positions], 'texts':texts,'roles':roles,'groups':shared_groups}


def expand_presentation_slots(view):
    """Read the one current model catalogue, retaining exact position order."""
    table=view.get('presentation_slots')
    if table is None:return []
    owners=table['owners']
    positions=[dict(zip(table['position_fields'],row[:-1]),**row[-1]) for row in table['positions']]
    for position in positions:
        position['original_text']=table['texts'][position['original_text']]
        position['role']=table['roles'][position['role']]
    result=[]
    for prefix,owner_indices,indices in table['groups']:
        for owner_index in owner_indices:
            owner=owners[owner_index]
            for index in indices:
                position=positions[index]
                result.append({'slot':'ps_'+prefix+owner['key']+position['key'],
                    'owner':deepcopy(owner['owner']),**{k:deepcopy(v) for k,v in position.items() if k!='key'}})
    return result


def _python_input_details(product):
    effect=product.get('action')=='run_python'
    views=(product['details'] if effect else product['target'])['input_views']
    prefix=['details' if effect else 'target','input_views']
    pieces=[]
    for name,view in views.items():
        for key in ('fields','rows','row_scopes'):
            path=[*prefix,name,key]
            if not _detail_allowed(path):continue
            shown=_execution_data(product,path,{name:{key:view[key]}})
            if shown:pieces.append(shown)
    return '\n\n'.join(pieces)


def _heading(path, original):
    return _present(path, original, 'column_label')


def presentation_slots(host, products, *, identity, product_detail_paths=None, reference_members=(),
                       include_execution_data=True, method_members=None):
    """Offer positions for every admitted product, before optional selection."""
    method_cache = {} if method_members is None else method_members
    slots = {}
    available = {kind:{row['id']:row for row in host.get(name, ())}
        for kind,name in (('claim','claims'),('artifact','artifacts'),('effect','effects'))}
    for selection in products.values():
        kind,ref = selection['kind'],selection['ref']
        product = available[kind][ref]
        with _presenting({'kind':kind,'ref':ref}, collect=slots, identity=identity, method_members=method_cache,
                detail_paths=product_detail_paths.get(ref, []) if product_detail_paths is not None else None,
                include_execution_data=include_execution_data):
            if kind == 'claim':
                claim_text(product, context=host['claims'])
                if type(product['value']) in (int,float,type(None)):
                    # Shared scalar rows render their scope when the group is
                    # flushed, outside claim_text. Offer those same positions.
                    _scope_caption(product,host['claims'])
                if product.get('target', {}).get('tool') == 'compare_periods':
                    _present(['scope','rows'], '记录数：')
                    _present(['scope','time_scope'], '共同比较窗口（适用于：', 'heading')
                    _present(['value','change_pct'], '变化率分母为前期值的绝对值；零分母或不可计算的量显示未知。', 'limitation')
                if product.get('limitations') or product['unit'] is None and product['scope'].get('dataset'):
                    _present(['limitations'], '共同限制（适用于：', 'heading')
                if product['scope'].get('dataset') and (product['unit'] is None
                        or product.get('target',{}).get('tool') in {'compare_periods','preview_data','curve_fitting'}):
                    _present(['unit'], '未声明的单位保持未知。', 'limitation')
                if product.get('target',{}).get('source_scale_declaration'):
                    _present(['target','source_scale_declaration'], '按原问声明尺度呈现，保留原值；源单位未独立核定。', 'limitation')
                    _present(['value'], '原值 ')
                if (product.get('target',{}).get('tool') in {'describe_dataset','compare_periods','curve_fitting'}
                        and type(product['value']) in (int,float,type(None))):
                    _present(['label'], '指标', 'column_label')
                    _present(['value'], '已核值与单位', 'column_label')
                _limitations(product)
            elif kind == 'artifact':
                artifact_text(product)
            else:
                effect_text(product)
    for ref in dict.fromkeys(member['claim_id'] for member in reference_members):
        claim=available['claim'].get(ref)
        if claim is None:continue
        with _presenting({'kind':'claim','ref':ref}, collect=slots, identity=identity, method_members=method_cache,
                detail_paths=product_detail_paths.get(ref,[]) if product_detail_paths is not None else None,
                include_execution_data=include_execution_data):
            for portion in ('common','specific'):
                reference_context_text(claim,[member for member in reference_members if member['claim_id']==ref],portion=portion)
    for requirement in host.get('requirements', ()):
        if requirement.get('withdrawn'):
            continue
        with _presenting({'requirement_id':requirement['id']}, collect=slots, identity=identity, method_members=method_cache):
            for status,label in STATUS_LABELS.items():
                _present(['status',status], label, 'status_text')
            _public_gap_details(requirement, 'partial', {'knowledge','interpretation','limitation','conditional_action'}, ['unassessed'])
            _present(['gap'], '该需求仍有未完成或未核的交付', 'limitation')
            _present(['source_request'], '原请求')
            _present(['audit_status','unavailable'], '本轮发布前语义审核不可用，待审开放文字未发布', 'limitation')
            _present(['gap_context','publication_product_invalidated'], '提交前部分产物失效，相关结果与解释未完成', 'limitation')
    active_businesses = {row.get('business_context',{}).get('owner_id') for row in host.get('requirements', ()) if not row.get('withdrawn')}
    for candidate in host.get('hypotheses', ()):
        if candidate['business_requirement_id'] not in active_businesses:
            continue
        with _presenting({'kind':'hypothesis','ref':candidate['part_id']},collect=slots,identity=identity, method_members=method_cache):
            for relation in ('supported','refuted','contested','unresolved','unassessed'):
                hypothesis_text(candidate, {'disposition':'accept','relation':relation})
    return list(slots.values())


def _detail_allowed(path):
    current=_presentation.get()
    paths=current.get('detail_paths') if current else None
    return paths is None or list(path) in paths


def _displayed_detail(path,value):
    """Record a value as it is emitted, separately from permission checks."""
    current=_presentation.get()
    shown=current.get('shown_details') if current else None
    if shown is not None and list(path) not in shown:shown.append(list(path))
    return value


def product_label(claim, *, allowed_paths=None):
    curve=claim.get('target',{}).get('curve_observation')
    if curve is not None and curve['label_fields'] and allowed_paths is not None and ['label'] not in allowed_paths:
        return '观测值'
    return claim['label']


def _display_label(claim):
    current=_presentation.get()
    value=product_label(claim,allowed_paths=current.get('detail_paths') if current else None)
    return _displayed_detail(['label'],value) if value==claim['label'] and _detail_allowed(['label']) else value


def _limitation_visible(claim,index):
    curve=claim.get('target',{}).get('curve_observation')
    return not (curve is not None and index==curve['range_limitation_index']
        and not _detail_allowed(['target','curve_observation','observed_x_range']))


def _limitations(claim):
    positions = claim.get('_limitation_positions', range(len(claim['limitations'])))
    notes=[]
    for index,note in zip(positions,claim['limitations']):
        if not _limitation_visible(claim,index):continue
        curve=claim.get('target',{}).get('curve_observation')
        resample=note==_resample_exclusion_note(claim)
        if resample and not _detail_allowed(['target','resample_audit','excluded_rows']):
            note='部分日期记录已排除，原请求范围未完整覆盖；具体数量尚未获准公开。'
        displayed=_present(['limitations',index],note,'limitation')
        if curve is not None and index==curve['range_limitation_index'] and displayed==note:
            _displayed_detail(['target','curve_observation','observed_x_range'],curve['observed_x_range'])
        if resample and displayed==_resample_exclusion_note(claim):
            _displayed_detail(['target','resample_audit','excluded_rows'],claim['target']['resample_audit']['excluded_rows'])
        notes.append(displayed)
    return notes


def _resample_exclusion_note(claim):
    audit=claim.get('target',{}).get('resample_audit')
    return (f"{audit['excluded_rows']} 条日期缺失或无法解析的记录已排除，原请求范围未完整覆盖。"
        if audit is not None and audit['excluded_rows'] else None)


def _unit_unknown():
    return _present(['unit'], '单位未知', 'status_text')


def verified_limit_text(item, *, path=('verified_limits',)):
    """One typed, host-verified limitation in products and final answers."""
    if item['kind'] == 'dataset_absence':
        return _cell(_present([*path,'dataset'], '所查询数据集 '))+_cell(item['dataset'])+_cell(_present([*path,'kind'], ' 当前不存在；未产生计算结果', 'limitation'))
    if item['kind'] == 'dataset_presence':
        return _cell(_present([*path,'dataset'], '所查询数据集 '))+_cell(item['dataset'])+_cell(_present([*path,'kind'], ' 当前存在；存在性不代表已取得本次分析结果', 'limitation'))
    if item["kind"] == "source_unit":
        label={"unit_mixed":"混合源单位，未执行换汇，金额不可相加比较","unit_missing":"有效度量观测存在缺失或非文本源单位","unit_unverified":"原源单位范围尚未核定"}[item["code"]]
        return _cell(item['dataset'])+' / '+_cell(item['metric'])+'：'+_cell(_present([*path,'code'], label, 'limitation'))+('（'+', '.join(_cell(u) for u in item['units'])+'）' if item['units'] else '')
    return ((_cell(_present([*path,'claim'],'候选解释：','heading'))+_cell(item['claim']) if item['claim'] else _cell(_present([*path,'hypothesis_id'],'假设 ','heading'))+_cell(item['hypothesis_id']))
            +_cell(_present([*path,'kind'],'；未决；缺少可核当前原测量关系。','limitation')))


def _public_gap_details(requirement, status, missing_purposes, coverage_gaps):
    """Project typed missing work, never turn a reject reason into public prose."""
    kinds={"measurement":"测量结果","comparison":"对照结果","table":"结果表","chart":"图表",
           "forecast":"实际预测序列","hypothesis":"假设检验","artifact":"产物","operation":"操作"}
    quantities={"sum":"合计","mean":"均值","rows":"记录数","calendar_days":"含首尾天数",
                "difference":"差值","relative_change":"相对变化","value":"值"}
    details=[]
    context=requirement.get("gap_context",{})
    if context.get("code") == "historical_reference_unresolved":
        details.append(_cell(_present(['gap_context','code'], '历史业务义务尚无本轮已核交付', 'limitation')))
    elif context:
        labels={"source_version_changed":"来源版本已变化：","dataset_missing":"当前会话缺少数据集：","source_replacement_pending":"新版来源尚未成功加载核验：","execution_failed":"本次执行未完成，诊断保留在审核记录：","source_trust_unavailable":"存在来源尚不能核验的产物："}
        details.append(_cell(_present(['gap_context','code'], labels[context['code']], 'limitation'))+', '.join(_cell(n) for n in context['datasets']))
        if context.get('next_step') == 'upload_dataset':
            details.append(_cell(_present(['gap_context','next_step'], '下一步：请上传 ')) + _cell(context['datasets'][0]))
    details.extend(verified_limit_text(item,path=('verified_limits',index)) for index,item in enumerate(requirement.get('verified_limits',[])))
    for claim in requirement.get('undelivered_claims', ()):
        target = claim.get('target', {})
        scope = target.get('business_product', {})
        quantity = quantities.get(scope.get('quantity'))
        label = ' / '.join([*scope.get('metrics', []), quantity]) if quantity else claim['label']
        details.append(_cell(_present(['claim_ids'], '尚未展示的已核结果：')) + _cell(label))
    _present(['claim_ids'], '尚未展示的已核结果：')
    details.extend(_cell(_present(['uncovered_request_spans'], '尚未交付的原问片段「'))+_cell(span)+'」'
                   for span in dict.fromkeys(requirement.get('reviewed_missing_spans', [])) if len(span) <= 512)
    _present(['uncovered_request_spans'], '尚未交付的原问片段「')
    for d in requirement.get("pending_deliveries",[]):
        path = ['pending_deliveries',d['id']]
        quantity = (_present([*path,'quantity'], quantities[d['quantity']], 'heading') if d['quantity'] in quantities else d['quantity'])
        scope=' / '.join([*d['datasets'],*d['metrics'],*d['hypothesis_ids'], *([quantity] if quantity else [])])
        if d.get('measurement_unverified'):
            scope += ' / '+_present([*path,'measurement_unverified'],'测量描述待核','status_text')
        if d.get('day'):
            scope += ' / '+_present([*path,'day'],'仅 ') + d['day']
        elif d.get('restriction_unverified'):
            scope += ' / '+_present([*path,'restriction_unverified'],'原问限定范围待核','status_text')
            if restriction := d.get('restriction_text'):
                scope += '「' + restriction[:512] + '」'
        details.append(_cell(_present([*path,'kind'], kinds.get(d['kind'],'必要交付'), 'heading'))+('（'+_cell(scope)+'）' if scope else '')+'：'+_cell(_present(['status',d['status']], STATUS_LABELS[d['status']], 'status_text')))
    purposes={"knowledge":"知识说明未核","interpretation":"方法与结果解释未核",
              "limitation":"限制说明未核","conditional_action":"条件性建议未核"}
    details.extend(_cell(_present(['open_purposes',p], purposes[p], 'limitation')) for p in sorted(missing_purposes))
    if coverage_gaps and not missing_purposes:details.append(_cell(_present(['coverage_gaps'], '原请求仍有未完成或未核的交付', 'limitation')))
    _present(['coverage_gaps'], '原请求仍有未完成或未核的交付', 'limitation')
    if not details:details.append(_cell(_present(['gap'], '该需求仍有未完成或未核的交付', 'limitation')))
    return details


def _cell(value):
    """Escape a canonical value for Markdown without changing its precision."""
    current=_presentation.get()
    if current is not None and current['collect'] is not None:
        if value is None:return _present(['value','unknown'], '未知', 'status_text')
        return value if isinstance(value,str) else '|'
    text = _present(['value','unknown'], '未知', 'status_text') if value is None else value if isinstance(value, str) else encode(value)
    text = escape(text, quote=True).replace("\\", "\\\\")
    for char in "|`*_[]":
        text = text.replace(char, "\\" + char)
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "&#10;")


def _table(columns, rows):
    current = _presentation.get()
    if current is not None and current['collect'] is not None:
        # Follow the same lazy rows so their heading/readonly positions stay
        # visible. Fact cell escaping and Markdown assembly belong to rendering.
        unknown = False
        for value in columns:
            if value is None and not unknown:
                _present(['value','unknown'], '未知', 'status_text')
                unknown = True
        for row in rows:
            for value in row:
                if value is None and not unknown:
                    _present(['value','unknown'], '未知', 'status_text')
                    unknown = True
        return '|'
    lines = ["| " + " | ".join(_cell(c) for c in columns) + " |",
             "| " + " | ".join("---" for _ in columns) + " |"]
    lines.extend("| " + " | ".join(_cell(v) for v in row) + " |" for row in rows)
    return "\n".join(lines)


def _context_value(claim, context, path):
    # Context may supply only a scalar from the very same verified receipt,
    # version and structured result. Never borrow a nearby dataset or run.
    bindings = [{k: v for k, v in b.items() if k != "result_path"}
                for b in claim["basis_refs"]]
    values = []
    for other in context:
        for basis in other.get("basis_refs", []):
            if (basis.get("result_path") == path and
                    {k: v for k, v in basis.items() if k != "result_path"} in bindings):
                values.append(other["value"])
    return values[0] if values and all(v == values[0] for v in values) else None


def _period_heading(claim, context, *, dates_only=False):
    # time_scope is host-generated structured JSON, not answer prose.
    try:
        scope = json.loads(claim["scope"]["time_scope"])
    except (ValueError, TypeError):
        scope = {}
    if dates_only and (not isinstance(scope, dict) or set(scope) != {"period_a", "period_b"}
            or any(not isinstance(v, list) or len(v) != 2
                   or any(item is not None and not isinstance(item, str) for item in v)
                   for v in scope.values())):
        return None
    parts = []
    for key, label in (("period_a", "前期"), ("period_b", "后期")):
        label = _cell(_present(['scope','time_scope',key], label, 'heading'))
        dates = scope.get(key) if isinstance(scope, dict) else None
        period = "—".join(_cell(v) for v in dates) if isinstance(dates, list) and len(dates) == 2 else _cell(_present(['scope','time_scope',key], '日期未知', 'status_text'))
        if dates_only:
            parts.append(label + "：" + period)
            continue
        days = _context_value(claim, context, [key, "day_count"])
        rows = _context_value(claim, context, [key, "rows"])
        parts.append(label + "：" + period + "（" + _cell(days) + _cell(_present(['scope','time_scope',key,'day_count'], '天')) + "；" + _cell(rows) + _cell(_present(['scope','time_scope',key,'rows'], '条')) + "）")
    return "；".join(parts)


def _business_table(claim, context, *, shared_comparison_scope=False):
    target = claim.get("target", {})
    product = target.get("business_product", {})
    if product.get("kind") != "table":
        return None
    params = product["parameters"]
    value = claim["value"]
    if target["tool"] == "top_n":
        output = params.get("topn_output")
        if output == "records" and isinstance(value, list):
            columns = list(params["topn_columns"])
            for row in value:
                columns.extend(k for k in row if k not in columns)
            heading = _cell(_present(['value','heading'], '实际排序记录', 'heading'))
            shown = heading + "\n\n" + _table(columns, ([row.get(k) for k in columns] for row in value))
            if not value:
                shown += '\n\n' + _cell(_present(['value'], '当前排行范围无返回记录。', 'status_text'))
            return shown
        if output == "observation" and isinstance(value, dict):
            return _table([_heading(['value','source_rows'], '源表记录数'), _heading(['value','returned_rows'], '实际返回记录数')], [[value.get("source_rows"), value.get("returned_rows")]])
    if target["tool"] == "distribution_analysis" and isinstance(value, dict):
        # The native distribution table is a verified per-column result.
        # Keep its existing numbers, unknowns and inference boundaries intact.
        observation = value["observation"]
        quantiles = value["quantiles"]
        normality = value["normality_test"]
        conclusion = _present(['value','normality_test','conclusion'], {"not_rejected": "未拒绝正态性", "rejected": "拒绝正态性"}.get(normality["conclusion"], "未知"), 'status_text')
        parts = [_cell(_display_label(claim)),
                 _table([_heading(['value',key], label) for key,label in [('count','有效观测数'),('mean','均值'),('std','总体标准差'),('skewness','偏度'),('kurtosis','峰度')]],
                        [[value[k] for k in ("count", "mean", "std", "skewness", "kurtosis")]]),
                 _table([_heading(['value','quantiles','min'], '最小值'), '25%'+_heading(['value','quantiles','25%'], '分位数'), _heading(['value','quantiles','50%'], '中位数'), '75%'+_heading(['value','quantiles','75%'], '分位数'), _heading(['value','quantiles','max'], '最大值')],
                        [[quantiles[k] for k in ("min", "25%", "50%", "75%", "max")]]),
                 _present(['value','quantiles','method'], '分位数：线性插值。', 'limitation'),
                 _table([_heading(['value','observation',key], label) for key,label in [('source_rows','原始记录数'),('count','有效观测数'),('missing_count','缺失数'),('excluded_nonfinite','非有限值排除数')]],
                        [[observation[k] for k in ("source_rows", "count", "missing_count", "excluded_nonfinite")]]),
                 _table([_heading(['value','normality_test',key], label) for key,label in [('method','正态检验'),('p_value','p值'),('conclusion','判断'),('reason','不可计算原因')]],
                        [["Shapiro–Wilk", normality["p_value"], conclusion, normality["reason"] or "—"]])]
        return "\n\n".join(parts)
    if target["tool"] != "compare_periods":
        return None
    output = params.get("comparison_output")
    heading = _period_heading(claim, context)
    if output == "observation" and isinstance(value, dict):
        labels = {"source_rows":"原始记录数", "valid_date_rows":"有效日期记录数",
                  "date_excluded_rows":"日期排除记录数", "missing_date":"日期缺失记录数",
                  "invalid_date":"坏日期记录数", "outside_windows_rows":"两期之外记录数",
                  "period_a_rows":"前期记录数", "period_b_rows":"后期记录数"}
        return heading + '\n\n' + _table([_heading(['value'], '日期范围审计'), _heading(['value','rows'], '记录数')], [[_present(['value',k], labels[k], 'heading') if k in labels else k, v] for k,v in value.items()])
    if output != "comparison":
        return None
    from .source_units import comparison_leaf_unit
    dimensions = params["comparison_dimensions"]
    grouped = isinstance(value, list)
    entries = value if grouped else [{"dimension_values":{}, **value}]
    parts = ([_cell(_present(['scope','rows'], '记录数：')) + _cell(_present(['scope','time_scope','period_a'], '前期', 'heading')) + _cell(_context_value(claim, context, ['period_a','rows']))
              + _cell(_present(['scope','time_scope','period_a','rows'], '条')) + '；' + _cell(_present(['scope','time_scope','period_b'], '后期', 'heading')) + _cell(_context_value(claim, context, ['period_b','rows'])) + _cell(_present(['scope','time_scope','period_b','rows'], '条'))]
             if shared_comparison_scope else
              [heading, _cell(_present(['value','change_pct'], '变化率分母为前期值的绝对值；零分母或不可计算的量显示未知。', 'limitation'))])
    for metric in product["metrics"]:
        items = [(index,row.get('dimension_values',{}),row[metric]) for index,row in enumerate(entries) if metric in row]
        if not items:
            continue
        a, b = ("a", "b") if grouped else ("period_a", "period_b")
        is_sum = all(item['aggregation']['operator']=='sum' for _,_,item in items)
        columns = list(dimensions) + [_heading(['value',metric,key], label) for key,label in
            [(a,'前期合计' if is_sum else '前期值'),(b,'后期合计' if is_sum else '后期值'),
             ('diff','差值'),('change_pct','变化率'),('effective_rows_a','前期有效数'),('effective_rows_b','后期有效数')]]
        daily = any('daily_avg_a' in item for _,_,item in items)
        if daily:
            columns += [_heading(['value',metric,key], label) for key,label in [('daily_avg_a','前期日均'),('daily_avg_b','后期日均'),('daily_avg_diff','日均差值'),('daily_avg_change_pct','日均变化率')]]
        fold_daily = daily and all(_context_value(claim, context, [key,'day_count']) == 1
                                    for key in ('period_a','period_b'))
        if fold_daily: columns = columns[:-4]
        rows, audit_rows, operand_rows, notes, daily_rows = [], [], [], [], []
        for original_index,groups,item in items:
            group = [groups.get(d) for d in dimensions]
            exact = item["exact_aggregates"]
            def percentage(field):
                value = item.get(field)
                return (_present(['value',metric,field], '未知', 'status_text') if value is None else
                        str(value) + ("%" if comparison_leaf_unit(claim, [metric, field]) == "percent" else ""))
            observation = item["observation"]
            row = group + [exact.get(a), exact.get(b), exact.get("diff"), percentage("change_pct"), observation[a].get("effective_rows"), observation[b].get("effective_rows")]
            if daily:
                daily_values = [item.get("daily_avg_a"), item.get("daily_avg_b"), item.get("daily_avg_diff"), percentage("daily_avg_change_pct")]
                if fold_daily: daily_rows.append(group + daily_values)
                else: row += daily_values
            rows.append(row)
            for key, label in ((a, "前期"), (b, "后期")):
                label = _present(['value',metric,'observation',key], label, 'heading')
                audit = observation[key]
                audits = [(_present(['value',metric,'observation',key], '指标'), audit)] if "operands" not in audit else [(_present(['value',metric,'observation',key], '共同有效范围'), audit)] + [(name, sub) for name, sub in audit["operands"].items()]
                for name, sub in audits:
                    audit_rows.append(group + [label, name] + [sub.get(k) for k in ("source_rows", "effective_rows", "excluded_rows", "missing_value", "nonfinite_value")])
                sums = item["aggregation"].get("operand_sums", {}).get(key)
                if sums is not None:
                    operand_rows.append(group + [label, sums.get("numerator"), sums.get("denominator")])
            original_path = ['value',original_index,metric] if grouped else ['value',metric]
            notes.extend(([*original_path,'completion_gaps',index],note) for index,note in enumerate(item.get('completion_gaps', ())))
            if item.get("percentage_limitation"):
                notes.append(([*original_path,'percentage_limitation'],item['percentage_limitation']))
        parts += [_cell(metric) + _cell(_present(['value',metric,'aggregation'], '（求和）' if is_sum else '（窗口比率）')), _table(columns, rows)]
        detail = [_table(list(dimensions) + [_heading(['value',metric,'observation',key], label) for key,label in [('period','时段'),('scope','观测范围'),('source_rows','原始数'),('effective_rows','有效数'),('excluded_rows','排除数'),('missing_value','缺失数'),('nonfinite_value','非有限数')]], audit_rows)]
        if daily_rows:
            detail.append(_table(list(dimensions) + [_heading(['value',metric,key], label) for key,label in [('daily_avg_a','前期日均'),('daily_avg_b','后期日均'),('daily_avg_diff','日均差值'),('daily_avg_change_pct','日均变化率')]], daily_rows))
        parts.append('<details><summary>' + escape(_present(['value',metric,'observation'], '观测与日均详情')) + '</summary>\n\n' + '\n\n'.join(detail) + '\n\n</details>')
        if operand_rows:
            formula = params["comparison_formulas"][metric]
            path=['target','business_product','parameters','comparison_formulas',metric]
            parts += [_cell(_present(path,'窗口比率：'))+_cell(formula['numerator'])+_cell(_present([*path,'numerator'],' 合计 '))+'÷ '+_cell(formula['denominator'])+_cell(_present([*path,'denominator'],' 合计；不累计逐行比率。','limitation')),
                      _table(list(dimensions)+[_heading(['value',metric,'aggregation',key],label) for key,label in [('period','时段'),('numerator','分子合计'),('denominator','分母合计')]],operand_rows)]
        parts.extend(dict.fromkeys(_cell(_present(path,note,'limitation')) for path,note in notes))
    return "\n\n".join(parts)


def _curve_display_scale(claim):
    reviewed = claim.get('target', {}).get('_reviewed_source_scale')
    if reviewed is not None:
        return reviewed['scale'] if reviewed['scale'] in {'fraction', 'percentage_points'} else None
    display=claim.get('target',{}).get('curve_display',{})
    scale=display.get('value_scale') if display.get('basis') in {'execution_parameters','plan_declaration'} else None
    source=claim.get('target',{}).get('source_unit_proof',{})
    verified=display.get('source_unit_verified') is True or (source.get('verified') is True
        and claim.get('unit')=={'fraction':'proportion','percentage_points':'percent'}.get(scale))
    return scale if verified else None


def _curve_declared_note(claim):
    if claim.get('target', {}).get('source_scale_declaration'):
        return (_cell(_present(['target','source_scale_declaration'], '按原问声明尺度呈现，保留原值；源单位未独立核定。', 'limitation'))
            if claim['target'].get('_reviewed_source_scale') else '')
    display=claim.get('target',{}).get('curve_display',{})
    if (_curve_display_scale(claim) is not None or display.get('source_unit_verified') is not False
            or display.get('basis') not in {'execution_parameters','plan_declaration'}):return ''
    scale=display.get('value_scale')
    if scale not in {'fraction','percentage_points'}:return ''
    path=claim['basis_refs'][0]['result_path'];value=claim['value']
    values=[row['y'] for row in value] if path==['points'] and isinstance(value,list) else (
        [value] if len(path)==3 and path[0]=='points' and path[-1]=='y' else [])
    return (_cell(_present(['target','curve_display'], '按参数假设的呈现示例（非观测源单位，原值和单位未知保持）：', 'limitation'))+
        '；'.join(_declared_curve_number(v,scale) for v in values)) if values else ''


def _declared_curve_number(value, scale):
    current=_presentation.get()
    if current is not None and current['collect'] is not None:
        return _present(['value'], '原值 ', 'caption')
    multiplier=100 if scale=="fraction" else 1
    shown=format(Decimal(str(value))*multiplier,"f")
    if "." in shown:shown=shown.rstrip("0").rstrip(".")
    return shown+'%（'+_present(['value'], '原值 ', 'caption')+str(value)+'）'


def _shown_claim_value(claim, *, for_table=False):
    source_unit = claim.get("target", {}).get("source_unit_proof", {})
    literal_unit = source_unit.get("render_as_source_label", False)
    label = (lambda value: str(value)) if for_table else _cell
    value, unit = claim["value"], claim["unit"]
    if value is None:
        shown = label(_present(['value'], '未知', 'status_text'))
    elif literal_unit:
        shown = label(value)
    elif (_presentation.get() is not None and _presentation.get()['collect'] is not None
            and unit!='hypothesis_status'):
        shown='|'
    elif type(value) in {int,float} and unit == "proportion":
        shown = format(Decimal(str(value))*100,"f")
        if "." in shown:
            shown = shown.rstrip("0").rstrip(".")
        shown += "%"
    elif unit == "hypothesis_status":
        shown = _present(['value'], {"supported":"受当前结构化测量支持","refuted":"被当前结构化测量反驳","contested":"支持与反证冲突未决"}[value], 'status_text')
    elif unit == "percent":
        shown = str(value) + "%" if value is not None else "未知"
    elif isinstance(value,str):
        shown = value
    else:
        shown = encode(value)
    catalog=claim.get("target",{}).get("tool")=="list_data" and claim["scope"]["dataset"] is None
    if catalog and not value:
        shown=(_present(['value'],'该授权可见范围内为空','status_text')+'（0'+_present(['value','count'],'个对象')+'）' if isinstance(value,dict) else _present(['value'],'该授权可见范围内无变换记录','status_text')+'（0'+_present(['value','count'],'条')+'）')
    file=claim.get("target",{}).get("tool") in {"read_file","list_files"} and claim["scope"]["dataset"] is None
    if file and not value:shown=(_present(['value'],'该页文件原文为空','status_text')+'（0'+_present(['value','count'],'字符')+'）' if isinstance(value,str) else _present(['value'],'该次授权文件枚举为空','status_text')+'（0'+_present(['value','count'],'条')+'）'+_present(['scope'],'；不代表不可见范围为空','limitation'))
    skills=claim.get("target",{}).get("tool")=="list_skills" and claim["scope"]["dataset"] is None
    if skills and not value:shown=_present(['value'],'当前宿主Skills目录为空','status_text')+'（0'+_present(['value','count'],'项')+'）'+_present(['scope'],'；加载状态仅属于本会话','limitation')
    if unit is None and source_unit:
        shown += '（'+_present(['target','source_unit_proof'],'核定源单位：')+label(source_unit['units'][0])+'）'
    elif unit is None and not (catalog or file or skills):
        shown += '（'+label(_unit_unknown())+'）'
    elif unit is not None and (literal_unit or unit not in {"proportion", "percent", "hypothesis_status"}):
        shown += " " + (label(unit) if literal_unit else unit)
    return shown


_CURVE_LABELS = {
    "x": "x（原值）", "y": "观测值（原值）", "n_observed": "有效观测数",
    "n_excluded_zeros": "排除零值数", "n_excluded_invalid": "排除无效值数",
    "n_excluded_immature": "排除未成熟数", "weight_sum": "权重合计",
    "family": "模型族", "formula": "拟合公式", "r_squared": "R²",
    "sse": "残差平方和", "mean_residual": "平均残差", "max_abs_residual": "最大绝对残差",
    "value": "情景值（原值）", "status": "状态", "validation": "验证状态",
    "observed_x_range": "观测x范围", "parameters": "参数",
}


def _structured_tables(value, *, labels=None, fit_vectors=False, path=('value',)):
    """Render every field of an already verified curve product; no row cap."""
    labels = labels or {}
    if isinstance(value, dict):
        if value and all(isinstance(row, dict) and row for row in value.values()):
            columns = list(next(iter(value.values())))
            if all(set(row) == set(columns) and all(not isinstance(cell, (dict, list)) for cell in row.values()) for row in value.values()):
                return _table([_heading([*path,'item'], '条目')] + columns, ([key] + [row[column] for column in columns] for key, row in value.items()))
        scalars = [(k, v) for k, v in value.items() if not isinstance(v, (dict, list))]
        parts = [_table([_heading([*path,'field'], '字段'), _heading([*path,'raw'], '原值')],
            ([_present([*path,k], labels[k], 'heading') if k in labels else k, v] for k, v in scalars))] if scalars else []
        for key, item in value.items():
            if isinstance(item, (dict, list)):
                parts += [_cell(_present([*path,key], labels[key], 'heading') if key in labels else key), _structured_tables(item, labels=labels, fit_vectors=fit_vectors, path=(*path,key))]
        return "\n\n".join(parts) or _present([*path,'empty'], '该结果为空。', 'status_text')
    if not isinstance(value, list):
        return _cell(value)
    if not value:
        return _present([*path,'empty_list'], '该结果为空', 'status_text') + '（0' + _present([*path,'item_unit'], '项') + '）。'
    if all(isinstance(row, dict) for row in value):
        keys = list(dict.fromkeys(k for row in value for k in row))
        columns = [k for k in keys if all(not isinstance(row.get(k), (dict, list)) for row in value)]
        parts = [_table([_heading([*path,k], labels[k]) if k in labels else k for k in columns], ([row[k] if k in row else _present([*path,k],'未提供','status_text') for k in columns] for row in value))] if columns else []
        for number, row in enumerate(value, 1):
            nested = {k: v for k, v in row.items() if k not in columns}
            if not nested:
                continue
            parts.append(_cell(_present([*path,number-1],'第 '))+str(number)+_cell(_present([*path,number-1],' 项','heading'))+('（'+_cell(row['family'])+'）' if 'family' in row else ''))
            paired = {k: nested.pop(k) for k in ("predicted", "residuals") if isinstance(nested.get(k), list)} if fit_vectors else {}
            if paired:
                keys = list(paired)
                parts.append(_table([_heading([*path,number-1,'point_index'], '点序')] + [_heading([*path,number-1,k], {"predicted": "拟合值", "residuals": "残差"}[k]) for k in keys],
                                    ([i + 1] + [paired[k][i] if i < len(paired[k]) else _present([*path,number-1,k],'未提供','status_text') for k in keys] for i in range(max(map(len, paired.values()), default=0)))))
            for key, item in nested.items():
                parts += [_cell(_present([*path,number-1,key], labels[key], 'heading') if key in labels else key), _structured_tables(item, labels=labels, fit_vectors=fit_vectors, path=(*path,number-1,key))]
        return "\n\n".join(parts)
    if all(not isinstance(item, (dict, list)) for item in value):
        return _table([_heading([*path,'index'], '序号'), _heading([*path,'raw'], '原值')], ([i, v] for i, v in enumerate(value, 1)))
    return '\n\n'.join(_cell(_present([*path,i-1],'第 '))+str(i)+_cell(_present([*path,i-1],' 项','heading'))+'\n\n'+_structured_tables(item,labels=labels,fit_vectors=fit_vectors,path=(*path,i-1)) for i,item in enumerate(value,1))


def _observed_date_caption(scope):
    """Return known scope text for the caption's single Markdown escaping pass."""
    if (not isinstance(scope, dict) or set(scope) != {"kind", "columns", "collection_cutoff"}
            or scope["kind"] != "observed_date_columns" or scope["collection_cutoff"] != "unknown"
            or not isinstance(scope["columns"], dict)):
        return None
    parts = []
    shown = lambda value: _present(['scope','time_scope'],'未知','status_text') if value is None else str(value)
    for name, row in scope["columns"].items():
        if (not isinstance(name, str) or not isinstance(row, dict)
                or set(row) != {"min", "max", "non_null_rows", "distinct_values"}
                or any(row[k] is not None and not isinstance(row[k], str) for k in ("min", "max"))
                or any(row[k] is not None and (type(row[k]) is not int or row[k] < 0)
                       for k in ("non_null_rows", "distinct_values"))):
            return None
        path=['scope','time_scope','columns',name]
        parts.append(_present(path,'观测日期列 ') + name + '：' + shown(row['min']) + _present([*path,'max'],' 至 ') + shown(row['max'])
                     + _present([*path,'non_null_rows'],'；有效日期记录：') + shown(row['non_null_rows'])
                     + _present([*path,'distinct_values'],'；不重复日期数：') + shown(row['distinct_values']))
    return '；'.join((parts or [_present(['scope','time_scope','columns'],'日期列观测范围：未提供','status_text')]) + [_present(['scope','time_scope','collection_cutoff'],'采集截止：未知','limitation')])


def _observed_date_details(observed):
    pieces=[]
    if observed is None:
        pieces.append(_cell(_present(['target','observed_date_columns'],'原正式产品未保存可核日期观测详情。','limitation')))
    else:
        current=_presentation.get()
        paths=current.get('detail_paths') if current else None
        columns={name:row for name,row in observed['columns'].items()
            if paths is None or ['target','observed_date_columns','columns',name] in paths}
        projected=dict(observed,columns=columns)
        if columns:
            caption=_observed_date_caption(projected)
            pieces.append(_cell(caption if caption is not None else encode(projected)))
            if caption is not None:
                for name,row in columns.items():_displayed_detail(['target','observed_date_columns','columns',name],row)
        else:
            pieces.append(_cell(_present(['target','observed_date_columns','empty'],
                '本轮无获准公开的日期观测详情。' if observed['columns'] else '原来源没有非空的日期类型观测。','status_text')))
            pieces.append(_cell(_present(['scope','time_scope','collection_cutoff'],'采集截止：未知','limitation')))
        if len(columns)!=len(observed['columns']):
            pieces.append(_cell(_present(['target','observed_date_columns','withheld'],
                '部分日期观测详情未获本轮披露资格，原完整证据保留。','limitation')))
    return '；'.join(pieces)


def _contribution_caption(claim):
    from data_agent.tools.eda import _CONTRIBUTION_PERIOD_ITEMS
    method=claim['target'].get('contribution_method');base=['target','contribution_method']
    pieces=[_cell(_present(['scope'],'来源与口径'))+'：'+_cell(claim['scope']['dataset'])]
    if method is None:
        pieces.append(_cell(_present(base,'原正式产品未保存可核贡献分解方法详情，完整方法依据尚未交付。','limitation')))
        return '\n\n'.join(pieces)
    members=method_members('contribute_decomposition',method,members=(_presentation.get() or {}).get('method_members'))
    brief=[row[:4] for row in members if row[6] and row[0][0]!='periods']
    pieces.append(_method_table(base,brief,'',withheld_text=''))
    for path,label,period,_,_,_,_ in members:
        if path[0]!='periods' or not _detail_allowed([*base,*path]):continue
        actual=[*base,*path];counts=_CONTRIBUTION_PERIOD_ITEMS[1:]
        pieces.append(_cell(_present(actual,label,'heading'))+'：'+'—'.join(_cell(value) for value in period['range']))
        pieces.append(_table([_heading([*actual,key],text) for key,text in counts],[[period[key] for key,_ in counts]]))
        _displayed_detail(actual,period)
    audit=[row[:4] for row in members if not row[6]]
    if any(_detail_allowed([*base,*row[0]]) for row in audit):
        title='源整体审计'
        pieces.append('<details><summary>'+title+'</summary>\n\n'+_method_table(base,audit,'',withheld_text='')+'\n\n</details>')
    pieces.append(_cell(_present([*base,'percentage_denominators'],
        '贡献百分比分母为总变化的绝对值；总体变化百分比分母为前期值的绝对值；实际分母保显示舍入前的原运算值，零分母保持未知。','limitation')))
    if any(not _detail_allowed([*base,*row[0]]) for row in members):
        pieces.append(_cell(_present([*base,'withheld'],
            '部分方法或源整体审计详情未获本轮披露资格，原完整依据保留。','limitation')))
    pieces.append(_cell(_present([*base,'window_role'],
        '以上为本方法实际窗口，不证明采集截止；逐项缺失计数可能重叠，不能相加替代联合排除数。','limitation')))
    return '\n\n'.join(pieces)


def _contribution_value(claim):
    key=claim['basis_refs'][0]['result_path'][0]
    value=claim['value']
    if key in {'total_change','total_change_pct'}:
        return _cell(_display_label(claim))+'：'+_shown_claim_value(claim)
    if key in {'period_a','period_b'}:
        # The caller's relative alias is an execution parameter, not the
        # resolved window. Keep actual values, counts and calendar members.
        names=('range','rows','value','day_count','weekday_count','weekend_count')
        return _cell(_present(['value'], '前期结果' if key=='period_a' else '后期结果','heading'))+'\n\n'+_structured_tables({name:value[name] for name in names})
    if key=='comparability':
        names=('lengths_equal','day_count_a','day_count_b','weekday_ratio_diff','daily_avg_recommended')
        return _structured_tables({name:value[name] for name in names})
    if key=='daily_normalized':
        names=('daily_avg_a','daily_avg_b','daily_change','daily_change_pct')
        return _structured_tables({name:value[name] for name in names})
    if key=='parameters':
        return _cell(_present(['value'],'实际配置见本产品已核方法详情。'))
    if key=='status':
        return _cell(_present(['value'],'实际状态：'))+_cell(value)
    # The exact source adapter has verified the original decomposition and
    # diagnostic result. No parameter/scope object is used as table content.
    if key in {'decomposition','observation'}:return _structured_tables(value)
    return _cell(_present(['value'],'本成员尚无可核公开呈现，原件保留。','limitation'))


def _forecast_caption(claim):

    base=['target','forecast_method'];method=claim['target'].get('forecast_method')
    pieces=[_cell(_present(['scope'],'来源与口径'))+'：'+_cell(claim['scope']['dataset'])]
    if method is None:
        pieces.append(_cell(_present(base,'原正式产品未保存可核预测方法详情，完整方法依据尚未交付。','limitation')))
        return '\n\n'.join(pieces)
    members=method_members('forecast',method,members=(_presentation.get() or {}).get('method_members'))
    brief=[row[:4] for row in members if row[6]]
    audit=[row[:4] for row in members if not row[6]]
    policy='完整有效历史用于最终预测；回测拟合与留出验证是其不同成员。未来期数按原时间步长，不自动等于日数；覆盖不证明采集截止。'
    pieces.append(_method_table(base,brief,policy,withheld_text=''))
    if any(_detail_allowed([*base,*row[0]]) for row in audit):
        title='原方法与范围审计详情'  # Fixed structural opener shared with safe Markdown readers.
        pieces.append('<details><summary>'+title+'</summary>\n\n'+_method_table(base,audit,'',withheld_text='')+'\n\n</details>')
    if any(not _detail_allowed([*base,*row[0]]) for row in members):
        pieces.append(_cell(_present([*base,'withheld'],
            '部分历史、留出或源整体详情未获本轮披露资格，原完整方法依据保留。','limitation')))
    return '\n\n'.join(pieces)


def _synthesis_caption(method, base):
    if method is None:
        return _cell(_present(base,'原正式产品未保存可核多源方法详情，完整方法依据尚未交付。','limitation'))

    members=method_members('synthesize_time_series',method,members=(_presentation.get() or {}).get('method_members'))
    shared=[row[:3]+(row[4],) for row in members if len(row[0])==1]
    pieces=[_method_table(base,shared,'',withheld_text='')]
    for index,source in enumerate(method['source_datasets']):
        own=[row for row in members if len(row[0])>1 and row[0][1]==source]
        pieces.append(_cell(_present([*base,'source_datasets',index],'来源','heading'))+'：'+_cell(source))
        pieces.append(_method_table(base,[row[:3]+(row[4],) for row in own if row[6]],'',withheld_text=''))
        audit=[row[:3]+(row[4],) for row in own if not row[6]]
        if any(_detail_allowed([*base,*row[0]]) for row in audit):
            pieces.append('<details><summary>源整体审计</summary>\n\n'+_method_table(base,audit,'',withheld_text='')+'\n\n</details>')
    withheld=any(not _detail_allowed([*base,*row[0]]) for row in members)
    if withheld:pieces.append(_cell(_present([*base,'withheld'],
        '部分来源方法或整体审计详情未获本轮披露资格，原完整依据保留。','limitation')))
    pieces.append(_cell(_present([*base,'day_role'],
        '日标签是同一明确时区的聚合坐标，不证明原记录发生在午夜、全天完整或中间每天都有观测；无时区输入按原本地自然日。','limitation')))
    pieces.append(_cell(_present([*base,'unknown_role'],
        'None表示本次原对齐中该源没有有效日观测，不是0或业务上不存在；各源覆盖不互相授予范围。','limitation')))
    pieces.append(_cell(_present([*base,'exclusions'],
        '逐项排除原因可重叠，不能相加替代联合排除行数。','limitation')))
    return '\n\n'.join(pieces)


def _synthesis_reference_context(claim, member, *, portion):
    path=member['path'];target=claim['target'];method=target['synthesis_method']
    if (member['kind']!='quantity' or len(path)!=2 or type(path[0]) is not int
            or not 0<=path[0]<len(claim['value']) or path[1] not in method['source_datasets']
            or claim['value'][path[0]][path[1]] is None):return ''
    index,source=path
    observations=target.get('synthesis_contributions',())
    if index>=len(observations) or source not in observations[index]:return ''
    detail=observations[index][source];base=['target','synthesis_contributions',index,source]
    from data_agent.tools.multifile import synthesis_contribution_items
    rows=[];withheld=False;pieces=[]
    if portion!='common':
        for path,label,value,_ in synthesis_contribution_items(detail,members=(_presentation.get() or {}).get('method_members')):
            actual=[*base,*path]
            if _detail_allowed(actual):rows.append([_present(actual,label,'heading'),_displayed_detail(actual,value)])
            else:withheld=True
        pieces.append(_cell(_present([*base,'heading'],'所引日值的方法与范围','heading'))+'：'+_cell(source))
    config=['target','synthesis_method']
    if portion!='specific':
        for path,label,value,_,_,source_path,_ in method_members('synthesize_time_series',method,members=(_presentation.get() or {}).get('method_members')):
            if source_path is not None:continue
            actual=[*config,*path]
            if _detail_allowed(actual):rows.append([_present(actual,label,'heading'),_displayed_detail(actual,value)])
            else:withheld=True
    if rows:pieces.append(_table([_heading([*config,'reference_label'],'方法项目'),_heading([*config,'reference_value'],'实际值')],rows))
    if portion!='specific':
        pieces.append(_cell(_present([*config,'reference_time_roles'],
            '仅对各源各自然日的有限有效观测求和；贡献行数不是全源样本量。日标签是聚合坐标，贡献时刻边界不是连续覆盖、全天完整或采集截止的证明；未知不补零，真实零保留。','limitation')))
        if claim['unit'] is None:pieces.append(_cell(_present(['unit'],'未声明的单位保持未知。','limitation')))
    if withheld:pieces.append(_cell(_present([*config,'reference_withheld'] if portion=='common' else [*base,'withheld'],
        '部分所引日值的方法详情未获本轮披露资格；原件保留，详情尚未完整交付。','limitation')))
    return '\n\n'.join(pieces)


def _curve_point_context(claim, point, base, kind, *, include_limits=True, portion='all'):
    method=claim['target']['curve_observation']
    from data_agent.tools.curve_fitting import curve_point_method_items
    config_base=['target','curve_observation']
    common=[([*config_base,*path],label,value) for path,label,value,_,_,_,point_context in method_members('curve_fitting',method,members=(_presentation.get() or {}).get('method_members')) if point_context]
    actual=[([*base,*path],label,value) for path,label,value,_ in curve_point_method_items(point,claim['target']['parameters'],kind,members=(_presentation.get() or {}).get('method_members'))]
    members=[*(common if portion!='specific' else []),*(actual if portion!='common' else [])];rows=[];withheld=False
    for path,label,value in members:
        if _detail_allowed(path):rows.append([_present(path,label,'heading'),_displayed_detail(path,value)])
        else:withheld=True
    pieces=[]
    if portion!='common':pieces.append(_cell(_present([*base,'method_heading'],'所引曲线点的方法与范围','heading')))
    if rows:pieces.append(_table([_heading([*config_base,'reference_label'],'方法项目'),_heading([*config_base,'reference_value'],'实际值')],rows))
    if portion!='specific':
        if include_limits:
            for index,note in zip(claim.get('_limitation_positions',range(len(claim['limitations']))),claim['limitations']):
                if index!=method['range_limitation_index']:pieces.append(_cell(_present(['limitations',index],note,'limitation')))
        pieces.append(_cell(_present([*config_base,'reference_sample_role'],
            '单点纳入数与各排除数属于各点的原观测选择，不是整条曲线的坐标点数；x不是日历窗或采集截止。未提供单点日历覆盖的原方法依据时保持未知。','limitation')))
        if claim['unit'] is None:pieces.append(_cell(_present(['unit'],'未声明的单位保持未知。','limitation')))
    if withheld:pieces.append(_cell(_present([*config_base,'reference_withheld'] if portion=='common' else [*base,'method_withheld'],
        '部分所引点的坐标、样本或权重／成熟详情未获本轮披露资格；原方法保留，必要详情尚未完整交付。','limitation')))
    return '\n\n'.join(pieces)


def _curve_reference_context(claim, member, *, portion):
    path=member['path']
    if (len(path)!=2 or type(path[0]) is not int or not 0<=path[0]<len(claim['value'])
            or (member['kind'],path[1]) not in {('quantity','y'),('coordinate','y')}):return ''
    return _curve_point_context(claim,claim['value'][path[0]],['value',path[0]],member['kind'],portion=portion)


def reference_context_text(claim, members, *, portion):
    """Necessary method context for these exact operands, never a parent table."""
    target=claim.get('target',{})
    basis=claim.get('basis_refs') or [{}]
    if target.get('tool')=='synthesize_time_series' and basis[0].get('result_path')==['aligned_data'] and target.get('synthesis_method'):
        return '\n\n'.join(text for member in members if (text:=_synthesis_reference_context(claim,member,portion=portion)))
    if target.get('tool')=='curve_fitting' and basis[0].get('result_path')==['points'] and target.get('curve_observation'):
        return '\n\n'.join(text for member in members if (text:=_curve_reference_context(claim,member,portion=portion)))
    if target.get('tool')=='curve_fitting' and target.get('curve_point') is not None and any(
            row['kind']=='quantity' and row['path']==[] for row in members):
        return _curve_point_context(claim,target['curve_point'],['target','curve_point'],'quantity',portion=portion)
    if portion=='specific' and target.get('tool') not in {'forecast','curve_fitting','synthesize_time_series'}:return ''
    if target.get('tool')=='transform_data' and target.get('transform_method') is not None and any(
            row['kind']=='quantity' and row['path']==[] for row in members):
        return _transform_caption(target['transform_method'],['target','transform_method'],target['parameters']['name'],
            observed=target.get('observed_date_columns'))
    if target.get('tool')=='top_n' and target.get('ranking_method') is not None and any(
            row['kind']=='quantity' and row['path']==[] for row in members):
        return _ranking_caption(target['ranking_method'])
    if target.get('tool')=='segmentation_analysis' and target.get('segmentation_method') is not None and any(
            row['kind']=='quantity' and row['path']==[] for row in members):
        return _segmentation_caption(target['segmentation_method'])
    if any(row['kind']=='quantity' and row['path']==[] for row in members):
        if target.get('tool')=='analyze_time_series':return _time_series_caption(target['time_series_method'])
        if target.get('tool')=='attribution_analysis':return _attribution_caption(target['attribution_method'])
        if target.get('tool')=='funnel_analysis':return _funnel_caption(target['funnel_method'])
        if target.get('tool')=='ab_test':return _ab_caption(target['ab_method'])
    if (target.get('tool')!='forecast' or basis[0].get('result_path')!=['forecast']
            or not target.get('forecast_method')):return ''
    indices=sorted({row['path'][0] for row in members if row['kind']=='quantity'
        and len(row['path'])==2 and type(row['path'][0]) is int
        and row['path'][1] in {'yhat','yhat_lower','yhat_upper'} and 0<=row['path'][0]<len(claim['value'])})
    if not indices:return ''
    pieces=[]
    if portion!='specific':
        pieces.append(_forecast_caption(claim))
        if claim['unit'] is None:pieces.append(_cell(_present(['unit'],'未声明的单位保持未知。','limitation')))
    if portion=='common':return '\n\n'.join(pieces)
    pieces.append(_cell(_present(['target','forecast_method','reference_heading'],'所引预测点的方法与范围','heading')))
    rows=[];withheld=False
    for index in indices:
        path=['value',index,'date']
        if _detail_allowed(path):rows.append([index+1,_displayed_detail(path,claim['value'][index]['date'])])
        else:withheld=True
    if rows:pieces.append(_table([_heading(['target','forecast_method','selected_index'],'原未来数组位置（从1起）'),
        _heading(['target','forecast_method','selected_date'],'实际未来输出时刻')],rows))
    if withheld:pieces.append(_cell(_present(['target','forecast_method','withheld_selected_date'],
        '部分所引点的日期定位未获本轮披露资格，原时间定位保留，详情尚未完整交付。','limitation')))
    return '\n\n'.join(pieces)


def _method_table(path,members,policy,*,withheld_text='部分方法详情未获本轮披露资格；完整实际配置、数量与原结果保留。'):
    values=[[_present([*path,*member],label,'heading'),_displayed_detail([*path,*member],value)]
        for member,label,value,_ in members if _detail_allowed([*path,*member])]
    pieces=[_cell(_present([*path,'method'],policy))] if policy else []
    if values:pieces.append(_table([_heading([*path,'label'],'方法项'),_heading([*path,'value'],'实际值')],values))
    if withheld_text and len(values)!=len(members):pieces.append(_cell(_present([*path,'withheld'],withheld_text,'limitation')))
    return '\n\n'.join(pieces)


def _segmentation_caption(method):

    return _method_table(['target','segmentation_method'],method_members('segmentation_analysis',method,members=(_presentation.get() or {}).get('method_members')),
        '实际方法：StandardScaler后按原KMeans聚类；profile保原尺度，记录数不冒独立用户数。')


def _cohort_caption(method):

    return _method_table(['target','cohort_method'],method_members('cohort_analysis',method,members=(_presentation.get() or {}).get('method_members')),
        '实际方法：首次观测月分cohort，逐月去重用户；未到达月份未知，不补零。原观测日期不证明采集完整或授权窗口。')


def _time_series_caption(method):

    return _method_table(['target','time_series_method'],method_members('analyze_time_series',method,members=(_presentation.get() or {}).get('method_members')),
        '实际方法：有限数值与有效日期筛样后按日期排序，保留重复日期。趋势斜率及自相关滞后以排序观测为单位，不是每个自然日；不授预测或因果验证。')


def _attribution_caption(method):

    return _method_table(['target','attribution_method'],method_members('attribution_analysis',method,members=(_presentation.get() or {}).get('method_members')),
        '实际方法：原按行标准化OLS＋HC3、Holm多重校正与VIF；仅为调整关联，不识别因果。声明单位／时间列不表示已聚类或校正时间相关。')


def _funnel_caption(method):

    if method['mode']=='steps':
        policy=('实际方法：逐用户最早有效顺序路径；时间窗口限制相邻已选事件。' if method['temporal_order_verified']
            else '实际方法：逐用户步骤集合包含；未验证时间顺序。')
    elif method['mode']=='aggregate':
        policy='实际方法：同一步骤的原预聚合计数求和；不证明用户去重或时间顺序。'
        if method['step_order']=='inferred_from_aggregate_counts':policy+='步骤顺序由原全范围聚合计数降序推断。'
    else:policy='实际方法：各累积率列的有效记录等权均值之比；人数未知，不代表真实用户转化或加权总体。'
    members=[item[:4] for item in method_members('funnel_analysis',method,members=(_presentation.get() or {}).get('method_members'))]
    return _method_table(['target','funnel_method'],members,policy)


def _ab_caption(method):
    """Keep the original necessary method/direction compact, with exact roles."""

    base=['target','ab_method'];members=method_members('ab_test',method,members=(_presentation.get() or {}).get('method_members'));parts=[]
    for path,label,value,_,_ in members:
        if not _detail_allowed([*base,*path]):continue
        actual=_displayed_detail([*base,*path],value)
        if path==['unit_aggregation'] and actual is None:actual='不适用（按原输入行）'
        if path[:1]==['group_order']:actual=encode(actual)
        parts.append(_cell(_present([*base,*path],label+'：'))+_cell(actual))
    if len(parts)!=len(members):parts.append(_cell(_present([*base,'withheld'],
        '部分组身份／单位字段详情未获本轮披露资格；实际设计与原结果保留。','limitation')))
    return '；'.join(parts)


def _ranking_caption(method):

    path=['target','ranking_method'];members=method_members('top_n',method,members=(_presentation.get() or {}).get('method_members'))
    allowed=[row for row in members if _detail_allowed([*path,*row[0]])]
    values=[];summary=[]
    for member,label,value,_ in allowed:
        actual=_displayed_detail([*path,*member],value)
        if member==['sort_by']:summary.append(_cell(_present([*path,*member],'按 '))+_cell(actual))
        elif member==['ascending']:
            direction=_cell('升序' if actual else '降序')
            if any(row[0]==['sort_by'] for row in allowed):summary[-1]+=' '+direction
            else:summary.append(_cell(_present([*path,*member],'实际方向：'))+direction)
        elif member==['requested_n']:summary.append(_cell(_present([*path,*member],'请求前 '))+_cell(actual)+_cell(_present([*path,'n_unit'],' 条记录')))
        else:values.append([_present([*path,*member],label,'heading'),actual])
    pieces=[_cell(_present([*path,'method'],'实际方法：按输入记录sort_values后head；并列次序及缺失置后沿原方法。'))]
    if summary:pieces.append('；'.join(summary))
    if values:pieces.append(_table([_heading([*path,'label'],'配置项'),_heading([*path,'value'],'实际值')],values))
    if len(allowed)!=len(members):pieces.append(_cell(_present([*path,'withheld'],
        '部分排序方法详情未获本轮披露资格；完整实际配置及原结果保留。','limitation')))
    return '\n\n'.join(pieces)


def _transform_caption(method,path,name,*,observed=None):
    if method is None:
        return _cell(_present(path,'原变换的必要配置详情尚不可核，原执行依据保留。','limitation'))

    members=method_members('transform_data',method,source=name,members=(_presentation.get() or {}).get('method_members'))
    values=[[_present([*path,*member],label,'heading'),_displayed_detail([*path,*member],value)] for member,label,value,_ in members
        if _detail_allowed([*path,*member])]
    result=_cell(_present([*path,'operation'],'实际变换方法：'))+_cell(_displayed_detail([*path,'operation'],method['operation']))
    if values:result+='\n\n'+_table([_heading([*path,'label'],'配置项'),_heading([*path,'value'],'实际值')],values)
    if len(values)!=len(members):result+='\n\n'+_cell(_present([*path,'withheld'],
        '部分变换配置详情未获本轮披露资格；原完整实参与实际结果保留。','limitation'))
    if observed is not None:result+='\n\n'+_observed_date_details(observed)
    return result


def _scope_caption(claim, context, *, include_time=True):
    scope = claim["scope"]
    if claim.get('target',{}).get('tool')=='top_n':
        return _ranking_caption(claim['target']['ranking_method'])
    if claim.get('target',{}).get('tool')=='segmentation_analysis':
        return _segmentation_caption(claim['target']['segmentation_method'])
    if claim.get('target',{}).get('tool')=='cohort_analysis':
        return _cohort_caption(claim['target']['cohort_method'])
    if claim.get('target',{}).get('tool')=='analyze_time_series':
        return _time_series_caption(claim['target']['time_series_method'])
    if claim.get('target',{}).get('tool')=='attribution_analysis':
        return _attribution_caption(claim['target']['attribution_method'])
    if claim.get('target',{}).get('tool')=='funnel_analysis':
        return _funnel_caption(claim['target']['funnel_method'])
    if claim.get('target',{}).get('tool')=='ab_test':
        return _ab_caption(claim['target']['ab_method'])
    if claim.get('target',{}).get('tool')=='run_python':
        return _python_input_details(claim)
    if claim.get('target',{}).get('tool')=='contribute_decomposition':
        return _contribution_caption(claim)
    if claim.get('target',{}).get('tool')=='forecast':
        return _forecast_caption(claim)
    if claim.get('target',{}).get('tool')=='synthesize_time_series':
        return _synthesis_caption(claim['target'].get('synthesis_method'),['target','synthesis_method'])
    audit = claim.get('target', {}).get('resample_audit')
    if audit is not None:
        # This exact method metadata travels with the formal product, including
        # a table-only rewrite. Never reopen a workspace or dump raw scope args.
        base=['target','resample_audit']
        labels={'source_rows':'输入行数','effective_rows':'有效日期输入行数','excluded_rows':'排除输入行数',
                'missing_date_rows':'日期缺失行数','invalid_date_rows':'无效日期行数'}
        members=[([*base,key],label,audit[key]) for key,label in labels.items()]
        members += [([*base,'method','date_column'],'日期字段',audit['method']['date_column']),
            ([*base,'method','frequency'],'实际频率',audit['method']['frequency']),
            (['target','resample_output_rows'],'输出桶／行数',claim['target']['resample_output_rows'])]
        members += [([*base,'method','aggregation',column],column,method) for column,method in audit['method']['aggregation'].items()]
        rows=[[label,_displayed_detail(path,value)] for path,label,value in members if _detail_allowed(path)]
        result=_cell(_present(['scope'],'来源与口径'))+'：'+_cell(scope['dataset'])
        if rows:result+='\n\n'+_table([_heading([*base,'label'],'项目'),_heading([*base,'value'],'实际值')],rows)
        if len(rows)!=len(members):result+='\n\n'+_cell(_present([*base,'withheld'],
            '部分重采样方法详情未获本轮披露资格，原完整方法与实际排除状态保留。','limitation'))
        return result
    if claim.get('target',{}).get('tool')=='curve_fitting':
        if claim['target'].get('curve_point') is not None:
            return _curve_point_context(claim,claim['target']['curve_point'],['target','curve_point'],'quantity',include_limits=False)
        pieces=[_cell(_present(['scope'],'来源与口径'))+'：'+_cell(scope['dataset'])]
        method=claim['target'].get('curve_observation')
        path=['target','curve_observation']
        if method is None:
            pieces.append(_cell(_present(path,'原正式产品未保存可核曲线方法详情，完整方法依据尚未交付。','limitation')))
        else:

            pieces.append(_method_table(path,[row[:4] for row in method_members('curve_fitting',method,members=(_presentation.get() or {}).get('method_members'))],'',
                withheld_text='部分曲线方法详情未获本轮披露资格，原完整方法依据保留。'))
            pieces.append(_cell(_present([*path,'coordinate_role'],'x 坐标覆盖不证明日历日期或采集截止。','limitation')))
        return '\n\n'.join(pieces)
    if claim.get('target', {}).get('tool')=='describe_dataset':
        observed=claim['target'].get('observed_date_columns')
        pieces=[_cell(_present(['scope'],'来源与口径'))+'：'+_cell(scope['dataset'])]
        proof=claim['target'].get('source_scope')
        if proof is not None:
            base=['target','source_scope','parameters']
            members=[([*base,'filters','date_column'],proof['date_column']),
                ([*base,'start_date'],proof['parameters']['start_date']),
                ([*base,'end_date'],proof['parameters']['end_date'])]
            if all(_detail_allowed(path) for path,_ in members):
                column,start,end=[_cell(_displayed_detail(path,value)) for path,value in members]
                pieces.append(_cell(_present(base,'原筛选方法闭区间（含两端；不等同观测覆盖）：'))+column+'：'+start+' ~ '+end)
            else:
                pieces.append(_cell(_present([*base,'withheld'],
                    '原筛选方法窗口详情未获本轮披露资格；观测日期不代替方法窗口。','limitation')))
        pieces.append(_observed_date_details(observed))
        return '；'.join(pieces)
    if claim.get('target',{}).get('tool')=='transform_data':
        product=claim['target'].get('business_product',{})
        if product.get('quantity')=='calendar_days' and product.get('parameters',{}).get('transform_output')=='source_observation':
            return (_cell(_present(['scope'],'来源与口径'))+'：'+_cell(scope['dataset'])+'；'+
                _observed_date_details(claim['target'].get('observed_date_columns')))
        # A count or saved child does not publish the predicate's private
        # constants. Exact requested text uses the existing execution_text ref.
        if claim['target']['parameters']['operation']=='filter':
            return (_cell(_present(['scope'],'来源与口径'))+'：'+_cell(scope['dataset'])+'；'+
                _cell(_present(['target','parameters','operation'],'实际方法：filter；筛选表达式保留在原执行依据中，未在此公开。','limitation')))
        return (_cell(_present(['scope'],'来源与口径'))+'：'+_cell(scope['dataset'])+'\n\n'+
            _transform_caption(claim['target'].get('transform_method'),['target','transform_method'],claim['target']['parameters']['name'],
                observed=claim['target'].get('observed_date_columns')))
    details = [scope["dataset"]]
    for label in (scope["population"], scope["grain"]):
        if label and label not in {"当前回执读取范围", "原工具计算粒度"}:
            details.append(label)
    time_scope = scope["time_scope"]
    parameters = ""
    formatted_time = None
    if claim.get("target", {}).get("tool") == "compare_periods":
        formatted_time = _period_heading(claim, context, dates_only=True)
        if not formatted_time and time_scope:time_scope=_present(['scope','time_scope'],'实际比较日期范围尚不可核。','limitation')
    elif claim.get('target',{}).get('tool')=='read_file' and time_scope:
        # Only the existing file-page producer owns this finite byte/character
        # extent. Other JSON shapes do not become method/scope authority here.
        try:
            structured = json.loads(time_scope)
        except (ValueError, TypeError):
            structured = None
        if isinstance(structured,dict) and set(structured)=={'sha256','offset','end_offset','next_offset','total_chars','total_bytes'}:
            parameters=_structured_tables(structured,path=('scope','time_scope'))
            details.append(_present(['scope','time_scope'],'文件原字节摘要与实际片段位置'))
            time_scope=''
        else:time_scope=_present(['scope','time_scope'],'原文件片段位置详情尚不可核，原件保留。','limitation')
    elif time_scope:
        time_scope=_present(['scope','time_scope'],'原方法范围详情尚未接到准确呈现位置；原执行依据保留。','limitation')
    shown = [_cell(v) for v in details if v]
    if include_time and (formatted_time or time_scope):
        shown.append(formatted_time or _cell(time_scope))
    return _cell(_present(['scope'], '来源与口径')) + '：' + '；'.join(shown) + ('\n\n' + parameters if parameters else '')


def _curve_table_kind(claim):
    if claim.get("target", {}).get("tool") != "curve_fitting":
        return None
    path = claim["basis_refs"][0]["result_path"]
    if path not in (["points"], ["fits"], ["scenarios"]) or not isinstance(claim["value"], list):
        return None
    return path[0]


def _curve_product_table(claim, context, *, include_context=True):
    kind = _curve_table_kind(claim)
    if kind is None:
        return None
    path = [kind]
    value = claim["value"]
    if path==['points']:
        for index,row in enumerate(value):
            for key,item in row.items():
                if _detail_allowed(['value',index,key]):_displayed_detail(['value',index,key],item)
    title = {"points": "实际观测", "fits": "拟合模型与误差", "scenarios": "未验证参数情景（未来真实值未知）"}[path[0]]
    title = _cell(_present(['value'], title, 'heading'))
    display = claim.get("target", {}).get("curve_display", {})
    scale = _curve_display_scale(claim)
    if path == ["points"] and scale in {"fraction", "percentage_points"}:
        value = [{**row, "y": _declared_curve_number(row["y"], scale)} for row in value]
    unit = _cell(_unit_unknown()) if claim["unit"] is None else _cell(claim["unit"])
    pieces=[title, _structured_tables(value, labels=_CURVE_LABELS, fit_vectors=path == ["fits"])]
    if _curve_declared_note(claim):pieces.append(_curve_declared_note(claim))
    if include_context:pieces += [_scope_caption(claim, context),unit,'；'.join(_cell(v) for v in dict.fromkeys(_limitations(claim)))]
    elif claim['unit'] is not None: pieces.append(unit)
    return "\n\n".join(pieces)


def _scalar_group_key(claim, requirement_ids):
    target = claim.get("target", {})
    tool = target.get("tool")
    if tool not in {"describe_dataset", "compare_periods", "curve_fitting"} or type(claim["value"]) not in {int, float, type(None)}:
        return None
    proofs = [{k: v for k, v in basis.items() if k != "result_path"} for basis in claim["basis_refs"]]
    if not proofs:
        return None
    return encode([tool, proofs, claim["scope"], claim["limitations"], sorted(requirement_ids),
                   {k: target.get(k) for k in ("curve_display", "source_unit_proof", "source_unit_proofs")}])


def claim_text(claim, *, context=(), include_context=True, shared_unknown_unit=False, shared_comparison_scope=False):
    if claim.get('target',{}).get('tool')=='run_python':
        key=claim['basis_refs'][0]['result_path'][-1]
        shown=_execution_data(claim,['value'],{key:claim['value']})
        result=(_cell(_present(['label'],'探索性Python程序输出：'))+shown if shown else
            _cell(_present(['value','unavailable'],'程序已执行；输出尚未核准公开，原件保留。','status_text')))
        result+='\n\n'+_cell(_present(['limitations'],'仅证明该次原代码的实际输出；不证明专业业务方法，未声明的单位保持未知。','limitation'))
        metadata=_python_input_details(claim) if include_context else ''
        return result+('\n\n'+metadata if metadata else '')
    curve_table = _curve_product_table(claim, context, include_context=include_context)
    if curve_table is not None:
        return curve_table
    target=claim.get("target",{})
    if target.get('tool') in {'contribute_decomposition','forecast','synthesize_time_series'}:
        shown=_contribution_value(claim) if target['tool']=='contribute_decomposition' else _structured_tables(claim['value'])
        if target['tool']=='forecast' and claim['basis_refs'][0]['result_path']==['forecast']:
            for index,row in enumerate(claim['value']):
                if _detail_allowed(['value',index,'date']):_displayed_detail(['value',index,'date'],row['date'])
        if include_context:
            shown+='\n\n'+_scope_caption(claim,context)+'\n\n'+('；'.join(_cell(note) for note in _limitations(claim)))
        if claim['unit'] is not None:shown+='\n\n'+_cell(claim['unit'])
        elif include_context:shown+='\n\n'+_cell(_unit_unknown())
        return shown
    source_unit=target.get("source_unit_proof",{})
    scale=_curve_display_scale(claim)
    path=claim["basis_refs"][0]["result_path"]
    if target.get("tool")=="curve_fitting" and path==["sensitivity"]:
        value=claim["value"]
        return (_table([_heading(['value','points',key],label) for key,label in [('x','日龄'),('ordinary_mean','普通均值（原值）'),('weighted_mean','人数加权均值（原值）'),('absolute_difference','绝对差（原值）')]],[[p[k] for k in ('x','ordinary_mean','weighted_mean','absolute_difference')] for p in value['points']])
            +'\n\n'+_cell(_present(['value','max_absolute_difference'],'最大绝对口径敏感性差：'))+_cell(value['max_absolute_difference'])+_cell(_present(['value','max_difference_x'],'；对应日龄：'))+_cell(value['max_difference_x'])+'。'+('\n\n'+_scope_caption(claim,context)+'\n\n'+'；'.join(_cell(x) for x in _limitations(claim)) if include_context else ''))
    if target.get("tool")=="curve_fitting" and _curve_declared_note(claim):
        return _cell(_display_label(claim))+'：'+_shown_claim_value(claim)+'；'+_cell(_unit_unknown())+'。\n\n'+_curve_declared_note(claim)+('\n\n'+_scope_caption(claim,context)+'；'+'；'.join(_cell(x) for x in _limitations(claim)) if include_context else '')
    if target.get("tool")=="curve_fitting" and len(path)==3 and path[0]=="points" and path[-1]=="y" and scale in {"fraction","percentage_points"}:
        return _cell(_display_label(claim))+'：'+_cell(_declared_curve_number(claim['value'],scale))+('\n\n'+_scope_caption(claim,context)+'；'+'；'.join(_cell(x) for x in _limitations(claim)) if include_context else '')
    if target.get('tool')=='curve_fitting' and target.get('curve_point') is not None:
        return _cell(_display_label(claim))+'：'+_shown_claim_value(claim)+('\n\n'+_scope_caption(claim,context)+'\n\n'+'；'.join(_cell(x) for x in _limitations(claim)) if include_context else '')
    table = _business_table(claim, context, shared_comparison_scope=shared_comparison_scope)
    if table is not None:
        details = [_scope_caption(claim, context, include_time=not shared_comparison_scope),
                   _cell(('' if shared_unknown_unit else _unit_unknown()) if claim['unit'] is None else claim['unit'])] + [_cell(v) for v in _limitations(claim)]
        common_count = len(details)
        if source_unit:details.append(_cell(_present(['target','source_unit_proof'], '核定源单位：'))+_cell(source_unit['units'][0]))
        multiple=target.get("source_unit_proofs")
        if multiple:
            metrics=target["business_product"]["metrics"]
            details.append(_cell(_present(['target','source_unit_proofs'],'逐指标源单位：'))+'；'.join(_cell(metric)+'→'+(_cell(multiple[metric]['units'][0]) if metric in multiple else _cell(_present(['target','source_unit_proofs',metric],'未知（未声明）','status_text'))) for metric in metrics))
        if not include_context:
            details = ([] if claim['unit'] is None else [_cell(claim['unit'])]) + details[common_count:]
        return table + ('\n\n' + '；'.join(v for v in details if v) if details else '')
    if (target.get("tool") == "list_data" and claim["scope"]["dataset"] is None
            and isinstance(claim["value"], (dict,list)) and claim["value"]):
        return "\n\n".join([_cell(_display_label(claim)),_structured_tables(claim["value"]),
            '；'.join(_cell(v) for v in [claim['scope']['population'],claim['scope']['time_scope']]+_limitations(claim))])
    if claim["scope"]["dataset"] is not None and isinstance(claim["value"], (dict, list)):
        unit = (_cell(_present(['target','source_unit_proof'], '核定源单位：')) + _cell(source_unit['units'][0]) if source_unit else _cell(_unit_unknown()) if claim['unit'] is None else _cell(claim['unit']))
        if not include_context:
            return "\n\n".join([_cell(_display_label(claim)), _structured_tables(claim["value"])]
                + ([unit] if source_unit or claim['unit'] is not None else []))
        return "\n\n".join([_cell(_display_label(claim)), _structured_tables(claim["value"]),
                                _scope_caption(claim, context), unit,
                                '；'.join(_cell(v) for v in dict.fromkeys(_limitations(claim)))])
    shown = _shown_claim_value(claim)
    if not include_context:
        return _cell(_display_label(claim)) + "：" + shown
    file = target.get("tool") in {"read_file", "list_files"} and claim["scope"]["dataset"] is None
    scope = claim["scope"]
    time_scope = scope["time_scope"]
    try:
        structured = json.loads(time_scope)
    except (ValueError, TypeError):
        structured = None
    product=target.get('business_product',{})
    source_calendar=(target.get('tool')=='transform_data' and product.get('quantity')=='calendar_days'
        and product.get('parameters',{}).get('transform_output')=='source_observation')
    if isinstance(structured, dict) or source_calendar:
        return _cell(_display_label(claim)) + '：' + shown + '\n\n' + _scope_caption(claim, context) + '\n\n' + '；'.join(_cell(v) for v in _limitations(claim))
    if time_scope and claim.get("target", {}).get("tool") == "compare_periods":
        # Render the existing verified host window, never parse answer prose or
        # rewrite an AcceptedAnswer that was already stored.
        time_scope = _period_heading(claim, context, dates_only=True) or time_scope
    details = ([scope["dataset"]] if scope["dataset"] is not None else ["文件范围" if file else "目录元数据"]) + [str(v) for v in (scope["population"], time_scope, scope["grain"]) if v]
    if claim["limitations"]:
        details.extend(_limitations(claim))
    return _cell(_display_label(claim)) + "：" + shown + "；" + "；".join(details)


def artifact_text(artifact):
    label = artifact["description"].replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")
    reference=artifact["path"].replace("\\", "/")
    if not reference.startswith("sessions/"): reference="sessions/"+artifact["session_id"]+"/"+reference
    path = "/api/files/" + quote(reference, safe="/")
    link = "[" + label + "](" + path + ")"
    target = artifact.get("target", {})
    target = target if isinstance(target, dict) else {}
    dataset = target.get("dataset")
    identities = target.get("data_identities")
    identity = identities.get(dataset) if isinstance(dataset, str) and isinstance(identities, dict) else None
    if (artifact.get("type") == "chart" and target.get("tool") == "create_chart"
            and isinstance(dataset, str) and dataset and isinstance(identities, dict)
            and set(identities) == {dataset} and isinstance(identity, dict)
            and isinstance(identity.get("version_id"), str) and identity["version_id"].strip()):
        return _cell(_present(['target','dataset'], '图表数据来源')) + '：' + _cell(dataset) + '；' + _cell(_present(['target','data_identities','version_id'], '数据版本')) + '：' + _cell(identity["version_id"]) + "。\n\n" + link
    return link


def hypothesis_text(part, decision):
    labels = {'supported': '支持', 'refuted': '反证', 'contested': '支持与反证冲突',
              'unresolved': '未决', 'unassessed': '关系待审核'}
    relation = decision.get('relation', 'unassessed') if decision['disposition'] == 'accept' else 'unassessed'
    text = _cell(_present(['text'],'候选解释：','heading')) + _cell(part['text']) + '；' + _cell(_present(['relation',relation],labels[relation],'status_text'))
    if relation != 'unassessed':
        text += _cell(_present(['relation'],'（原一次语义审核结论）','limitation'))
    limits = decision.get('limitations', []) if decision['disposition'] == 'accept' else []
    if limits: text += '；' + '；'.join(_cell(v) for v in limits)
    return text + '。'


def _effect_method_details(effect):
    """Fixed actual method values, with open reasons at original text slots."""
    current = _presentation.get()
    paths = current.get('detail_paths') if current else None
    allowed = lambda path: paths is None or list(path) in paths
    details, pieces, withheld = effect['details'], [], False
    def table(path, pairs):
        return _table([_heading([*path,'label'],'项目'),_heading([*path,'value'],'实际值')],pairs)
    def item(path, value):
        nonlocal withheld
        if allowed(path):return _displayed_detail(path,value)
        withheld=True
        return _present(['details','withheld_member'],'该详情未获本轮披露资格','status_text')
    def reason(path, value):
        return _cell(_present(path,value,'limitation',open_default=True,
            fallback='原因文字未核；实际数量与状态保留。')) if value else ''
    if effect['action']=='clean_data':
        args=effect['arguments'];handling=details['missing_handling']
        pieces.append(table(['arguments'],[[key,item(['arguments',key],args[key])]
            for key in ('missing_strategy','deduplicate','outlier_strategy') if allowed(['arguments',key])]))
        path=['details','row_audit']
        labels={'original_rows':'原始行数','rows_after_deduplicate':'去重后行数',
            'duplicate_rows_removed':'去重删行','rows_after_missing_strategy':'缺失处理后行数',
            'missing_rows_removed':'缺失删行','outlier_rows_removed':'异常处理删行',
            'final_rows':'最终行数','rows_removed':'总删行'}
        values=[[label,item([*path,key],details['row_audit'][key])] for key,label in labels.items() if allowed([*path,key])]
        if values:pieces.append(table(path,values))
        if len(values)!=len(labels):withheld=True
        shown=[]
        for index,row in enumerate(handling['columns']):
            path=['details','missing_handling','columns',index]
            if not allowed([*path,'column']):withheld=True;continue
            shown.append([item([*path,key],row[key]) for key in ('column','missing_before','filled','missing_after_strategy','missing_after')])
            state=row['reason_state']
            fixed={'retained_missing':'按明确选择保留缺失。',
                'unsupported_original_dtype':'所选均值／中位数填充不适用于该原列类型。',
                'no_observed_value':'该原列没有可用于所选填充的非缺失观测。',
                'missing_fill_value':'未指定固定填充值。'}
            if state:
                note=reason([*path,'reason'],row['reason']) if state=='open_reason' else _cell(_present([*path,'reason'],fixed[state],'limitation'))
                pieces.append(_cell(row['column'])+'：'+note)
        if shown:
            base=['details','missing_handling','columns']
            pieces.append(_table([_heading([*base,key],label) for key,label in
                [('column','字段'),('missing_before','处理前缺失单元格'),('filled','填充单元格'),
                 ('missing_after_strategy','缺失处理后缺失单元格'),('missing_after','最终缺失单元格')]],shown))
        path=['details','missing_handling']
        values=[[label,item([*path,key],handling[key])] for key,label in [('filled','填充单元格合计'),('remaining','最终缺失单元格合计')] if allowed([*path,key])]
        if values:pieces.append(table(path,values))
        if len(values)!=2:withheld=True
    elif effect['action']=='apply_type_conversion':
        for index,row in enumerate(details['conversion_audit']):
            path=['details','conversion_audit',index]
            if not allowed([*path,'column']):withheld=True;continue
            fields=['column','from_dtype','to','new_dtype','source_non_null','converted_values',
                'conversion_failures','conversion_failure_rate','original_missing','remaining_missing','new_missing']
            pieces.append(table(path,[[key,item([*path,key],row[key])] for key in fields if allowed([*path,key])]))
            if any(not allowed([*path,key]) for key in fields):withheld=True
            if details['conversion_errors'][index]:pieces.append(reason([*path,'reason'],row['reason']))
            elif row['conversion_failures']:
                pieces.append(_cell(_present([*path,'reason'],'部分非缺失值未转换，原处理方式保持；实际失败数见表。','limitation')))
        for index,row in enumerate(details.get('skipped', ())):
            path=['details','skipped',index]
            if not allowed([*path,'column']):withheld=True;continue
            pieces.append(_cell(item([*path,'column'],row['column']))+'：'+_cell(_present([*path,'reason'],
                '本次记录为未应用转换；具体原因文字未核。','status_text')))
    else:
        path=['details','resample_audit']
        labels={'source_rows':'输入行数','effective_rows':'有效日期输入行数','excluded_rows':'排除输入行数',
                'missing_date_rows':'日期缺失行数','invalid_date_rows':'无效日期行数'}
        values=[[label,item([*path,key],details['resample_audit'][key])] for key,label in labels.items() if allowed([*path,key])]
        if values:pieces.append(table(path,values))
        if len(values)!=len(labels):withheld=True
        method=details['resample_audit']['method']
        values=[[label,item([*path,'method',key],method[key])] for key,label in [('date_column','日期字段'),('frequency','实际频率')] if allowed([*path,'method',key])]
        if values:pieces.append(table([*path,'method'],values))
        if len(values)!=2:withheld=True
        path=['details','output_rows']
        if allowed(path):pieces.append(table(path,[['输出桶／行数',item(path,details['output_rows'])]]))
        else:withheld=True
        for column,method in details['resample_audit']['method']['aggregation'].items():
            path=['details','resample_audit','method','aggregation',column]
            if allowed(path):pieces.append(table(path,[[column,item(path,method)]]))
            else:withheld=True
    if withheld:pieces.append(_cell(_present(['details'],'部分方法详情未获本轮披露资格，原完整证据保留。','limitation')))
    return '\n\n'.join(pieces)


def effect_text(effect):
    if effect['action'] in {'record_data_requirement','record_analysis_spec','record_evidence_record'}:
        label={'record_data_requirement':'数据需求记录','record_analysis_spec':'分析说明记录',
               'record_evidence_record':'研究备注记录'}[effect['action']]
        return _cell(_present(['action'],'已保存'+label,'status_text'))+'；'+_cell(_present(['details','boundary'],effect['details']['boundary'],'limitation'))
    if effect['object']['kind']=='program_output':
        shown=_execution_data(effect,['details','outputs'],effect['details']['outputs'])
        result=(_cell(_present(['details','outputs'],'Python程序输出：'))+shown if shown else
            _cell(_present(['details','outputs','unavailable'],'程序已执行；输出尚未核准公开，原件保留。','status_text')))
        result+='；'+_cell(_present(['details','boundary'],effect['details']['boundary'],'limitation'))
        metadata=_python_input_details(effect)
        return result+('\n\n'+metadata if metadata else '')
    if effect['object']['kind']=='business_task':
        action=effect['action'];args=effect['arguments']
        if action=='start_analysis':return _cell(_present(['action'],'已登记本次原请求的独立业务；实际完成以交付结果为准。','status_text'))
        if action=='continue_analysis':return _cell(_present(['action'],'已继续原业务分析；保留其未完成义务，实际完成以交付结果为准。','status_text'))
        if action=='withdraw_current_analysis':return _cell(_present(['action'],'已撤回所选原业务范围；历史结果及失败原件保持可查。','status_text'))
        if action=='replace_current_analysis_source':return _cell(_present(['arguments','data'],'当前分析已由 '))+_cell(args['data'])+_cell(_present(['arguments','replacement'],' 改用 '))+_cell(args['replacement'])+_cell(_present(['action'],'；原对象及其他分析保持。','limitation'))
        if action=='propose_hypotheses':return _cell(_present(['action'],'实际竞争候选已登记；登记不表示验证成立。完整命题及其关系以原一次审核的正式保留内容为准。','status_text'))
    if effect['action']=='synthesize_time_series':
        result=_cell(_present(['action'],'对齐对象已创建：','status_text'))+_cell(effect['object']['name'])
        result+=_cell(_present(['object','identity'],'；已核身份 '))+_cell(effect['object']['identity']['version_id'])
        result+='\n\n'+_synthesis_caption(effect.get('details',{}).get('synthesis_method'),['details','synthesis_method'])
        if effect.get('completion_gap'):
            result+='\n\n'+_cell(_present(['completion_gap'],'部分来源范围未完整覆盖；已创建对象、真实零与未知保持。','limitation'))
        return result
    obj=effect["object"];identity=obj["identity"]
    if effect["action"]=="export_conversation":
        if effect["arguments"].get("reply_target")=="current_answer":
            artifact={'description':_present(['object','name'],'下载')+effect['details']['format'].upper()+_present(['details','format'],'当前报告'),'path':obj['name'],'session_id':effect['session_id']}
            return _cell(_present(['action'],'当前报告已导出：','status_text'))+artifact_text(artifact)+_cell(_present(['details','source_reply'],'；精确原回复 '))+_cell(effect['details']['source_reply']['reply_id'])+_cell(_present(['permission_scope'],'；原正文及保存时交付状态未改写。','limitation'))
        label=_present(['object','name'],'下载')+effect['details']['format'].upper()+_present(['details','format'],'会话文件')
        artifact={"description":label,"path":obj["name"],"session_id":effect["session_id"]}
        result=_cell(_present(['action'],'会话导出部分完成：' if effect.get('completion_gap') else '会话已导出：','status_text'))+artifact_text(artifact)
        if effect.get('completion_gap'):result+='；'+_cell(_present(['completion_gap','reason'],effect['completion_gap']['reason'],'limitation'))
        return result+_cell(_present(['permission_scope'],'；范围为调用前已保存的公开会话快照；导出不验证正文中的数据结论。','limitation'))
    shown=identity.get("version_id") if obj["kind"]=="dataset" else identity.get("sha256")
    gap=effect.get("completion_gap")
    result=_cell(_present(['action'],'操作部分完成：' if gap else '操作完成：','status_text'))+_cell(effect['action'])+_cell(_present(['object','name'],'；对象 '))+_cell(obj['name'])+_cell(_present(['object','identity'],'；已核身份 '))+_cell(str(shown))
    if effect['action']=='transform_data':
        # The verified native operation enum is a method fact. Its arbitrary
        # predicate/SQL/program strings are optional execution_text sources,
        # never implicitly public because the resulting object was selected.
        result+=_cell(_present(['arguments','operation'],'；变换类型 '))+_cell(effect['arguments']['operation'])
    if (effect['action'] in {'clean_data','apply_type_conversion'}
            or effect['action']=='transform_data' and effect['arguments']['operation']=='resample'):
        result+='\n\n'+_effect_method_details(effect)
        if gap:result+='\n\n'+_cell(_present(['completion_gap'],'部分处理未完成；已保存对象及真实数量保持。','limitation'))
        return result
    if effect['action']=='transform_data' and effect.get('details',{}).get('transform_method') is not None:
        result+='\n\n'+_transform_caption(effect['details']['transform_method'],['details','transform_method'],effect['arguments']['name'])
    if gap:result+='；'+_cell(_present(['completion_gap'],'部分处理未完成；已核效果保留，未核详情不公开。','limitation'))
    return result


def _same_result_cell(value, path, expected):
    try:
        for key in path:
            value = value[key]
    except (KeyError, IndexError, TypeError):
        return False
    return encode(value) == encode(expected)


class Renderer:
    def __init__(self, *, product_detail_paths=None, method_members=None):
        self._method_members = {} if method_members is None else method_members
        self._product_detail_paths = product_detail_paths
        self._pieces = []
        self._length = 0
        self.trace = []
        self._pending_claims = []
        self._reviewed_text_spans = {}
        self._receipt_bundles = {}
        self._receipt_spans = {}
        self._last_text_origin = None
        self._presentation_claims = {}
        self._common_limits = []
        self._limits_added = False
        self._unknown_unit_shared = set()
        self._comparison_scopes = {}
        self._comparison_headers = {}
        self._shown_comparison_scopes = set()
        self._labels = {}
        self._label_rows = []
        self._rendered_details = {}
        self._detail_groups = {}
        self._reference_contexts = {}

    def bind_presentation(self, rows):
        """Bind only the current composition's accepted, exact text positions."""
        self._label_rows = list(rows)
        self._labels = {_presentation_key(row['owner'], row['path'], row['role']):row['text'] for row in rows}

    def _presentation_signature(self, claim):
        rows = [{key:row[key] for key in ('path','role','text')} for row in self._label_rows
                if row['owner'] == {'kind':'claim','ref':claim['id']}]
        return encode(sorted(rows, key=encode))

    def _claim_text(self, claim, *, context=(), **options):
        with _presenting({'kind':'claim','ref':claim['id']}, labels=self._labels, method_members=self._method_members,
                detail_paths=self._product_detail_paths.get(claim['id'], []) if self._product_detail_paths is not None else None,
                shown_details=self._rendered_details.setdefault(claim['id'],[])):
            return claim_text(claim, context=context, **options)

    def _product_label(self, claim):
        value=product_label(claim,allowed_paths=self._product_detail_paths.get(claim['id'], [])
            if self._product_detail_paths is not None else None)
        if claim.get('target',{}).get('tool')=='curve_fitting' and value==claim['label']:
            shown=self._rendered_details.setdefault(claim['id'],[])
            if ['label'] not in shown:shown.append(['label'])
        return value

    def _claim_label(self, claim, path, original, role='caption'):
        with _presenting({'kind':'claim','ref':claim['id']}, labels=self._labels, method_members=self._method_members,
                detail_paths=self._product_detail_paths.get(claim['id'], []) if self._product_detail_paths is not None else None):
            return _present(path, original, role)

    def _claim_scope(self, claim, context, **options):
        with _presenting({'kind':'claim','ref':claim['id']}, labels=self._labels, method_members=self._method_members,
                detail_paths=self._product_detail_paths.get(claim['id'], []) if self._product_detail_paths is not None else None,
                shown_details=self._rendered_details.setdefault(claim['id'],[])):
            return _scope_caption(claim, context, **options)

    def displayed_detail_paths(self, claim):
        """Actual method fields emitted into this product's exact body span."""
        shown=deepcopy(self._rendered_details.get(claim['id'],[]))
        group=self._detail_groups.get(claim['id'],self._receipt_bundles.get(claim['id'],(None,[claim]))[1])
        for source in group:
            for path in self._rendered_details.get(source['id'],()):
                mapped=None
                if (path[:2]==['target','curve_observation'] or
                        path[:2] in (['target','segmentation_method'],['target','cohort_method'],['target','time_series_method'],['target','attribution_method'],['target','funnel_method'],['target','ab_method'])
                            and claim.get('target',{}).get(path[1])==source.get('target',{}).get(path[1])
                            and claim['target']['parameters']==source['target']['parameters'] or
                        path[:2]==['target','ranking_method']
                            and claim.get('target',{}).get('ranking_method')==source.get('target',{}).get('ranking_method')
                            and claim['target']['parameters']==source['target']['parameters'] or
                        path[:2]==['target','transform_method']
                            and claim.get('target',{}).get('transform_method')==source.get('target',{}).get('transform_method')
                            and claim['target']['parameters']==source['target']['parameters'] or
                        claim.get('target',{}).get('resample_audit') is not None and
                            (path[:2]==['target','resample_audit'] or path==['target','resample_output_rows']) or
                        path[:2]==['target','observed_date_columns']
                            and claim.get('target',{}).get('tool') in {'describe_dataset','transform_data'} or
                        claim.get('target',{}).get('tool')=='describe_dataset' and (
                            path in (['target','source_scope','parameters','start_date'],
                                ['target','source_scope','parameters','end_date'],
                                ['target','source_scope','parameters','filters','date_column'])
                            and claim['target'].get('source_scope')==source['target'].get('source_scope')
                            and claim['scope']['dataset']==source['scope']['dataset'])):
                    try:
                        expected=claim
                        for key in path:expected=expected[key]
                    except (KeyError,IndexError,TypeError):continue
                    if _same_result_cell(source,path,expected):mapped=path
                elif (claim.get('target',{}).get('curve_point') is not None
                        and source['basis_refs'][0]['result_path']==['points']
                        and len(path)==3
                        and path[:2]==['value',claim['basis_refs'][0]['result_path'][1]]
                        and self._curve_cell_covered(claim,[source])):
                    mapped=['target','curve_point',path[2]]
                if mapped is not None and mapped not in shown:shown.append(mapped)
        allowed=self._product_detail_paths.get(claim['id'],[]) if self._product_detail_paths is not None else shown
        return [path for path in shown if path in allowed]

    def _claim_limits(self, claim):
        with _presenting({'kind':'claim','ref':claim['id']}, labels=self._labels, method_members=self._method_members,
                detail_paths=self._product_detail_paths.get(claim['id'], []) if self._product_detail_paths is not None else None):
            return _limitations(claim)

    def _record_emitted_limits(self, claim, notes):
        """Record a fixed range only where its original words are emitted."""
        curve=claim.get('target',{}).get('curve_observation')
        note=_resample_exclusion_note(claim)
        if note is not None and note in notes:
            path=['target','resample_audit','excluded_rows']
            shown=self._rendered_details.setdefault(claim['id'],[])
            if path not in shown:shown.append(path)
        if curve is None:return
        for index,note in zip(claim.get('_limitation_positions',range(len(claim['limitations']))),claim['limitations']):
            if index==curve['range_limitation_index'] and note in notes:
                path=['target','curve_observation','observed_x_range']
                shown=self._rendered_details.setdefault(claim['id'],[])
                if path not in shown:shown.append(path)

    @staticmethod
    def _curve_identity(claim):
        target=claim.get("target",{})
        if target.get("tool")!="curve_fitting":return None
        proofs=[{k:v for k,v in p.items() if k!="result_path"} for p in claim["basis_refs"]]
        if len(proofs)!=1:return None
        scope={k:v for k,v in claim["scope"].items() if k!="time_scope"}
        return encode([proofs,scope,claim["unit"],target.get("metric"),target.get("parameters"),
                       {k:target.get(k) for k in ("curve_display","source_unit_proof","source_unit_proofs")}])

    def bind_reviewed_source_scales(self, declarations):
        """Apply only this composition's accepted declarations to display copies."""
        accepted = {encode(row) for row in declarations}
        for claim in self._presentation_claims.values():
            declaration = claim.get('target', {}).get('source_scale_declaration')
            if declaration is not None and encode(declaration) in accepted:
                claim['target']['_reviewed_source_scale'] = declaration

    def bind_products(self, claims):
        """Compose exact receipt/scope peers, including metadata-only views.

        This never infers equality from rendered text. A leaf shares a curve
        table only when its full proof, method, unit and exact path/value match.
        """
        from copy import deepcopy
        visible=[]
        for claim in claims:
            with _presenting({'kind':'claim','ref':claim['id']},method_members=self._method_members,
                    detail_paths=self._product_detail_paths.get(claim['id'], []) if self._product_detail_paths is not None else None):
                rows=[(i,note) for i,note in enumerate(claim['limitations']) if _limitation_visible(claim,i)]
            visible.append(dict(claim,limitations=[note for _,note in rows],_limitation_positions=[i for i,_ in rows]))
        claims=visible
        self._receipt_bundles = {}
        self._receipt_spans = {}
        self._common_limits = []
        self._comparison_scopes = {}
        self._comparison_headers = {}
        self._shown_comparison_scopes = set()
        self._unknown_unit_shared = set()
        methods = {}
        for claim in claims:
            methods.setdefault((claim.get('target', {}).get('tool'), self._presentation_signature(claim)), []).append(claim)
        shared = {}
        unknown = {}
        for claim in claims:
            if claim.get('unit') is None and claim['scope'].get('dataset'):
                unknown.setdefault(self._presentation_signature(claim), []).append(claim)
        for members in unknown.values():
            if len({c['scope']['dataset'] for c in members})>1:
                self._unknown_unit_shared.update(c['id'] for c in members)
                self._common_limits.append({'text':self._claim_label(members[0], ['unit'], '未声明的单位保持未知。', 'limitation'),
                    'scopes':[c['scope'] for c in members],'claims':[c['id'] for c in members]})
        for method, members in methods.items():
            scopes = list(dict.fromkeys(encode(c['scope']) for c in members))
            if method[0] is None or len(scopes)<2:
                continue
            common = set(members[0]['limitations']).intersection(*(set(c['limitations']) for c in members[1:]))
            # Data-bearing ranges stay in their actual product body span;
            # only fixed policies move to the separate shared footer.
            common.difference_update(note for claim in members
                for index,note in zip(claim.get('_limitation_positions',range(len(claim['limitations']))),claim['limitations'])
                if (claim.get('target',{}).get('curve_observation') is not None
                    and index==claim['target']['curve_observation']['range_limitation_index'])
                    or note==_resample_exclusion_note(claim))
            shared[method] = common
            for note in members[0]['limitations']:
                if note in common:
                    position = members[0]['limitations'].index(note)
                    index = members[0].get('_limitation_positions',range(len(members[0]['limitations'])))[position]
                    self._common_limits.append({'text':self._claim_label(members[0], ['limitations',index], note, 'limitation'),'scopes':[json.loads(s) for s in scopes],
                        'claims':[c['id'] for c in members]})
        # Exact producer notes shared by every selected object of this method
        # become one scoped disclosure. Source-specific notes stay attached.
        self._presentation_claims = {}
        for claim in claims:
            keep = [(index,note) for index,note in zip(claim.get('_limitation_positions',range(len(claim['limitations']))),claim['limitations'])
                if note not in shared.get((claim.get('target',{}).get('tool'),self._presentation_signature(claim)),set())]
            self._presentation_claims[claim['id']] = dict(deepcopy(claim),
                limitations=[note for _,note in keep], _limitation_positions=[index for index,_ in keep])
        claims = list(self._presentation_claims.values())
        windows = {}
        for claim in claims:
            if claim.get('target', {}).get('tool') != 'compare_periods': continue
            heading = _period_heading(claim, (), dates_only=True)
            if heading is not None:
                windows.setdefault((claim['scope']['time_scope'], self._presentation_signature(claim)), []).append(claim)
        for key, members in windows.items():
            sources = list(dict.fromkeys(c['scope']['dataset'] for c in members))
            if len(sources) < 2: continue
            with _presenting({'kind':'claim','ref':members[0]['id']}, labels=self._labels, method_members=self._method_members):
                self._comparison_headers[key] = (_cell(_present(['scope','time_scope'], '共同比较窗口（适用于：', 'heading')) + '、'.join(_cell(n) for n in sources)
                    + '）：' + _period_heading(members[0], (), dates_only=True)
                    + '\n\n' + _cell(_present(['value','change_pct'], '变化率分母为前期值的绝对值；零分母或不可计算的量显示未知。', 'limitation')))
            self._comparison_scopes.update((c['id'], key) for c in members)
        groups = {}
        for claim in claims:
            tool = claim.get('target', {}).get('tool')
            if tool not in {'compare_periods', 'preview_data', 'curve_fitting'}:
                continue
            proofs = [{k:v for k,v in proof.items() if k != 'result_path'}
                      for proof in claim.get('basis_refs', [])]
            if len(proofs) != 1:
                continue
            identity = self._curve_identity(claim) if tool == 'curve_fitting' else None
            key = encode([tool, proofs, claim['scope'], identity,
                          claim['limitations'] if tool == 'preview_data' else [], self._presentation_signature(claim)])
            groups.setdefault(key, []).append(claim)
        # A curve table's exact leaf may omit its table's time caption. This
        # exception does not merge arbitrary windows or mismatched values.
        for key, group in list(groups.items()):
            if key not in groups or not group or group[0]['target'].get('tool') != 'curve_fitting':
                continue
            matches = []
            for other_key, other in groups.items():
                if other_key == key:
                    continue
                if self._presentation_signature(group[0]) != self._presentation_signature(other[0]):
                    continue
                if all(self._curve_cell_covered(c, other) for c in group):
                    matches.append(other_key)
                elif (all(c['target'].get('metric') is None and not c['scope']['time_scope']
                          and c['basis_refs'][0]['result_path'][0] not in ('points','fits','scenarios')
                          for c in group)
                      and any(_curve_table_kind(c) is not None for c in other)
                      and all(self._curve_identity(dict(c,target={**c['target'],
                          'metric':other[0]['target'].get('metric')})) == self._curve_identity(other[0])
                          for c in group)):
                    matches.append(other_key)
            if len(matches) == 1:
                groups[matches[0]].extend(groups.pop(key))
        for key, group in groups.items():
            if len(group) > 1:
                for claim in group:
                    self._receipt_bundles[claim['id']] = (key, group)

    @classmethod
    def _curve_cell_covered(cls, claim, group):
        if claim.get('target', {}).get('tool') != 'curve_fitting':
            return False
        for table in group:
            if _curve_table_kind(table) is None or cls._curve_identity(claim) != cls._curve_identity(table):
                continue
            if claim['scope']['time_scope'] not in ('', table['scope']['time_scope']):
                continue
            path, prefix = claim['basis_refs'][0]['result_path'], table['basis_refs'][0]['result_path']
            if len(path) <= len(prefix) or path[:len(prefix)] != prefix:
                continue
            if _same_result_cell(table['value'], path[len(prefix):], claim['value']):
                return True
        return False

    @staticmethod
    def _comparison_cell_covered(claim, group):
        if claim.get('target', {}).get('tool') != 'compare_periods':
            return False
        path = claim['basis_refs'][0]['result_path']
        if type(claim['value']) not in (int, float, type(None)):
            return False
        # These are the original fields rendered by _business_table. Do not
        # suppress arbitrary descendant metadata merely because values match.
        if not (len(path) == 4 and path[0] == 'metrics' and path[2] == 'exact_aggregates'
                and path[3] in ('period_a','period_b','diff')
                or len(path) == 3 and path[0] == 'metrics' and path[2] in (
                    'change_pct','daily_avg_a','daily_avg_b','daily_avg_diff','daily_avg_change_pct')):
            return False
        for table in group:
            product = table.get('target', {}).get('business_product', {})
            if (table['basis_refs'][0]['result_path'] != ['metrics']
                    or product.get('parameters', {}).get('comparison_output') != 'comparison'
                    or path[1] not in product.get('metrics', [])):
                continue
            if _same_result_cell(table['value'], path[1:], claim['value']):
                return True
        return False

    def _add_receipt_product(self, claim, context, part_id, ref, requirement_ids):
        key, group = self._receipt_bundles[claim['id']]
        self._flush_claims()
        if key not in self._receipt_spans:
            pieces, scalars = [], []
            for item in group:
                if self._comparison_cell_covered(item, group) or self._curve_cell_covered(item, group):
                    continue
                if type(item['value']) in (int, float, type(None)):
                    with _presenting({'kind':'claim','ref':item['id']}, labels=self._labels, method_members=self._method_members):
                        scalars.append([self._product_label(item), _shown_claim_value(item, for_table=True)])
                else:
                    pieces.append(self._claim_text(item, context=context, include_context=False,
                        shared_comparison_scope=item['id'] in self._comparison_scopes))
            if scalars:
                pieces.append(_table([self._claim_label(group[0], ['label'], '指标', 'column_label'),
                    self._claim_label(group[0], ['value'], '已核值与单位', 'column_label')], scalars))
            first = group[0]
            limits = [note for note in dict.fromkeys(self._claim_limits(first))
                      if all(note in self._claim_limits(item) for item in group)]
            # Only common boundaries belong to the shared footer. Keep each
            # differing prerequisite attached to its actual product, including
            # an exact leaf whose value is already visible in a whole table.
            specific = list(dict.fromkeys(note for item in group for note in self._claim_limits(item) if note not in limits))
            applicability = {}
            for note in specific:
                owners = []
                for item in group:
                    if note not in self._claim_limits(item):
                        continue
                    path = item['basis_refs'][0]['result_path']
                    label = ({'points':'实际观测','fits':'拟合模型与误差',
                        'scenarios':'未验证参数情景','effective_n':'有效观测数'}.get(path[0],item['label'])
                        if item['target'].get('tool')=='curve_fitting' and len(path)==1 else self._product_label(item))
                    if label not in owners: owners.append(label)
                applicability.setdefault(tuple(owners), []).append(note)
            for owners, notes in applicability.items():
                content = _cell(notes[0]) if len(notes)==1 else '\n'+'\n'.join('- '+_cell(note) for note in notes)
                pieces.append('、'.join(_cell(label) for label in owners) + '：' + content)
                for item in group:self._record_emitted_limits(item,notes)
            for item in group:
                if item.get('target',{}).get('curve_point') is not None:
                    pieces.append(_cell(self._product_label(item))+'\n\n'+self._claim_scope(item,context))
            scope_first=next((item for item in group if item.get('target',{}).get('curve_point') is None),first)
            scope_text='' if scope_first.get('target',{}).get('curve_point') is not None else self._claim_scope(scope_first,context,include_time=scope_first['id'] not in self._comparison_scopes)
            pieces += [scope_text, '' if first['id'] in self._unknown_unit_shared else _cell(self._claim_label(first, ['unit'], '未声明的单位保持未知。', 'limitation')),
                       '；'.join(_cell(note) for note in limits)]
            for item in group:self._record_emitted_limits(item,limits)
            value = '\n\n'.join(piece for piece in pieces if piece)
            self._receipt_spans[key] = (*self._append_block(value), value)
        start,end,value = self._receipt_spans[key]
        self.trace.append(dict(part_id=part_id,kind='claim',ref=ref,requirement_ids=list(requirement_ids),
            disposition='accepted',reason='',start=start,end=end,rendered_text=value))

    def add(self, value, *, part_id, kind, ref=None, requirement_ids=(), disposition="accepted", reason="",
            purpose=None, claim_refs=(), semantic_reviewed=False, source_turns=(), text_origin=None):
        self._flush_claims()
        start = end = None
        origin = None
        parent_text = None
        if kind == 'text' and disposition == 'accepted' and value is not None and text_origin:
            span = text_origin.get('source', text_origin)
            parent_sha = text_origin.get('parent_sha256', text_origin.get('sha256'))
            substring_sha = text_origin.get('unit_sha256', text_origin.get('substring_sha256'))
            if (type(span.get('start')) is not int or type(span.get('end')) is not int
                    or not 0 <= span['start'] < span['end'] or span['end'] - span['start'] != len(value)
                    or substring_sha != digest(value) or not parent_sha or not text_origin.get('parent_part_id')):
                raise ContractError('text_origin', '保留单元的原文位置或摘要无效。')
            parent_text = text_origin.get('text')
            if parent_text is not None and (digest(parent_text) != parent_sha
                    or parent_text[span['start']:span['end']] != value):
                raise ContractError('text_origin', '保留单元不属于准确原全文。')
            origin = (text_origin['parent_part_id'], parent_sha, tuple(source_turns), span['start'], span['end'])
        identity = (value,tuple(sorted(set(claim_refs))),tuple(sorted(set(source_turns)))) if kind=="text" and semantic_reviewed and source_turns and value is not None else None
        if identity is not None and origin is not None:
            identity += (origin,)
        shared=self._reviewed_text_spans.get(identity) if identity is not None else None
        if shared is not None:
            start,end=shared
            self._last_text_origin = None
        elif value is not None:
            gap = ''
            if origin is not None and self._last_text_origin is not None and parent_text is not None:
                gap = parent_text[self._last_text_origin[4]:origin[3]]
            contiguous = (origin is not None and self._last_text_origin is not None
                and origin[:3] == self._last_text_origin[:3] and origin[3] >= self._last_text_origin[4]
                and (origin[3] == self._last_text_origin[4] or parent_text is not None and not gap.strip())
                and self._last_text_origin[5] == len(self._pieces) - 1)
            leading = (gap if contiguous else parent_text[:origin[3]]
                if parent_text is not None and not parent_text[:origin[3]].strip() else '')
            trailing = (parent_text[origin[4]:] if parent_text is not None
                and not parent_text[origin[4]:].strip() else '')
            start = self._length + (0 if contiguous else 2 if self._pieces else 0) + len(leading)
            end = start + len(value)
            if contiguous:
                self._pieces[-1] += leading + value + trailing
            else:
                self._pieces.append(leading + value + trailing)
            self._length = end + len(trailing)
            self._last_text_origin = (*origin, len(self._pieces) - 1) if origin is not None else None
            if identity is not None:self._reviewed_text_spans[identity]=(start,end)
        else:
            self._last_text_origin = None
        self.trace.append(dict(part_id=part_id,kind=kind,ref=ref,requirement_ids=list(requirement_ids),
            disposition=disposition,reason=reason,start=start,end=end,rendered_text=value))
        if kind == 'request':
            self.trace[-1]['semantic_reviewed'] = semantic_reviewed
        if purpose is not None:
            self.trace[-1].update(purpose=purpose, claim_refs=list(claim_refs), semantic_reviewed=semantic_reviewed)

    def add_claim(self, claim, *, context=(), part_id, ref, requirement_ids=()):
        claim = self._presentation_claims.get(claim['id'], claim)
        if claim.get('target',{}).get('tool')=='run_python':
            value=self._claim_text(claim,context=context)
            if ['value'] not in self._rendered_details.get(ref,()):
                self.add(None,part_id=part_id,kind='claim',ref=ref,requirement_ids=requirement_ids,
                    disposition='unassessed',reason='实际执行数据未核准公开。')
                self.add(value,part_id=part_id+':output_gap',kind='limitation',requirement_ids=requirement_ids)
                return
            self.add(value,part_id=part_id,kind='claim',ref=ref,requirement_ids=requirement_ids)
            return
        scope = self._comparison_scopes.get(claim['id'])
        if scope is not None and scope not in self._shown_comparison_scopes:
            self._flush_claims()
            self.add(self._comparison_headers[scope],part_id='host:window:'+claim['id'],
                     kind='limitation',requirement_ids=requirement_ids)
            self.trace[-1]['scope_claims'] = [ref for ref,key in self._comparison_scopes.items() if key==scope]
            self._shown_comparison_scopes.add(scope)
        if claim['id'] in self._receipt_bundles:
            self._add_receipt_product(claim,context,part_id,ref,requirement_ids)
            return
        key = _scalar_group_key(claim, requirement_ids)
        if key is None:
            self.add(self._claim_text(claim, context=context, shared_unknown_unit=claim['id'] in self._unknown_unit_shared,
                                shared_comparison_scope=scope is not None),
                     part_id=part_id, kind="claim", ref=ref, requirement_ids=requirement_ids)
            return
        self._pending_claims.append((claim, context, part_id, ref, list(requirement_ids)))

    def add_reference_context(self, claim, members, *, source_part_id, requirement_ids):
        tool=claim.get('target',{}).get('tool')
        if tool in {'synthesize_time_series','curve_fitting'} and len(members)>1:
            for member in members:
                self.add_reference_context(claim,[member],source_part_id=source_part_id,requirement_ids=requirement_ids)
            return
        suffix=(':'+members[0]['kind']+':'+(str(members[0]['path'][0])+':'+members[0]['path'][1] if members[0]['path'] else 'scalar')
            if tool in {'synthesize_time_series','curve_fitting'} else '')
        for portion in ('common','specific'):
            shown=[]
            with _presenting({'kind':'claim','ref':claim['id']},labels=self._labels, method_members=self._method_members,
                    detail_paths=self._product_detail_paths.get(claim['id'],[]) if self._product_detail_paths is not None else None,
                    shown_details=shown):
                value=reference_context_text(claim,members,portion=portion)
            if not value:continue
            bindings=[dict(deepcopy(member),part_id=source_part_id) for member in members]
            previous=None;identity=None
            if portion=='common':
                actual=[]
                for path in shown:
                    item=claim
                    for key in path:item=item[key]
                    actual.append([path,item])
                proofs=[{key:value for key,value in row.items() if key!='result_path'} for row in claim['basis_refs']]
                identity=encode([proofs,tool,claim['target']['parameters'],claim['scope'],claim['unit'],actual,value])
                previous=self._reference_contexts.get(identity)
            if previous is None:
                self.add(value,part_id=source_part_id+':method:'+claim['id']+(':'+portion if portion=='common' else suffix+':'+portion),
                    kind='limitation',ref=claim['id'],requirement_ids=requirement_ids)
                previous=self.trace[-1]
                previous.update(scope_claims=[],product_detail_paths=shown,scope_bindings=[])
                if identity is not None:self._reference_contexts[identity]=previous
            previous['scope_claims']=list(dict.fromkeys([*previous['scope_claims'],claim['id']]))
            previous['requirement_ids']=list(dict.fromkeys([*previous['requirement_ids'],*requirement_ids]))
            for binding in bindings:
                if binding not in previous['scope_bindings']:previous['scope_bindings'].append(binding)

    def add_saved_reference_context(self, context, *, source_part_id, requirement_ids):
        """Preserve the actual accepted method words; do not regenerate them."""
        pid='retained:'+context['part_id']
        previous=next((trace for trace in self.trace if trace['part_id']==pid and trace['kind']=='limitation'),None)
        if previous is None:
            self.add(context['text'],part_id=pid,kind='limitation',ref=context.get('ref'),requirement_ids=requirement_ids)
            previous=self.trace[-1]
            previous.update(scope_claims=[],product_detail_paths=deepcopy(context['product_detail_paths']),scope_bindings=[])
        elif previous['rendered_text']!=context['text'] or previous['product_detail_paths']!=context['product_detail_paths']:
            raise ContractError('answer_detail_binding','同一原方法段的保留内容不一致。')
        previous['scope_claims']=list(dict.fromkeys([*previous['scope_claims'],*context['scope_claims']]))
        previous['requirement_ids']=list(dict.fromkeys([*previous['requirement_ids'],*requirement_ids]))
        for row in context['scope_bindings']:
            binding=dict(deepcopy(row),part_id=source_part_id)
            if binding not in previous['scope_bindings']:previous['scope_bindings'].append(binding)
        location={key:previous[key] for key in ('part_id','start','end')}
        for original in context.get('_presentation_traces',()):
            pid='retained:'+original['part_id']
            previous=next((trace for trace in self.trace if trace['part_id']==pid and trace['kind']=='constraint'),None)
            if previous is None:
                previous=dict(deepcopy(original),part_id=pid,owner_ranges=[],requirement_ids=list(requirement_ids),
                              start=None,end=None,rendered_text=None)
                self.trace.append(previous)
            if location not in previous['owner_ranges']:previous['owner_ranges'].append(dict(location))

    def add_requirement_gaps(self, gaps, *, audit_status=None, issue_code=None):
        """One public block per canonical request; every child keeps its trace."""
        groups={}
        for req,status,missing,coverage,reason in gaps:
            key=(req['source_turn'],req['source_request']) if req.get('source_request') else ('requirement',req['id'])
            signature = encode(sorted([{key:row[key] for key in ('path','role','text')}
                for row in self._label_rows if row['owner']=={'requirement_id':req['id']}], key=encode))
            key += (signature,)
            groups.setdefault(key,[]).append((req,status,missing,coverage,reason))
        for number,group in enumerate(groups.values(),1):
            first=group[0][0]
            details=[]
            labels=[]
            for req,status,missing,coverage,_ in group:
                with _presenting({'requirement_id':req['id']},labels=self._labels, method_members=self._method_members):
                    details.extend(_public_gap_details(req,status,missing,coverage))
                    labels.append(_present(['status',status],STATUS_LABELS[status],'status_text'))
            details=list(dict.fromkeys(details))
            if audit_status == 'unavailable':
                with _presenting({'requirement_id':first['id']},labels=self._labels, method_members=self._method_members):
                    details.append(_cell(_present(['gap_context','publication_product_invalidated'], '提交前部分产物失效，相关结果与解释未完成', 'limitation')
                        if issue_code == 'publication_product_invalidated' else
                        _present(['audit_status','unavailable'], '本轮发布前语义审核不可用，待审开放文字未发布', 'limitation')))
            labels='、'.join(_cell(label) for label in dict.fromkeys(labels))
            # Canonical input is preserved in the answer's source snapshot,
            # not copied as unaudited protocol/instruction text into its body.
            with _presenting({'requirement_id':first['id']},labels=self._labels, method_members=self._method_members):
                label=(_cell(_present(['source_request'],'原请求'))+('（'+str(number)+'）' if len(groups)>1 else '')) if first.get('request_root') else _cell(first.get('source_request',first['text']))
            value=label+'：'+labels+'；'+'；'.join(details)+'。'
            span=None
            for req,_,_,_,reason in group:
                self.add(value if span is None else None,part_id='gap:'+req['id'],kind='gap',ref=req['id'],
                    requirement_ids=[req['id']],reason=reason)
                if span is None:span={k:self.trace[-1][k] for k in ('start','end','rendered_text')}
                else:self.trace[-1].update(span)

    def _flush_claims(self):
        pending = self._pending_claims
        if not pending:
            return
        self._pending_claims = []
        groups = {}
        for entry in pending:
            groups.setdefault((_scalar_group_key(entry[0], entry[4]), self._presentation_signature(entry[0])), []).append(entry)
        for group in groups.values():
            self._flush_claim_group(group)

    def _flush_claim_group(self, pending):
        formatted = any(row['owner']=={'kind':'claim','ref':pending[0][0]['id']}
            and (row['role']=='column_label' or row['path']==['scope']) for row in self._label_rows)
        if len(pending) == 1 and not formatted:
            claim, context, pid, ref, rids = pending[0]
            self.add(self._claim_text(claim, context=context), part_id=pid, kind="claim", ref=ref, requirement_ids=rids)
            return
        first, context = pending[0][:2]
        rows = []
        for claim, _, _, _, _ in pending:
            scale = _curve_display_scale(claim)
            path = claim["basis_refs"][0]["result_path"]
            with _presenting({'kind':'claim','ref':claim['id']}, labels=self._labels, method_members=self._method_members,
                detail_paths=self._product_detail_paths.get(claim['id'], []) if self._product_detail_paths is not None else None):
                shown = (_declared_curve_number(claim["value"], scale) if claim["value"] is not None and
                         claim.get("target", {}).get("tool") == "curve_fitting" and len(path) == 3 and path[0] == "points" and path[-1] == "y" and scale in {"fraction", "percentage_points"}
                          else _shown_claim_value(claim, for_table=True))
            rows.append([self._product_label(claim), shown])
        table = _table([self._claim_label(first, ['label'], '指标', 'column_label'),
                        self._claim_label(first, ['value'], '已核值与单位', 'column_label')], rows)
        notes=[]
        for claim,*_ in pending:
            with _presenting({'kind':'claim','ref':claim['id']}, labels=self._labels, method_members=self._method_members,
                detail_paths=self._product_detail_paths.get(claim['id'], []) if self._product_detail_paths is not None else None):
                note = _curve_declared_note(claim)
            if note and note not in notes: notes.append(note)
        if notes:table+="\n\n"+"\n\n".join(notes)
        limits = list(dict.fromkeys(self._claim_limits(first)))
        scopes='\n\n'.join(self._claim_scope(claim,context) for claim,*_ in pending if claim.get('target',{}).get('curve_point') is not None)
        if not scopes:scopes=self._claim_scope(first,context)
        pieces = ([table, scopes, "\n".join("- " + _cell(v) for v in limits)]
                  if first.get("target", {}).get("tool") == "describe_dataset" else
                  [scopes, table, "；".join(_cell(v) for v in limits)])
        value = "\n\n".join(pieces)
        for claim,*_ in pending:self._record_emitted_limits(claim,limits)
        self._append_claim_group(value,pending)

    def add_product(self, kind, product, *, context, part_id, requirement_ids):
        ref = product['id']
        if kind == 'claim':
            self.add_claim(product, context=context, part_id=part_id, ref=ref, requirement_ids=requirement_ids)
        else:
            with _presenting({'kind':kind,'ref':ref}, labels=self._labels, method_members=self._method_members,
                    detail_paths=self._product_detail_paths.get(ref, []) if self._product_detail_paths is not None else None,
                    shown_details=self._rendered_details.setdefault(ref,[]) if kind=='effect' else None):
                value = artifact_text(product) if kind == 'artifact' else effect_text(product)
            self.add(value, part_id=part_id, kind=kind, ref=ref, requirement_ids=requirement_ids)

    def add_hypothesis(self, part, decision):
        with _presenting({'kind':'hypothesis','ref':part['part_id']},labels=self._labels, method_members=self._method_members):
            value=hypothesis_text(part,decision) if decision['disposition']=='accept' else None
        self.add(value,part_id=part['part_id'],kind='hypothesis',ref=part['hypothesis_id'],
            requirement_ids=part['requirement_ids'],
            disposition='accepted' if decision['disposition']=='accept' else decision['disposition'],reason=decision['reason'])

    def _append_claim_group(self,value,pending):
        start, end = self._append_block(value)
        group=[entry[0] for entry in pending]
        for _, _, pid, ref, rids in pending:
            self._detail_groups[ref]=group
            self.trace.append(dict(part_id=pid, kind="claim", ref=ref, requirement_ids=rids,
                                   disposition="accepted", reason="", start=start, end=end, rendered_text=value))

    def _append_block(self, value):
        start = self._length + (2 if self._pieces else 0)
        self._pieces.append(value)
        self._length = start + len(value)
        return start, self._length

    @property
    def body(self):
        self._flush_claims()
        if not self._limits_added:
            self._limits_added = True
            shown_scopes = set()
            for i, note in enumerate(self._common_limits):
                scopes = list(dict.fromkeys(scope.get('dataset') or '当前范围' for scope in note['scopes']))
                owners = list(dict.fromkeys(rid for t in self.trace if t.get('ref') in note['claims']
                    and t['disposition']=='accepted' for rid in t['requirement_ids']))
                scope_key = encode(sorted(set(encode(s) for s in note['scopes'])))
                first = self._presentation_claims[note['claims'][0]]
                prefix = (_cell(self._claim_label(first, ['limitations'], '共同限制（适用于：', 'heading'))+'、'.join(_cell(s) for s in scopes)+'）：'
                          if scope_key not in shown_scopes else '- ')
                shown_scopes.add(scope_key)
                self.add(prefix+_cell(note['text']),
                    part_id='host:limit:'+str(i),kind='limitation',requirement_ids=owners)
                self.trace[-1]['limitation_scope'] = note
        return "\n\n".join(self._pieces)


def rendered_text(answer, row, *, spans=None):
    """Read a member's exact Unicode span from its one accepted public body."""
    start, end = row.get('start'), row.get('end')
    if start is None and end is None:
        return None
    body = answer['body']
    if (type(start) is int and start==end and 0<=start<=len(body)
            and (row.get('content_sha256')==digest('') or row.get('rendered_text')=='')):
        return None
    if (type(start) is not int or type(end) is not int
            or not 0 <= start < end <= len(body)):
        raise ContractError('answer_detail_binding', '正式成员的原正文区间无效。')
    key = (id(body), start, end)
    original = spans.get(key) if spans is not None else None
    if original is None:
        value = body[start:end]
        original = (body, value, digest(value))
        if spans is not None:
            spans[key] = original
    _, value, content_sha256 = original
    # Old immutable originals remain data. Their redundant copy, when present,
    # must agree with the same body/span; no retired writer is resumed.
    if 'rendered_text' in row and row['rendered_text'] != value:
        raise ContractError('answer_detail_binding', '正式成员的原正文区间不一致。')
    if row.get('content_sha256')!=content_sha256 and 'rendered_text' not in row:
        raise ContractError('answer_detail_binding', '正式成员的原正文区间摘要不一致。')
    return value


def accepted_render_rows(answer, kinds=None, *, visible=False, spans=None):
    """Read the producer's accepted trace in saved order."""
    spans = {} if spans is None else spans
    return (row for row in answer.get('render_trace', ())
            if row.get('disposition') == 'accepted'
            and (kinds is None or row.get('kind') in kinds)
            and (not visible or rendered_text(answer, row, spans=spans)))

def rendered_product_refs(answer):
    products = {kind: set() for kind in ('claim', 'artifact', 'effect')}
    for row in accepted_render_rows(answer, products):
        if row.get('ref'):
            products[row['kind']].add(row['ref'])
    return products
