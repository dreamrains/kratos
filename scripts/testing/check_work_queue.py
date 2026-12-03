"""Validate that the plan's task queue and its machine-readable mirror agree.

The plan (§7.6) is the single source of truth for what to do next. This script
makes it hard to drift away from it:

- every Q row and Q subtask in §7.6.2 must match the mirror in queue order
- every closed item in §7.5 must appear in the mirror
- the six P-ID classification counts must stay 3 / 9 / 22 / 6 / 56
- a closed item must name an evidence type; a queue item must name a criterion
- retired P items must have no live reference in src/

Usage:
    python scripts/testing/check_work_queue.py
    python scripts/testing/check_work_queue.py --next   # print the next item only
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLAN = ROOT / 'docs/superpowers/plans/2026-11-04-requirements-convergence-plan.md'
MIRROR = ROOT / 'docs/superpowers/plans/2026-12-01-work-queue.json'
EXPECTED_CLASS_COUNTS = {'A': 3, 'B': 9, 'C': 22, 'D': 6, 'E': 56}
QUEUE_ID = r'Q\d{2}(?:-[A-Z0-9]+)?'

RETIRED_SYMBOLS = {
    'P2-04': ['formal_plan_required'],
    'P2-05': ['workflow_projection', 'commit_plan', 'load_execution_plan'],
    'P2-08': ['task_complete', '_close_ledger'],
    'P2-15': ['plan_schema'],
    'P5-01': ['create_task', 'update_task', 'delete_task'],
    'P5-02': ['mcp'],
    'P5-05': ['search_knowledge'],
    'P5-06': ['EvidenceStore'],
    'P5-09': ['rename_dataset'],
}


def _src_hits(symbol: str) -> int:
    out = subprocess.run(['git', '--no-optional-locks', 'grep', '-c', '--', symbol, '--', 'src/'],
                         cwd=ROOT, capture_output=True, text=True)
    total = 0
    for line in out.stdout.splitlines():
        path = line.rsplit(':', 1)[0].replace(chr(92), '/')
        if '/static/vendor/' in path:
            continue
        try:
            total += int(line.rsplit(':', 1)[1])
        except (IndexError, ValueError):
            pass
    return total


def _plan_queue(plan: str) -> list[dict]:
    section = plan.split('#### 7.6.2')[1].split('#### 7.6.3')[0]
    rows = []
    for line in section.split('\n'):
        m = re.match(rf'^\| ({QUEUE_ID}) \| ([^|]+) \| ([^|]+) \| ([^|]+) \| ([^|]+) \|$', line)
        if m:
            rows.append({'id': m.group(1), 'serves': m.group(2).strip(),
                         'action': m.group(3).strip(), 'entry': m.group(4).strip(),
                         'criterion': m.group(5).strip()})
    return rows


def _plan_closed(plan: str) -> list[dict]:
    section = plan.split('### 7.5 ')[1].split('### 7.6 ')[0]
    rows = []
    for line in section.split('\n'):
        m = re.match(r'^\| ([^|]+) \| ([^|]+) \| ([^|]+) \|$', line)
        if not m:
            continue
        ident = m.group(1).strip()
        if ident.startswith(('P', 'T', '能力', '300')) or re.fullmatch(QUEUE_ID, ident):
            rows.append({'id': ident, 'what': m.group(2).strip(), 'evidence': m.group(3).strip()})
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--next', action='store_true', help='print only the first open item')
    args = parser.parse_args()

    plan = PLAN.read_text(encoding='utf-8')
    mirror = json.loads(MIRROR.read_text(encoding='utf-8'))
    problems: list[str] = []

    queue = _plan_queue(plan)
    closed = _plan_closed(plan)
    if not queue:
        problems.append('plan §7.6.2 has no Q rows; the queue must never be empty')
    if not closed:
        problems.append('plan §7.5 has no closed rows')

    mirrored_queue = mirror.get('queue', [])
    planned_ids = [row['id'] for row in queue]
    mirrored_ids = [row['id'] for row in mirrored_queue]
    if len(planned_ids) != len(set(planned_ids)) or len(mirrored_ids) != len(set(mirrored_ids)):
        problems.append('duplicate Q task in plan or mirror')
    if planned_ids != mirrored_ids:
        problems.append('queue order or task IDs differ between plan and mirror')
    mirrored_q = {row['id']: row for row in mirrored_queue}
    for row in queue:
        other = mirrored_q.get(row['id'])
        if other is None:
            problems.append(f'{row["id"]}: in the plan but not in the mirror')
        elif other != row:
            problems.append(f'{row["id"]}: task fields differ between plan and mirror')
        if not row['criterion'] or row['criterion'] in {'—', '-'}:
            problems.append(f'{row["id"]}: no completion criterion')
        if not row['entry'] or row['entry'] in {'—', '-'}:
            problems.append(f'{row["id"]}: no entry point')
    for ident in mirrored_q:
        if ident not in planned_ids:
            problems.append(f'{ident}: in the mirror but no longer in the plan (close it by deleting both)')

    mirrored_c = {r['id']: r for r in mirror.get('closed', ())}
    for row in closed:
        if row['id'] not in mirrored_c:
            problems.append(f'closed {row["id"]}: in the plan but not in the mirror')
        if not row['evidence']:
            problems.append(f'closed {row["id"]}: no evidence type')

    # Classification counts must not drift silently.
    counts: dict[str, int] = {}
    for line in plan.split('| 分类 | 数量 | 处置 |')[1].split('\n\n')[0].split('\n'):
        m = re.match(r'^\| ([A-E]) [^|]+ \| (\d+)', line)
        if m:
            counts[m.group(1)] = int(m.group(2))
    if counts and counts != EXPECTED_CLASS_COUNTS:
        problems.append(f'class counts drifted: {counts} != {EXPECTED_CLASS_COUNTS}')

    # A retired item whose symbol still lives has not retired.
    retired_ids = {r['id'] for r in closed}
    for ident, symbols in RETIRED_SYMBOLS.items():
        if ident not in retired_ids:
            continue
        alive = {s: _src_hits(s) for s in symbols if _src_hits(s)}
        if alive:
            problems.append(f'{ident}: marked closed/retired but still in src/: {alive}')

    if problems:
        print(f'FAIL: {len(problems)} problem(s)')
        for problem in problems:
            print(' -', problem)
        return 1
    if args.next:
        first = queue[0]
        print(f'{first["id"]} ({first["serves"]}): {first["action"]}')
        print(f'  entry: {first["entry"]}')
        print(f'  done when: {first["criterion"]}')
        return 0
    print(f'OK: {len(queue)} queued items, {len(closed)} closed items, classes at {counts or "?"}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
