"""Execute the frozen RealWorld fixtures against genuine local NestJS handlers."""

import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from typing import NamedTuple
from urllib.error import HTTPError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
APP = ROOT / 'upstream-service'
PROTOCOL = ROOT / 'protocol.json'
ARCHIVE = ROOT / 'restestbench-pinned.tar.gz'
ARTICLE_SERVICE = 'src/article/article.service.ts'


class Response(NamedTuple):
    code: int
    body: dict | None


def request(port, method, path, data=None, token=None):
    headers = {'Accept': 'application/json'}
    payload = None
    if data is not None:
        payload = json.dumps(data).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    if token:
        headers['Authorization'] = f'Token {token}'
    call = Request(f'http://127.0.0.1:{port}/api/{path}', data=payload, method=method, headers=headers)
    try:
        response = urlopen(call, timeout=10)
    except HTTPError as exc:
        response = exc
    with response:
        try:
            body = json.loads(response.read())
        except (UnicodeDecodeError, json.JSONDecodeError):
            body = None
        return Response(response.status, body if isinstance(body, dict) else None)


def article(response):
    return (response.body or {}).get('article') or {}


def comments(response):
    return (response.body or {}).get('comments')


def status_checks(response):
    return {'success': 200 <= response.code < 300, 'http_200': response.code == 200,
            'http_404': response.code == 404}


def put_update(port, token, slug):
    updated = {'title': 'Updated Title', 'description': 'Updated description'}
    response = request(port, 'PUT', f'articles/{slug}', {'article': updated}, token)
    readback = request(port, 'GET', f'articles/{slug}')
    a, b = article(response), article(readback)
    return {**status_checks(response), 'updated_title': a.get('title') == updated['title'],
            'updated_description': a.get('description') == updated['description'],
            'same_slug': a.get('slug') == slug,
            'stored_updated_values': all(b.get(key) == value for key, value in updated.items())}, {
            'measured': {'status': response.code, 'title': a.get('title'), 'description': a.get('description'),
                         'slug_matches_fixture': a.get('slug') == slug},
            'readback': {'status': readback.code, 'title': b.get('title'), 'description': b.get('description')}}


def delete_article(port, token, slug):
    before = request(port, 'GET', f'articles/{slug}')
    assert article(before).get('slug') == slug, 'The setup article was not initially retrievable.'
    response = request(port, 'DELETE', f'articles/{slug}', token=token)
    readback = request(port, 'GET', f'articles/{slug}')
    present = article(readback).get('slug') == slug
    return {**status_checks(response), 'readback_http_200': readback.code == 200,
            'readback_empty_object': readback.body == {},
            'article_absent': 200 <= readback.code < 300 and not present}, {
            'setup': {'status': before.code, 'article_present': True}, 'measured': {'status': response.code},
            'readback': {'status': readback.code, 'empty_object': readback.body == {}, 'article_present': present}}


def create_comment(port, token, slug):
    text = 'This is my test comment'
    response = request(port, 'POST', f'articles/{slug}/comments', {'comment': {'body': text}}, token)
    readback = request(port, 'GET', f'articles/{slug}/comments')
    returned = article(response).get('comments') or []
    observed = comments(readback) or []
    match = [comment for comment in observed if comment.get('body') == text]
    return {**status_checks(response), 'comment_returned': bool(returned), 'readback_http_200': readback.code == 200,
            'comment_body_matches': bool(match), 'comment_id_numeric': any(type(c.get('id')) is int for c in match)}, {
            'measured': {'status': response.code, 'comments_count': len(returned)},
            'readback': {'status': readback.code, 'comments': [{k: c.get(k) for k in ('id', 'body')} for c in observed]}}


