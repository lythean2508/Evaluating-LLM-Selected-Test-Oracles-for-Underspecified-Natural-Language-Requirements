"""Reproduce FastAPI annotation agreement and scoring under unanimous labels."""

from collections import Counter, defaultdict
from fractions import Fraction
from itertools import product
from pathlib import Path

from replay import MODELS, read_rows, write_summary
from design import SCENARIOS
from diagnostics import kills
from pilot import HERE as PILOT, VARIANTS, read_json, read_lines


HERE = Path(__file__).resolve().parent


def load_ratings():
    expected = {(req, variant, assertion) for req, scenario in SCENARIOS.items()
                for variant, assertion in product(VARIANTS, scenario.checks)}
    ratings = {}
    for row in read_rows(HERE / 'annotation-labels.csv'):
        key = int(row['id']), row['variant'], row['assertion']
        labels = row['rater_a'], row['rater_b']
        if key in ratings or set(labels) - {'0', '1'}:
            raise ValueError(f'Duplicate or invalid rating for {key}')
        ratings[key] = tuple(map(int, labels))
    if ratings.keys() != expected:
        raise ValueError('The ratings must cover the frozen FastAPI requirement variants and candidates')
    return ratings


def agreement(ratings, baseline):
    for variant in (*VARIANTS, 'all'):
        counts = Counter()
        baseline_agreement = 0
        for (req, version, assertion), labels in ratings.items():
            if variant != 'all' and version != variant:
                continue
            counts[labels] += 1
            baseline_agreement += labels == (int(assertion in baseline[req, version]),) * 2
        a, b, c, d = (counts[1, 1], counts[1, 0], counts[0, 1], counts[0, 0])
        n = a + b + c + d
        observed = Fraction(a + d, n)
        expected = Fraction((a + b) * (a + c) + (c + d) * (b + d), n * n)
        yield dict(variant=variant, items=n, both_supported=a, a_only_supported=b, b_only_supported=c,
                   both_unsupported=d, observed_agreement=f'{float(observed):.6f}',
                   expected_agreement=f'{float(expected):.6f}',
                   cohens_kappa='' if expected == 1 else f'{float((observed - expected) / (1 - expected)):.6f}',
                   both_match_baseline=baseline_agreement)


def rescore(replayed, policies):
    originals, mutants = {}, defaultdict(list)
    for row in read_lines(PILOT / 'results/observations.jsonl'):
        if row['mutant'] is None:
            originals[row['id']] = row['checks']
        else:
            mutants[row['id']].append(row['checks'])
    groups = defaultdict(list)
    for model in MODELS:
        for row in read_rows(replayed / model / 'api/comparison.csv'):
            method = row['method']
            if method == 'rules':
                if model == MODELS[0]:
                    groups['rules', row['variant'], method].append(row)
            else:
                groups[model, row['variant'], method].append(row)
    for name, support in policies.items():
        for (model, variant, method), rows in groups.items():
            totals = dict.fromkeys(('suites', 'selected', 'supported_available', 'supported_selected',
                                    'unsupported_selected', 'qualified_suites', 'qualified_detections',
                                    'mutant_opportunities', 'observable_mutant_opportunities'), 0)
            pruned = 0 if method == 'llm' else None
            for row in rows:
                req = int(row['id'])
                supported = support[req, variant]
                selected = set(filter(None, row['selected_ids'].split('|')))
                original, changes = originals[req], mutants[req]
                grounded = selected & supported
                qualified = bool(int(row['passes_original'])) and selected <= supported
                totals['suites'] += 1
                totals['selected'] += len(selected)
                totals['supported_available'] += len(supported)
                totals['supported_selected'] += len(grounded)
                totals['unsupported_selected'] += len(selected - supported)
                totals['qualified_suites'] += qualified
                totals['qualified_detections'] += int(row['killed_if_passes_original']) if qualified else 0
                totals['mutant_opportunities'] += len(changes)
                totals['observable_mutant_opportunities'] += kills(supported, original, changes)
                if pruned is not None:
                    pruned += kills(grounded, original, changes)
            yield dict(label_set=name, model=model, variant=variant, method=method, **totals,
                       reference_pruned_detections=pruned)


def write_annotation_results(destination):
    ratings = load_ratings()
    original = read_json(PILOT / 'semantic_gold.json')
    baseline = {(req, variant): set(original[str(req)][variant])
                for req, variant in product(SCENARIOS, VARIANTS)}
    write_summary(destination / 'diagnostic-human-annotation-agreement.csv', list(agreement(ratings, baseline)))
    consensus = {key: set() for key in baseline}
    for (req, variant, assertion), (a, b) in ratings.items():
        if a != b:
            raise ValueError(f'An adjudicated label is required for {(req, variant, assertion)}')
        if a:
            consensus[req, variant].add(assertion)
    write_summary(destination / 'diagnostic-human-annotation-fastapi.csv',
                  list(rescore(destination / 'replayed', {'baseline': baseline, 'human_consensus': consensus})))
