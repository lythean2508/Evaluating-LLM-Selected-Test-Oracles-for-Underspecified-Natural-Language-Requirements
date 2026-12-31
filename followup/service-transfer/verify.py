"""Recompute the two new held-out service studies from archived evidence."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SERVICES = ('nestjs-realworld', 'pocketbase')


def replay(service, destination):
    study = HERE / service
    trace_check = (['verify_observations.py', 'observations.jsonl', '--compare', 'observations-repeat.jsonl']
                   if service == 'nestjs-realworld'
                   else ['observe.py', '--verify'])
    subprocess.run([sys.executable, '-B', *trace_check], check=True, cwd=study)
    subprocess.run([sys.executable, '-B', str(HERE / 'study.py'), 'score', '--repository', str(ROOT),
                    '--study', str(study), '--output', str(destination)], check=True, cwd=ROOT)
    for name in ('comparison.csv', 'summary.csv', 'reference-incompatible.csv'):
        if (study / 'scored' / name).read_bytes() != (destination / name).read_bytes():
            raise ValueError(f'Replayed table differs: {service}/{name}')
        print(f'MATCH: {service}/{name}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    runtime = json.loads((HERE / 'model-runtime.json').read_text(encoding='utf-8-sig'))
    if sha256((ROOT / 'api/restest-extension/design.py').read_bytes()).hexdigest() != runtime['frozen_rule_sha256']:
        raise ValueError('Frozen lexical-rule source differs from the model collection record.')
    for service in SERVICES:
        replay(service, output / service)


if __name__ == '__main__':
    main()
