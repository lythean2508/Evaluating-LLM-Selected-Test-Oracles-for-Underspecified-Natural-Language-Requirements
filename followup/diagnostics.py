"""Rescore the saved observations with additional diagnostic baselines."""

from collections import defaultdict
from fractions import Fraction
from itertools import combinations, product
from math import comb
from pathlib import Path

from replay import MODELS, read_rows, write_summary
from pilot import HERE as PILOT, SEEDS, read_json, read_lines
from design import SCENARIOS, rule_agrees
from heldout import evaluation_inputs

HERE = Path(__file__).resolve().parent


def kills(selected, original, mutants):
    if not selected or not all(original[key] for key in selected):
        return 0
    return sum(any(not mutant[key] for key in selected) for mutant in mutants)


def api_diagnostics():
    archive = PILOT / 'results'
    labels = read_json(PILOT / 'semantic_gold.json')
    originals, mutants = {}, defaultdict(list)
    for row in read_lines(archive / 'observations.jsonl'):
        if row['mutant'] is None:
            originals[row['id']] = row['checks']
        else:
            mutants[row['id']].append(row['checks'])

    groups = {'archive-0.5b': archive / 'runs.jsonl'}
    groups.update({model: HERE / 'results' / model / 'api/runs.jsonl' for model in MODELS})
    output, exploratory = [], []
    for cohort, path in groups.items():
        runs = read_lines(path)
        for variant in ('precise', 'vague'):
            selected_runs = [r for r in runs if r['variant'] == variant]
            majority = {}
            for req_id, scenario in SCENARIOS.items():
                requirement_runs = [r for r in selected_runs if r['id'] == req_id]
                majority[req_id] = {key for key in scenario.checks if
                                    2 * sum(key in r['selected'] for r in requirement_runs) > len(SEEDS)}
            for row in selected_runs:
                req_id = row['id']
                menu = set(SCENARIOS[req_id].checks)
                supported = set(labels[str(req_id)][variant])
                original, changes = originals[req_id], mutants[req_id]
                if not all(original[key] for key in supported):
                    raise ValueError(f'Reference labels disagree with the recorded original for {req_id}/{variant}')
                raw = set(row['selected'])
                pruned = raw & supported
                unsupported = raw - supported
                compatible = bool(raw) and all(original[key] for key in raw)
                raw_detections = {i for i, values in enumerate(changes)
                                  if compatible and any(not values[key] for key in raw)}
                supported_detections = {i for i, values in enumerate(changes)
                                        if any(not values[key] for key in pruned)}
                disputed_detections = raw_detections if unsupported else set()
                output.append({
                    'cohort': cohort, 'variant': variant, 'id': req_id, 'seed': row['seed'],
                    'mutant_opportunities': len(changes), 'raw_supported': len(pruned),
                    'raw_unsupported': len(unsupported),
                    'unsupported_passing_original': sum(original[key] for key in unsupported),
                    'raw_compatible_detections': len(raw_detections),
                    'raw_qualified_detections': len(raw_detections) if not unsupported else 0,
                    'gold_pruned_detections': len(supported_detections),
                    'unqualified_detections_also_supported': len(disputed_detections & supported_detections),
                    'unqualified_detections_unsupported_only': len(disputed_detections - supported_detections),
                })
                if cohort == 'archive-0.5b':
                    continue
                # Expectation under uniform selection of the same number of candidates as the raw run.
                # Only nonempty subsets of the support set can pass qualification.
                size = len(raw)
                n_possible = comb(len(menu), size)
                total_random_kills = sum(kills(set(subset), original, changes)
                                         for subset in combinations(sorted(supported), size))
                votes = majority[req_id]
                exploratory.append({
                    'model': cohort, 'variant': variant, 'id': req_id, 'seed': row['seed'],
                    'mutant_opportunities': len(changes),
                    'all_candidates_qualified_kills': kills(menu, original, changes) if menu <= supported else 0,
                    'matched_random_expected_qualified_kills': f'{total_random_kills / n_possible:.12f}',
                    'retrospective_majority_qualified_kills': kills(votes, original, changes) if votes <= supported else 0,
                    'majority_unsupported': len(votes - supported),
                })
    return output, exploratory


