"""Verify TodoApp assertion booleans independently from recorded HTTP traces."""

import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def rows_json(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8-sig').splitlines() if line.strip()]


def assert_same(actual, expected, place):
    if actual != expected:
        raise AssertionError(f'{place}: expected {expected!r}, got {actual!r}')


def title_errors(body, field):
    errors = body.get('errors') if isinstance(body, dict) else None
    if not isinstance(errors, dict):
        return []
    return [entry for key, items in errors.items() if key.casefold() == field.casefold() and isinstance(items, list)
            for entry in items if isinstance(entry, str) and entry.strip()]


def assertion_holds(test, response, fixture):
    op = test['op']
    code = response['status']
    body = response['body'] if response['body_format'] == 'json' else None
    if op == 'status':
        return code == test['value']
    if op == 'status_class':
        return code // 100 == test['value']
    if op in ('json_equals', 'json_equals_fixture'):
        wanted = test['value'] if op == 'json_equals' else fixture[test['key']]
        value = body.get(test['field']) if isinstance(body, dict) else None
        return type(value) is type(wanted) and value == wanted
    if op == 'validation_field':
        return bool(title_errors(body, test['field']))
    if op == 'validation_message':
        return test['value'] in title_errors(body, test['field'])
    if op == 'list_omits_fixture_id':
        return (200 <= code <= 299 and isinstance(body, list)
                and all(isinstance(item, dict) and type(item.get('id')) is int for item in body)
                and fixture[test['key']] not in [item['id'] for item in body])
    raise ValueError(f'Unknown predicate {op!r}')


def allowed_routes(pair, step, fixture):
    pattern = step['path']
    if '{id}' not in pattern:
        return {pattern}
    fixture_id = fixture.get('missing_id', fixture.get('created_id'))
    if type(fixture_id) is not int or fixture_id < 1:
        raise ValueError(f'Invalid fixture ID for R{pair["id"]}/{step["id"]}')
    return {pattern, pattern.replace('{id}', str(fixture_id))}


def observe_trace(row, pair):
    trace = row['trace']
    fixture = trace['fixture']
    expected = pair['steps']
    actual = trace['steps']
    scope = (row['id'], row['mutant'], row['repeat'])
    assert_same([event['step'] for event in actual], [event['id'] for event in expected], (scope, 'steps'))
    indexed = {event['step']: event for event in actual}
    for plan, event in zip(expected, actual):
        assert_same(event['method'].upper(), plan['method'], (scope, plan['id'], 'method'))
        if event['route'] not in allowed_routes(pair, plan, fixture):
            raise AssertionError(f'{scope}, {plan["id"]}: incorrect route {event["route"]!r}')
        assert type(event['status']) is int and 100 <= event['status'] <= 599
        assert event['body_format'] in {'json', 'empty', 'non_json'}
        if event['body_format'] != 'json':
            assert event['body'] is None
    expected_checks = {item['id']: assertion_holds(item['predicate'], indexed[item['step']], fixture)
                       for item in pair['candidates']}
    assert_same(set(row['checks']), set(expected_checks), (scope, 'check IDs'))
    for name, wanted in expected_checks.items():
        reported = row['checks'][name]
        assert type(reported) is bool, (scope, name, 'observer did not record a boolean')
        assert_same(reported, wanted, (scope, name))
    return frozenset(check for check, holds in expected_checks.items() if holds)


def read_observations(path, pairs, mutants):
    actual = {}
    raw = {}
    for observation in rows_json(path):
        req = observation['id']
        key = (req, observation['mutant'], observation['repeat'])
        assert key not in actual, f'Duplicate execution {key}'
        actual[key] = observe_trace(observation, pairs[req])
        raw[key] = observation['trace']
    expected = {(req, mut, repeat) for req in pairs for mut in (None, *mutants[req]) for repeat in (1, 2)}
    assert_same(set(actual), expected, 'observed originals, mutants and repeats')
    trace_differences = []
    for req in pairs:
        for mut in (None, *mutants[req]):
            assert_same(actual[req, mut, 1], actual[req, mut, 2], (req, mut, 'repeat predicates'))
            if raw[req, mut, 1] != raw[req, mut, 2]:
                trace_differences.append([req, mut])
    return ({req: actual[req, None, 1] for req in pairs},
            {req: {mut: actual[req, mut, 1] for mut in mutants[req]} for req in pairs}, trace_differences)


def expected_mutants(study, protocol, pairs):
    path = study / 'execution-manifest.json'
    if not path.is_file():
        # This checks trace completeness relative to the IDs in the supplied file.
        rows = rows_json(study / 'observations.jsonl')
        return {req: sorted({r['mutant'] for r in rows if r['id'] == req and r['mutant'] is not None})
                for req in pairs}, False, []
    provenance = read_json(path)
    require_sha256(provenance['protocol_sha256'], 'protocol')
    assert_same(sha256((study / 'protocol.json').read_bytes()).hexdigest(), provenance['protocol_sha256'],
                'manifest protocol digest')
    assert_same(provenance['upstream_revision'], protocol['revision'], 'manifest upstream revision')
    assert_same(provenance['repeats'], [1, 2], 'manifest repeats')
    require_sha256(provenance['reference_assembly_sha256'], 'reference assembly')
    indices = defaultdict(set)
    selected = defaultdict(list)
    unobserved = []
    for mutant in provenance['mutants']:
        req, index = mutant['id'], mutant['definition_index']
        assert type(req) is int and type(index) is int and req in pairs, 'Invalid mutant manifest index'
        variant = mutant['mutant']
        assert variant == f'R{req}-M{index}', f'Mutant name/index differs for {variant!r}'
        assert index not in indices[req], f'Duplicate manifest entry for {variant}'
        indices[req].add(index)
        assert_same(mutant['source_path'], pairs[req]['source_path'], (variant, 'source path'))
        assert_same(mutant['source_sha256'], pairs[req]['source_sha256'], (variant, 'source digest'))
        if mutant['status'] == 'observed_twice':
            for key in ('file_sha256_original', 'file_sha256_applied', 'assembly_sha256'):
                require_sha256(mutant[key], (variant, key))
            selected[req].append(variant)
        else:
            unobserved.append(dict(id=req, mutant=variant, status=mutant['status']))
    assert_same(set(indices), set(pairs), 'manifest requirement IDs')
    for req, seen in indices.items():
        assert_same(seen, set(range(1, len(seen) + 1)), (req, 'manifest definition indices'))
    return {req: selected[req] for req in pairs}, True, unobserved


def require_sha256(digest, place):
    assert isinstance(digest, str) and re.fullmatch('[a-f0-9]{64}', digest), f'Invalid SHA-256 for {place}'


def verify_study(study):
    protocol = read_json(study / 'protocol.json')
    pairs = {pair['id']: pair for pair in protocol['pairs']}
    assert len(protocol['pairs']) == len(pairs) and pairs, 'Duplicate or empty protocol requirements'
    support = read_json(study / 'support.json')
    assert_same(set(support), set(map(str, pairs)), 'support requirement IDs')
    for req, pair in pairs.items():
        ids = {c['id'] for c in pair['candidates']}
        assert len(ids) == len(pair['candidates']) and ids, f'Duplicate or empty menu for R{req}'
        labels = support[str(req)]
        assert_same(set(labels), {'precise', 'vague'}, (req, 'variants'))
        for variant, entry in labels.items():
            supported = set(entry['supported'])
            assert len(supported) == len(entry['supported']) and supported <= ids, (req, variant, 'support menu')
    planned_mutants, checked_manifest, unobserved = expected_mutants(study, protocol, pairs)
    original, mutants, trace_differences = read_observations(study / 'observations.jsonl', pairs, planned_mutants)
    return {'reference_fixtures': len(original), 'mutant_fixtures': sum(map(len, mutants.values())),
            'execution_manifest_verified': checked_manifest, 'unobserved_mutants': unobserved,
            'repeat_raw_trace_differences': trace_differences}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study', type=Path, required=True, help='Directory containing the frozen study files.')
    parser.add_argument('--output', type=Path, help='Optional path for a JSON verification summary.')
    args = parser.parse_args()
    report = verify_study(args.study)
    text = json.dumps(report, indent=2) + '\n'
    if args.output:
        args.output.write_text(text, encoding='utf-8')
    print(text, end='')


if __name__ == '__main__':
    main()
