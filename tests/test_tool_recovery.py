"""Technical recovery through current admission, with the original code and numeric inputs."""
import json

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import native_operation_request, native_method_call, native_tool_receipt


def _sales(engine, *, date='date', values=range(20, 40)):
    loop, _ = engine
    persist_original_data(loop, 'sales', pd.DataFrame({
        date: pd.date_range('2026-01-01', periods=20), 'revenue': list(values)}))
    return loop


def _python(engine, code, outputs, *, purpose=''):
    loop, _ = engine
    native_operation_request(loop, '仅运行本段受限Python，输入表为空，保完整输出及真实错误：\n' + code,
                             ['run_python'])
    return json.loads(native_method_call(loop, 'run_python', code, inputs=[], outputs=outputs, purpose=purpose))


def test_forecast_rejects_retired_simple_method_with_string_periods(engine):
    loop = _sales(engine)
    native_operation_request(loop, '预测sales.revenue；非法方法或期数类型必须在执行前拒绝。', ['forecast'])
    receipt, result = native_tool_receipt(loop, 'automatic', 'forecast',
        {'name': 'sales', 'target_col': 'revenue', 'date_col': 'date', 'periods': '3', 'method': 'simple'})
    # Preserve the original double-invalid input. Both fields are invalid in
    # the actual public schema; no raw direct-function coercion is restored.
    assert not receipt and result['error_type'] == 'invalid_tool_arguments'
    assert result['phase'] == 'admission'
    fields = {row['path'][0] for row in json.loads(result['error'])}
    assert fields == {'method', 'periods'}
    assert not loop.context.analysis_state.tool_receipts


def test_forecast_rejects_invalid_periods_with_structured_error(engine):
    loop = _sales(engine, values=range(20))
    native_operation_request(loop, '预测sales.revenue；期数必须是合法整数。', ['forecast'])
    receipt, result = native_tool_receipt(loop, 'automatic', 'forecast',
        {'name': 'sales', 'target_col': 'revenue', 'date_col': 'date', 'periods': 'abc', 'method': 'auto'})
    # The retired simple-method error is owned by the preceding case. A
    # supported method lets this independent periods oracle reach its field.
    assert not receipt and result['error_type'] == 'invalid_tool_arguments'
    assert result['phase'] == 'admission' and result['path'] == ['periods']


def test_forecast_infers_date_column_when_missing(engine):
    loop = _sales(engine, date='biz_date')
    native_operation_request(loop, '用sales当前revenue做auto预测未来2期，日期列按实际类型识别。', ['forecast'])
    result = json.loads(native_method_call(loop, 'forecast', 'sales', target_col='revenue', periods=2, method='auto'))
    assert result['date_col'] == 'biz_date' and len(result['forecast']) == 2


def test_run_python_sandbox_error_contains_recovery_hint(engine):
    result = _python(engine, "open('x.txt').read()", [{'key': 'calculation', 'kind': 'table'}])
    assert result['error_type'] == 'sandbox_violation'
    assert 'describe_dataset' in ' '.join(result['alternatives'])


def test_run_python_result_marks_fallback_policy_and_purpose(engine):
    result = _python(engine, "result={'calculation':1 + 1}",
                     [{'key': 'calculation', 'kind': 'measurement'}],
                     purpose='quick unsupported calculation check')
    assert '2' in result['result'] and result['result_data'] == {'calculation': 2}
    assert result['result_data_status'] == 'available' and result['dataset_reads'] == []
    assert result['fallback_policy']['role'] == 'supplemental'
    assert result['fallback_policy']['purpose'] == 'quick unsupported calculation check'


def test_run_python_accepts_safe_pandas_numpy_imports(engine):
    result = _python(engine,
        "import pandas as pd\nimport numpy as np\nresult = {'calculation':float(pd.Series(np.array([1, 2, 3])).mean())}",
        [{'key': 'calculation', 'kind': 'measurement'}])
    assert result['result_data'] == {'calculation': 2.0}


def test_run_python_exposes_safe_datetime_helpers(engine):
    result = _python(engine,
        "from datetime import datetime, timedelta, timezone\n"
        "result = {'calculation':{'iso':(datetime(2026, 9, 6, tzinfo=timezone.utc) + timedelta(days=1)).isoformat()}}",
        [{'key': 'calculation', 'kind': 'table'}])
    assert result['result_data']['calculation']['iso'] == '2026-09-07T00:00:00+00:00'


def test_run_python_rejects_imports_outside_the_allowlist(engine):
    result = _python(engine, "import pathlib\nresult = pathlib.Path('.')",
                     [{'key': 'calculation', 'kind': 'table'}])
    assert result['error_type'] == 'sandbox_violation' and '可用模块' in result['error']


def test_sandbox_runtime_rejects_submodule_import_with_recovery_guidance():
    from data_agent.tools.sandbox import _build_safe_globals
    with pytest.raises(ImportError, match='native analysis tool'):
        _build_safe_globals({})['__builtins__']['__import__']('numpy._core._methods')
