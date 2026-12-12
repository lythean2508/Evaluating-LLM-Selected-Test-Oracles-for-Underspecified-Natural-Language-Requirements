"""Collect and replay Qwen masks for the six additional FastAPI pairs."""

import argparse
from collections import defaultdict
from hashlib import sha256
from itertools import product
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
BASELINE = HERE.parents[1] / 'api' / 'restest-extension'
sys.path.insert(0, str(BASELINE))
import design
import pilot


METHODS = ('llm', 'llm+gate', 'rules')
COUNTS = ('selected', 'supported_available', 'supported_selected',
          'unsupported_selected', 'empty', 'passes_original', 'qualified',
          'mutant_opportunities', 'observable_mutants', 'qualified_detections')


def inputs():
    protocol = HERE / 'protocol.json'
    expected_hash = (HERE / 'protocol.sha256').read_text(encoding='ascii').split()[0]
    if sha256(protocol.read_bytes()).hexdigest() != expected_hash:
        raise ValueError('FastAPI extension protocol differs from its frozen hash')
    pairs = pilot.read_json(protocol)['pairs']
    scenarios, texts, labels, descriptions = {}, {}, {}, {}
    for pair in pairs:
        case = pair['id']
        menu = tuple(candidate['id'] for candidate in pair['candidates'])
        if case in design.SCENARIOS or case in scenarios or len(menu) != len(set(menu)):
            raise ValueError(f'Repeated case or candidate in R{case}')
        scenarios[case] = design.Scenario(str(case), pair['path'], pair['method'], pair['fixture'], menu)
        texts[case] = {variant: pair[variant] for variant in pilot.VARIANTS}
        labels[case] = {variant: set(pair['supported'][variant]) for variant in pilot.VARIANTS}
        if any(not supported or not supported <= set(menu) for supported in labels[case].values()):
            raise ValueError(f'Missing or invalid support labels in R{case}')
        for candidate in pair['candidates']:
            previous = descriptions.setdefault(candidate['id'], candidate['description'])
            if previous != candidate['description']:
                raise ValueError(f'Inconsistent description of {candidate["id"]}')
    if len(scenarios) != 6:
        raise ValueError('Expected six additional FastAPI pairs')
    # The archived prompt renderer uses a fixed description dictionary.
    pilot.DESCRIPTIONS = descriptions
    spec = pilot.read_json(pilot.REPO / 'services/fastapi/spec.json')
    return scenarios, texts, labels, spec


def load_masks(path, scenarios, texts, spec):
    expected = set(product(scenarios, pilot.VARIANTS, pilot.SEEDS))
    masks = {}
    for row in pilot.read_lines(path):
        case, variant, seed = key = row['id'], row['variant'], row['seed']
        if key not in expected or key in masks:
            raise ValueError(f'Unknown or duplicate model call: {key}')
        scenario = scenarios[case]
        settings = row['settings']
        grammar = 'root ::= label ("," label){' + str(len(scenario.checks) - 1) + '}\nlabel ::= [YN]'
        wanted = {'prompt': pilot.make_prompt(texts[case][variant], scenario, spec),
                  'n_predict': 32, 'seed': seed, 'temperature': 0.3,
                  'top_k': 40, 'top_p': 0.95, 'cache_prompt': True, 'grammar': grammar}
        response = row['response']
        if (settings != wanted or response.get('model') != 'qwen-7b-fastapi-extension'
                or response.get('stop') is not True or response.get('truncated') is not False):
            raise ValueError(f'Settings or response mismatch: {key}')
        decisions = response['content'].strip().split(',')
        if len(decisions) != len(scenario.checks) or set(decisions) - {'Y', 'N'}:
            raise ValueError(f'Malformed completion: {key}')
        selection = [check for check, label in zip(scenario.checks, decisions) if label == 'Y']
        if row['selected'] != selection:
            raise ValueError(f'Saved mask differs from completion: {key}')
        masks[key] = set(selection)
    if masks.keys() != expected:
        raise ValueError(f'Incomplete model calls: {len(masks)} of {len(expected)}')
    return masks


def load_observations(path, scenarios):
    observations = defaultdict(dict)
    for row in pilot.read_lines(path):
        case, mutant, checks = row['id'], row['mutant'], row['checks']
        if case not in scenarios or mutant in observations[case]:
            raise ValueError(f'Unknown or duplicate observation: R{case}/{mutant}')
        if set(checks) != set(scenarios[case].checks) or any(type(x) is not bool for x in checks.values()):
            raise ValueError(f'Missing or invalid observations: R{case}/{mutant}')
        observations[case][mutant] = checks
    for pair in pilot.read_json(HERE / 'protocol.json')['pairs']:
        case = pair['id']
        expected = {None, *(f'upstream-{index}' for index in pair['mutant_indices'])}
        if observations[case].keys() != expected:
            raise ValueError(f'Reference or mutant observation inventory differs from the frozen protocol: R{case}')
    return observations


