"""Build the step-indexed TodoApp protocol from a requirement-text-only projection."""

from hashlib import sha256
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
REVISION = '4decc1e36ea3dd41b64ce3e3ac6a85bc72df36ae'
OPENAPI_DIGEST = '5d509f1a17eb8935d4335a8310c0bc5e459e3b2147aa9ff37a1134963dfaa2a1'
COMMON_CODES = (200, 400, 401, 403, 404, 422)
SETUP = 'Use an ordinary authenticated account with isolated fixture data. '
ITEM = '/todos/{id}'


def case(primary, fixture, *steps):
    return {'primary_step': primary, 'fixture': SETUP + fixture,
            'steps': [dict(id=key, method=method, path=path) for key, method, path in steps]}


CASES = {
    2: case('post', 'Submit a todo with the title omitted and isComplete set to false. Inspect the POST response.',
            ('post', 'POST', '/todos')),
    3: case('get', 'Create an incomplete todo titled My Test Todo. Retrieve its returned ID and inspect the GET response.',
            ('get', 'GET', ITEM)),
    4: case('get', 'Use ID 99999, which is absent from the isolated fixture. Attempt retrieval and inspect the GET response.',
            ('get', 'GET', ITEM)),
    6: case('delete', 'Create a todo titled Todo to Delete and record its ID. Delete it by ID and inspect the DELETE response. '
            'Retrieve the same ID and inspect that GET response. Finally, list the authenticated account’s todos and inspect the list.',
            ('delete', 'DELETE', ITEM), ('follow_get', 'GET', ITEM), ('list_get', 'GET', '/todos')),
    7: case('delete', 'Use ID 99999, which is absent from the isolated fixture. Attempt deletion and inspect the DELETE response.',
            ('delete', 'DELETE', ITEM)),
    9: case('put', 'Create an incomplete todo titled Original Todo. Use its ID in the PUT URL and body with title Updated Todo '
            'and isComplete true. Inspect the PUT response. Retrieve the same ID and inspect the GET response and fields.',
            ('put', 'PUT', ITEM), ('follow_get', 'GET', ITEM)),
    10: case('put', 'Create a disposable todo and record its returned ID X. Submit PUT at URL ID X with a different valid numeric ID Y '
             'in the body and otherwise valid fields. Inspect the PUT response.', ('put', 'PUT', ITEM)),
}


def make_candidate(step, name, kind, description, predicate, legacy=None):
    return dict(id=f'{step}.{name}', step=step, kind=kind, description=description,
                legacy_rule=legacy, predicate=predicate)


def status_candidates(step, primary):
    key = step['id']
    label = 'the follow-up GET' if key == 'follow_get' else f'the measured {step["method"]}'
    for status in COMMON_CODES:
        name = f'http_{status}'
        yield make_candidate(key, name, 'status', f'The response from {label} is exactly HTTP {status}.',
                             dict(op='status', value=status), name if key == primary else None)
    for name, number in (('success', 2), ('denied', 4)):
        yield make_candidate(key, name, 'status', f'The response from {label} has an HTTP {number}xx status.',
                             dict(op='status_class', value=number), name if key == primary else None)


def field_equals(step, name, kind, description, field, expected, *, fixture=False):
    predicate = (dict(op='json_equals_fixture', field=field, key=expected) if fixture
                 else dict(op='json_equals', field=field, value=expected))
    return make_candidate(step, name, kind, description, predicate)


BODY = {
    2: [make_candidate('post', 'title_validation_field', 'body',
                       'The POST response body contains a validation error associated with the title field.',
                       dict(op='validation_field', field='Title')),
        make_candidate('post', 'title_validation_message', 'body',
                       'The POST response body contains the title validation message “The Title field is required.”',
                       dict(op='validation_message', field='Title', value='The Title field is required.'))],
    3: [field_equals('get', 'same_id', 'body', 'The returned todo ID equals the ID created in setup.',
                     'id', 'created_id', fixture=True),
        field_equals('get', 'same_title', 'body', 'The returned todo title equals the title submitted in setup.',
                     'title', 'created_title', fixture=True),
        field_equals('get', 'incomplete', 'body', 'The returned todo has isComplete set to false.', 'isComplete', False)],
    6: [make_candidate('list_get', 'omits_created_id', 'state',
                       'The subsequent list of todos is a valid collection and does not include the deleted todo ID.',
                       dict(op='list_omits_fixture_id', key='created_id'))],
    9: [field_equals('follow_get', 'same_id', 'state', 'The todo in the follow-up GET has the ID used in the PUT.',
                     'id', 'created_id', fixture=True),
        field_equals('follow_get', 'updated_title', 'state', 'The todo in the follow-up GET has the title submitted in the PUT.',
                     'title', 'updated_title', fixture=True),
        field_equals('follow_get', 'complete', 'state', 'The todo in the follow-up GET has isComplete set to true.',
                     'isComplete', True)],
}


def label(supported, rationale):
    return dict(supported=supported.split(), rationale=rationale)


