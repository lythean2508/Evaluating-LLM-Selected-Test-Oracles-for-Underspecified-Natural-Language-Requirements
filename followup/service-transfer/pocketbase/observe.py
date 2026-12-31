"""Observe the pinned local PocketBase catalog and eight functional mutants."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import platform
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, ProxyHandler, Request


HERE = Path(__file__).resolve().parent
PROTO = HERE / 'protocol.json'
MIGRATION = HERE / '1735689600_catalog.js'
EXECUTABLE = HERE / 'runtime/pocketbase.exe'
EVIDENCE = HERE / 'observations.jsonl'
RUNTIME = HERE / 'execution.json'
PINNED_BINARY = '6c58d9ee2bd2bb0915bd3a54540ac3c76b30d985541f323353e42c341a0f5202'
BASE_PATH = '/api/collections/catalog/records'
OLD_ID = 'catalogold00001'
NEW_ID = 'catalognew00001'
OLD_RECORD = {'id': OLD_ID, 'title': 'Graph Book', 'category': 'books'}
NEW_RECORD = {'id': NEW_ID, 'title': 'Drafting Pen', 'category': 'stationery'}
UPDATE_TITLE = 'Spiral Book'
CLIENT = build_opener(ProxyHandler({}))


def mutate_field(hook, field, value):
    return f'{hook}((e) => {{ e.record.set({json.dumps(field)}, {json.dumps(value)}); return e.next(); }}, "catalog");\n'


HOOKS = {
    'create-wrong-title': mutate_field('onRecordCreateRequest', 'title', 'Incorrect Pen'),
    'create-wrong-category': mutate_field('onRecordCreateRequest', 'category', 'books'),
    'view-wrong-title': mutate_field('onRecordViewRequest', 'title', 'Incorrect Book'),
    'view-wrong-category': mutate_field('onRecordViewRequest', 'category', 'stationery'),
    'update-ignores-title': mutate_field('onRecordUpdateRequest', 'title', OLD_RECORD['title']),
    'update-changes-category': mutate_field('onRecordUpdateRequest', 'category', 'stationery'),
    'delete-leaves-record': 'onRecordDeleteRequest((e) => { return e.noContent(204); }, "catalog");\n',
    'delete-rejects-record': ('onRecordDeleteRequest((e) => { return e.json(400, '
                             '{"status": 400, "message": "Catalog deletion rejected", "data": {}}); }, "catalog");\n'),
}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read_protocol():
    expected, path = (HERE / 'protocol.sha256').read_text(encoding='utf-8').split()
    if path != PROTO.name or digest(PROTO) != expected:
        raise ValueError('The frozen PocketBase protocol digest does not match.')
    pairs = json.loads(PROTO.read_text(encoding='utf-8'))['pairs']
    if {name for pair in pairs for name in pair['mutants']} != HOOKS.keys():
        raise ValueError('The runtime mutations differ from the frozen protocol.')
    return pairs


def http(base, method, path, value=None):
    data = None if value is None else json.dumps(value).encode('utf-8')
    request = Request(base + path, data=data, method=method, headers={'Content-Type': 'application/json'})
    try:
        response = CLIENT.open(request, timeout=5)
    except HTTPError as error:
        response = error
    with response:
        status = response.code
        payload = response.read()
    fields = json.loads(payload) if payload else {}
    if not isinstance(fields, dict):
        raise ValueError(f'Unexpected PocketBase JSON type for {method} {path}.')
    return {'status': status, 'fields': {key: fields[key] for key in OLD_RECORD if key in fields},
            'body_empty': not payload}


def await_ready(process, base):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and process.poll() is None:
        try:
            if http(base, 'GET', '/api/health')['status'] == 200:
                return
        except URLError:
            pass
        time.sleep(0.15)
    raise RuntimeError('The pinned PocketBase service did not become ready.')


def exercise(base, pair_id):
    item = f'{BASE_PATH}/{OLD_ID}'
    if pair_id == 1:
        return {'primary': http(base, 'POST', BASE_PATH, NEW_RECORD)}
    if pair_id == 2:
        return {'primary': http(base, 'GET', item)}
    if pair_id == 3:
        primary = http(base, 'PATCH', item, {'title': UPDATE_TITLE})
    elif pair_id == 4:
        primary = http(base, 'DELETE', item)
    else:
        raise ValueError(f'Unexpected scenario ID {pair_id}.')
    return {'primary': primary, 'followup': http(base, 'GET', item)}


def evaluate(pair_id, trace):
    primary = trace['primary']
    status = primary['status']
    fields = primary['fields']
    checks = {'success': 200 <= status < 300}
    if pair_id == 1:
        return checks | {
            'http_200': status == 200, 'http_400': status == 400,
            'same_id': fields.get('id') == NEW_ID,
            'submitted_title': fields.get('title') == NEW_RECORD['title'],
            'submitted_category': fields.get('category') == NEW_RECORD['category'],
        }
    if pair_id == 2:
        return checks | {
            'http_200': status == 200, 'http_404': status == 404,
            'same_id': fields.get('id') == OLD_ID,
            'same_title': fields.get('title') == OLD_RECORD['title'],
            'same_category': fields.get('category') == OLD_RECORD['category'],
        }
    followup = trace['followup']
    if pair_id == 3:
        return checks | {
            'http_200': status == 200, 'http_400': status == 400,
            'updated_title': fields.get('title') == UPDATE_TITLE,
            'stored_title': followup['fields'].get('title') == UPDATE_TITLE,
            'stored_category': followup['fields'].get('category') == OLD_RECORD['category'],
        }
    if pair_id == 4:
        return checks | {
            'http_204': status == 204, 'response_empty': primary['body_empty'],
            'followup_http_404': followup['status'] == 404,
            'record_absent': followup['status'] in (404, 410), 'denied': 400 <= status < 500,
        }
    raise ValueError(f'Unexpected scenario ID {pair_id}.')


def observe(executable, pair_id, mutant):
    with tempfile.TemporaryDirectory(prefix='pocketbase-evidence-', dir=HERE, ignore_cleanup_errors=True) as root:
        folder = Path(root).resolve()
        if folder.parent != HERE:
            raise ValueError('Run directory is outside the study workspace.')
        migrations = folder / 'migrations'
        hooks = folder / 'hooks'
        migrations.mkdir()
        hooks.mkdir()
        shutil.copyfile(MIGRATION, migrations / MIGRATION.name)
        if mutant is not None:
            (hooks / 'functional-fault.pb.js').write_text(HOOKS[mutant], encoding='utf-8', newline='\n')
        flags = ['--dir', str(folder / 'data'), '--migrationsDir', str(migrations),
                 '--hooksDir', str(hooks), '--hooksWatch=false', '--hooksPool=1']
        options = {'cwd': HERE, 'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0)}
        # A disposable local account prevents automatic browser launch on first serve.
        # The catalog scenarios still use the same unauthenticated requests.
        init = subprocess.run([str(executable), 'superuser', 'create', 'fixture@example.com',
                               secrets.token_urlsafe(30), *flags], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=15, **options)
        if init.returncode:
            raise RuntimeError('Could not initialize the isolated PocketBase test database.')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        endpoint = f'127.0.0.1:{port}'
        args = [str(executable), 'serve', '--http', endpoint, *flags]
        log_path = folder / 'process.log'
        with log_path.open('wb') as log:
            process = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, **options)
            try:
                base = 'http://' + endpoint
                await_ready(process, base)
                return exercise(base, pair_id)
            except Exception as error:
                output = log_path.read_text(encoding='utf-8', errors='replace')[-4000:]
                output = re.sub(r'(/_/#/pbinstall/)\S+', r'\1[redacted]', output)
                raise RuntimeError(f'PocketBase case {pair_id}/{mutant} failed.\n{output}') from error
            finally:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)


def verify_rows(rows, pairs):
    expected = {(pair['id'], name) for pair in pairs for name in (None, *pair['mutants'])}
    if len(rows) != len(expected) or {(row['id'], row['mutant']) for row in rows} != expected:
        raise ValueError('The observations do not cover exactly the frozen reference and mutant cases.')
    pair_map = {pair['id']: pair for pair in pairs}
    reference = {row['id']: row for row in rows if row['mutant'] is None}
    for row in rows:
        pair = pair_map[row['id']]
        checks = evaluate(row['id'], row['trace'])
        if row['checks'] != checks or set(checks) != {candidate['id'] for candidate in pair['candidates']}:
            raise ValueError(f"Cannot reproduce check mask for {row['id']}/{row['mutant']}.")
        if row['mutant'] is None:
            if not all(checks[key] for key in pair['supported']['precise'] + pair['supported']['vague']):
                raise ValueError(f"A supported candidate failed on reference case {row['id']}.")
        elif row['trace'] == reference[row['id']]['trace']:
            raise ValueError(f"No observed change for functional mutant {row['mutant']}.")


def generate(executable, pairs):
    previous = digest(executable)
    if previous != PINNED_BINARY:
        raise ValueError('Executable SHA-256 differs from the pinned Windows 0.25.9 binary.')
    version = subprocess.check_output([str(executable), '--version'], text=True, timeout=10).strip()
    if not re.search(r'\b0\.25\.9$', version):
        raise ValueError(f'Unexpected runtime version: {version}')
    rows = []
    for pair in pairs:
        pair_id = pair['id']
        for mutant in (None, *pair['mutants']):
            trace = observe(executable, pair_id, mutant)
            repeat = observe(executable, pair_id, mutant)
            if trace != repeat:
                raise ValueError(f'Repeat trace differs for {pair_id}/{mutant}: {trace} vs {repeat}')
            rows.append({'id': pair_id, 'mutant': mutant, 'trace': trace, 'checks': evaluate(pair_id, trace)})
            print(f'Observed repeat match: {pair_id} / {mutant or "reference"}', flush=True)
    verify_rows(rows, pairs)
    EVIDENCE.write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows), encoding='utf-8', newline='\n')
    RUNTIME.write_text(json.dumps({
        'service': 'PocketBase', 'version': '0.25.9', 'platform': platform.platform(),
        'source_release': 'https://github.com/pocketbase/pocketbase/releases/tag/v0.25.9',
        'binary_sha256': previous, 'migration_sha256': digest(MIGRATION),
        'protocol_sha256': digest(PROTO), 'observation_sha256': digest(EVIDENCE),
        'repetitions_per_case': 2, 'reference_cases': 4, 'functional_mutants': 8,
        'hook_sha256': {name: sha256(source.encode('utf-8')).hexdigest() for name, source in HOOKS.items()},
        'fixture_isolation': 'Fresh PocketBase SQLite data directory for each execution. Loopback HTTP only.',
        'initialization': 'A temporary test account disables the first-run browser installer. Catalog requests are unauthenticated.',
        'retained_fields': 'Status code, body emptiness, and catalog id/title/category when present.',
    }, indent=2) + '\n', encoding='utf-8', newline='\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify', action='store_true', help='recompute check masks from archived traces')
    parser.add_argument('--binary', type=Path, default=EXECUTABLE, help='pinned PocketBase Windows executable')
    args = parser.parse_args()
    pairs = read_protocol()
    if args.verify:
        verify_rows([json.loads(line) for line in EVIDENCE.read_text(encoding='utf-8').splitlines()], pairs)
        runtime = json.loads(RUNTIME.read_text(encoding='utf-8'))
        if runtime['observation_sha256'] != digest(EVIDENCE) or runtime['migration_sha256'] != digest(MIGRATION):
            raise ValueError('Observation or migration digest differs from the execution record.')
    else:
        generate(args.binary.resolve(), pairs)
    print('Verified four reference observations and eight functional-mutant observations.')


if __name__ == '__main__':
    main()
