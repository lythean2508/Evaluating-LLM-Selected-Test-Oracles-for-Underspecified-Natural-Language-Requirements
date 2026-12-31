"""Collect paired selections and score saved observations on held-out REST services."""

import argparse
import csv
import json
from collections import defaultdict
from hashlib import sha256
from itertools import product
from pathlib import Path
import sys
from time import perf_counter
from urllib.request import ProxyHandler, Request, build_opener


ALIAS = 'qwen-7b-service-transfer'


def load_protocol(folder):
    path = folder / 'protocol.json'
    expected = (folder / 'protocol.sha256').read_text(encoding='utf-8-sig').split()[0]
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError(f'Frozen protocol hash differs: {path}')
    protocol = json.loads(raw)
    if len(protocol['pairs']) < 3:
        raise ValueError('At least three pairs are needed in this exploratory follow-up.')
    ids = [pair['id'] for pair in protocol['pairs']]
    if any(type(case) is not int for case in ids) or len(ids) != len(set(ids)):
        raise ValueError('Requirement IDs must be unique integers within a service.')
    return protocol['pairs']


def make_inputs(pairs, pilot, design):
    scenarios, texts, labels, plans = {}, {}, {}, {}
    for pair in pairs:
        case = pair['id']
        candidates = pair['candidates']
        descriptions = {candidate['id']: candidate['description'] for candidate in candidates}
        if len(descriptions) != len(candidates) or not 2 <= len(candidates) <= 16:
            raise ValueError(f'Invalid candidate menu: {case}')
        path, method = pair['path'], pair['method'].lower()
        scenarios[case] = design.Scenario(str(case), path, method, pair['fixture'], tuple(descriptions))
        texts[case] = {variant: pair[variant] for variant in pilot.VARIANTS}
        labels[case] = {variant: set(pair['supported'][variant]) for variant in pilot.VARIANTS}
        if any(not supported or not supported <= descriptions.keys() for supported in labels[case].values()):
            raise ValueError(f'Invalid support labels: {case}')
        pilot.DESCRIPTIONS = descriptions
        spec = {'paths': {path: {method: pair['operation']}}}
        grammar = 'root ::= label ("," label){' + str(len(candidates) - 1) + '}\nlabel ::= [YN]'
        for variant, seed in product(pilot.VARIANTS, pilot.SEEDS):
            plans[case, variant, seed] = {
                'prompt': pilot.make_prompt(texts[case][variant], scenarios[case], spec),
                'n_predict': 32, 'seed': seed, 'temperature': 0.3, 'top_k': 40, 'top_p': 0.95,
                'cache_prompt': True, 'grammar': grammar,
            }
    return scenarios, texts, labels, plans


def decode(response, checks):
    decisions = response['content'].strip().split(',')
    if (len(decisions) != len(checks) or set(decisions) - {'Y', 'N'} or response.get('model') != ALIAS
            or response.get('stop') is not True or response.get('truncated') is not False):
        raise ValueError('Malformed or incomplete model completion.')
    return [check for check, decision in zip(checks, decisions) if decision == 'Y']


def saved_masks(path, scenarios, plans, pilot):
    masks = {}
    for row in pilot.read_lines(path) if path.is_file() else []:
        case, variant, seed = key = row['id'], row['variant'], row['seed']
        if key in masks or key not in plans or row['settings'] != plans[key]:
            raise ValueError(f'Duplicate, out-of-scope or modified model call: {key}')
        selected = decode(row['response'], scenarios[case].checks)
        if selected != row['selected']:
            raise ValueError(f'Saved selection differs from raw response: {key}')
        masks[key] = set(selected)
    return masks


def collect(path, port, scenarios, plans, pilot):
    completed = saved_masks(path, scenarios, plans, pilot)
    opener = build_opener(ProxyHandler({}))
    url = f'http://127.0.0.1:{port}/completion'
    with path.open('a', encoding='utf-8', newline='\n') as sink:
        for (case, variant, seed), settings in plans.items():
            if (case, variant, seed) in completed:
                continue
            request = Request(url, json.dumps(settings).encode(), {'Content-Type': 'application/json'})
            start = perf_counter()
            with opener.open(request, timeout=120) as stream:
                response = json.load(stream)
            selected = decode(response, scenarios[case].checks)
            row = dict(id=case, variant=variant, seed=seed, settings=settings, response=response,
                       selected=selected, seconds=perf_counter() - start)
            sink.write(json.dumps(row, ensure_ascii=False) + '\n')
            sink.flush()
            print(f'{path.parent.name} R{case}/{variant}/{seed} generated', flush=True)
    if saved_masks(path, scenarios, plans, pilot).keys() != plans.keys():
        raise ValueError('Model call inventory is incomplete.')


