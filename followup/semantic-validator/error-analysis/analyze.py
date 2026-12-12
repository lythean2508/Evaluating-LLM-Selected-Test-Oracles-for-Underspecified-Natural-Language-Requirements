"""Reproduce the unsupported Semantic Gate approval inventory from the offline archive."""

import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
from io import StringIO
from itertools import product
import json
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from experiment import MASKS, REPO, frozen_inputs, key, parse_mask
from design import DESCRIPTIONS, SCENARIOS
from heldout import evaluation_inputs
from pilot import SEEDS, VARIANTS, read_json, read_lines
from replay import MODELS, matched_runs, read_rows
from verify import verify_digests


COHORTS = ('api', 'heldout')
FASTAPI_LABELS = 'api/restest-extension/semantic_gold.json'
TODO_LABELS = 'followup/heldout-support.json'
CATEGORIES = (
    'different_request_step', 'measured_outcome_conflict',
    'exact_code_unspecified', 'response_field_unspecified',
)


def verify_source_digests():
    verify_digests()
    digests = {}
    for line in (REPO / 'SHA256SUMS.txt').read_text(encoding='utf-8').splitlines():
        digest, name = line.split('  ', 1)
        digests[name] = digest
    runs = (f'followup/results/{model}/{cohort}/runs.jsonl' for model, cohort in product(MODELS, COHORTS))
    for name in (FASTAPI_LABELS, TODO_LABELS, *runs):
        if sha256((REPO / name).read_bytes()).hexdigest() != digests.get(name):
            raise ValueError(f'Published input digest differs for {name}')


def load_cases():
    verify_source_digests()
    fastapi_labels = read_json(REPO / FASTAPI_LABELS)
    todo_labels = read_json(REPO / TODO_LABELS)
    _, todo_scenarios, _ = evaluation_inputs()
    cases = {}
    for frozen, saved in zip(frozen_inputs(), read_lines(MASKS), strict=True):
        identity = key(frozen)
        cohort, req_id, variant = identity
        if identity in cases or any(saved[name] != value for name, value in frozen.items()):
            raise ValueError(f'Saved gate inputs differ for {identity}')
        approved = parse_mask(saved['response'], frozen['menu'])
        if approved != saved['selected']:
            raise ValueError(f'Saved gate approval list differs for {identity}')
        if cohort == 'api':
            scenario = SCENARIOS[req_id]
            supported = set(fastapi_labels[str(req_id)][variant])
        else:
            scenario = todo_scenarios[req_id]
            supported = set(todo_labels[str(req_id)][variant]['supported'])
        if not supported <= set(frozen['menu']):
            raise ValueError(f'Primary reference contains assertions outside the menu for {identity}')
        cases[identity] = (frozen['menu'], set(approved), supported, f'{scenario.method.upper()} {scenario.path}')
    return cases


def replay_intersections(cases):
    published = {}
    for row in read_rows(HERE.parent / 'per-suite.csv'):
        if row['method'] == 'semantic-intersection':
            identity = (row['model'], row['cohort'], int(row['id']), row['variant'], int(row['seed']))
            if identity in published:
                raise ValueError(f'Duplicate published Semantic Gate suite for {identity}')
            published[identity] = row
    hits = defaultdict(list)
    selected_counts = Counter()
    for model, cohort in product(MODELS, COHORTS):
        results = REPO / 'followup/results' / model / cohort
        runs = matched_runs(results, ('id', 'variant', 'seed'))
        expected = {(req_id, variant, seed) for case_cohort, req_id, variant in cases
                    if case_cohort == cohort for seed in SEEDS}
        if runs.keys() != expected:
            raise ValueError(f'Unexpected set of archived selector runs for {model}/{cohort}')
        for (req_id, variant, seed), run in sorted(runs.items()):
            identity = (cohort, req_id, variant)
            menu, approved, supported, _ = cases[identity]
            raw = parse_mask(run['response'], menu)
            if raw != run['selected']:
                raise ValueError(f'Saved selector approval list differs for {model}/{identity}/{seed}')
            selected = [check for check in raw if check in approved]
            unsupported = [check for check in selected if check not in supported]
            archived = published.pop((model, *identity, seed))
            if ('|'.join(selected), str(len(unsupported))) != (archived['selected_ids'], archived['unsupported_selected']):
                raise ValueError(f'Replayed intersection differs for {model}/{identity}/{seed}')
            selected_counts[identity] += len(selected)
            for check in unsupported:
                hits[(*identity, check)].append(f'{model}:{seed}')
    if published:
        raise ValueError('Unmatched published Semantic Gate suites')
    return selected_counts, hits