def score_rows(scenarios, texts, labels, masks, observations):
    rows = []
    for case, variant in product(scenarios, pilot.VARIANTS):
        original = observations[case][None]
        mutants = {name: checks for name, checks in observations[case].items() if name is not None}
        supported = labels[case][variant]
        if not all(original[c] for c in supported):
            raise ValueError(f'Reference does not satisfy the frozen support labels: R{case}/{variant}')
        rules = {c for c in scenarios[case].checks
                 if c in design.DESCRIPTIONS and design.rule_agrees(c, texts[case][variant])}
        observable = sum(any(not checks[c] for c in supported) for checks in mutants.values())
        for method in METHODS:
            for seed in (None,) if method == 'rules' else pilot.SEEDS:
                raw = masks[(case, variant, seed)] if seed is not None else None
                chosen = rules if raw is None else raw if method == 'llm' else raw & rules
                passes = bool(chosen) and all(original[c] for c in chosen)
                qualified = passes and chosen <= supported
                kills = [name for name, checks in mutants.items()
                         if qualified and any(not checks[c] for c in chosen)]
                rows.append(dict(id=case, variant=variant, method=method, seed=seed,
                                 selected=len(chosen), supported_available=len(supported),
                                 supported_selected=len(chosen & supported),
                                 unsupported_selected=len(chosen - supported), empty=int(not chosen),
                                 passes_original=int(passes), qualified=int(qualified),
                                 mutant_opportunities=len(mutants), observable_mutants=observable,
                                 qualified_detections=len(kills), selected_ids='|'.join(sorted(chosen)),
                                 qualified_mutant_ids='|'.join(sorted(kills))))
    return rows


def summarize(rows):
    summary = []
    for variant, method in product(pilot.VARIANTS, METHODS):
        subset = [row for row in rows if row['variant'] == variant and row['method'] == method]
        baseline = sum(row['supported_selected'] for row in rows
                       if row['variant'] == variant and row['method'] == 'llm')
        summary.append(dict(variant=variant, method=method, suites=len(subset),
                            supported_retention_denominator=baseline if method == 'llm+gate' else '',
                            **{name: sum(row[name] for row in subset) for name in COUNTS}))
    return summary


def score(path, observation_path, output, scenarios, texts, labels, spec):
    masks = load_masks(path, scenarios, texts, spec)
    observations = load_observations(observation_path, scenarios)
    rows = score_rows(scenarios, texts, labels, masks, observations)
    summary = summarize(rows)
    # Reuse the scored masks under an explicit-code policy for vague error text.
    strict_labels = {**labels, 7: {**labels[7], 'vague': labels[7]['vague'] - {'http_404'}}}
    strict = summarize(score_rows(scenarios, texts, strict_labels, masks, observations))
    state_labels = {**labels, 53: {**labels[53], 'vague': labels[53]['vague'] | {'not_created'}}}
    state = summarize(score_rows(scenarios, texts, state_labels, masks, observations))
    sensitivity = [dict(policy=policy, **row)
                   for policy, results in (('frozen', summary), ('explicit-r7-code', strict),
                                           ('r53-no-creation', state))
                   for row in results if row['variant'] == 'vague']
    output.mkdir(parents=True, exist_ok=False)
    pilot.write_rows(output / 'comparison.csv', rows)
    pilot.write_rows(output / 'summary.csv', summary)
    pilot.write_rows(output / 'label-sensitivity.csv', sensitivity)
    print(f'Validated {len(masks)} completions and {sum(map(len, observations.values()))} observations.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('plan', 'collect', 'score'))
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--port', type=int, default=18921)
    parser.add_argument('--runs', type=Path, default=HERE / 'runs.jsonl')
    parser.add_argument('--observations', type=Path, default=HERE / 'observations.jsonl')
    args = parser.parse_args()
    scenarios, texts, labels, spec = inputs()
    if args.stage == 'plan':
        print(f'Frozen pairs: {", ".join(map(str, scenarios))}. Expected completions: {len(scenarios)*6}.')
    elif args.stage == 'collect':
        args.output.mkdir(parents=True, exist_ok=True)
        pilot.collect(args.output, f'http://127.0.0.1:{args.port}', dataset=texts,
                      scenarios=scenarios, spec=spec, cache_prompt=True)
        load_masks(args.output / 'runs.jsonl', scenarios, texts, spec)
    else:
        score(args.runs, args.observations, args.output, scenarios, texts, labels, spec)


if __name__ == '__main__':
    main()
