"""Verify checksums and reproduce the paper's archived numerical tables."""

import argparse
from hashlib import file_digest
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parent


def verify_manifest():
    entries = (ROOT / 'SHA256SUMS.txt').read_text(encoding='utf-8').splitlines()
    for row in entries:
        expected, relative = row.split('  ', 1)
        path = (ROOT / relative).resolve()
        if not path.is_relative_to(ROOT):
            raise ValueError(f'Manifest path escapes the repository: {relative}')
        with path.open('rb') as source:
            actual = file_digest(source, 'sha256').hexdigest()
        if actual != expected:
            raise ValueError(f'Published checksum differs: {relative}')
    print(f'PASS: {len(entries)} published SHA-256 digests verified.', flush=True)


def verify_todoapp_mutation(output):
    study = ROOT / 'followup/todoapp-mutation'
    replay = output / 'todoapp-mutation'
    subprocess.run([sys.executable, str(study / 'verify_observations.py'), '--study', str(study)],
                   check=True, cwd=ROOT)
    subprocess.run([sys.executable, str(study / 'run_todoapp_mutation.py'), 'score',
                    '--repository', str(ROOT), '--study', str(study), '--output', str(replay)],
                   check=True, cwd=ROOT)
    for name in ('todoapp-mutation-suites.csv', 'todoapp-mutation-summary.csv',
                 'todoapp-mutation-by-requirement.csv', 'todoapp-mutation-replay.json'):
        if (study / 'results' / name).read_bytes() != (replay / name).read_bytes():
            raise ValueError(f'Replayed TodoApp mutation file differs: {name}')
        print(f'MATCH: {name}')


def verify_exploratory_comparisons(output):
    multimodel = ROOT / 'followup/multimodel'
    replay = output / 'multimodel'
    subprocess.run([sys.executable, str(multimodel / 'run-family-api.py'), 'score', '--output', str(replay)],
                   check=True, cwd=ROOT)
    for name in ('api-summary.csv', 'api-vague-filtered-by-requirement.csv', 'heldout-summary.csv',
                 'fastapi-label-sensitivity.csv'):
        if (multimodel / 'results' / name).read_bytes() != (replay / name).read_bytes():
            raise ValueError(f'Replayed model-family comparison differs: {name}')
        print(f'MATCH: multimodel/{name}')
    semantic = ROOT / 'followup/semantic-validator'
    subprocess.run([sys.executable, str(semantic / 'verify.py'), '--output', str(output / 'semantic-validator')],
                   check=True, cwd=ROOT)
    subprocess.run([sys.executable, str(semantic / 'cost' / 'measure.py'), 'verify'], check=True, cwd=ROOT)
    subprocess.run([sys.executable, str(semantic / 'error-analysis' / 'analyze.py'), '--check'],
                   check=True, cwd=ROOT)


def verify_hosted_comparison(output):
    commercial = ROOT / 'followup/multimodel/commercial'
    replay = output / f'gemini-{uuid4().hex}'
    subprocess.run([sys.executable, str(commercial / 'gemini_pilot.py'), 'score',
                    '--runs', str(commercial / 'runs.jsonl'), '--output', str(replay)],
                   check=True, cwd=ROOT)
    for name in ('provenance.json', 'api/comparison.csv', 'api/summary.csv',
                 'heldout/comparison.csv', 'heldout/summary.csv'):
        if (commercial / 'results' / name).read_bytes() != (replay / name).read_bytes():
            raise ValueError(f'Replayed Gemini comparison differs: {name}')
        print(f'MATCH: commercial/{name}')


def verify_fastapi_transfer(output):
    study = ROOT / 'followup/fastapi-extension'
    replay = output / 'fastapi-extension'
    subprocess.run([sys.executable, str(study / 'observe.py'), '--verify'], check=True, cwd=ROOT)
    subprocess.run([sys.executable, str(study / 'model_study.py'), 'score', '--output', str(replay)],
                   check=True, cwd=ROOT)
    for name in ('comparison.csv', 'summary.csv', 'label-sensitivity.csv'):
        if (study / name).read_bytes() != (replay / name).read_bytes():
            raise ValueError(f'Replayed FastAPI transfer table differs: {name}')
        print(f'MATCH: fastapi-extension/{name}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    verify_manifest()
    subprocess.run([sys.executable, str(ROOT / 'verify_paper_results.py'), 'score',
                    '--output', str(output / f'pilots-{uuid4().hex}')], check=True, cwd=ROOT)
    subprocess.run([sys.executable, str(ROOT / 'followup/sensitivity.py'), '--output', str(output)],
                   check=True, cwd=ROOT)
    published = ROOT / 'followup/results'
    for expected in sorted(published.glob('*.csv')):
        standalone = expected.name in ('label-sensitivity.csv', 'support-partition.csv')
        folder = output if standalone or expected.name.startswith('diagnostic-') else output / 'replayed'
        fresh = folder / expected.name
        if expected.read_bytes() != fresh.read_bytes():
            raise ValueError(f'Replayed CSV differs: {expected.name}')
        print(f'MATCH: {expected.name}')
    verify_todoapp_mutation(output)
    verify_exploratory_comparisons(output)
    verify_hosted_comparison(output)
    verify_fastapi_transfer(output)
    subprocess.run([sys.executable, '-B', str(ROOT / 'followup/service-transfer/verify.py'),
                    '--output', str(output / 'service-transfer')], check=True, cwd=ROOT)
    subprocess.run([sys.executable, '-B', str(ROOT / 'followup/external-rating/replay.py'),
                    '--check'], check=True, cwd=ROOT)
    print('PASS: archived pilots and follow-up results, including all exploratory comparisons, reproduced.')


if __name__ == '__main__':
    main()
