"""Review projection preserves original scope and untyped user values."""
import json


def test_lean_claim_preserves_original_scope_and_compact_windows():
    from data_agent.agent.publication.live_review import _lean_claim
    blob = json.dumps({'collection_cutoff': 'unknown', 'columns': {'date': {
        'distinct_values': 14, 'min': '2026-09-07 00:00:00', 'max': '2026-09-20 00:00:00'}}})
    fat = {'id': 'c9', 'label': 'amount·sum', 'value': 120.0, 'unit': None,
           'scope': {'dataset': 'orders', 'time_scope': blob},
           'target': {'tool': 'describe_dataset', 'dataset': 'orders',
                      'metric': 'amount', 'statistic': 'sum'}}
    row = _lean_claim(fat, 'c9', [])
    assert row['range'] == json.loads(blob) and row['value'] == 120.0 and row['dataset'] == 'orders'

    window = {'period_a': ['2026-09-07', '2026-09-13'], 'period_b': ['2026-09-14', '2026-09-20']}
    slim = dict(fat, scope={'dataset': 'orders', 'time_scope': json.dumps(window)})
    row2 = _lean_claim(slim, 'c9', [])
    assert row2.get('range') == window

    already = dict(fat, scope={'dataset': 'orders', 'time_scope': window})
    row3 = _lean_claim(already, 'c9', [])
    assert row3.get('range') == window


def test_untyped_values_keep_fields_with_method_like_names():
    from data_agent.agent.publication.live_review import _lean_claim
    value = {'amount': {'aggregation': {'operator': 'sum'}, 'change_pct': 10.0,
                        'diff': 70.0, 'exact_aggregates': {'diff': 70.0, 'period_a': 700.0, 'period_b': 770.0},
                        'completion_gaps': [], 'percentage_limitation': 'x',
                        'observation': {'period_a': {'effective_rows': 7, 'source_rows': 7}}},
             'orders': {'aggregation': {'operator': 'sum'}, 'diff': 7,
                        'exact_aggregates': {'diff': 7, 'period_a': 70, 'period_b': 77}}}
    row = _lean_claim({'id': 't', 'label': '跨时间窗比较', 'value': value, 'unit': None,
                       'scope': {}, 'target': {}}, 't', [])
    compact = row['value']
    assert compact['amount']['exact_aggregates'] == {'diff': 70.0, 'period_a': 700.0, 'period_b': 770.0}
    # A label and field names cannot confer a typed method/private role.
    # Keep every original amount/order value and the supplied observation.
    assert compact == value
