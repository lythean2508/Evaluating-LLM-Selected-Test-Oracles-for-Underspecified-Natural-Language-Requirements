"""Verify frozen RealWorld observation keys and rescore saved projections offline."""

import argparse
from hashlib import sha256
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def scores(req_id, trace):
    if req_id == 12:
        measured, shared, unknown = (trace[key] for key in ('javascript', 'testing', 'nonexistent'))
    else:
        measured, readback = (trace[key] for key in ('measured', 'readback'))
    code = measured['status']
    result = {'success': 200 <= code < 300, 'http_200': code == 200, 'http_404': code == 404}
    if req_id in (5, 7, 8):
        result['readback_http_200'] = readback['status'] == 200
    if req_id == 4:
        expected = ('Updated Title', 'Updated description')
        result.update(updated_title=measured['title'] == expected[0],
                      updated_description=measured['description'] == expected[1],
                      same_slug=measured['slug_matches_fixture'],
                      stored_updated_values=(readback['title'], readback['description']) == expected)
    elif req_id == 5:
        assert trace['setup']['article_present']
        result.update(readback_empty_object=readback['empty_object'],
                      article_absent=200 <= readback['status'] < 300 and not readback['article_present'])
    elif req_id == 7:
        matches = [c for c in readback['comments'] if c['body'] == 'This is my test comment']
        result.update(comment_returned=measured['comments_count'] >= 1, comment_body_matches=bool(matches),
                      comment_id_numeric=any(type(c['id']) is int for c in matches))
    elif req_id == 8:
        comments = readback['comments']
        identifier = trace['setup']['comment']['id']
        result.update(comment_id_absent=comments is not None and all(c['id'] != identifier for c in comments),
                      comment_body_absent=comments is not None and all(c['body'] != 'Comment to delete' for c in comments),
                      comments_empty=comments == [])
    elif req_id == 12:
        result.update(single_tag_count=measured['count'] == 1,
                      single_tag_members=measured['titles'] == ['First Tagged Article'],
                      shared_tag_count=shared['count'] == 2,
                      shared_tag_members=shared['titles'] == ['First Tagged Article', 'Second Tagged Article'],
                      unknown_tag_count=unknown['count'] == 0, unknown_tag_empty=unknown['titles'] == [])
    else:
        raise ValueError(req_id)
    return result


def verify_observations(path):
    raw = (ROOT / 'protocol.json').read_bytes()
    assert sha256(raw).hexdigest() == (ROOT / 'protocol.sha256').read_text().split()[0]
    pairs = {pair['id']: pair for pair in json.loads(raw)['pairs']}
    expected = {(req_id, mutant) for req_id, pair in pairs.items() for mutant in [None, *pair['mutants']]}
    observed = {}
    for row in map(json.loads, path.read_text(encoding='utf-8').splitlines()):
        key = row['id'], row['mutant']
        assert key in expected and key not in observed, key
        assert len(bytes.fromhex(row['handler_sha256'])) == 32
        assert {c['id'] for c in pairs[row['id']]['candidates']} == set(row['checks']), key
        assert all(type(value) is bool for value in row['checks'].values()), key
        assert scores(row['id'], row['trace']) == row['checks'], key
        observed[key] = row
    assert set(observed) == expected
    return observed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('--compare', type=Path, help='Independent repeated capture to compare')
    args = parser.parse_args()
    first = verify_observations(args.input)
    print(f'Verified {len(first)} RealWorld observations from saved HTTP projections.')
    if args.compare:
        second = verify_observations(args.compare)
        assert first == second
        print(f'Independent repeat agrees on checks, normalized trace and handler digest in all {len(first)} cases.')


if __name__ == '__main__':
    main()