def delete_comment(port, token, slug):
    submitted = 'Comment to delete'
    before = request(port, 'POST', f'articles/{slug}/comments', {'comment': {'body': submitted}}, token)
    original = article(before).get('comments') or []
    assert len(original) == 1, 'The setup did not create exactly one comment.'
    identifier = original[0]['id']
    response = request(port, 'DELETE', f'articles/{slug}/comments/{identifier}', token=token)
    readback = request(port, 'GET', f'articles/{slug}/comments')
    observed = comments(readback)
    valid = isinstance(observed, list)
    return {**status_checks(response), 'readback_http_200': readback.code == 200,
            'comment_id_absent': valid and all(c.get('id') != identifier for c in observed),
            'comment_body_absent': valid and all(c.get('body') != submitted for c in observed),
            'comments_empty': observed == []}, {
            'setup': {'status': before.code, 'comment': {k: original[0][k] for k in ('id', 'body')}},
            'measured': {'status': response.code},
            'readback': {'status': readback.code,
                         'comments': [{k: c.get(k) for k in ('id', 'body')} for c in observed] if valid else None}}


def filter_tags(port, token):
    titles = ['First Tagged Article', 'Second Tagged Article', 'No Match Article']
    for title, tags in zip(titles, [['javascript', 'testing'], ['python', 'testing'], ['ruby']]):
        make_article(port, token, title, tags=tags)
    trace = {}
    codes = ('javascript', 'testing', 'nonexistent')
    responses = [request(port, 'GET', f'articles?tag={tag}') for tag in codes]
    for tag, response in zip(codes, responses):
        body = response.body or {}
        observed = body.get('articles')
        trace[tag] = {'status': response.code, 'count': body.get('articlesCount'),
                      'titles': sorted(x['title'] for x in observed) if isinstance(observed, list) else None}
    single, shared, unknown = (trace[tag] for tag in codes)
    return {**status_checks(responses[0]), 'single_tag_count': single['count'] == 1,
            'single_tag_members': single['titles'] == [titles[0]], 'shared_tag_count': shared['count'] == 2,
            'shared_tag_members': shared['titles'] == sorted(titles[:2]), 'unknown_tag_count': unknown['count'] == 0,
            'unknown_tag_empty': unknown['titles'] == []}, trace


def make_article(port, token, title, description='Original description', tags=None):
    response = request(port, 'POST', 'articles', {'article': {
        'title': title, 'description': description, 'body': 'Original body', 'tagList': tags or []}}, token)
    assert 200 <= response.code < 300 and isinstance(response.body, dict) and response.body.get('slug'), (
        f'Article setup returned {response.code}.')
    return response.body['slug']


def fixture(port, pair):
    signup = request(port, 'POST', 'users', {'user': {
        'username': 'local-fixture-author', 'email': 'local-fixture@example.test', 'password': 'fixture-pass123'}})
    assert 200 <= signup.code < 300 and isinstance(signup.body, dict) and signup.body.get('user', {}).get('token'), (
        f'Account setup returned {signup.code}.')
    token = signup.body['user']['token']
    if pair == 12:
        return filter_tags(port, token)
    title, check = {4: ('Original Title', put_update), 5: ('Article To Delete', delete_article),
                    7: ('Comment Test Article', create_comment), 8: ('Delete Comment Test', delete_comment)}[pair]
    return check(port, token, make_article(port, token, title))


def prepare(path):
    shutil.copytree(APP / 'src', path / 'src')
    shutil.copy2(APP / 'tsconfig.json', path)
    shutil.copy2(ROOT / 'launch-local.cjs', path)
    config = path / 'src/app.module.ts'
    source = config.read_bytes()
    anchor = b'TypeOrmModule.forRoot()'
    assert source.count(anchor) == 1
    config.write_bytes(source.replace(anchor,
        b"TypeOrmModule.forRoot({type: 'sqljs', autoSave: false, synchronize: true, "
        b"entities: [__dirname + '/**/**.entity{.ts,.js}']})"))
    for name in ('article.entity.ts', 'comment.entity.ts'):
        entity = path / 'src/article' / name
        raw = entity.read_bytes()
        assert raw.count(b"type: 'timestamp'") == 2
        entity.write_bytes(raw.replace(b"type: 'timestamp'", b"type: 'datetime'"))


