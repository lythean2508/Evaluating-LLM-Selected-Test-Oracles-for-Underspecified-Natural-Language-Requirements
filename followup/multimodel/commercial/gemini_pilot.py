"""Collect and replay Gemini 3.5 Flash-Lite selections on the archived tasks."""

import argparse
from collections import Counter
from datetime import UTC, datetime
from http.client import HTTPException
import json
from math import isfinite
import os
from pathlib import Path
import re
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from openai_pilot import NoRedirect, REPEATS, replay_records, save_records, tasks, unique_object


MODEL = 'gemini-3.5-flash-lite'
ENDPOINT = f'https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent'
DEFAULT_INTERVAL = 6.2
MAX_OUTPUT_TOKENS = 1024
MAX_ATTEMPTS = 4
RPC_STATUSES = {'INVALID_ARGUMENT', 'FAILED_PRECONDITION', 'UNAUTHENTICATED', 'PERMISSION_DENIED',
                'NOT_FOUND', 'RESOURCE_EXHAUSTED', 'DEADLINE_EXCEEDED', 'INTERNAL', 'UNAVAILABLE'}
FINISH_REASONS = {'MAX_TOKENS', 'SAFETY', 'RECITATION', 'LANGUAGE', 'OTHER', 'BLOCKLIST',
                  'PROHIBITED_CONTENT', 'SPII', 'MALFORMED_FUNCTION_CALL', 'CONTINUATION'}
USAGE_COUNTS = ('promptTokenCount', 'cachedContentTokenCount', 'candidatesTokenCount',
                'thoughtsTokenCount', 'totalTokenCount')


def payload(prompt, menu):
    body = prompt.removeprefix('<|im_start|>system\n').removesuffix('<|im_end|>\n<|im_start|>assistant\n')
    system, user = body.split('<|im_end|>\n<|im_start|>user\n')
    system = system.replace('Output only comma-separated letters.',
                            'Return a JSON object whose mask value is an array of letters.', 1)
    order = f'Output exactly {len(menu)} Y or N decisions in this order'
    user = user.replace(order + ', separated by commas.', order + ' as strings in the JSON mask array.', 1)
    return {
        'systemInstruction': {'parts': [{'text': system}]},
        'contents': [{'role': 'user', 'parts': [{'text': user}]}],
        'generationConfig': {
            'maxOutputTokens': MAX_OUTPUT_TOKENS,
            'thinkingConfig': {'thinkingLevel': 'MINIMAL', 'includeThoughts': False},
            'responseMimeType': 'application/json',
            'responseJsonSchema': {
                'type': 'object', 'required': ['mask'], 'additionalProperties': False,
                'properties': {'mask': {'type': 'array', 'minItems': len(menu), 'maxItems': len(menu),
                                        'items': {'type': 'string', 'enum': ['Y', 'N']}}},
            },
        },
        'store': False,
    }


def validated_selection(response, menu):
    if not isinstance(response, dict) or response.get('finishReason') != 'STOP':
        raise ValueError('Expected a normally finished Gemini candidate')
    for field in ('modelVersion', 'responseId'):
        if field in response and (not isinstance(response[field], str) or not response[field].strip()):
            raise ValueError(f'Invalid Gemini {field} metadata')
    answer = response.get('text')
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError('Gemini candidate has no visible text answer')
    try:
        data = json.loads(answer, object_pairs_hook=unique_object)
    except ValueError:
        raise ValueError('Gemini candidate did not return a valid JSON mask') from None
    if not isinstance(data, dict) or set(data) != {'mask'} or not isinstance(data['mask'], list):
        raise ValueError('Expected exactly one mask array in the Gemini answer')
    decisions = data['mask']
    if len(decisions) != len(menu) or any(decision not in ('Y', 'N') for decision in decisions):
        raise ValueError('Gemini mask must contain exactly one uppercase Y or N per archived candidate')
    selected = [check for check, answer in zip(menu, decisions, strict=True) if answer == 'Y']
    return ','.join(decisions), selected


