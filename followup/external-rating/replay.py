"""Recompute the blinded rating agreement and an external-label sensitivity."""

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
COHORTS = ('fastapi-extension', 'todoapp-mutation')
VARIANTS = ('precise', 'vague')
METHODS = ('llm', 'llm+gate', 'rules')


def load_ratings(path):
    counts = {name: Counter() for name in ('all', *COHORTS)}
    resolved = {name: {} for name in COHORTS}
    ids = set()
    disputed = None
    with path.open(newline='', encoding='utf-8') as stream:
        for row in csv.DictReader(stream):
            cohort = row['cohort']
            key = int(row['requirement_id']), row['variant'], row['candidate_id']
            item = row['item_id']
            if item in ids or key in resolved[cohort] or key[1] not in VARIANTS:
                raise ValueError(f'Duplicate or invalid rating item: {item}')
            ids.add(item)
            a, b, final = (int(row[col]) for col in ('rating_a', 'rating_b', 'adjudicated'))
            if {a, b, final} - {0, 1} or (a == b and final != a):
                raise ValueError(f'Invalid adjudication: {item}')
            if a != b:
                if disputed is not None or (item, cohort, key, final) != (
                    'M095', 'todoapp-mutation', (2, 'vague', 'post.title_validation_field'), 0
                ):
                    raise ValueError(f'Unexpected pre-adjudication disagreement: {item}')
                disputed = item
            counts['all'][a, b] += 1
            counts[cohort][a, b] += 1
            resolved[cohort][key] = final
    if disputed is None or {name: len(items) for name, items in resolved.items()} != dict(zip(COHORTS, (86, 162))):
        raise ValueError('Rating inventory differs from the reported study')
    return counts, resolved, disputed


def agreement(counts):
    total = sum(counts.values())
    both, a_only, b_only, neither = (counts[a, b] for a, b in ((1, 1), (1, 0), (0, 1), (0, 0)))
    a_yes = both + a_only
    b_yes = both + b_only
    agreeing = both + neither
    expected = a_yes * b_yes + (total - a_yes) * (total - b_yes)
    scale = total ** 2
    return {
        'items': total,
        'agreeing': agreeing,
        'both_supported': both,
        'a_supported_only': a_only,
        'b_supported_only': b_only,
        'both_unsupported': neither,
        'observed_agreement': agreeing / total,
        'cohens_kappa': (total * agreeing - expected) / (scale - expected) if scale != expected else None,
    }


def support_sets(menus, ratings):
    expected = {(case, variant, check) for (case, variant), menu in menus.items() for check in menu}
    if ratings.keys() != expected:
        raise ValueError('Rating inventory differs from frozen assertion menus')
    return {
        (case, variant): {check for check in menu if ratings[case, variant, check]}
        for (case, variant), menu in menus.items()
    }


def report_rows(rows, raw_field):
    return {
        f'{row["variant"]}/{row["method"]}': {
            'suites': row['suites'], 'empty': row['empty'],
            'supported_available': row['supported_available'],
            'supported_selected': row['supported_selected'],
            'unsupported_selected': row['unsupported_selected'],
            'retention_denominator': row[raw_field] if row['method'] == 'llm+gate' else None,
            'qualified': row['qualified'],
            'qualified_detections': row['qualified_detections'],
            'mutant_opportunities': row['mutant_opportunities'],
        }
        for row in rows if row['method'] in METHODS
    }


def changed_labels(frozen, external):
    return sum(len(frozen[key] ^ external[key]) for key in frozen)


def score_todoapp(study, ratings):
    import pilot
    import run_todoapp_mutation as todo

    todo.verify_study_hashes(study, ('protocol.json', 'support.json'))
    pairs = todo.verify_protocol(study, pilot.DESCRIPTIONS)
    frozen = todo.load_support(study / 'support.json', pairs)
    menus = {(pair['id'], variant): [c['id'] for c in pair['candidates']]
             for pair in pairs for variant in VARIANTS}
    external = support_sets(menus, ratings)
    path = study / 'observations.jsonl'
    manifest = todo.read_json(study / 'execution-manifest.json')
    if manifest['protocol_sha256'] != todo.checksum(study / 'protocol.json'):
        raise ValueError('TodoApp execution used a different protocol')
    originals, mutants = todo.load_observations(path, pairs, pilot.read_lines, manifest)
    expected = todo.expected_runs(pairs)
    runs = todo.read_runs(study / 'runs.jsonl', expected, pilot.read_lines)
    if runs.keys() != expected.keys():
        raise ValueError('Incomplete TodoApp model runs')

    def summarize(labels):
        rows = list(todo.score_rows(pairs, labels, originals, mutants, runs, pilot.rule_agrees))
        return report_rows(todo.summarize(rows, mutants), 'raw_supported')

    return {
        'changes_from_frozen_labels': changed_labels(frozen, external),
        'frozen': summarize(frozen), 'adjudicated_external': summarize(external),
    }


def score_fastapi(study, ratings):
    import model_study as fast

    original_descriptions = fast.pilot.DESCRIPTIONS
    try:
        scenarios, texts, frozen, spec = fast.inputs()
        masks = fast.load_masks(study / 'runs.jsonl', scenarios, texts, spec)
    finally:
        fast.pilot.DESCRIPTIONS = original_descriptions
    menus = {(case, variant): scenario.checks
             for case, scenario in scenarios.items() for variant in VARIANTS}
    external = support_sets(menus, ratings)
    observations = fast.load_observations(study / 'observations.jsonl', scenarios)

    def summarize(labels):
        rows = fast.score_rows(scenarios, texts, labels, masks, observations)
        return report_rows(fast.summarize(rows), 'supported_retention_denominator')

    return {
        'changes_from_frozen_labels': changed_labels(
            {(case, variant): frozen[case][variant] for case, variant in menus}, external),
        'frozen': summarize(frozen),
        'adjudicated_external': summarize({case: {variant: external[case, variant] for variant in VARIANTS}
                                          for case in scenarios}),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository', type=Path, default=HERE.parents[1])
    parser.add_argument('--check', action='store_true', help='Compare with the archived replay.json')
    args = parser.parse_args()
    followup = args.repository.resolve() / 'followup'
    fastapi, todoapp = (followup / cohort for cohort in COHORTS)
    sys.path[:0] = [str(path) for path in (fastapi, todoapp, followup, followup.parent / 'api/restest-extension')]
    from heldout import verify_frozen

    verify_frozen()
    counts, labels, disputed = load_ratings(HERE / 'paired-labels.csv')
    todoapp_result = score_todoapp(todoapp, labels['todoapp-mutation'])
    fastapi_result = score_fastapi(fastapi, labels['fastapi-extension'])
    result = {
        'agreement_before_adjudication': {name: agreement(count) for name, count in counts.items()},
        'adjudication': {'item_id': disputed, 'supported': False},
        'sensitivity': {'fastapi-extension': fastapi_result, 'todoapp-mutation': todoapp_result},
    }
    if args.check:
        if json.loads((HERE / 'replay.json').read_text(encoding='utf-8')) != result:
            raise SystemExit('Rating replay differs from replay.json')
        print('Verified pre-adjudication agreement and both external-label sensitivity replays.')
    else:
        print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
