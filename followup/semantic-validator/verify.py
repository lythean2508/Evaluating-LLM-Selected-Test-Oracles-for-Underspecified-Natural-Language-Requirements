"""Verify the archived semantic comparison and reproduce its two result files."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from experiment import HERE, REPO, MASKS, SEAL, frozen_inputs, score
from replay import read_rows
from pilot import read_lines


def indexed(path, key_fields, keep_methods):
    return {tuple(row[field] for field in key_fields): row for row in read_rows(path)
            if row['method'] in keep_methods and row['variant'] in ('precise', 'vague')}


def verify_digests():
    for line in (HERE / 'SHA256SUMS.txt').read_text(encoding='ascii').splitlines():
        expected, name = line.split('  ', 1)
        if Path(name).name != name or sha256((HERE / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f'Semantic validator file digest mismatch: {name}')


def verify(output):
    verify_digests()
    provenance = json.loads((HERE / 'provenance.json').read_text(encoding='utf-8-sig'))
    runtime = json.loads((HERE / 'runtime.json').read_text(encoding='utf-8'))
    assert runtime['input_sha256'] == SEAL.read_text().strip()
    assert sha256((HERE / 'prompt.txt').read_bytes()).hexdigest() == provenance['prompt_file_sha256']
    cases = frozen_inputs()
    masks = read_lines(MASKS)
    assert len(cases) == len(masks) == 20
    assert Counter(case['cohort'] for case in cases) == {'api': 12, 'heldout': 8}
    assert all(row['response']['model'] == 'qwen-7b-semantic' for row in masks)
    assert sum(len(case['menu']) for case in cases) == 152
    score(output)
    for name in ('summary.csv', 'per-suite.csv'):
        if (output / name).read_bytes() != (HERE / name).read_bytes():
            raise ValueError(f'Semantic replay differs from archived {name}')
    fields = ('model', 'variant', 'method')
    metrics = ('suites', 'selected', 'supported_available', 'supported_selected', 'unsupported_selected', 'empty')
    aliases = {'raw': 'llm', 'lexical-intersection': 'llm+gate'}
    statuses = read_rows(output / 'summary.csv')
    assert len(statuses) == 36
    for cohort in ('api', 'heldout'):
        expected = indexed(REPO / 'followup/results' / f'{cohort}-summary.csv', fields, aliases.values())
        actual = {tuple(row[field] if field != 'method' else aliases[row[field]] for field in fields): row
                  for row in statuses if row['cohort'] == cohort and row['method'] in aliases}
        assert actual.keys() == expected.keys()
        for key, row in actual.items():
            assert all(row[field] == expected[key][field] for field in metrics), key
            if cohort == 'api':
                assert row['qualified_detections'] == expected[key]['killed_if_qualified'], key
                assert row['mutant_opportunities'] == expected[key]['mutants'], key
            else:
                assert row['qualified_detections'] == row['mutant_opportunities'] == '', key
    print('Verified 20 semantic masks, 152 decisions, both replay CSVs, and 24 archived raw/lexical summary rows.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='Separate directory for the regenerated CSVs.')
    args = parser.parse_args()
    verify(args.output)


if __name__ == '__main__':
    main()
