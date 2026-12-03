"""Collect or replay the GPT-4o mini comparison on the archived status/oracle tasks."""

import argparse
from collections import Counter
from hashlib import sha256
from itertools import product
import json
import os
from pathlib import Path
import re
import shutil
import sys
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, HTTPRedirectHandler, Request
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[3]
FOLLOWUP = ROOT / 'followup'
API = ROOT / 'api/restest-extension'
sys.path.insert(0, str(FOLLOWUP))

from heldout import evaluation_inputs, score as score_heldout, verify_frozen
from pilot import SCENARIOS, SEEDS, VARIANTS, make_prompt, read_json, read_lines, score as score_api, texts, write_rows
from replay import read_rows

MODEL = 'gpt-4o-mini-2024-07-18'
ENDPOINT = 'https://api.openai.com/v1/chat/completions'
REPEATS = (1, 2, 3)
ORDINAL_TO_REPLAY_SEED = dict(zip(REPEATS, SEEDS, strict=True))
ARCHIVES = {'api': API / 'results/runs.jsonl',
            'heldout': FOLLOWUP / 'results/qwen-0.5b/heldout/runs.jsonl'}


def tasks():
    verify_frozen()
    inputs = {'api': (texts(), SCENARIOS, read_json(ROOT / 'api/RESTestBench/services/fastapi/spec.json')),
              'heldout': evaluation_inputs()}
    if set(inputs['api'][1]) != {2, 3, 4, 6, 13, 34} or set(inputs['heldout'][1]) != {2, 3, 6, 9}:
        raise ValueError('The archived comparison cohort has changed')
    jobs = {}
    for dataset, (requirements, scenarios, spec) in inputs.items():
        archived = read_lines(ARCHIVES[dataset])
        prompts = {(row['id'], row['variant'], row['seed']): row['settings']['prompt'] for row in archived}
        if len(prompts) != len(archived) or set(prompts) != set(product(scenarios, VARIANTS, SEEDS)):
            raise ValueError(f'Missing, extra or duplicate archived {dataset} prompts')
        for case, variant in product(scenarios, VARIANTS):
            menu = scenarios[case].checks
            prompt = make_prompt(requirements[case][variant], scenarios[case], spec)
            if any(prompts[case, variant, seed] != prompt for seed in SEEDS):
                raise ValueError(f'The {dataset}/R{case}/{variant} prompt differs from the archive')
            for repeat in REPEATS:
                jobs[dataset, case, variant, repeat] = (prompt, menu)
    return jobs, inputs


def payload(prompt, menu):
    body = prompt.removeprefix('<|im_start|>system\n').removesuffix('<|im_end|>\n<|im_start|>assistant\n')
    system, user = body.split('<|im_end|>\n<|im_start|>user\n')
    system = system.replace('Output only comma-separated letters.',
                            'Return a JSON object whose mask value is a string of comma-separated letters.', 1)
    user += ' Place the comma-separated decisions in the JSON object’s mask string.'
    mask_schema = {'type': 'string', 'pattern': '^[YN](,[YN]){' + str(len(menu) - 1) + '}$'}
    return {'model': MODEL, 'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
            'n': 1, 'temperature': 0.3, 'top_p': 0.95, 'max_completion_tokens': 64, 'store': False,
            'response_format': {'type': 'json_schema', 'json_schema': {'name': 'selected_assertions', 'strict': True,
                'schema': {'type': 'object', 'properties': {'mask': mask_schema}, 'required': ['mask'],
                           'additionalProperties': False}}}}


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate JSON field in provider mask')
    return result