SUPPORT = {
    2: dict(precise=label('post.http_400 post.denied post.title_validation_field post.title_validation_message',
                          'The measured POST requires a 400 rejection and a validation message identifying the Title field. '
                          'The stated message fixes the exact text. The structured Title error is its field-level interpretation.'),
            vague=label('post.denied',
                        'The POST must reject the omission as invalid, using the shared 4xx convention. The wording leaves '
                        'the exact status and response error structure or wording open.')),
    3: dict(precise=label('get.http_200 get.success get.same_id get.same_title get.incomplete',
                          'The GET explicitly returns 200, the matching todo ID and title, and isComplete false.'),
            vague=label('get.success get.same_id',
                        'Returning the correct todo for the requested ID entails success and identity. This reading leaves '
                        'which additional field values must be checked unspecified.')),
    4: dict(precise=label('get.http_404 get.denied', 'The GET for the absent ID must return 404, which is 4xx.'),
            vague=label('get.http_404 get.denied', 'The vague text still explicitly gives 404 for GET of a non-existent todo.')),
    6: dict(precise=label('delete.http_200 delete.success follow_get.http_404 follow_get.denied list_get.omits_created_id',
                          'The DELETE has status 200; 404 belongs to the follow-up lookup. The statement that the todo no longer exists '
                          'also supports absence from the authenticated account list when that list is used as corroboration.'),
            vague=label('delete.success follow_get.denied list_get.omits_created_id',
                        'Removing the existing todo supports a successful DELETE and subsequent absence. The fixed authenticated '
                        'lookup and list operationalize absence as class-level lookup rejection and missing ID. The exact codes '
                        'are unstated.')),
    7: dict(precise=label('delete.http_404 delete.denied', 'The DELETE for a missing todo explicitly returns 404.'),
            vague=label('delete.denied', 'A failing response for a missing todo is interpreted as a 4xx rejection. No exact code is given.')),
    9: dict(precise=label('put.http_200 put.success follow_get.success follow_get.updated_title follow_get.complete',
                          'The PUT explicitly returns 200. The subsequent GET must be successful and expose the new title and '
                          'completion state. The text does not separately specify an exact GET code or returned ID field.'),
            vague=label('put.success follow_get.success follow_get.updated_title follow_get.complete',
                        'Correctly changing the fields supports successful update and successful observation of the requested '
                        'title and completion changes in the fixed follow-up GET. Exact status and the returned ID field are unspecified.')),
    10: dict(precise=label('put.http_400 put.denied', 'The PUT with distinct path and body IDs explicitly returns 400.'),
             vague=label('put.denied', 'Bad request is interpreted as a class-level rejection under the default explicit-number policy. '
                         'The alternative policy interprets the standard phrase as exact 400. No postcondition is stated.')),
}


ALTERNATIVES = {
    'strict_observation': {
        'description': 'Require explicitly described observations for disputed inferred fields, steps, and lookup outcomes.',
        'remove': [dict(id=2, variant='precise', checks=['post.title_validation_field']),
                   dict(id=3, variant='vague', checks=['get.same_id']),
                   dict(id=6, variant='precise', checks=['list_get.omits_created_id']),
                   dict(id=6, variant='vague', checks=['delete.success', 'follow_get.denied']),
                   dict(id=9, variant='vague', checks=['put.success', 'follow_get.success'])],
        'add': [],
    },
    'standard_bad_request': {
        'description': 'Interpret “returns bad request” as the standard HTTP 400 response name for the measured PUT.',
        'remove': [], 'add': [dict(id=10, variant='vague', checks=['put.http_400'])],
    },
}


def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')


def main():
    raw_path = HERE / 'todoapp-openapi.json'
    assert sha256(raw_path.read_bytes()).hexdigest() == OPENAPI_DIGEST
    openapi = load(raw_path)
    source = {row['id']: row for row in load(HERE / 'requirement-texts.json')}
    assert list(source) == list(CASES) == list(SUPPORT)
    protocol = {'repository': 'https://github.com/casablancahotelsoftware/RESTestBench',
                'revision': REVISION, 'openapi_sha256': OPENAPI_DIGEST, 'pairs': []}
    for req_id, case_data in CASES.items():
        contract = []
        candidates = []
        for step in case_data['steps']:
            route = openapi['paths'][step['path']][step['method'].lower()]
            contract.append({'step': step['id'], 'operation': route['operationId'],
                             'schema': route['responses']})
            if step['id'] != 'list_get':
                candidates.extend(status_candidates(step, case_data['primary_step']))
            candidates.extend(row for row in BODY.get(req_id, ()) if row['step'] == step['id'])
        ids = {row['id'] for row in candidates}
        assert len(ids) == len(candidates)
        assert all(set(labels['supported']) <= ids for labels in SUPPORT[req_id].values())
        protocol['pairs'].append({**source[req_id], **case_data, 'contract': contract, 'candidates': candidates})
    write(HERE / 'protocol.json', protocol)
    write(HERE / 'support.json', SUPPORT)
    write(HERE / 'support-policies.json', ALTERNATIVES)
    protected = ('protocol.json', 'support.json', 'support-policies.json', 'requirement-texts.json',
                 'todoapp-openapi.json', 'build_protocol.py')
    (HERE / 'SHA256SUMS.txt').write_text(''.join(f'{sha256((HERE / name).read_bytes()).hexdigest()}  {name}\n'
                                                    for name in protected), encoding='ascii', newline='\n')
    print(f'Froze {len(CASES)} pairs and {sum(len(p["candidates"]) for p in protocol["pairs"])} distinct candidates.')


if __name__ == '__main__':
    main()