def todoapp_deletion():
    req_id, variant = 6, 'precise'
    dataset, scenarios, _ = evaluation_inputs()
    requirement = dataset[req_id][variant]
    rules = {c for c in scenarios[req_id].checks if rule_agrees(c, requirement)}
    rows = []
    for model in MODELS:
        for row in read_lines(HERE / 'results' / model / 'heldout/runs.jsonl'):
            if row['id'] == req_id and row['variant'] == variant:
                raw = set(row['selected'])
                rows.append({'model': model, 'seed': row['seed'], 'rules': '|'.join(sorted(rules)),
                             'raw': '|'.join(sorted(raw)), 'filtered': '|'.join(sorted(rules & raw))})
    return rows


def threshold_abstention():
    rows = read_rows(PILOT.parents[1] / 'controlled/results/oracles.csv')
    groups = [
        ('partial', 'determined', False), ('partial', 'underdetermined', True), ('exact', 'determined', False),
    ]
    output = []
    for variant, group, unknown in groups:
        probes = [r for r in rows if r['method'] == 'abstain' and r['variant'] == variant
                  and (r['gold'] == '?') == unknown]
        output.append({'variant': variant, 'probe_group': group,
                       'abstentions': sum(r['oracle'] == '?' for r in probes), 'probes': len(probes)})
    return output


def relaxed_policy(replayed):
    """Treat HTTP 200 as supported on R2 vague under a relaxed retrieval convention."""
    labels = read_json(PILOT / 'semantic_gold.json')
    output = []
    for model in MODELS:
        rows = read_rows(replayed / model / 'api/comparison.csv')
        for method in ('llm', 'llm+gate'):
            totals = dict.fromkeys(('supported_selected', 'supported_available', 'unsupported_selected',
                                   'selected', 'qualified_kills', 'mutant_opportunities'), 0)
            for row in rows:
                if row['method'] != method or row['variant'] != 'vague':
                    continue
                supported = set(labels[row['id']]['vague'])
                if row['id'] == '2':
                    supported.add('http_200')
                selected = set(filter(None, row['selected_ids'].split('|')))
                totals['supported_selected'] += len(selected & supported)
                totals['supported_available'] += len(supported)
                totals['unsupported_selected'] += len(selected - supported)
                totals['selected'] += len(selected)
                if selected <= supported:
                    totals['qualified_kills'] += int(row['killed_if_passes_original'])
                totals['mutant_opportunities'] += int(row['mutants'])
            output.append({'policy': 'r2_vague_admit_http_200', 'model': model, 'variant': 'vague',
                           'method': method, **totals})
    return output


def leave_one_requirement_out(replayed):
    """Omit one FastAPI requirement together with its repeated mutant observations."""
    comparison = read_rows(replayed / 'api-vague-filtered-by-requirement.csv')
    requirements = sorted({int(row['id']) for row in comparison})
    rows = []
    for excluded in (None, *requirements):
        for model in MODELS:
            kept = [row for row in comparison if row['model'] == model and int(row['id']) != excluded]
            rows.append({'omitted_requirement': excluded if excluded is not None else 'none', 'model': model,
                         'requirements_remaining': len(kept),
                         'qualified_detections': sum(int(row['killed_if_qualified']) for row in kept),
                         'mutant_opportunities': sum(int(row['mutants']) for row in kept)})
    return rows


def matched_filtered_results(replayed):
    """Summarize distinct mutants and resample paired requirement clusters."""
    paired = {model: read_rows(replayed / model / 'api/comparison.csv') for model in MODELS}
    summaries, intervals = [], []
    for variant in ('precise', 'vague'):
        per_model = {}
        for model in MODELS:
            rows = [r for r in paired[model] if r['variant'] == variant and r['method'] == 'llm+gate']
            counts, totals = defaultdict(int), {}
            for row in rows:
                req = int(row['id'])
                totals[req] = int(row['mutants'])
                for mutant in range(totals[req]):
                    counts[req, mutant] += int(bool(int(row['qualified'])) and str(mutant) in row['killed_ids'].split('|'))
            summaries.append({'variant': variant, 'selector': model, 'distinct_mutants': len(counts),
                              'detected_at_least_once': sum(n > 0 for n in counts.values()),
                              'detected_every_seed': sum(n == len(SEEDS) for n in counts.values()),
                              'evaluations_per_mutant': len(SEEDS)})
            per_model[model] = {req: sum(counts[req, m] for m in range(n)) for req, n in totals.items()}
        rules = [r for r in paired[MODELS[0]] if r['variant'] == variant and r['method'] == 'rules']
        rule_detections = sum(int(row['killed_if_qualified']) for row in rules)
        summaries.append({'variant': variant, 'selector': 'rules', 'distinct_mutants': sum(totals.values()),
                          'detected_at_least_once': rule_detections, 'detected_every_seed': '',
                          'evaluations_per_mutant': 1})
        requirements = tuple(sorted(totals))
        for smaller, larger in combinations(MODELS, 2):
            differences = {req: per_model[larger][req] - per_model[smaller][req] for req in requirements}
            values = sorted(100 * sum(differences[r] for r in sample) / (len(SEEDS) * sum(totals[r] for r in sample))
                            for sample in product(requirements, repeat=len(requirements)))

            def percentile(fraction):
                position = fraction * (len(values) - 1)
                lower = int(position)
                return values[lower] + (position - lower) * (values[lower + 1] - values[lower])

            intervals.append({'variant': variant, 'requirement_clusters': len(requirements),
                              'resamples': len(values), 'comparison': f'{larger}_minus_{smaller}',
                              'difference_pp': f'{100 * sum(differences.values()) / (len(SEEDS) * sum(totals.values())):.6f}',
                              'percentile_2_5_pp': f'{percentile(0.025):.6f}',
                              'percentile_97_5_pp': f'{percentile(0.975):.6f}'})
    return summaries, intervals