def validated_selection(response, menu):
    if response.get('model') != MODEL or not isinstance(response.get('id'), str) or not response['id']:
        raise ValueError('Missing completion ID or unexpected provider model snapshot')
    choices = response.get('choices')
    if not isinstance(choices, list) or len(choices) != 1:
        raise ValueError('Expected a single provider choice')
    choice = choices[0]
    message = choice.get('message', {})
    if (choice.get('finish_reason') != 'stop' or message.get('role') != 'assistant'
            or message.get('refusal') or message.get('tool_calls') or not isinstance(message.get('content'), str)):
        raise ValueError('Provider completion is incomplete, refused or lacks a text answer')
    data = json.loads(message['content'], object_pairs_hook=unique_object)
    if not isinstance(data, dict) or set(data) != {'mask'} or not isinstance(data['mask'], str):
        raise ValueError('Expected exactly one mask string in the provider answer')
    decisions = data['mask'].split(',')
    if len(decisions) != len(menu) or set(decisions) - {'Y', 'N'}:
        raise ValueError('Mask must contain exactly one uppercase Y or N per archived candidate')
    return data['mask'], [check for check, answer in zip(menu, decisions, strict=True) if answer == 'Y']


def validated_records(path, jobs, *, complete):
    records = {}
    response_ids = set()
    for row in read_lines(path) if path.exists() else ():
        key = (row['dataset'], row['id'], row['variant'], row['repeat'])
        if type(row['id']) is not int or type(row['repeat']) is not int or key not in jobs or key in records:
            raise ValueError(f'Unexpected or duplicate completion key: {key}')
        prompt, menu = jobs[key]
        if row['request'] != payload(prompt, menu):
            raise ValueError(f'Mismatched provider request for {key}')
        _, selected = validated_selection(row['response'], menu)
        response_id = row['response']['id']
        if row['selected'] != selected or response_id in response_ids:
            raise ValueError(f'Mismatched selection or reused provider completion ID for {key}')
        response_ids.add(response_id)
        records[key] = row
    if complete and set(records) != jobs.keys():
        raise ValueError(f'Incomplete commercial run: {len(records)}/{len(jobs)} valid completions')
    return records


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(opener, request, key):
    headers = {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key}
    body = json.dumps(request, ensure_ascii=False).encode('utf-8')
    for attempt in range(4):
        delay = 2 ** attempt
        try:
            with opener.open(Request(ENDPOINT, data=body, headers=headers), timeout=60) as reply:
                result = json.load(reply)
                return {name: result[name] for name in ('id', 'model', 'created', 'choices', 'usage',
                                                        'system_fingerprint', 'service_tier') if name in result}
        except HTTPError as error:
            with error:
                try:
                    code = json.loads(error.read(8192)).get('error', {}).get('code')
                except (ValueError, AttributeError):
                    code = None
            status = error.code
            quota_codes = (
                'insufficient_quota', 'billing_hard_limit_reached', 'billing_not_active',
                'credit_balance_exhausted', 'api_key_spend_limit_exceeded', 'project_spend_limit_exceeded',
                'organization_spend_limit_exceeded', 'organization_usage_limit_exceeded',
            )
            retryable = status in (408, 429) or 500 <= status <= 599
            if not retryable or code in quota_codes or attempt == 3:
                safe_codes = quota_codes + ('rate_limit_exceeded', 'slow_down', 'model_not_found', 'invalid_api_key')
                detail = f' ({code})' if code in safe_codes else ''
                raise RuntimeError(f'OpenAI API returned HTTP {status}{detail}') from None
            retry_after = error.headers.get('Retry-After', '')
            if retry_after.isdecimal():
                delay = max(delay, min(int(retry_after), 30))
        except (URLError, TimeoutError, ConnectionError):
            if attempt == 3:
                raise RuntimeError('OpenAI API transport failed after four attempts') from None
        sleep(delay)
    raise AssertionError('Unreachable retry state')


def save_records(path, records):
    pending = path.with_name(path.name + '.pending')
    with pending.open('w', encoding='utf-8', newline='\n') as stream:
        for row in records.values():
            stream.write(json.dumps(row, ensure_ascii=False) + '\n')
        stream.flush()
        os.fsync(stream.fileno())
    pending.replace(path)


