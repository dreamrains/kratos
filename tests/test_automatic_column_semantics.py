import pandas as pd
import pytest

from data_agent.tools.auto_insight import _generate_observations
from data_agent.tools.data_clean import infer_column_type
from data_agent.tools.data_understand import _classify_columns
from data_agent.utils.data_features import scan_data_quality


@pytest.mark.parametrize('name', ['user_id', 'userId', '主用户ID', '订单编号'])
def test_identifier_name_is_only_a_candidate_and_does_not_control_type_advice(name):
    values = ['20250101', '20250102'] * 10
    df = pd.DataFrame({name: values, '售价': [12, 45] * 10})
    classified = _classify_columns(df)
    assert classified['id_columns'] == [{'column':name,'unique_count':2,'status':'candidate_only'}]
    assert scan_data_quality(df)['columns'][name]['type']=='date'
    advice=infer_column_type(df[name])
    assert advice['suggested_type']=='datetime'
    assert advice['name_hints']['identifier'] and advice['name_hints']['status']=='candidate_only'
    assert df[name].tolist() == values
    assert [m['column'] for m in classified['key_metrics']] == ['售价']


@pytest.mark.parametrize('name', ['paid', 'bid', 'liquidity', 'user_id_count'])
def test_id_substrings_and_aggregated_counts_are_not_identifiers(name):
    df = pd.DataFrame({name: range(20)})
    assert not _classify_columns(df)['id_columns']


@pytest.mark.parametrize('name', ['售价', '实收金额', '代金券面值(分)', 'unit_price', 'revenue'])
def test_low_cardinality_monetary_values_remain_numeric_without_guessing_units(name):
    series = pd.Series([12, 45] * 10, name=name)
    assert infer_column_type(series)['suggested_type']=='category_maybe'
    assert scan_data_quality(series.to_frame())['columns'][name]['type'] == 'numeric'
    assert infer_column_type(pd.Series([0, 1] * 10, name='status'))['suggested_type'] == 'category_maybe'


def test_automatic_observations_do_not_change_numeric_eligibility_when_a_column_is_renamed():
    df = pd.DataFrame({
        'user_id': [700000000000000000, 900000000000000000] * 10,
        '支付时间': pd.date_range('2026-04-07', periods=20),
        '商品名称': ['周卡', '月卡'] * 10,
        '售价': [12, 45] * 10,
    })
    before = df.copy(deep=True)
    observations = _generate_observations(df, 'full')
    renamed=_generate_observations(df.rename(columns={'user_id':'series_x'}),'full')
    assert observations and any('售价' in item for item in observations)
    assert [item.replace('user_id','series_x') for item in observations]==renamed
    pd.testing.assert_frame_equal(df, before)


def test_numeric_name_hint_does_not_deny_explicit_axes_and_grouped_categories():
    from data_agent.tools.chart_contract import infer_chart_value_role, validate_chart_request
    df = pd.DataFrame({'user_id': [10, 20] * 10, 'revenue': range(20)})
    assert infer_chart_value_role(df.user_id)=='measure'
    assert validate_chart_request(df,'scatter','user_id',['revenue']).valid
    assert validate_chart_request(df,'line','user_id',['revenue']).valid
    grouped = df.groupby('user_id', as_index=False).revenue.sum()
    assert validate_chart_request(grouped, 'bar', 'user_id', ['revenue']).valid


@pytest.mark.parametrize('chart_type', ['bar', 'line', 'box', 'pie'])
def test_numeric_named_identifiers_use_actual_values_and_count_remains_explicit(chart_type):
    from data_agent.tools.chart_contract import validate_chart_request
    df = pd.DataFrame({'group': ['a', 'b'], 'user_id': [123, 456]})
    result = validate_chart_request(df, chart_type, 'group', ['user_id'])
    assert result.valid and result.dataframe['user_id'].tolist()==[123,456]
    counted = validate_chart_request(df, chart_type, 'group', ['user_id'], aggregation='count')
    assert counted.valid == (chart_type in {'bar', 'line', 'pie'})


@pytest.mark.parametrize('name',['user_id','grid_x','用户编号','amount'])
def test_actual_nonnumeric_values_still_fail_explicit_numeric_chart_axes(name):
    from data_agent.tools.chart_contract import validate_chart_request
    frame=pd.DataFrame({name:['bad','unknown'],'y':[1,2]})
    assert validate_chart_request(frame,'scatter',name,['y']).error_code=='invalid_scatter_measure'


@pytest.mark.parametrize('name', ['用户平均金额', '用户数', 'customer_count', 'user_id_count'])
def test_named_measures_are_not_identifiers_just_because_they_mention_users(name):
    from data_agent.tools.chart_contract import infer_chart_value_role
    assert infer_chart_value_role(pd.Series([10, 20],name=name)) == 'measure'
