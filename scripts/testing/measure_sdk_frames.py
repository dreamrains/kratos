"""Measure the actual outbound SDK frame for the five paired scenarios.

Runs the sanctioned offline entry once per scenario with an opt-in metrics
file, then aggregates tools, system prompt, history, request bytes and a local
token estimate. No Provider call, no behaviour change: the metrics hook only
records and forwards.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

SCENARIOS = {
    'm01_no_file_first_question':
        'tests/test_unknown_first_answer_review.py::test_ordinary_m01_consultation_and_scoped_followup_survive_cold_open',
    'm02_first_fit':
        'tests/test_n2_publication_simplification.py::test_original_products_reach_same_formal_object_and_cold_export[M02]',
    # The real node builds one LLMClient over a fixed local transport, so the
    # measurement sees actual SDK frames instead of a hand-written author that
    # bypasses the client. The switch only observes; the scenario's own author,
    # prompts and products are the ones this node already uses.
    'm05_exact_rewrite':
        'tests/test_s5_main_turn.py::test_m05_actual_main_client_app_two_turns_preview_reuse_refresh_and_export[None-False]',
    # The real node is parametrised by (author, route); the bare [exact-http]
    # id no longer collects. This is the matrix SDK author on the exact HTTP
    # route, the same business variant the scenario is about.
    'm06_three_cards':
        'tests/test_publication_runtime_semantics.py::test_original_m06_five_prompts_and_three_cards_share_one_session[matrix_sdk-exact-http]',
}


def _rows(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def _summarise(rows):
    if not rows:
        # A run that produced no frame is not a valid measurement, whichever
        # reason it had; the caller reports it as such rather than as zero cost.
        return {'calls': 0, 'measurement': 'no_frames'}
    first = rows[0]
    return {
        'calls': len(rows),
        'tool_count': sorted({row['tool_count'] for row in rows}),
        'tool_schema_bytes': {'first': first['tool_schema_bytes'],
                              'max': max(row['tool_schema_bytes'] for row in rows)},
        'system_bytes': {'first': first['system_bytes'],
                         'max': max(row['system_bytes'] for row in rows)},
        'history_bytes': {'first': first['history_bytes'],
                          'max': max(row['history_bytes'] for row in rows)},
        'request_bytes': {'first': first['request_bytes'],
                          'max': max(row['request_bytes'] for row in rows)},
        'request_tokens_estimate': {'first': first.get('request_tokens_estimate'),
                                    'max': max((row.get('request_tokens_estimate') or 0) for row in rows)},
        'purposes': sorted({str(row.get('purpose')) for row in rows}),
        'purpose_counts': {purpose: sum(row.get('purpose') == purpose for row in rows)
                           for purpose in sorted({str(row.get('purpose')) for row in rows})},
        'paired_catalogue_frames': [row['paired_catalogue'] for row in rows if 'paired_catalogue' in row],
        'provider_usage': 'unavailable: fixed offline transport',
        'tool_names_sample': sorted(set(first.get('tool_names') or [])),
        'measurement': 'valid',
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', default='artifacts/n2c-sdk-baseline')
    parser.add_argument('--python', default=sys.executable)
    args = parser.parse_args(argv)
    out = ROOT / args.out
    (out / 'frames').mkdir(parents=True, exist_ok=True)
    summary = {'schema': 'n2c.sdk_baseline.v1', 'scenarios': {}}
    for name, node in SCENARIOS.items():
        frames = out / 'frames' / (name + '.jsonl')
        frames.write_text('', encoding='utf-8')
        os.environ['DATA_AGENT_SDK_METRICS'] = str(frames)
        os.environ['DATA_AGENT_SDK_METRICS_TEXT'] = '1'
        # The measured scenario is the test node itself. Its own fixed author is
        # constructed directly by that test; nothing substitutes the author here,
        # so the frames come from the real SDK assembly the test uses.
        # Short run-dir: the evidence tree nests deep enough that a long
        # scenario name overflows the Windows path limit.
        stamp = datetime.now().strftime('%H%M%S')
        run_dir = f'tmp/sdkm/{name.split("_")[0]}-{stamp}'
        completed = subprocess.run(
            [args.python, '-I', 'scripts/testing/run_regression.py', 'quick', node,
             '--run-dir', run_dir],
            cwd=ROOT, capture_output=True, text=True)
        rows = _rows(frames)
        measured = _summarise(rows)
        # A scenario is only a valid measurement when the node ran and the SDK
        # actually emitted frames. A failed node, a node that never reached the
        # client, or a business failure each stay distinguishable.
        if completed.returncode != 0:
            measured['measurement'] = 'node_failed'
        elif measured['measurement'] != 'valid':
            measured['measurement'] = 'no_frames'
        summary['scenarios'][name] = {
            'node': node,
            'exit_code': completed.returncode,
            'run_dir': run_dir,
            'frames_file': str(frames.relative_to(ROOT)),
            **measured,
        }
        print(name, 'exit', completed.returncode, 'calls', len(rows),
              'measurement', measured['measurement'])
        if completed.returncode != 0:
            print((completed.stderr or completed.stdout or '')[-800:])
    (out / 'baseline.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
    print('written', out / 'baseline.json')


if __name__ == '__main__':
    main()