def build_inventory(cases, hits):
    notes = {}
    for row in read_rows(HERE / 'audit-codes.csv'):
        identity = (row['cohort'], int(row['id']), row['variant'], row['assertion_id'])
        if identity in notes or row['category'] not in CATEGORIES or not row['audit_rationale'].strip():
            raise ValueError(f'Invalid audit code for {identity}')
        notes[identity] = row

    inventory = []
    for identity, (menu, approved, supported, operation) in cases.items():
        for position, check in enumerate(menu, 1):
            if check in approved - supported:
                note = notes.pop((*identity, check))
                runs = hits.get((*identity, check), [])
                inventory.append(dict(
                    cohort=identity[0], id=identity[1], variant=identity[2], assertion_id=check,
                    measured_operation=operation, candidate_position=position, candidate_text=DESCRIPTIONS[check],
                    supported_ids='|'.join(item for item in menu if item in supported), category=note['category'],
                    audit_rationale=note['audit_rationale'], unsupported_intersections=len(runs),
                    selector_runs='|'.join(runs),
                ))
    if notes:
        raise ValueError(f'Audit codes without a corresponding unsupported approval: {sorted(notes)}')
    return inventory


def summarize(cases, selected_counts, inventory):
    groups = []
    for cohort, variant in (*product(COHORTS, (*VARIANTS, 'all')), ('all', 'all')):
        identities = {identity for identity in cases if (cohort in ('all', identity[0])
                                                         and variant in ('all', identity[2]))}
        rows = [row for row in inventory if (row['cohort'], row['id'], row['variant']) in identities]
        groups.append(dict(
            cohort=cohort, variant=variant, gate_masks=len(identities),
            candidate_decisions=sum(len(cases[identity][0]) for identity in identities),
            approved_checks=sum(len(cases[identity][1]) for identity in identities),
            gate_masks_with_unsupported_approvals=len({(row['cohort'], row['id'], row['variant']) for row in rows}),
            unique_unsupported_approvals=len(rows),
            unique_unsupported_approvals_in_intersections=sum(row['unsupported_intersections'] > 0 for row in rows),
            intersected_suites=len(identities) * len(MODELS) * len(SEEDS),
            intersected_checks=sum(selected_counts[identity] for identity in identities),
            unsupported_intersections=sum(row['unsupported_intersections'] for row in rows),
        ))
    categories = []
    for category in CATEGORIES:
        for cohort in (*COHORTS, 'all'):
            rows = [row for row in inventory if row['category'] == category and (cohort == 'all' or row['cohort'] == cohort)]
            categories.append(dict(
                category=category, cohort=cohort, unique_unsupported_approvals=len(rows),
                unsupported_intersections=sum(row['unsupported_intersections'] for row in rows),
            ))
    return dict(by_cohort_variant=groups, by_category=categories)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check', action='store_true', help='Check committed outputs against a fresh offline replay.')
    mode.add_argument('--output', type=Path, help='Directory for the regenerated outputs.')
    args = parser.parse_args()

    cases = load_cases()
    selected_counts, hits = replay_intersections(cases)
    inventory = build_inventory(cases, hits)
    summary = summarize(cases, selected_counts, inventory)
    csv_output = StringIO(newline='')
    writer = csv.DictWriter(csv_output, fieldnames=list(inventory[0]), lineterminator='\n')
    writer.writeheader()
    writer.writerows(inventory)
    outputs = {'unsupported-approvals.csv': csv_output.getvalue(),
               'summary.json': json.dumps(summary, indent=2) + '\n'}
    if args.output:
        args.output.mkdir(parents=True, exist_ok=True)
    for name, content in outputs.items():
        if args.check:
            if (HERE / name).read_bytes() != content.encode('utf-8'):
                raise ValueError(f'Error analysis replay differs from {name}')
        else:
            (args.output / name).write_bytes(content.encode('utf-8'))
    total = summary['by_cohort_variant'][-1]
    print(f"Replayed {total['gate_masks']} Semantic Gate masks and {total['intersected_suites']} intersections. "
          f"Found {total['unique_unsupported_approvals']} unsupported approvals and "
          f"{total['unsupported_intersections']} unsupported intersection instances.")


if __name__ == '__main__':
    main()