def completion(result):
    if not isinstance(result, dict):
        raise ValueError('Gemini returned an invalid response object')
    candidates = result.get('candidates')
    if not isinstance(candidates, list) or len(candidates) != 1 or not isinstance(candidates[0], dict):
        raise ValueError('Expected a single Gemini candidate; the prompt may have been blocked')
    candidate = candidates[0]
    reason = candidate.get('finishReason')
    if reason != 'STOP':
        detail = f' ({reason})' if isinstance(reason, str) and reason in FINISH_REASONS else ''
        raise ValueError(f'Gemini candidate did not finish normally{detail}')
    content = candidate.get('content')
    if not isinstance(content, dict) or content.get('role', 'model') != 'model':
        raise ValueError('Gemini candidate did not contain model content')
    parts = content.get('parts')
    if not isinstance(parts, list) or not parts or any(not isinstance(part, dict) for part in parts):
        raise ValueError('Gemini candidate contained invalid content parts')
    visible = [part for part in parts if part.get('thought') is not True]
    if any(not isinstance(part.get('text'), str) or set(part) - {'text', 'thought', 'thoughtSignature'}
           for part in visible):
        raise ValueError('Gemini candidate contained an unexpected non-text part')
    response = {'finishReason': reason, 'text': ''.join(part['text'] for part in visible)}
    response.update({field: result[field] for field in ('modelVersion', 'responseId') if field in result})
    usage = result.get('usageMetadata')
    if isinstance(usage, dict):
        response['usageMetadata'] = {field: usage[field] for field in USAGE_COUNTS
                                     if type(usage.get(field)) is int and usage[field] >= 0}
    return response


def validated_records(path, jobs, *, complete):
    records = {}
    response_ids = set()
    if path.exists():
        with path.open(encoding='utf-8') as stream:
            for line_number, line in enumerate(stream, 1):
                try:
                    row = json.loads(line, object_pairs_hook=unique_object)
                    job = (row['dataset'], row['id'], row['variant'], row['repeat'])
                    if type(row['id']) is not int or type(row['repeat']) is not int or job in records:
                        raise ValueError('Invalid or duplicate task')
                    prompt, menu = jobs[job]
                    if row['model'] != MODEL or row['endpoint'] != ENDPOINT or row['request'] != payload(prompt, menu):
                        raise ValueError('Recorded request differs from the current protocol')
                    _, selected = validated_selection(row['response'], menu)
                    if row['selected'] != selected:
                        raise ValueError('Stored selection differs from the returned mask')
                    register_response_id(row['response'], response_ids)
                except (KeyError, TypeError, ValueError):
                    raise ValueError(f'Invalid Gemini run record at line {line_number}') from None
                records[job] = row
    if complete and len(records) != len(jobs):
        raise ValueError(f'Incomplete Gemini run ({len(records)}/{len(jobs)} valid completions)')
    return records, response_ids


def register_response_id(response, used_ids):
    if 'responseId' in response:
        response_id = response['responseId']
        if response_id in used_ids:
            raise ValueError('Gemini reused a response ID')
        used_ids.add(response_id)


def http_error(error):
    status_code = error.code
    with error:
        try:
            body = json.loads(error.read(8192))
        except (OSError, ValueError, HTTPException):
            body = {}
    info = body.get('error') if isinstance(body, dict) else None
    info = info if isinstance(info, dict) else {}
    status = info.get('status')
    detail = f' ({status})' if isinstance(status, str) and status in RPC_STATUSES else ''
    message = f'Gemini API returned HTTP {status_code}{detail}'
    delay = 61 if status_code == 429 else 0
    retry_after = error.headers.get('Retry-After', '')
    if re.fullmatch(r'[0-9]{1,10}', retry_after):
        delay = max(delay, int(retry_after))
    for item in info.get('details', ()) if isinstance(info.get('details'), list) else ():
        if not isinstance(item, dict):
            continue
        if item.get('@type') == 'type.googleapis.com/google.rpc.QuotaFailure':
            for violation in item.get('violations', ()) if isinstance(item.get('violations'), list) else ():
                if isinstance(violation, dict) and (violation.get('quotaValue') in (0, '0') or
                        'perday' in str(violation.get('quotaId', '')).lower()):
                    return message + ' with exhausted daily or zero quota', None
        if item.get('@type') == 'type.googleapis.com/google.rpc.RetryInfo':
            value = item.get('retryDelay')
            if isinstance(value, str) and re.fullmatch(r'[0-9]{1,10}(\.[0-9]{1,9})?s', value):
                delay = max(delay, float(value[:-1]))
    if (status_code not in (408, 429) and not 500 <= status_code <= 599) or delay > 120:
        return message, None
    return message, delay


