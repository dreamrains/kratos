import base64
import json

import numpy as np
import plotly.graph_objects as go
import pytest

from data_agent.tools.chart_contract import validate_figure_renderability


@pytest.mark.parametrize("kind", ["scatter", "bar", "heatmap"])
@pytest.mark.parametrize("valid", [True, False])
def test_renderability_survives_plotly_binary_roundtrip(kind, valid):
    values = np.array([1.5, np.nan]) if valid else np.array([np.nan, np.inf])
    trace = go.Heatmap(z=values.reshape(1, 2)) if kind == "heatmap" else getattr(go, kind.title())(y=values)
    figure = go.Figure(trace)
    expected = validate_figure_renderability(figure)
    assert bool(expected) is not valid
    reloaded = go.Figure(json.loads(figure.to_json()))
    assert validate_figure_renderability(reloaded) == expected


@pytest.mark.parametrize("payload", [
    {"dtype":"f8","bdata":"not-base64"},
    {"dtype":"O","bdata":base64.b64encode(b"12345678").decode()},
    {"dtype":"f8","bdata":base64.b64encode(b"x").decode()},
    {"dtype":"f8","bdata":base64.b64encode(np.array([1.]).tobytes()).decode(),"shape":"2, 3"},
])
def test_malformed_binary_payload_does_not_bypass_finite_value_guard(payload):
    from types import SimpleNamespace
    figure = SimpleNamespace(data=[SimpleNamespace(type="scatter", y=payload)])
    assert validate_figure_renderability(figure)


@pytest.mark.parametrize('coordinate',[200000000000000001,200000000000000002])
@pytest.mark.parametrize('axis',['x','y'])
def test_actual_integer_precision_risk_is_independent_of_column_words(coordinate,axis):
    fields={'x':[1],'y':[2]};fields[axis]=[coordinate]
    figure=go.Figure(go.Scatter(**fields))
    error=validate_figure_renderability(figure)
    assert 'integer values' in error
    assert validate_figure_renderability(go.Figure(json.loads(figure.to_json())))==error
    fields[axis]=[str(coordinate)]
    categorical=go.Figure(go.Scatter(**fields))
    categorical.update_layout(**{axis+'axis':{'type':'category'}})
    assert not validate_figure_renderability(categorical)


def test_exactly_representable_large_integer_is_not_rejected_by_a_magnitude_rule():
    assert not validate_figure_renderability(go.Figure(go.Scatter(x=[200000000000000000],y=[1])))


@pytest.mark.parametrize('coordinate',['200000000000000001','2.00000000000000001e17','200000000000000001.0'])
def test_original_integer_string_precision_is_checked_before_renderer_numeric_coercion(coordinate):
    figure=go.Figure(go.Scatter(x=[1],y=[coordinate]))
    assert 'integer values' in validate_figure_renderability(figure)
    assert validate_figure_renderability(go.Figure(json.loads(figure.to_json())))==validate_figure_renderability(figure)
    figure.update_yaxes(type='category')
    assert not validate_figure_renderability(figure)


@pytest.mark.parametrize('coordinate',['200000000000000000','2e17','200000000000000000.0'])
def test_exactly_representable_integer_strings_keep_numeric_plot_qualification(coordinate):
    assert not validate_figure_renderability(go.Figure(go.Scatter(x=[1],y=[coordinate])))
