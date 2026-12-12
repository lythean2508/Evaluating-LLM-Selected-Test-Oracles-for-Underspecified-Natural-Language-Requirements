"""Measure warm lexical masks and replay the matched gate cost comparison offline."""

import argparse
import csv
from datetime import datetime, timezone
from functools import partial
from hashlib import sha256
import io
import json
from math import ceil, isfinite
from pathlib import Path
import platform
from statistics import median
import sys
from time import get_clock_info, perf_counter_ns
from timeit import Timer


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from experiment import MASKS, MODELS, REPO, frozen_inputs, key, parse_mask
from heldout import evaluation_inputs
from design import rule_agrees
from pilot import SEEDS, read_lines, texts
from replay import matched_runs

LEXICAL = HERE / 'lexical-timing.json'
PER_SUITE = HERE.parent / 'per-suite.csv'
ROUNDS = 31
ITERATIONS = 2_000
WARMUP = 200


def dump_json(data):
    return json.dumps(data, indent=2, allow_nan=False) + '\n'


def lexical_mask(menu, requirement):
    return {check for check in menu if rule_agrees(check, requirement)}


def mask_cases():
    heldout, _, _ = evaluation_inputs()
    datasets = {'api': texts(), 'heldout': heldout}
    cases = frozen_inputs()
    masks = {}
    for row in cases:
        cohort, req_id, variant = key(row)
        menu = tuple(row['menu'])
        requirement = datasets[cohort][req_id][variant]
        mask = lexical_mask(menu, requirement)
        masks[key(row)] = {'menu': menu, 'requirement': requirement,
                           'selected': [check for check in menu if check in mask]}
    return cases, masks


def check_seals():
    expected = dict(line.split('  ', 1)[::-1] for line in
                    (HERE.parent / 'SHA256SUMS.txt').read_text(encoding='ascii').splitlines())
    for path in (MASKS, PER_SUITE):
        if sha256(path.read_bytes()).hexdigest() != expected[path.name]:
            raise ValueError(f'Published input digest mismatch: {path.name}')


def verify_intersections(cases):
    with PER_SUITE.open(encoding='utf-8-sig', newline='') as stream:
        indexed = {}
        for row in csv.DictReader(stream):
            if row['method'] not in ('raw', 'lexical-intersection'):
                continue
            suite = row['model'], row['cohort'], int(row['id']), row['variant'], int(row['seed']), row['method']
            if suite in indexed:
                raise ValueError(f'Duplicate archived selection: {suite}')
            indexed[suite] = set(filter(None, row['selected_ids'].split('|')))
    expected = {(model, *case, seed, method) for model in MODELS for case in cases
                for seed in SEEDS for method in ('raw', 'lexical-intersection')}
    if indexed.keys() != expected:
        raise ValueError('Missing or unexpected archived selections')
    for model, cohort, req_id, variant, seed, method in expected:
        if method != 'raw':
            continue
        suite = model, cohort, req_id, variant, seed
        case = cases[cohort, req_id, variant]
        raw = indexed[(*suite, 'raw')]
        lexical = indexed[(*suite, 'lexical-intersection')]
        if raw - set(case['menu']) or raw & set(case['selected']) != lexical:
            raise ValueError(f'Lexical mask differs from the archived intersection: {suite}')


