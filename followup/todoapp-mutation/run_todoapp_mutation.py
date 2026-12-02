"""Collect and replay the frozen step-indexed TodoApp assertion experiment."""

import argparse
from collections import defaultdict
from hashlib import file_digest
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter
from urllib.request import ProxyHandler, Request, build_opener


VARIANTS = ('precise', 'vague')
SEEDS = (11, 23, 47)
METHODS = ('rules', 'llm', 'llm+gate', 'llm_status_only')
KINDS = ('status', 'body', 'state')
MODEL_ALIAS = 'qwen-7b'
SAMPLING = {'n_predict': 48, 'temperature': 0.3, 'top_k': 40, 'top_p': 0.95, 'cache_prompt': True}
RUNTIME_FLAGS = ('-t', '4', '-c', '2048', '-ngl', '99', '-np', '1')


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')


def checksum(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def verify_study_hashes(study, names):
    manifest = study / 'SHA256SUMS.txt'
    if not manifest.is_file():
        return False
    entries = {}
    for row in manifest.read_text(encoding='utf-8-sig').splitlines():
        expected, filename = row.split('  ', 1)
        entries[filename] = expected
    for name in names:
        if name not in entries or checksum(study / name) != entries[name]:
            raise ValueError(f'Frozen TodoApp study checksum differs for {name}')
    return True


def find_repository(explicit):
    if explicit is not None:
        candidates = (explicit.resolve(),)
    else:
        candidates = tuple(Path(__file__).resolve().parents) + (Path.cwd(),)
    for candidate in candidates:
        if (candidate / 'followup/frozen-rules.json').is_file():
            return candidate
        if (candidate / 'repository/followup/frozen-rules.json').is_file():
            return candidate / 'repository'
    raise ValueError('Cannot find the research repository. Pass --repository.')


def verify_protocol(study, legacy_ids):
    protocol = read_json(study / 'protocol.json')
    if tuple(protocol.get('seeds', SEEDS)) != SEEDS:
        raise ValueError('Protocol seeds differ from the three frozen matched seeds')
    if not protocol['pairs'] or len({pair['id'] for pair in protocol['pairs']}) != len(protocol['pairs']):
        raise ValueError('Protocol must contain nonempty, unique requirement pairs')
    for pair in protocol['pairs']:
        candidates = pair['candidates']
        if not candidates or len({candidate['id'] for candidate in candidates}) != len(candidates):
            raise ValueError(f'R{pair["id"]} candidates must be nonempty and unique')
        if len(candidates) > SAMPLING['n_predict'] // 2:
            raise ValueError(f'R{pair["id"]} candidate menu may exceed the frozen decoding budget')
        steps = {step['id'] for step in pair['steps']}
        primary = pair['primary_step']
        if primary not in steps:
            raise ValueError(f'R{pair["id"]} has an unknown primary step')
        for candidate in candidates:
            if candidate['step'] not in steps or candidate['kind'] not in KINDS:
                raise ValueError(f'Invalid step or kind in R{pair["id"]}/{candidate["id"]}')
            legacy = candidate['legacy_rule']
            if legacy is not None and (legacy not in legacy_ids or candidate['step'] != primary
                                       or candidate['kind'] != 'status'):
                raise ValueError(f'Invalid legacy rule mapping in R{pair["id"]}/{candidate["id"]}')
    return protocol['pairs']


def make_prompt(pair, variant):
    candidates = '\n'.join(f'{i}. [{c["step"]}] {c["description"]}' for i, c in enumerate(pair['candidates'], 1))
    contract = json.dumps(pair['contract'], ensure_ascii=False, separators=(',', ':'))
    return (
        '<|im_start|>system\nYou select assertions for a black-box test. '
        'Use Y for a justified assertion and N to leave it out. Output only comma-separated letters. '
        'Judge each assertion at its named step in the scenario. An exact status or error message '
        'needs support in the requirement. A general success or rejection may justify checking the '
        'status class. The API schema describes the interface. Do not infer an exact error for a specific '
        'scenario from a default response in the schema. Example: when the requirement says '
        '"Reject an order with no items", reject with 4xx is Y, HTTP 401 is N, and detail equals '
        '"Empty order" is N.<|im_end|>\n'
        '<|im_start|>user\n'
        f'API contract by step: {contract}\n'
        f'Fixed scenario: {pair["fixture"]}\n'
        f'Visible requirement: {pair[variant]}\n'
        f'Test assertions to consider:\n{candidates}\n'
        f'Output exactly {len(pair["candidates"])} Y or N decisions in this order, separated by commas.'
        '<|im_end|>\n<|im_start|>assistant\n'
    )


def settings_for(pair, variant, seed):
    count = len(pair['candidates'])
    return {**SAMPLING, 'prompt': make_prompt(pair, variant), 'seed': seed,
            'grammar': 'root ::= label ("," label){' + str(count - 1) + '}\nlabel ::= [YN]'}


def decision_mask(pair, response):
    decisions = response['content'].strip().split(',')
    if (response.get('model') != MODEL_ALIAS or response.get('truncated')
            or len(decisions) != len(pair['candidates']) or set(decisions) - {'Y', 'N'}):
        raise ValueError(f'Unexpected model alias, truncation or mask for R{pair["id"]}')
    return [candidate['id'] for candidate, yes in zip(pair['candidates'], decisions) if yes == 'Y']


def expected_runs(pairs):
    return {(pair['id'], variant, seed): (pair, settings_for(pair, variant, seed))
            for pair, variant, seed in product(pairs, VARIANTS, SEEDS)}


def read_runs(path, expected, read_lines):
    rows = read_lines(path) if path.exists() else []
    saved = {}
    for row in rows:
        key = row['id'], row['variant'], row['seed']
        if key not in expected or key in saved:
            raise ValueError(f'Unexpected or duplicate saved run {key}')
        pair, settings = expected[key]
        response = row['response']
        if (row['settings'] != settings or response.get('prompt', settings['prompt']) != settings['prompt']
                or row['selected'] != decision_mask(pair, response)):
            raise ValueError(f'Saved prompt settings or selected assertions differ for {key}')
        saved[key] = row
    return saved


def generation_environment(repository, study, server, model):
    environment = read_json(repository / 'followup/environment.json')
    expected = environment['models'][MODEL_ALIAS]['files']
    if model.name != next(iter(expected)):
        raise ValueError('Choose the first pinned Qwen 7B GGUF shard')
    model_hashes = {name: checksum(model.parent / name) for name in expected}
    server_hash = checksum(server)
    if model_hashes != expected or server_hash != environment['runtime']['server_sha256']:
        raise ValueError('The pinned Qwen 7B model or llama.cpp executable checksum differs')
    return {'model': MODEL_ALIAS, 'weights_sha256': model_hashes, 'llama_server_sha256': server_hash,
            'llama_cpp_revision': environment['runtime']['revision'], 'runtime_flags': list(RUNTIME_FLAGS),
            'protocol_sha256': checksum(study / 'protocol.json'), 'seeds': list(SEEDS), 'sampling': SAMPLING}


def collect(args, repository, pairs, pilot, wait_for_server, runs_path):
    executable = args.server.resolve(strict=True)
    model = args.model.resolve(strict=True)
    environment = generation_environment(repository, args.study, executable, model)
    env_path = args.output / 'run-environment.json'
    expected = expected_runs(pairs)
    saved = read_runs(runs_path, expected, pilot.read_lines)
    if env_path.exists():
        if read_json(env_path) != environment:
            raise ValueError('Existing inference environment record differs')
    elif saved:
        raise ValueError('Cannot resume runs without their inference environment')
    if saved.keys() == expected.keys():
        print(f'All {len(saved)} settings and outputs already verified.', flush=True)
        return

    host = f'http://127.0.0.1:{args.port}'
    command = [str(executable), '--host', '127.0.0.1', '--port', str(args.port), *RUNTIME_FLAGS,
               '--alias', MODEL_ALIAS, '-m', str(model)]
    with (args.output / 'server.log').open('ab') as log:
        server = subprocess.Popen(command, cwd=executable.parent, stdout=log, stderr=subprocess.STDOUT,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            wait_for_server(server, host)
            write_json(env_path, environment)
            client = build_opener(ProxyHandler({}))
            with runs_path.open('a', encoding='utf-8', newline='\n') as sink:
                for (req, variant, seed), (pair, settings) in expected.items():
                    if (req, variant, seed) in saved:
                        continue
                    started = perf_counter()
                    request = Request(host + '/completion', json.dumps(settings).encode(),
                                      {'Content-Type': 'application/json'})
                    with client.open(request, timeout=args.request_timeout) as response:
                        result = json.load(response)
                    selected = decision_mask(pair, result)
                    record = dict(id=req, variant=variant, seed=seed, settings=settings, response=result,
                                  selected=selected, seconds=perf_counter() - started)
                    sink.write(json.dumps(record, ensure_ascii=False) + '\n')
                    sink.flush()
                    print(f'Generated R{req}/{variant}/{seed}: {len(selected)} assertions', flush=True)
        finally:
            if server.poll() is None:
                server.terminate()
                server.wait(timeout=15)


def load_support(path, pairs):
    data = read_json(path)
    if set(data) != {str(pair['id']) for pair in pairs}:
        raise ValueError('Support labels cover different requirement IDs')
    support = {}
    for pair in pairs:
        cases = data[str(pair['id'])]
        if set(cases) != set(VARIANTS):
            raise ValueError(f'Expected both support variants for R{pair["id"]}')
        menu = {candidate['id'] for candidate in pair['candidates']}
        for variant, row in cases.items():
            chosen = set(row['supported'])
            if not chosen <= menu or len(chosen) != len(row['supported']) or not row['rationale'].strip():
                raise ValueError(f'Invalid support record for R{pair["id"]}/{variant}')
            support[pair['id'], variant] = chosen
    return support


def alternate_policies(path, pairs, baseline):
    menus = {pair['id']: {candidate['id'] for candidate in pair['candidates']} for pair in pairs}
    for name, policy in read_json(path).items():
        support = {key: checks.copy() for key, checks in baseline.items()}
        for entry in policy['remove']:
            key = entry['id'], entry['variant']
            checks = set(entry['checks'])
            if not checks <= support[key]:
                raise ValueError(f'Cannot remove non-supported checks for {name}/{key}')
            support[key].difference_update(checks)
        for entry in policy['add']:
            key = entry['id'], entry['variant']
            checks = set(entry['checks'])
            if not checks <= menus[key[0]] or checks & support[key]:
                raise ValueError(f'Invalid new support checks for {name}/{key}')
            support[key].update(checks)
        yield name, policy['description'], support


def load_observations(path, pairs, read_lines, manifest):
    menus = {pair['id']: {candidate['id'] for candidate in pair['candidates']} for pair in pairs}
    by_subject = defaultdict(dict)
    for row in read_lines(path):
        req, mutant, repeat = row['id'], row['mutant'], row.get('repeat', 1)
        if (req not in menus or (mutant is not None and (not isinstance(mutant, str) or not mutant))
                or type(repeat) is not int or repeat < 1):
            raise ValueError(f'Invalid observation identity {req}/{mutant}/{repeat}')
        checks = row['checks']
        if set(checks) != menus[req] or any(type(value) is not bool for value in checks.values()):
            raise ValueError(f'Observation does not contain complete Boolean checks for R{req}/{mutant}/{repeat}')
        repeats = by_subject[req, mutant]
        if repeat in repeats:
            raise ValueError(f'Duplicate R{req}/{mutant}/{repeat} observation')
        repeats[repeat] = checks

    if manifest is not None:
        inventory = [(row['id'], row['mutant']) for row in manifest['mutants']
                     if row['status'] == 'observed_twice']
        expected = {(req, None) for req in menus} | set(inventory)
        if len(set(inventory)) != len(inventory) or by_subject.keys() != expected:
            raise ValueError('Observed subjects differ from the eligible execution inventory')
        if manifest['repeats'] != [1, 2] or any(set(repeats) != {1, 2} for repeats in by_subject.values()):
            raise ValueError('Expected both independently executed repeats for every subject')

    originals, mutants = {}, {pair['id']: {} for pair in pairs}
    for (req, mutant), repeats in by_subject.items():
        if sorted(repeats) != list(range(1, len(repeats) + 1)):
            raise ValueError(f'Nonconsecutive R{req}/{mutant} observation repeats')
        first = repeats[1]
        if any(checks != first for checks in repeats.values()):
            raise ValueError(f'Step checks disagree across R{req}/{mutant} repeats')
        if mutant is None:
            if len(repeats) < 2:
                raise ValueError(f'Expected at least two stable original observations for R{req}')
            originals[req] = first
        else:
            mutants[req][mutant] = first

    for pair in pairs:
        req = pair['id']
        if req not in originals or not mutants[req]:
            raise ValueError(f'Original or mutant observations are missing for R{req}')
        if 'mutants' in pair and set(pair['mutants']) != set(mutants[req]):
            raise ValueError(f'Mutant inventory does not match observations for R{req}')
    return originals, mutants


def score_suite(selected, raw, menu, groups, supported, original, mutants):
    original_compatible = bool(selected) and all(original[check] for check in selected)
    qualified = original_compatible and selected <= supported
    compatible_kills = [mutant for mutant, checks in sorted(mutants.items())
                        if original_compatible and any(not checks[check] for check in selected)]
    qualified_kills = compatible_kills if qualified else []
    status_support = supported & groups['status']
    full_observable = sum(any(original[c] and not checks[c] for c in supported) for checks in mutants.values())
    status_observable = sum(any(original[c] and not checks[c] for c in status_support) for checks in mutants.values())
    return dict(candidate_count=len(menu), selected_count=len(selected), supported_available=len(supported),
                supported_selected=len(selected & supported), unsupported_selected=len(selected - supported),
                raw_supported=(len(raw & supported) if raw is not None else ''), empty=int(not selected),
                original_compatible=int(original_compatible), qualified=int(qualified),
                mutant_opportunities=len(mutants),
                observable_full=full_observable, observable_status=status_observable,
                observable_body_or_state_only=full_observable - status_observable,
                compatible_detections=len(compatible_kills), qualified_detections=len(qualified_kills),
                **{f'{kind}_supported_available': len(group & supported) for kind, group in groups.items()},
                **{f'{kind}_supported_selected': len(group & supported & selected) for kind, group in groups.items()},
                selected_ids=json.dumps([check for check in menu if check in selected], separators=(',', ':')),
                unsupported_ids=json.dumps([check for check in menu if check in selected - supported],
                                           separators=(',', ':')),
                qualified_mutant_ids=json.dumps(qualified_kills, separators=(',', ':')))


def score_rows(pairs, support, originals, mutants, runs, rule_agrees):
    for pair, variant in product(pairs, VARIANTS):
        req = pair['id']
        menu = [candidate['id'] for candidate in pair['candidates']]
        groups = {kind: {c['id'] for c in pair['candidates'] if c['kind'] == kind} for kind in KINDS}
        rules = {c['id'] for c in pair['candidates'] if c['legacy_rule'] is not None
                 and rule_agrees(c['legacy_rule'], pair[variant])}
        supported, original = support[req, variant], originals[req]
        # Validating a support judgement against the reference would silently change its scope.
        # Report disagreements alongside scores so the frozen labels remain auditable.
        incompatible = [check for check in menu if check in supported and not original[check]]
        prefix = {'id': req, 'variant': variant, 'model': MODEL_ALIAS,
                  'reference_incompatible_supported_ids': json.dumps(incompatible, separators=(',', ':'))}
        yield dict(prefix, method='rules', seed='',
                   **score_suite(rules, None, menu, groups, supported, original, mutants[req]))
        for seed in SEEDS:
            raw = set(runs[req, variant, seed]['selected'])
            choices = {'llm': raw, 'llm+gate': raw & rules, 'llm_status_only': raw & groups['status']}
            for method, selection in choices.items():
                yield dict(prefix, method=method, seed=seed,
                           **score_suite(selection, raw, menu, groups, supported, original, mutants[req]))


def summarize(rows, mutants, by_requirement=False):
    groups = defaultdict(list)
    for row in rows:
        key = (row['id'], row['variant'], row['method']) if by_requirement else (row['variant'], row['method'])
        groups[key].append(row)
    for group in groups.values():
        first = group[0]
        totals = {name: sum(row[name] for row in group) for name in first
                  if isinstance(first[name], int) and name not in ('id', 'seed', 'raw_supported')}
        suites = len(group)
        per_requirement = {row['id']: row for row in group}
        distinct = {f'distinct_{column}': sum(row[column] for row in per_requirement.values())
                    for column in ('observable_full', 'observable_status', 'observable_body_or_state_only')}
        killed = {(row['id'], mutant) for row in group for mutant in json.loads(row['qualified_mutant_ids'])}
        prefix = {'id': first['id']} if by_requirement else {}
        raw_supported = ('' if first['raw_supported'] == ''
                         else sum(row['raw_supported'] for row in group))
        yield dict(prefix, variant=first['variant'], model=first['model'], method=first['method'],
                   requirements=len(per_requirement), suites=suites, **totals, raw_supported=raw_supported,
                   distinct_fixture_mutants=sum(len(mutants[req]) for req in per_requirement),
                   qualified_distinct_fixture_mutants=len(killed), **distinct)


def score(study, output, runs_path, observations_path, repository, pairs, pilot):
    expected = expected_runs(pairs)
    runs = read_runs(runs_path, expected, pilot.read_lines)
    if runs.keys() != expected.keys():
        raise ValueError(f'Incomplete model runs: found {len(runs)} of {len(expected)}')
    policy_path = study / 'support-policies.json'
    label_files = ('support.json', 'support-policies.json') if policy_path.is_file() else ('support.json',)
    study_hashes_verified = verify_study_hashes(study, ('protocol.json', *label_files))
    support = load_support(study / 'support.json', pairs)
    manifest_path = observations_path.with_name('execution-manifest.json')
    manifest = read_json(manifest_path) if manifest_path.is_file() else None
    protocol_sha256 = checksum(study / 'protocol.json')
    if manifest is not None and manifest['protocol_sha256'] != protocol_sha256:
        raise ValueError('The collected execution used a different protocol')
    originals, mutants = load_observations(observations_path, pairs, pilot.read_lines, manifest)
    rows = list(score_rows(pairs, support, originals, mutants, runs, pilot.rule_agrees))
    pilot.write_rows(output / 'todoapp-mutation-suites.csv', rows)
    pilot.write_rows(output / 'todoapp-mutation-summary.csv', list(summarize(rows, mutants)))
    pilot.write_rows(output / 'todoapp-mutation-by-requirement.csv',
                     list(summarize(rows, mutants, by_requirement=True)))
    policies = {}
    if policy_path.is_file():
        for name, description, labels in alternate_policies(policy_path, pairs, support):
            alternate_rows = list(score_rows(pairs, labels, originals, mutants, runs, pilot.rule_agrees))
            policies[name] = {'description': description, 'summary': list(summarize(alternate_rows, mutants))}
    paths = {name: study / name for name in ('protocol.json', *label_files)}
    paths['observations.jsonl'] = observations_path
    paths['runs.jsonl'] = runs_path
    if manifest is not None:
        paths['execution-manifest.json'] = manifest_path
    replay = {
        'model': MODEL_ALIAS, 'seeds': list(SEEDS), 'sampling': SAMPLING,
        'inputs_sha256': {name: checksum(path) for name, path in paths.items()},
        'frozen_rules_sha256': read_json(repository / 'followup/frozen-rules.json'),
        'study_design_sha256_verified': study_hashes_verified,
        'requirements': list(mutants), 'model_completions': len(runs),
        'distinct_fixture_mutants': sum(len(changes) for changes in mutants.values()),
        'mutants_by_requirement': {req: sorted(changes) for req, changes in mutants.items()},
        'label_policy_sensitivity': policies,
    }
    run_environment = runs_path.with_name('run-environment.json')
    if run_environment.is_file():
        provenance = read_json(run_environment)
        expected = {'model': MODEL_ALIAS, 'protocol_sha256': protocol_sha256,
                    'seeds': list(SEEDS), 'sampling': SAMPLING, 'runtime_flags': list(RUNTIME_FLAGS)}
        if any(provenance[key] != value for key, value in expected.items()):
            raise ValueError('Generation environment differs from the replay protocol or settings')
        replay['inputs_sha256']['run-environment.json'] = checksum(run_environment)
        replay['generation_environment'] = provenance
    write_json(output / 'todoapp-mutation-replay.json', replay)
    print(f'Scored {len(runs)} validated model completions across {len(pairs)} pairs.', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('collect', 'score', 'all'))
    parser.add_argument('--repository', type=Path)
    parser.add_argument('--study', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--runs', type=Path)
    parser.add_argument('--observations', type=Path)
    parser.add_argument('--server', type=Path)
    parser.add_argument('--model', type=Path)
    parser.add_argument('--port', type=int, default=18936)
    parser.add_argument('--request-timeout', type=float, default=240)
    args = parser.parse_args()
    if args.stage != 'score' and (args.server is None or args.model is None):
        parser.error('--server and --model are required for collection')
    if args.request_timeout <= 0:
        parser.error('--request-timeout must be positive')
    repository = find_repository(args.repository)
    sys.path.insert(0, str(repository / 'followup'))
    from heldout import verify_frozen
    import pilot
    from run_api import wait_for_server
    verify_frozen()
    verify_study_hashes(args.study, ('protocol.json',))
    pairs = verify_protocol(args.study, pilot.DESCRIPTIONS)
    args.output.mkdir(parents=True, exist_ok=True)
    runs_path = args.runs or (args.study if args.stage == 'score' else args.output) / 'runs.jsonl'

    if args.stage in ('collect', 'all'):
        collect(args, repository, pairs, pilot, wait_for_server, runs_path)
    if args.stage in ('score', 'all'):
        observations_path = args.observations or args.study / 'observations.jsonl'
        score(args.study, args.output, runs_path, observations_path, repository, pairs, pilot)


if __name__ == '__main__':
    main()
