"""Shared session authorization, comparison products, and accepted-answer checks."""

import json
from copy import deepcopy

from tests.support.execution_authorization import authorization_response, is_authorization_request


def _s3_original_authorization(model,messages,tools,*,permitted):
    """A named original-input oracle on the real independent typed call."""
    assert is_authorization_request(tools)
    value=json.loads(messages[-1]['content'])
    if value['schema']=='request_execution_authorization.v3':
        assert value['proposed_actions'].keys()==value['tool_catalog'].keys()
        assert all(item['name']==value['tool_catalog'][slot]['name']
                   for slot,item in value['proposed_actions'].items())
    else:
        assert value['schema']=='request_execution_authorization.v2'
    model.authorization_requests.append(deepcopy(value))
    return authorization_response(value,permitted=permitted)


def _comparison_products(dataset):
 return [{'kind':'claim','tool':'compare_periods','dataset':dataset,'product_kind':'table',
          'parameters':{'comparison_output':'comparison'}}]


def _s3_assert_workbench_uses_original_accepted_parts(view, answer, prior_answers=()):
    original = {t["ref"]: t["rendered_text"] for accepted in (*prior_answers, answer) for t in accepted["render_trace"]
                if t["kind"] == "claim" and t["disposition"] == "accepted"}
    assert {c["id"]: c["summary"] for c in view["workbench"]["verified_conclusions"]} == original
