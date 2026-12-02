"""Collect repeatable black-box observations for pinned RESTestBench TodoApp CRUD cases."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener
from xml.sax.saxutils import quoteattr


HERE = Path(__file__).resolve().parent
REVISION = '4decc1e36ea3dd41b64ce3e3ac6a85bc72df36ae'
SERVICE = 'services/todoapp/original'
SOURCE_FILES = ('Todo.Api', 'TodoApp.ServiceDefaults', 'Directory.Build.props',
                'Directory.Packages.props', 'global.json', 'nuget.config')
CASES = {2: (1, 2), 3: (1, 2), 4: (1,), 6: (1, 2), 7: (1,), 9: (1, 2, 3), 10: (1,)}
PATCH_FILES = {'Todo.Api/Todos/Todo.cs', 'Todo.Api/Todos/TodoApi.cs'}
REPEATS = (1, 2)
MARKER = object()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def json_write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=True, indent=2) + '\n', encoding='utf-8')


def pinned_data(upstream):
    git = ['git', '-C', str(upstream)]
    env = {**os.environ, 'GIT_NO_LAZY_FETCH': '1', 'GIT_TERMINAL_PROMPT': '0'}

    def git_read(*args):
        return subprocess.check_output([*git, *args], env=env)

    wanted = [f'{SERVICE}/{item}' for item in SOURCE_FILES]
    entries = git_read('ls-tree', '-rz', '--name-only', REVISION, '--', *wanted)
    names = sorted(entry.decode() for entry in entries.split(b'\0') if entry)
    names = [entry for entry in names if not {'obj', 'bin'}.intersection(Path(entry).parts)]
    code = {name.removeprefix(f'{SERVICE}/'): git_read('cat-file', 'blob', f'{REVISION}:{name}')
            for name in names}

    definitions = {}
    for case, indices in CASES.items():
        path = f'data/requirements/todoapp/requirement_{case}.json'
        raw = git_read('cat-file', 'blob', f'{REVISION}:{path}')
        requirement = json.loads(raw)
        if requirement['service'] != 'todoapp' or requirement['id'] != case:
            raise ValueError(f'Wrong requirement at {path}')
        if len(requirement['mutants']) != len(indices):
            raise ValueError(f'Unexpected number of definitions at {path}')
        definitions[case] = [(index, requirement['mutants'][index - 1], path, sha(raw))
                             for index in indices]
    return code, definitions


def patch_once(original, item):
    if item['file'] not in PATCH_FILES or '\n' in item['original'] or '\n' in item['mutated']:
        raise ValueError('Source definition does not match the audited CRUD mutation form')
    lines = original.splitlines(keepends=True)
    index = item['line'] - 1
    if not 0 <= index < len(lines):
        raise ValueError('Definition source line is outside the pinned file')
    line = lines[index]
    expected = item['original'].encode().strip()
    replacement = item['mutated'].encode().strip()
    if line.strip() != expected or expected == replacement:
        raise ValueError('Definition source line does not match the pinned file')
    lines[index] = line.replace(expected, replacement, 1)
    return b''.join(lines)


def prepare(root, cached_feed, source):
    project = root / 'project'
    if (project / 'Todo.Api/obj/project.assets.json').is_file():
        return project
    for name, data in source.items():
        destination = project / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
    config = root / 'offline-nuget.config'
    config.write_text('<configuration><packageSources><clear/>'
                      f'<add key="local" value={quoteattr(str(cached_feed))}/>'
                      '</packageSources></configuration>\n', encoding='utf-8')
    run_dotnet(root, project, root / 'restore.log', 'restore', 'Todo.Api/Todo.Api.csproj',
               '--configfile', str(config), '--packages', str(root / 'packages'), '-p:NuGetAudit=false')
    return project


def run_dotnet(root, project, log, *args):
    env = {**os.environ, 'DOTNET_CLI_HOME': str(root / 'dotnet-home'),
           'DOTNET_CLI_TELEMETRY_OPTOUT': '1', 'DOTNET_NOLOGO': '1',
           'NUGET_PACKAGES': str(root / 'packages'), 'NUGET_HTTP_CACHE_PATH': str(root / 'nuget-cache')}
    with log.open('wb') as handle:
        subprocess.run(['dotnet', *args, '--disable-build-servers', '--verbosity', 'minimal'],
                       cwd=project, env=env, stdout=handle, stderr=subprocess.STDOUT,
                       creationflags=subprocess.CREATE_NO_WINDOW, timeout=180, check=True)


def safe_body(body):
    """Retain only application fields used by the studied CRUD assertions."""
    if isinstance(body, list):
        return [safe_body(item) for item in body]
    if not isinstance(body, dict):
        return None
    allowed = ('id', 'title', 'isComplete', 'type', 'status')
    sanitized = {key: body[key] for key in allowed if key in body and type(body[key]) in (str, int, bool)}
    if isinstance(body.get('errors'), dict):
        sanitized['errors'] = {key: [v for v in values if isinstance(v, str)]
                               for key, values in body['errors'].items()
                               if key.casefold() == 'title' and isinstance(values, list)}
    return sanitized


class LocalTodo:
    def __init__(self, url):
        self.url = url
        self.opener = build_opener(ProxyHandler({}))
        self.token = None

    def request(self, method, path, payload=None, *, with_token=True):
        headers = {'Accept': 'application/json'}
        if with_token and self.token is not None:
            headers['Authorization'] = f'Bearer {self.token}'
        data = None
        if payload is not None:
            data = json.dumps(payload).encode()
            headers['Content-Type'] = 'application/json'
        request = Request(self.url + path, method=method, headers=headers, data=data)
        try:
            response = self.opener.open(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            raw, status = response.read(), response.status
        try:
            body = json.loads(raw) if raw else None
            fmt = 'json' if raw else 'empty'
        except (UnicodeDecodeError, json.JSONDecodeError):
            body, fmt = None, 'non_json'
        return status, body, fmt

    def ready(self, process):
        deadline = monotonic() + 25
        while monotonic() < deadline and process.poll() is None:
            try:
                if self.request('GET', '/openapi/v1.json')[0] == 200:
                    return
            except URLError:
                sleep(0.2)
        raise RuntimeError('Official TodoApp process did not become ready on loopback')

    def create_account(self):
        account = {'email': f'local-{secrets.token_hex(8)}@example.test',
                   'password': f'Local_Aa1!{secrets.token_hex(16)}'}
        if self.request('POST', '/users/register', account, with_token=False)[0] != 200:
            raise RuntimeError('Setup could not register the ordinary fixture account')
        status, body, _ = self.request('POST', '/users/login', account, with_token=False)
        if status != 200 or not isinstance(body, dict) or not isinstance(body.get('accessToken'), str):
            raise RuntimeError('Setup could not log in as the ordinary fixture account')
        self.token = body['accessToken']

    def create_todo(self, title):
        status, body, _ = self.request('POST', '/todos', {'title': title})
        if status != 201 or not isinstance(body, dict) or type(body.get('id')) is not int:
            raise RuntimeError('Setup could not create the fixture todo')
        return body['id']

    def observe(self, step, method, route, *, resource_id=None, payload=None):
        path = route.format(id=resource_id)
        status, body, fmt = self.request(method, path, payload)
        return {'step': step, 'method': method, 'route': route,
                'status': status, 'body_format': fmt, 'body': safe_body(body)}


def fixture(service, case, steps):
    service.create_account()
    metadata = {}
    titles = {3: 'My Test Todo', 6: 'Todo to Delete', 9: 'Original Todo', 10: 'Todo with mismatched ID'}
    if case in titles:
        metadata['created_title'] = titles[case]
        metadata['created_id'] = service.create_todo(titles[case])
    if case in (4, 7):
        metadata['missing_id'] = 99999
    resource = metadata.get('created_id', metadata.get('missing_id'))
    payload = None
    if case == 9:
        metadata['updated_title'] = 'Updated Todo'
        payload = {'id': resource, 'title': metadata['updated_title'], 'isComplete': True}
    if case == 10:
        metadata['mismatched_id'] = resource + 1
        payload = {'id': metadata['mismatched_id'], 'title': metadata['created_title'], 'isComplete': False}

    observed = []
    for step in steps:
        if step == 'post':
            row = service.observe(step, 'POST', '/todos', payload={})
        elif step == 'list_get':
            row = service.observe(step, 'GET', '/todos')
        else:
            method = 'GET' if step == 'follow_get' else step.upper()
            row = service.observe(step, method, '/todos/{id}', resource_id=resource,
                                  payload=payload if method == 'PUT' else None)
        observed.append(row)
    return {'fixture': metadata, 'steps': observed}


def trial(root, dll, case, steps, logs, repeat):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    state = root / f'state-{secrets.token_hex(10)}'
    state.mkdir()
    try:
        (state / 'appdata').mkdir()
        (state / 'localappdata').mkdir()
        env = {**os.environ, 'ASPNETCORE_URLS': url, 'ASPNETCORE_ENVIRONMENT': 'Production',
               'DOTNET_ENVIRONMENT': 'Production', 'DOTNET_CLI_TELEMETRY_OPTOUT': '1',
               'DOTNET_CLI_HOME': str(root / 'dotnet-home'), 'OTEL_SDK_DISABLED': 'true',
               'APPDATA': str(state / 'appdata'), 'LOCALAPPDATA': str(state / 'localappdata'),
               'Logging__EventLog__LogLevel__Default': 'None',
               'ConnectionStrings__Todos': f'Data Source={state / "run.sqlite"}'}
        with (logs / f'repeat-{repeat}.log').open('wb') as log:
            process = subprocess.Popen(['dotnet', str(dll)], cwd=dll.parent, env=env, stdout=log,
                                       stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                service = LocalTodo(url)
                service.ready(process)
                return fixture(service, case, steps)
            finally:
                if process.poll() is None:
                    process.terminate()
                    process.wait(timeout=10)
    finally:
        target = state.resolve()
        if target.parent != root or not target.name.startswith('state-'):
            raise RuntimeError('Refusing to clean outside the isolated observation directory')
        shutil.rmtree(target)


def predicate_passes(predicate, row, metadata):
    op = predicate['op']
    status, body = row['status'], row['body']
    if op == 'status':
        return status == predicate['value']
    if op == 'status_class':
        return status // 100 == predicate['value']
    if op == 'absent_on_lookup':
        return status == 404
    if op == 'list_omits_fixture_id':
        known_id = metadata[predicate['key']]
        return isinstance(body, list) and all(
            isinstance(item, dict) and type(item.get('id')) is int and item['id'] != known_id for item in body)
    if op in ('json_equals', 'json_equals_fixture'):
        expected = (metadata[predicate['key']] if op == 'json_equals_fixture' else predicate['value'])
        observed = body.get(predicate['field'], MARKER) if isinstance(body, dict) else MARKER
        return type(observed) is type(expected) and observed == expected
    if op in ('validation_field', 'validation_message'):
        errors = body.get('errors', {}) if isinstance(body, dict) else {}
        matches = [m for key, values in errors.items() if key.casefold() == predicate['field'].casefold()
                   for m in values]
        return bool(matches) if op == 'validation_field' else predicate['value'] in matches
    raise ValueError(f'Unsupported protocol predicate: {op}')


def evaluate(pair, trace):
    by_step = {row['step']: row for row in trace['steps']}
    checks = {check['id']: predicate_passes(check['predicate'], by_step[check['step']], trace['fixture'])
              for check in pair['candidates']}
    if len(checks) != len(pair['candidates']):
        raise ValueError(f'Duplicate candidate IDs in case {pair["id"]}')
    return checks


def read_protocol(path):
    raw = path.read_bytes()
    pairs = {item['id']: item for item in json.loads(raw)['pairs']}
    if set(pairs) != CASES.keys():
        raise ValueError('Protocol cases differ from the predeclared TodoApp cohort')
    for pair in pairs.values():
        if not all(isinstance(x, str) for x in pair['steps']):
            pair['steps'] = [step['id'] for step in pair['steps']]
    return pairs, sha(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--upstream', type=Path, required=True)
    parser.add_argument('--cached-feed', type=Path, required=True)
    parser.add_argument('--protocol', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--prepare-only', action='store_true')
    args = parser.parse_args()
    if args.protocol is None and not args.prepare_only:
        parser.error('--protocol must identify the frozen experiment design')
    root = args.output.resolve()
    root.mkdir(exist_ok=True)
    if (root / 'original').exists() or (root / 'observations.jsonl').exists():
        parser.error('--output already contains observation work; choose another output directory')
    source, definitions = pinned_data(args.upstream.resolve())
    project = prepare(root, args.cached_feed.resolve(), source)
    if any((project / name).read_bytes() != data for name, data in source.items()):
        raise RuntimeError('Isolated project source differs from the official pinned project')
    if args.prepare_only:
        print('Official TodoApp prepared from the pinned source and local NuGet cache.', flush=True)
        return
    pairs, protocol_sha = read_protocol(args.protocol)
    attempts, observations = [], []

    def build(name):
        output = root / name
        output.mkdir()
        dll = output / 'build/Todo.Api.dll'
        run_dotnet(root, project, output / 'build.log', 'build', 'Todo.Api/Todo.Api.csproj',
                   '--no-restore', '--no-incremental', '--output', str(dll.parent))
        if not dll.is_file():
            raise RuntimeError('Built TodoApp assembly is missing')
        return output, dll

    def record(case, mutant, name, logs, dll):
        logs.mkdir(exist_ok=True)
        for repeat in REPEATS:
            trace = trial(root, dll, case, pairs[case]['steps'], logs, repeat)
            observations.append({'id': case, 'mutant': mutant, 'repeat': repeat,
                                 'checks': evaluate(pairs[case], trace), 'trace': trace})
        print(f'{name}: recorded two local repeats', flush=True)

    reference_dir, reference = build('original')
    for case in CASES:
        record(case, None, f'R{case} original', reference_dir / f'R{case}', reference)
        for index, definition, filename, req_sha in definitions[case]:
            name = f'R{case}-M{index}'
            item = {'id': case, 'mutant': name, 'definition_index': index, 'source_path': filename,
                    'source_sha256': req_sha, 'status': 'definition_selected'}
            attempts.append(item)
            original = source[definition['file']]
            path = project / definition['file']
            if path.read_bytes() != original:
                raise RuntimeError(f'{name}: project source differs from the pinned original')
            modified = patch_once(original, definition)
            item['status'] = 'applied'
            item['file_sha256_original'] = sha(original)
            item['file_sha256_applied'] = sha(modified)
            path.write_bytes(modified)
            try:
                trial_dir, dll = build(name)
                item['status'] = 'built'
                item['assembly_sha256'] = sha(dll.read_bytes())
                record(case, name, name, trial_dir, dll)
                item['status'] = 'observed_twice'
            except (subprocess.SubprocessError, RuntimeError, URLError) as error:
                item['diagnostic'] = type(error).__name__
                print(f'{name}: {item["status"]} then {type(error).__name__}; consult local logs', flush=True)
            finally:
                path.write_bytes(original)
    if any((project / name).read_bytes() != data for name, data in source.items()):
        raise RuntimeError('Isolated project source was not restored byte-for-byte')
    manifest = {'upstream_revision': REVISION, 'protocol_sha256': protocol_sha,
                'runtime_version': subprocess.check_output(['dotnet', '--version'], cwd=project, text=True).strip(),
                'reference_assembly_sha256': sha(reference.read_bytes()), 'repeats': list(REPEATS),
                'mutants': attempts}
    json_write(root / 'execution-manifest.json', manifest)
    with (root / 'observations.jsonl').open('w', encoding='utf-8', newline='\n') as handle:
        for row in observations:
            handle.write(json.dumps(row, ensure_ascii=True, sort_keys=True) + '\n')
    print(f'Recorded {len(observations)} rows, including clean reference traces.', flush=True)


if __name__ == '__main__':
    main()