def collect_lexical(output, processor_model):
    if output.exists():
        raise FileExistsError(f'Existing lexical timing data: {output}')
    _, cases = mask_cases()
    check_seals()
    verify_intersections(cases)
    keys = list(cases)
    timers = {}
    for case, row in cases.items():
        call = partial(lexical_mask, row['menu'], row['requirement'])
        for _ in range(WARMUP):
            call()
        timers[case] = Timer(call, timer=perf_counter_ns)
    samples = {case: [] for case in keys}
    started = datetime.now(timezone.utc).isoformat(timespec='seconds')
    for batch in range(ROUNDS):
        offset = batch % len(keys)
        for case in keys[offset:] + keys[:offset]:
            samples[case].append(timers[case].timeit(number=ITERATIONS))
    metadata = {'started_utc': started, 'os': platform.platform(),
                'machine': platform.machine(), 'processor': processor_model or platform.processor(),
                'python_implementation': platform.python_implementation(),
                'python_version': platform.python_version(),
                'clock': get_clock_info('perf_counter').implementation,
                'clock_resolution_ns': get_clock_info('perf_counter').resolution * 1e9,
                'batch_rounds': ROUNDS, 'iterations_per_batch': ITERATIONS,
                'untimed_warmup_per_case': WARMUP}
    rows = [dict(cohort=cohort, id=req_id, variant=variant,
                 selected=cases[cohort, req_id, variant]['selected'],
                 elapsed_ns=samples[cohort, req_id, variant]) for cohort, req_id, variant in keys]
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x', encoding='utf-8', newline='\n') as stream:
        stream.write(dump_json({'metadata': metadata, 'cases': rows}))
    print(f'Collected {ROUNDS * ITERATIONS * len(keys):,} lexical gate calls over {len(keys)} cases.')


def distribution(values):
    ordered = sorted(values)
    return dict(min=ordered[0], median=median(ordered), p95=ordered[ceil(.95 * len(ordered)) - 1],
                max=ordered[-1], total=sum(ordered))


def rounded_distribution(values):
    return {field: round(value, 6) for field, value in distribution(values).items()}


def selector_cost(cases):
    summary = {}
    for model in MODELS:
        summary[model] = {}
        for cohort in ('api', 'heldout'):
            expected = {(req_id, variant, seed) for source, req_id, variant in cases
                        if source == cohort for seed in SEEDS}
            path = REPO / 'followup' / 'results' / model / cohort
            records = matched_runs(path, ('id', 'variant', 'seed'))
            if records.keys() != expected:
                raise ValueError(f'Selector timing cohort differs from frozen cases: {model}/{cohort}')
            seconds = [row['seconds'] for row in records.values()]
            if not all(row['response']['model'] == model and row['settings']['cache_prompt'] is True
                       for row in records.values()) or not all(isfinite(t) and t > 0 for t in seconds):
                raise ValueError(f'Invalid archived selector metadata: {model}/{cohort}')
            summary[model][cohort] = dict(requests=len(seconds), client_seconds=rounded_distribution(seconds))
    return summary


def semantic_cost(record, frozen_row):
    identity = key(record)
    if any(record[name] != value for name, value in frozen_row.items()):
        raise ValueError(f'Saved semantic inputs differ from frozen inputs: {identity}')
    response = record['response']
    if (record['settings']['cache_prompt'] is not True or response['model'] != 'qwen-7b-semantic'
            or response['stop_type'] != 'eos'
            or record['selected'] != parse_mask(response, record['menu'])):
        raise ValueError(f'Unsuccessful or inconsistent semantic response: {identity}')
    timings = response['timings']
    prompt = response['tokens_evaluated']
    evaluated = timings['prompt_n']
    generated = response['tokens_predicted']
    if not (0 < evaluated <= prompt and generated == timings['predicted_n'] > 0):
        raise ValueError(f'Invalid semantic token counts: {identity}')
    client_ms = record['seconds'] * 1000
    prompt_ms, decode_ms = timings['prompt_ms'], timings['predicted_ms']
    residual_ms = client_ms - (prompt_ms + decode_ms)
    if not all(isfinite(v) and v > 0 for v in (prompt_ms, decode_ms, residual_ms)):
        raise ValueError(f'Invalid semantic timing: {identity}')
    return dict(semantic_client_ms=client_ms, semantic_prompt_eval_ms=prompt_ms,
                semantic_decode_ms=decode_ms, semantic_unallocated_ms=residual_ms,
                prompt_tokens=prompt, cached_prefix_tokens=prompt - evaluated,
                evaluated_prompt_tokens=evaluated, generated_tokens=generated)


