"""B.8: a runner can name the original question numbers it executes (Q35).

The launcher only supported a per-scenario prefix, so EP-07 (M06's third
question) could not be expressed without also running questions 1 and 2 and
reusing their uploads and cards. The seven-round protocol forbids exactly that.
"""
import pathlib

import pytest

from scripts.testing.run_p08_real_matrix import MATRIX_CONTRACT_PATH, _frozen_matrix_contract


def _contract(**kwargs):
    return _frozen_matrix_contract(pathlib.Path('.'), 8000, **kwargs)


def test_ep07_selects_only_the_third_original_question():
    contract = _contract(turn_selection={'M06': [3]})
    prompts = contract['scenario_inputs']['M06']['prompts']
    assert len(prompts) == 1, prompts
    # The real EP-07 original: load the promo file and compute net profit.
    assert 'm06_promo' in prompts[0] and 'M06-promo.csv' in prompts[0], prompts[0]
    assert contract['diagnostic_selection'] == {'M06': [3]}
    skipped = {row['turn'] for row in contract['diagnostic_unexecuted_turns']
               if row['scenario'] == 'M06'}
    assert skipped == {1, 2, 4, 5}, skipped


def test_a_prefix_selection_cannot_produce_the_same_thing():
    """A prefix of one runs question 1, not question 3 - the old limitation."""
    contract = _contract(diagnostic_turns={'M06': 1})
    prompt = contract['scenario_inputs']['M06']['prompts'][0]
    assert 'missing_orders' in prompt, prompt
    assert 'm06_promo' not in prompt, prompt


@pytest.mark.parametrize('numbers', [[0], [6], [3, 3], [1, 3], []])
def test_an_invalid_turn_selection_is_refused(numbers):
    with pytest.raises(SystemExit):
        _contract(turn_selection={'M06': numbers})


def test_an_unknown_scenario_is_refused():
    with pytest.raises(SystemExit):
        _contract(turn_selection={'M99': [1]})



def test_seven_round_dispatch_binds_original_uploads_cards_and_sessions():
    from scripts.testing.run_p08_http_matrix import dispatch_preview
    from scripts.testing.run_p08_real_matrix import _selection_scope

    chosen = {'M01':[1], 'M05':[1,2], 'M02':[1], 'M03':[1,2], 'M06':[3]}
    contract = _contract(turn_selection=chosen)
    scope, budgets = _selection_scope(None, chosen, None, 120)
    assert not budgets
    fixtures = {name: name for spec in contract['scenario_inputs'].values() for name in spec['fixtures']}
    rows = dispatch_preview(dict(contract, execution_scope=scope, fixtures=fixtures))['requests']
    assert [(r['scenario'], r['turn']) for r in rows] == [
        ('M01',1), ('M05',1), ('M05',2), ('M02',1), ('M03',1), ('M03',2), ('M06',3)]
    assert rows[0]['request'] == {'message':'什么是 p 值，如何正确解释？'}
    assert [r['request'].get('session_id') for r in rows] == [
        None, None, 'same-session:M05', None, None, 'same-session:M03', None]
    ep7 = rows[-1]
    assert ep7['dependencies'] == [] and ep7['request']['uploads'] == [
        {'filename':'M06-promo.csv', 'sha256':'M06-promo.csv'}]
    assert ep7['confirmation'] == {'kind':'metric_scope_formula', 'datasets':['m06_promo'],
        'effect_column':'incremental_revenue', 'cost_columns':['coupon_cost','channel_cost']}
    assert 'M04' not in contract['scenario_inputs']

def test_fixed_browser_reads_frozen_original_numbers_and_refuses_input_drift():
    from copy import deepcopy
    from scripts.testing.run_p08_real_matrix import _git_head, _source_inventory, original_turns, rehearsal_scenario

    root = pathlib.Path(__file__).resolve().parents[1]
    manifest = dict(_contract(turn_selection={"M06": [3]}), execution_scope=["M06"], call_cap=120,
                    source_commit=_git_head(root), source_inventory=_source_inventory(root))
    spec = rehearsal_scenario(root, manifest, "M06")
    [(number, prompt)] = original_turns(spec)
    assert number == 3 and "incremental_revenue" in prompt
    assert spec["upload_stages"] == [{"before_prompt": 3, "fixtures": ["M06-promo.csv"]}]
    assert spec["confirmations"]["3"]["cost_columns"] == ["coupon_cost", "channel_cost"]
    with pytest.raises(ValueError, match="not selected"):
        rehearsal_scenario(root, manifest, "M04")
    altered = deepcopy(manifest)
    altered["scenario_inputs"]["M06"]["original_turn_numbers"] = [1]
    with pytest.raises(ValueError, match="drifted"):
        rehearsal_scenario(root, altered, "M06")