def fetch(opener, request, key, interval):
    headers = {'Content-Type': 'application/json', 'x-goog-api-key': key}
    body = json.dumps(request, ensure_ascii=False).encode('utf-8')
    for attempt in range(MAX_ATTEMPTS):
        started = monotonic()
        try:
            with opener.open(Request(ENDPOINT, data=body, headers=headers), timeout=60) as reply:
                try:
                    result = json.load(reply, object_pairs_hook=unique_object)
                except ValueError:
                    raise ValueError('Gemini returned invalid response JSON') from None
                return completion(result), started
        except HTTPError as error:
            message, delay = http_error(error)
            if delay is None:
                raise RuntimeError(message) from None
        except (URLError, OSError, HTTPException):
            message, delay = 'Gemini API transport failed', 0
        if attempt == MAX_ATTEMPTS - 1:
            raise RuntimeError(f'{message} after {MAX_ATTEMPTS} attempts') from None
        sleep(max(2 ** attempt, delay, interval - (monotonic() - started)))
    raise AssertionError('Unreachable retry state')


def collect(path, jobs, key, interval):
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name(path.name + '.lock')
    with lock.open('x', encoding='ascii') as marker:
        marker.write(f'{os.getpid()}\n')
    try:
        records, used_ids = validated_records(path, jobs, complete=False)
        opener = build_opener(NoRedirect())
        previous_start = None
        for job, (prompt, menu) in jobs.items():
            if job in records:
                continue
            if previous_start is not None:
                sleep(max(0, interval - (monotonic() - previous_start)))
            dataset, case, variant, repeat = job
            label = f'{dataset}/R{case}/{variant}/{repeat}'
            request = payload(prompt, menu)
            try:
                response, previous_start = fetch(opener, request, key, interval)
                _, selected = validated_selection(response, menu)
                register_response_id(response, used_ids)
                if key in json.dumps(response, ensure_ascii=False):
                    raise ValueError('Gemini response contained the configured authorization value')
            except (RuntimeError, ValueError) as error:
                raise ValueError(f'{label} ({len(records)}/{len(jobs)} saved) {error}') from None
            records[job] = {'dataset': dataset, 'id': case, 'variant': variant, 'repeat': repeat,
                            'model': MODEL, 'endpoint': ENDPOINT, 'request': request, 'response': response,
                            'selected': selected, 'collected_at': datetime.now(UTC).isoformat(timespec='seconds')}
            save_records(path, records)
            print(f'{label} saved {len(records)}/{len(jobs)}', flush=True)
    finally:
        lock.unlink()


def replay(path, output, jobs, inputs):
    records, used_ids = validated_records(path, jobs, complete=True)
    versions = Counter(row['response'].get('modelVersion') for row in records.values())
    missing_versions = versions.pop(None, 0)
    provider = {'model': MODEL, 'endpoint': ENDPOINT, 'model_versions': dict(sorted(versions.items())),
                'records_without_model_version': missing_versions, 'records_with_response_id': len(used_ids)}
    replay_records(path, output, jobs, inputs, records, validated_selection, provider)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='stage', required=True)
    commands.add_parser('plan', help='Verify the archived request schedule offline')
    collection = commands.add_parser('collect', help='Send authorized requests to the Gemini Developer API')
    collection.add_argument('--runs', type=Path, required=True)
    collection.add_argument('--interval', type=float, default=DEFAULT_INTERVAL,
                            help='minimum seconds between request starts (default %(default)s)')
    scoring = commands.add_parser('score', help='Replay the completed observations offline')
    scoring.add_argument('--runs', type=Path, required=True)
    scoring.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        jobs, inputs = tasks()
        if args.stage == 'plan':
            print(json.dumps({'model': MODEL, 'endpoint': ENDPOINT, 'repeats': REPEATS,
                              'requests': dict(Counter(job[0] for job in jobs)),
                              'default_interval_seconds': DEFAULT_INTERVAL}, indent=2))
        elif args.stage == 'collect':
            key = os.environ.get('GEMINI_API_KEY', '').strip()
            if not key.isascii() or not key.isprintable() or any(char.isspace() for char in key) or not key:
                parser.error('set a valid GEMINI_API_KEY for collection; plan and score run offline')
            if not isfinite(args.interval) or args.interval <= 0:
                parser.error('--interval must be a finite positive number')
            collect(args.runs.resolve(), jobs, key, args.interval)
        else:
            replay(args.runs.resolve(), args.output.resolve(), jobs, inputs)
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