def comparison(lexical):
    check_seals()
    frozen, cases = mask_cases()
    verify_intersections(cases)
    data = json.loads(lexical.read_text(encoding='utf-8'))
    measurements = data['cases']
    semantic = read_lines(MASKS)
    for name, records in (('semantic', semantic), ('lexical', measurements)):
        if [key(record) for record in records] != list(cases):
            raise ValueError(f'Missing, unexpected, or out-of-order {name} cases')
    metadata = data['metadata']
    if (metadata['batch_rounds'] != ROUNDS or metadata['iterations_per_batch'] != ITERATIONS
            or metadata['untimed_warmup_per_case'] != WARMUP):
        raise ValueError('Lexical timing protocol differs from the documented settings')
    rows = []
    for frozen_row, record, measurement in zip(frozen, semantic, measurements, strict=True):
        cohort, req_id, variant = key(record)
        case = cases[cohort, req_id, variant]
        if measurement['selected'] != case['selected']:
            raise ValueError(f'Saved lexical mask differs from frozen rules: {key(record)}')
        samples = measurement['elapsed_ns']
        if (len(samples) != metadata['batch_rounds'] or not samples
                or any(type(sample) is not int or sample <= 0 for sample in samples)):
            raise ValueError(f'Invalid lexical timing samples: {key(record)}')
        lexical_us = distribution([ns / (1000 * metadata['iterations_per_batch']) for ns in samples])
        rows.append(dict(cohort=cohort, id=req_id, variant=variant, candidates=len(case['menu']),
                         lexical_mask='|'.join(case['selected']), semantic_mask='|'.join(record['selected']),
                         lexical_min_us=lexical_us['min'], lexical_median_us=lexical_us['median'],
                         lexical_p95_us=lexical_us['p95'], **semantic_cost(record, frozen_row)))
    fields = ('lexical_median_us', 'semantic_client_ms', 'semantic_prompt_eval_ms', 'semantic_decode_ms',
              'semantic_unallocated_ms', 'prompt_tokens', 'cached_prefix_tokens', 'evaluated_prompt_tokens',
              'generated_tokens')
    summary = {}
    for cohort in ('overall', 'api', 'heldout'):
        subset = [row for row in rows if cohort in ('overall', row['cohort'])]
        stats = {field: rounded_distribution([row[field] for row in subset]) for field in fields}
        summary[cohort] = dict(cases=len(subset), candidates=sum(row['candidates'] for row in subset),
                               **stats)
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
    writer.writeheader()
    writer.writerows({key: f'{value:.6f}' if isinstance(value, float) else value
                      for key, value in row.items()} for row in rows)
    return {'per-case.csv': stream.getvalue(),
            'summary.json': dump_json({'gate': summary, 'shared_selector': selector_cost(cases)})}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    collect_args = actions.add_parser('collect-lexical', help='Run the lexical benchmark and save raw timings.')
    collect_args.add_argument('--output', type=Path, required=True)
    collect_args.add_argument('--processor-model', help='CPU model when the OS reports only a generic processor name.')
    summary_args = actions.add_parser('summarize', help='Write cost tables from saved timing records.')
    summary_args.add_argument('--lexical', type=Path, default=LEXICAL)
    summary_args.add_argument('--output', type=Path, required=True)
    actions.add_parser('verify', help='Check that both archived tables regenerate byte-for-byte.')
    args = parser.parse_args()
    if args.action == 'collect-lexical':
        collect_lexical(args.output, args.processor_model)
    elif args.action == 'summarize':
        args.output.mkdir(parents=True, exist_ok=True)
        for name, contents in comparison(args.lexical).items():
            (args.output / name).write_text(contents, encoding='utf-8', newline='\n')
    else:
        for name, contents in comparison(LEXICAL).items():
            if contents.encode('utf-8') != (HERE / name).read_bytes():
                raise ValueError(f'Regenerated output differs from {name}')
        print('Verified 20 matched cases, 180 archived lexical intersections, and both cost tables.')


if __name__ == '__main__':
    main()