def observations(path, pairs, scenarios, pilot):
    inventory = {pair['id']: {None, *pair['mutants']} for pair in pairs}
    result = defaultdict(dict)
    for row in pilot.read_lines(path):
        case, mutant, checks = row['id'], row['mutant'], row['checks']
        if case not in inventory or mutant not in inventory[case] or mutant in result[case]:
            raise ValueError(f'Duplicate or unplanned observation: {case}, {mutant}')
        if set(checks) != set(scenarios[case].checks) or not all(type(value) is bool for value in checks.values()):
            raise ValueError(f'Check inventory differs: {case}, {mutant}')
        result[case][mutant] = checks
    if any(set(result[case]) != expected for case, expected in inventory.items()):
        raise ValueError('Observation inventory is incomplete.')
    return result


def score(scenarios, texts, labels, masks, observed, pilot, design):
    rows, reference_mismatches = [], []
    for case, variant in product(scenarios, pilot.VARIANTS):
        original = observed[case][None]
        mutants = {name: checks for name, checks in observed[case].items() if name is not None}
        supported = labels[case][variant]
        compatible_support = {candidate for candidate in supported if original[candidate]}
        reference_mismatches.extend(dict(id=case, variant=variant, assertion=assertion)
                                    for assertion in sorted(supported - compatible_support))
        rules = {candidate for candidate in scenarios[case].checks
                 if candidate in design.DESCRIPTIONS and design.rule_agrees(candidate, texts[case][variant])}
        observable = sum(any(not checks[candidate] for candidate in compatible_support)
                         for checks in mutants.values())
        for method in pilot.METHODS:
            for seed in (None,) if method == 'rules' else pilot.SEEDS:
                raw = masks[(case, variant, seed)] if seed is not None else None
                chosen = rules if raw is None else raw if method == 'llm' else raw & rules
                passes = bool(chosen) and all(original[candidate] for candidate in chosen)
                qualified = passes and chosen <= supported
                kills = [name for name, checks in mutants.items()
                         if qualified and any(not checks[candidate] for candidate in chosen)]
                rows.append(dict(id=case, variant=variant, method=method, seed=seed,
                                 selected=len(chosen), supported_available=len(supported),
                                 supported_selected=len(chosen & supported),
                                 unsupported_selected=len(chosen - supported), empty=int(not chosen),
                                 passes_original=int(passes), qualified=int(qualified),
                                 mutant_opportunities=len(mutants), observable_mutants=observable,
                                 qualified_detections=len(kills), selected_ids='|'.join(sorted(chosen)),
                                 qualified_mutant_ids='|'.join(sorted(kills))))
    return rows, reference_mismatches


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('collect', 'score'))
    parser.add_argument('--repository', type=Path, required=True)
    parser.add_argument('--study', type=Path, required=True)
    parser.add_argument('--port', type=int, default=18924)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(args.repository.resolve() / 'followup' / 'fastapi-extension'))
    import model_study
    pilot, design = model_study.pilot, model_study.design

    pairs = load_protocol(args.study)
    scenarios, texts, labels, plans = make_inputs(pairs, pilot, design)
    runs = args.study / 'runs.jsonl'
    if args.stage == 'collect':
        collect(runs, args.port, scenarios, plans, pilot)
    else:
        masks = saved_masks(runs, scenarios, plans, pilot)
        if masks.keys() != plans.keys():
            raise ValueError('Model call inventory is incomplete.')
        observed = observations(args.study / 'observations.jsonl', pairs, scenarios, pilot)
        rows, mismatches = score(scenarios, texts, labels, masks, observed, pilot, design)
        destination = args.output or args.study / 'scored'
        destination.mkdir(parents=True, exist_ok=False)
        pilot.write_rows(destination / 'comparison.csv', rows)
        pilot.write_rows(destination / 'summary.csv', model_study.summarize(rows))
        with (destination / 'reference-incompatible.csv').open('w', encoding='utf-8-sig', newline='') as sink:
            writer = csv.DictWriter(sink, fieldnames=['id', 'variant', 'assertion'])
            writer.writeheader()
            writer.writerows(mismatches)
        print(f'Validated {len(masks)} model calls and {sum(map(len, observed.values()))} observations. '
              f'{len(mismatches)} supported assertions fail on the reference.')


if __name__ == '__main__':
    main()
