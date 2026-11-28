"""Shared comparison products and accepted-answer checks."""
from tests.support.rendered_text import span_text

import json
from copy import deepcopy
def _comparison_products(dataset):
 return [{'kind':'claim','tool':'compare_periods','dataset':dataset,'product_kind':'table',
          'parameters':{'comparison_output':'comparison'}}]


def _s3_assert_exact_evidence(view, answer):
    original={t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    assert {c['id'] for c in view['claims']}==original
    assert view['answer_id']==answer['answer_id'] and view['body']==answer['body']
