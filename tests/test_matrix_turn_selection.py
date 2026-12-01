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
