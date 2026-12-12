"""Collect selected FastAPI CRUD observations against upstream ASGI and SQLite."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import secrets
import shutil
import subprocess
import sys
import tarfile
from uuid import UUID


HERE = Path(__file__).resolve().parent
APP_ROOT = 'services/fastapi/original/backend/app/'
ITEMS = '/api/v1/items/'
UNKNOWN_ITEM = '00000000-0000-4000-8000-000000000042'
SELECTED_MUTANTS = {1: (0, 1), 5: (0, 1, 2), 7: (1, 2), 9: (0, 1, 2), 10: (0, 1, 2), 53: (0,)}
FIRST_ITEM = {'title': 'First sample', 'description': 'First sample description'}
SECOND_ITEM = {'title': 'Second sample', 'description': 'Second sample description'}


def sha256(content):
    return hashlib.sha256(content).hexdigest()


def load_source(archive_path, protocol):
    with tarfile.open(archive_path) as archive:
        if archive.pax_headers.get('comment') != protocol['source_revision']:
            raise ValueError('Expected a git archive of the exact upstream commit')
        if any(member.name == 'services/fastapi/spec.json' for member in archive.getmembers()):
            prefix = ''
        else:
            spec = next(member.name for member in archive.getmembers()
                        if member.name.endswith('/services/fastapi/spec.json'))
            prefix = spec.removesuffix('services/fastapi/spec.json')

        def verify(relative_path, expected_hash):
            content = archive.extractfile(prefix + relative_path).read()
            if sha256(content) != expected_hash:
                raise ValueError(f'Upstream source hash mismatch for {relative_path}')
            return content

        verify('services/fastapi/spec.json', protocol['openapi_sha256'])
        for relative_path, expected_hash in protocol['implementation_sha256'].items():
            verify(relative_path, expected_hash)
        requirements = {
            row['id']: json.loads(verify(row['source_file'], row['source_sha256']))
            for row in protocol['pairs']
        }
        source = {
            member.name.removeprefix(prefix + APP_ROOT): archive.extractfile(member).read()
            for member in archive.getmembers()
            if member.isfile() and member.name.startswith(prefix + APP_ROOT)
        }
    if not source or not all(PurePosixPath(name).as_posix() == name and '..' not in PurePosixPath(name).parts
                             and not PurePosixPath(name).is_absolute() and '\\' not in name and ':' not in name
                             for name in source):
        raise ValueError('Invalid upstream backend path')
    return source, requirements


def apply_mutant(file_content, mutation):
    find = mutation['original']
    replacement = mutation['mutated']
    source = file_content.decode('utf-8').replace('\r\n', '\n')
    if mutation.get('line') is not None and '\n' not in find.strip():
        lines = source.splitlines(keepends=True)
        index = mutation['line'] - 1
        if lines[index].count(find.strip()) != 1:
            raise ValueError(f'Line mutation anchor differs at {mutation["file"]}:{index + 1}')
        lines[index] = lines[index].replace(find.strip(), replacement.strip())
        changed = ''.join(lines)
    else:
        if source.count(find) != 1:
            raise ValueError(f'Mutation anchor is absent or ambiguous in {mutation["file"]}')
        changed = source.replace(find, replacement, 1)
    compile(changed, mutation['file'], 'exec')
    return changed.encode('utf-8')


@contextmanager
def temporary_backend(parent):
    scratch = parent / f'restest-fastapi-{secrets.token_hex(8)}'
    scratch.mkdir()
    try:
        yield scratch / 'backend'
    finally:
        if scratch.resolve().parent != parent.resolve():
            raise ValueError('Scratch directory escaped its parent')
        shutil.rmtree(scratch)


def run_observations(archive_path, output):
    protocol = json.loads((HERE / 'protocol.json').read_bytes())
    source, requirements = load_source(archive_path, protocol)
    if {row['id']: tuple(row['mutant_indices']) for row in protocol['pairs']} != SELECTED_MUTANTS:
        raise ValueError('The protocol must match the fixed selection of functional mutants')
    records = []
    for row in protocol['pairs']:
        req_id = row['id']
        requirement = requirements[req_id]
        for variant in ('precise', 'vague'):
            if row[variant] != requirement[f'requirement_{variant}']:
                raise ValueError(f'Upstream requirement text differs for R{req_id}/{variant}')
        for index in (None, *SELECTED_MUTANTS[req_id]):
            mutation = requirement['mutants'][index] if index is not None else None
            with temporary_backend(output.parent) as backend:
                files = dict(source)
                if mutation:
                    relative_file = mutation['file'].removeprefix('backend/app/')
                    files[relative_file] = apply_mutant(files[relative_file], mutation)
                for name, content in files.items():
                    target = backend / 'app' / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)
                completed = subprocess.run(
                    [sys.executable, str(Path(__file__).resolve()), '--worker', str(backend), str(req_id)],
                    cwd=backend, text=True, capture_output=True, check=False, timeout=45,
                    env={**os.environ, 'PYTHONUTF8': '1', 'PYTHONDONTWRITEBYTECODE': '1'},
                )
                if completed.returncode != 0:
                    raise RuntimeError(f'Observation failed for R{req_id}/{index}:\n{completed.stderr}')
                observation = json.loads(completed.stdout)
            checks = observation['checks']
            if set(checks) != {candidate['id'] for candidate in row['candidates']}:
                raise ValueError(f'Worker did not evaluate every candidate for R{req_id}')
            if index is None and not all(checks[candidate] for values in row['supported'].values() for candidate in values):
                raise ValueError(f'Canonical data conflict with frozen labels for R{req_id}')
            records.append({'id': req_id, 'mutant': f'upstream-{index}' if mutation else None,
                            **observation,
                            **({'mutation_file': mutation['file'], 'mutation_sha256': sha256(files[relative_file])}
                               if mutation else {})})
            print(f'Observed R{req_id}/{records[-1]["mutant"] or "reference"}', flush=True)
    pending = output.parent / f'observations-{secrets.token_hex(8)}.tmp'
    try:
        with pending.open('x', encoding='utf-8', newline='\n') as handle:
            for record in records:
                handle.write(json.dumps(record, separators=(',', ':')) + '\n')
        pending.replace(output)
    finally:
        pending.unlink(missing_ok=True)


class Fixture:
    def __init__(self, client):
        self.client = client
        self.statuses = {}

    def request(self, phase, method, path, **kwargs):
        response = self.client.request(method, path, **kwargs)
        self.statuses[phase] = response.status_code
        return response

    def login(self, email, password):
        response = self.request('login', 'POST', '/api/v1/login/access-token',
                                data={'username': email, 'password': password})
        if response.status_code != 200:
            raise ValueError('Login fixture failed')
        self.client.headers['Authorization'] = 'Bearer ' + response.json()['access_token']

    def register(self, email, password):
        response = self.request('signup', 'POST', '/api/v1/users/signup',
                                json={'email': email, 'password': password, 'full_name': 'Item fixture'})
        if response.status_code != 200 or response.json()['is_superuser']:
            raise ValueError('Signup fixture failed')
        return response.json()['id']

    def create(self, phase, data):
        response = self.request(phase, 'POST', ITEMS, json=data)
        if response.status_code != 200 or not response.json().get('id'):
            raise ValueError('Setup item creation failed')
        return response.json()


def item_document(body):
    allowed = ('id', 'owner_id', 'title', 'description', 'message', 'count')
    result = {key: body[key] for key in allowed if key in body}
    if 'data' in body:
        result['data'] = [item_document(item) for item in body['data']]
    if 'detail' in body:
        detail = body['detail']
        result['detail'] = [{'loc': entry.get('loc')} for entry in detail] if isinstance(detail, list) else detail
    return result


def measure(req_id, fixture, user_id):
    item_path = ITEMS + UNKNOWN_ITEM
    values = {}
    if req_id == 1:
        values['creator_id'] = user_id
        response = fixture.request('target', 'POST', ITEMS, json=FIRST_ITEM)
    elif req_id == 5:
        one = fixture.create('create_first', FIRST_ITEM)
        two = fixture.create('create_second', SECOND_ITEM)
        values['created_ids'] = [one['id'], two['id']]
        response = fixture.request('target', 'GET', ITEMS)
    elif req_id == 7:
        response = fixture.request('target', 'PUT', item_path, json=SECOND_ITEM)
    elif req_id == 9:
        item = fixture.create('create', FIRST_ITEM)
        item_path = ITEMS + item['id']
        response = fixture.request('target', 'DELETE', item_path)
        fixture.request('reread', 'GET', item_path)
    elif req_id == 10:
        response = fixture.request('target', 'DELETE', item_path)
    elif req_id == 53:
        response = fixture.request('target', 'POST', ITEMS, json={**FIRST_ITEM, 'title': ''})
        listing = fixture.request('list_after', 'GET', ITEMS)
        if listing.status_code != 200:
            raise ValueError('Could not inspect resulting item list')
        values['listing_after'] = item_document(listing.json())
    else:
        raise ValueError(f'Unknown fixture R{req_id}')
    values['response'] = item_document(response.json())
    return {'checks': evaluate(req_id, fixture.statuses, values), 'http_status': fixture.statuses, 'values': values}


def evaluate(req_id, statuses, values):
    status = statuses['target']
    body = values['response']
    denied = 400 <= status < 500
    not_found = body.get('detail') == 'Item not found'
    deleted = body.get('message') == 'Item deleted successfully'
    if req_id == 1:
        checks = {'submitted_title': body.get('title') == FIRST_ITEM['title'],
                  'http_400': status == 400,
                  'creator_id_matches': body.get('owner_id') == values['creator_id'],
                  'has_item_id': bool(body.get('id')),
                  'submitted_description': body.get('description') == FIRST_ITEM['description'],
                  'denied': denied}
    elif req_id == 5:
        listing = {item['id']: item for item in body.get('data', [])}
        expected = dict(zip(values['created_ids'], (FIRST_ITEM, SECOND_ITEM), strict=True))
        checks = {'list_count_consistent': body.get('count') == len(body.get('data', [])),
                  'lists_both': expected.keys() <= listing.keys(),
                  'http_404': status == 404,
                  'list_fields_match': all(listing.get(item_id, {}).get(key) == value
                                           for item_id, fields in expected.items() for key, value in fields.items()),
                  'list_exactly_two': len(body.get('data', [])) == 2}
    elif req_id == 7:
        checks = {'http_400': status == 400, 'item_not_found': not_found, 'denied': denied,
                  'json_item': bool(body.get('id') and body.get('title')),
                  'http_404': status == 404}
    elif req_id == 9:
        checks = {'http_404': status == 404, 'deleted_message': deleted, 'denied': denied,
                  'reread_404': statuses['reread'] == 404, 'item_not_found': not_found}
    elif req_id == 10:
        checks = {'item_not_found': not_found, 'http_400': status == 400, 'deleted_message': deleted,
                  'denied': denied, 'http_404': status == 404}
    elif req_id == 53:
        details = body.get('detail')
        checks = {'http_400': status == 400,
                  'validation_title': isinstance(details, list) and any(entry['loc'] == ['body', 'title'] for entry in details),
                  'denied': denied, 'not_created': values['listing_after']['data'] == [],
                  'http_422': status == 422}
    else:
        raise ValueError(f'Unknown fixture R{req_id}')
    checks['success'] = 200 <= status < 300
    checks['http_200'] = status == 200
    return checks


def verify_observations(observations):
    protocol = json.loads((HERE / 'protocol.json').read_bytes())
    pairs = {row['id']: row for row in protocol['pairs']}
    expected = {(req_id, mutant) for req_id, indices in SELECTED_MUTANTS.items()
                for mutant in (None, *(f'upstream-{i}' for i in indices))}
    seen = set()
    for line in observations.read_text(encoding='utf-8').splitlines():
        row = json.loads(line)
        key = row['id'], row['mutant']
        if key not in expected or key in seen:
            raise ValueError(f'Unexpected observation or duplicate {key}')
        seen.add(key)
        pair = pairs[row['id']]
        checks = row['checks']
        if (set(checks) != {candidate['id'] for candidate in pair['candidates']}
                or any(type(check) is not bool for check in checks.values())
                or checks != evaluate(row['id'], row['http_status'], row['values'])):
            raise ValueError(f'Captured values and candidate checks disagree for {key}')
        if row['mutant'] is None and not all(checks[check] for group in pair['supported'].values() for check in group):
            raise ValueError(f'Canonical data conflict with frozen labels for R{row["id"]}')
    if seen != expected:
        raise ValueError(f'Missing {len(expected - seen)} observations')
    print(f'Verified {len(seen)} observations across {len(pairs)} pinned requirement pairs')


def worker(backend, req_id):
    from unittest.mock import patch

    from fastapi.testclient import TestClient
    from sqlalchemy import event
    from sqlalchemy.pool import StaticPool
    from sqlalchemy.types import TypeDecorator, Uuid
    from sqlmodel import Session, SQLModel, create_engine

    sys.path.insert(0, str(backend))
    admin_email = 'fixture-admin@example.com'
    admin_password = secrets.token_urlsafe(24)
    os.environ.update({'PROJECT_NAME': 'RESTestBench FastAPI fixture',
                       'API_V1_STR': '/api/v1', 'SECRET_KEY': secrets.token_urlsafe(32),
                       'POSTGRES_SERVER': 'localhost', 'POSTGRES_USER': 'fixture',
                       'FIRST_SUPERUSER': admin_email, 'FIRST_SUPERUSER_PASSWORD': admin_password,
                       'ENVIRONMENT': 'local'})
    for optional in ('SMTP_HOST', 'SMTP_PASSWORD', 'EMAILS_FROM_EMAIL', 'SENTRY_DSN'):
        os.environ.pop(optional, None)

    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)

    @event.listens_for(engine, 'connect')
    def enable_foreign_keys(connection, _record):
        connection.execute('PRAGMA foreign_keys=ON')

    # Redirect only the engine construction at import; routes and dependencies stay upstream.
    with patch('sqlmodel.create_engine', return_value=engine):
        from app.core import db
    from app.main import app
    from app.models import User

    class SQLiteUserUUID(TypeDecorator):
        impl = Uuid
        cache_ok = True

        def process_bind_param(self, value, dialect):
            return UUID(value) if isinstance(value, str) else value

    # PostgreSQL accepts the verified token subject as text. SQLite's UUID emulation needs a UUID.
    User.__table__.c.id.type = SQLiteUserUUID()

    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        db.init_db(session)
    with TestClient(app, follow_redirects=False) as client:
        fixture = Fixture(client)
        user_id = None
        if req_id in (1, 53):
            email = 'fixture-owner@example.com'
            password = secrets.token_urlsafe(24)
            user_id = fixture.register(email, password)
            fixture.login(email, password)
        else:
            fixture.login(admin_email, admin_password)
        print(json.dumps(measure(req_id, fixture, user_id)))
    engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path, nargs='?', help='Git archive of the pinned upstream commit')
    parser.add_argument('--output', type=Path, default=HERE / 'observations.jsonl')
    parser.add_argument('--verify', action='store_true', help='recompute saved checks offline from the projected responses')
    parser.add_argument('--worker', nargs=2, metavar=('BACKEND', 'REQ_ID'), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        worker(Path(args.worker[0]), int(args.worker[1]))
    elif args.verify:
        verify_observations(args.output.resolve())
    elif args.archive:
        run_observations(args.archive.resolve(), args.output.resolve())
    else:
        parser.error('archive is required')


if __name__ == '__main__':
    main()