def menu_sensitivity(replayed):
    """Delete unsupported choices after inference and rescore fixed selection masks."""
    labels = read_json(PILOT / 'semantic_gold.json')
    originals, mutants = {}, defaultdict(list)
    for row in read_lines(PILOT / 'results/observations.jsonl'):
        if row['mutant'] is None:
            originals[row['id']] = row['checks']
        else:
            mutants[row['id']].append(row['checks'])
    inventory = [{'id': req, 'variant': variant, 'candidates': len(scenario.checks),
                  'supported': len(labels[str(req)][variant]),
                  'unsupported': len(scenario.checks) - len(labels[str(req)][variant])}
                 for req, scenario in SCENARIOS.items() for variant in ('precise', 'vague')]
    output = []
    for model in MODELS:
        rows = read_rows(replayed / model / 'api/comparison.csv')
        for variant, method, scenario in product(('precise', 'vague'), ('llm', 'llm+gate'), ('none', 'half', 'all')):
            selected_total = unsupported_total = qualified_total = Fraction(0)
            opportunities = 0
            for row in rows:
                if row['variant'] != variant or row['method'] != method:
                    continue
                req = int(row['id'])
                supported = set(labels[row['id']][variant])
                unsupported = set(SCENARIOS[req].checks) - supported
                remove = {'none': 0, 'half': len(unsupported) // 2, 'all': len(unsupported)}[scenario]
                masks = list(combinations(sorted(unsupported), remove))
                selected = set(filter(None, row['selected_ids'].split('|')))
                kept = [selected - set(mask) for mask in masks]
                selected_total += Fraction(sum(map(len, kept)), len(kept))
                unsupported_total += Fraction(sum(len(s - supported) for s in kept), len(kept))
                qualified_total += Fraction(sum(kills(s, originals[req], mutants[req]) for s in kept if s <= supported), len(kept))
                opportunities += len(mutants[req])
            output.append({'model': model, 'variant': variant, 'method': method, 'unsupported_removed': scenario,
                           'expected_selected': f'{float(selected_total):.6f}',
                           'expected_unsupported': f'{float(unsupported_total):.6f}',
                           'expected_qualified_detections': f'{float(qualified_total):.6f}',
                           'mutant_opportunities': opportunities})
    return inventory, output


def write_diagnostics(destination):
    api, baselines = api_diagnostics()
    write_summary(destination / 'diagnostic-fastapi.csv', api)
    write_summary(destination / 'diagnostic-exploratory-baselines.csv', baselines)
    write_summary(destination / 'diagnostic-todoapp-delete.csv', todoapp_deletion())
    write_summary(destination / 'diagnostic-threshold-abstention.csv', threshold_abstention())
    write_summary(destination / 'diagnostic-relaxed-policy.csv', relaxed_policy(destination / 'replayed'))
    write_summary(destination / 'diagnostic-leave-one-requirement-out.csv',
                  leave_one_requirement_out(destination / 'replayed'))
    distinct, intervals = matched_filtered_results(destination / 'replayed')
    inventory, sensitivity = menu_sensitivity(destination / 'replayed')
    write_summary(destination / 'diagnostic-distinct-mutants.csv', distinct)
    write_summary(destination / 'diagnostic-paired-cluster-bootstrap.csv', intervals)
    write_summary(destination / 'diagnostic-menu-inventory.csv', inventory)
    write_summary(destination / 'diagnostic-fixed-mask-menu-sensitivity.csv', sensitivity)