def collect(path, jobs, key):
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name(path.name + '.lock')
    with lock.open('x', encoding='ascii') as marker:
        marker.write(f'{os.getpid()}\n')
    try:
        records = validated_records(path, jobs, complete=False)
        used_ids = {row['response']['id'] for row in records.values()}
        opener = build_opener(NoRedirect())
        for task, (prompt, menu) in jobs.items():
            if task in records:
                continue
            request = payload(prompt, menu)
            response = fetch(opener, request, key)
            _, selected = validated_selection(response, menu)
            if response['id'] in used_ids:
                raise ValueError(f'Provider reused a completion ID for {task}')
            used_ids.add(response['id'])
            dataset, case, variant, repeat = task
            records[task] = {'dataset': dataset, 'id': case, 'variant': variant, 'repeat': repeat,
                             'request': request, 'response': response, 'selected': selected}
            save_records(path, records)
            print(f'{dataset}/R{case}/{variant}/{repeat}: saved {len(records)}/{len(jobs)}', flush=True)
    finally:
        lock.unlink()


def replay(path, output, jobs, inputs):
    records = validated_records(path, jobs, complete=True)
    replay_records(path, output, jobs, inputs, records, validated_selection, {'model': MODEL})


def replay_records(path, output, jobs, inputs, records, validate_selection, provider):
    output.mkdir(parents=True, exist_ok=False)
    scratch = output / ('replay-' + uuid4().hex)
    scratch.mkdir()
    replay_seed_to_repeat = {str(seed): repeat for repeat, seed in ORDINAL_TO_REPLAY_SEED.items()}
    try:
        for dataset in ARCHIVES:
            directory = scratch / dataset
            directory.mkdir()
            archived_format = []
            for task, row in records.items():
                if task[0] != dataset:
                    continue
                _, case, variant, repeat = task
                prompt, menu = jobs[task]
                mask, selected = validate_selection(row['response'], menu)
                slot = ORDINAL_TO_REPLAY_SEED[repeat]
                archived_format.append({'id': case, 'variant': variant, 'seed': slot,
                    'settings': {'prompt': prompt, 'seed': slot}, 'response': {'content': mask}, 'selected': selected})
            (directory / 'runs.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in archived_format),
                                                  encoding='utf-8')
            if dataset == 'api':
                shutil.copyfile(API / 'results/observations.jsonl', directory / 'observations.jsonl')
                score_api(directory)
            else:
                score_heldout(directory, *inputs[dataset])
            destination = output / dataset
            destination.mkdir()
            comparisons = read_rows(directory / 'comparison.csv')
            for row in comparisons:
                row['repeat'] = replay_seed_to_repeat.get(row.pop('seed'), '')
            write_rows(destination / 'comparison.csv', comparisons)
            summary = read_rows(directory / 'summary.csv')
            raw = {row['variant']: row['supported_selected'] for row in summary if row['method'] == 'llm'}
            for row in summary:
                gated = row['method'] == 'llm+gate'
                row['retained_supported'] = row['supported_selected'] if gated else ''
                row['retention_denominator'] = raw[row['variant']] if gated else ''
            write_rows(destination / 'summary.csv', summary)
    finally:
        resolved = scratch.resolve()
        if resolved.parent == output and resolved.name.startswith('replay-'):
            shutil.rmtree(resolved)
    provenance = {**provider, 'records': len(records), 'repeats': list(REPEATS),
                  'run_sha256': sha256(path.read_bytes()).hexdigest(),
                  'archived_inputs_sha256': {name: sha256(p.read_bytes()).hexdigest() for name, p in ARCHIVES.items()}}
    (output / 'provenance.json').write_text(json.dumps(provenance, indent=2) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='stage', required=True)
    commands.add_parser('plan', help='Verify the archived input schedule without using the network')
    commands.add_parser('collect', help='Send authorized requests to the OpenAI API').add_argument('--runs', type=Path, required=True)
    scoring = commands.add_parser('score', help='Replay completed observations offline')
    scoring.add_argument('--runs', type=Path, required=True)
    scoring.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        jobs, inputs = tasks()
        if args.stage == 'plan':
            print(json.dumps({'model': MODEL, 'requests': dict(Counter(key[0] for key in jobs)),
                              'repeats': REPEATS}, indent=2))
        elif args.stage == 'collect':
            key = os.environ.get('OPENAI_API_KEY', '').strip()
            if not key:
                parser.error('set OPENAI_API_KEY for collection; plan and score run offline')
            collect(args.runs.resolve(), jobs, key)
        else:
            replay(args.runs.resolve(), args.output.resolve(), jobs, inputs)
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