def port_from(process, log, offset):
    for _ in range(720):
        output = log.read_text(encoding='utf-8', errors='replace')[offset:]
        match = re.search(r'^READY (\d+) ([a-f0-9]{64})\r?$', output, re.M)
        if match:
            return int(match.group(1)), match.group(2)
        if process.poll() is not None or 'Unable to connect to the database' in output:
            raise RuntimeError(output[-3500:])
        time.sleep(0.125)
    raise TimeoutError('NestJS did not report a loopback port.')


def observe(tasks, node, repetitions):
    completed = [[] for _ in range(repetitions)]
    with tempfile.TemporaryDirectory(prefix='fixture-', dir=APP) as directory:
        path = Path(directory)
        prepare(path)
        log = path / 'nest.log'
        with log.open('wb') as handle:
            process = subprocess.Popen([node, 'launch-local.cjs'], cwd=path, stdout=handle,
                                       stderr=subprocess.STDOUT, stdin=subprocess.PIPE,
                                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            try:
                for rows in completed:
                    for pair, mutant, mutation in tasks:
                        offset = len(log.read_text(encoding='utf-8', errors='replace'))
                        process.stdin.write((json.dumps(mutation) + '\n').encode('utf-8'))
                        process.stdin.flush()
                        port, digest = port_from(process, log, offset)
                        checks, trace = fixture(port, pair['id'])
                        assert set(checks) == {c['id'] for c in pair['candidates']}
                        assert all(type(value) is bool for value in checks.values())
                        print(f"Observed R{pair['id']} {mutant or 'reference'}", flush=True)
                        rows.append({'id': pair['id'], 'mutant': mutant, 'checks': checks,
                                     'trace': trace, 'handler_sha256': digest})
            except Exception as exc:
                raise RuntimeError(f"R{pair['id']} {mutant}: {exc}\n"
                                   f"{log.read_text(encoding='utf-8',errors='replace')[-3500:]}") from exc
            finally:
                process.terminate()
                process.wait(timeout=10)
    return completed


def read_tasks(protocol, selected):
    prefix = f'RESTestBench-{protocol["source_revision"]}/'
    with tarfile.open(ARCHIVE) as archive:
        for pair in protocol['pairs']:
            if selected is not None and pair['id'] != selected:
                continue
            payload = archive.extractfile(prefix + pair['requirements_file']).read()
            assert sha256(payload).hexdigest() == pair['requirements_sha256']
            variants = json.loads(payload)['mutants']
            yield pair, None, None
            for identifier, index in zip(pair['mutants'], pair['mutant_indices']):
                assert variants[index]['file'] == ARTICLE_SERVICE
                yield pair, identifier, variants[index]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node', default='node')
    parser.add_argument('--pair', type=int)
    parser.add_argument('--reference-only', action='store_true')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--repeat-output', type=Path)
    arguments = parser.parse_args()
    raw = PROTOCOL.read_bytes()
    assert sha256(raw).hexdigest() == (ROOT / 'protocol.sha256').read_text().split()[0]
    protocol = json.loads(raw)
    with ARCHIVE.open('rb') as source:
        assert file_digest(source, 'sha256').hexdigest() == protocol['source_archive_sha256']
    tasks = [item for item in read_tasks(protocol, arguments.pair) if not arguments.reference_only or item[1] is None]
    assert tasks
    destinations = [destination for destination in (arguments.output, arguments.repeat_output) if destination]
    for destination, rows in zip(destinations, observe(tasks, arguments.node, len(destinations))):
        destination.write_text(''.join(json.dumps(row, sort_keys=True) + '\n' for row in rows),
                               encoding='utf-8', newline='\n')
        print(f'Wrote {len(rows)} genuine HTTP observations to {destination}.')


if __name__ == '__main__':
    main()
