"""Collect and replay a local model with matching native API prompt formatting."""

import argparse
from hashlib import file_digest
from itertools import product
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.request import ProxyHandler, Request, build_opener

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / 'followup'))

import annotation
from heldout import evaluation_inputs, verify_frozen
from design import SCENARIOS
import pilot
from replay import DATASETS, MODELS, matched_runs, replay, write_summary
from run_api import collection_timeout, wait_for_server


PUBLISHED = HERE / 'results'
ALIAS = 'smollm2-1.7b'
QWEN_FORMAT = re.compile(r'<\|im_start\|>system\n(.*?)<\|im_end\|>\n'
                         r'<\|im_start\|>user\n(.*?)<\|im_end\|>\n'
                         r'<\|im_start\|>assistant\n', re.S)


def digest(path):
    with path.open('rb') as source:
        return file_digest(source, 'sha256').hexdigest()


def archived_runs():
    controls = REPO / 'followup/results'
    reference = {}
    for dataset, keys in DATASETS.items():
        anchor = matched_runs(controls / MODELS[0] / dataset, keys)
        for model in MODELS[1:]:
            other = matched_runs(controls / model / dataset, keys)
            if anchor.keys() != other.keys() or any(anchor[key]['settings'] != other[key]['settings']
                                                      for key in anchor):
                raise ValueError(f'Archived Qwen controls differ for {model}/{dataset}')
        reference[dataset] = anchor
    return reference


def prompt_messages(prompt):
    parts = QWEN_FORMAT.fullmatch(prompt)
    if parts is None:
        raise ValueError('Unexpected archived prompt format')
    return [{'role': role, 'content': content}
            for role, content in zip(('system', 'user'), parts.groups())]


def describe_template_difference(archived, native):
    offset = next((i for i, (a, b) in enumerate(zip(archived, native)) if a != b),
                  min(len(archived), len(native)))
    start, stop = max(0, offset - 12), offset + 24
    return (f'First difference at character {offset}. '
            f'Archived ({len(archived)} characters): {archived[start:stop]!r}. '
            f'Native ({len(native)} characters): {native[start:stop]!r}.')


def check_native_template(url, reference):
    prompts = {row['settings']['prompt'] for runs in reference.values() for row in runs.values()}
    client = build_opener(ProxyHandler({}))
    for archived in sorted(prompts):
        body = json.dumps({'messages': prompt_messages(archived), 'add_generation_prompt': True})
        request = Request(url + '/apply-template', body.encode(), {'Content-Type': 'application/json'})
        with client.open(request, timeout=30) as response:
            native = json.load(response)['prompt']
        if native != archived:
            detail = describe_template_difference(archived, native)
            raise ValueError(f'The model native template differs from the archived prompt. {detail} '
                             'No inference was attempted.')
    print(f'Native template matches all {len(prompts)} distinct archived prompts.', flush=True)
    return len(prompts)


def validate_collected(path, reference, environment):
    for dataset, keys in DATASETS.items():
        directory = path / ALIAS / dataset
        if path == PUBLISHED and digest(directory / 'runs.jsonl') != environment['archived_runs_sha256'][dataset]:
            raise ValueError(f'Published SmolLM2 completions differ for {dataset}')
        runs = matched_runs(directory, keys)
        expected = reference[dataset]
        if runs.keys() != expected.keys():
            raise ValueError(f'Collected run keys differ in {dataset}')
        for key, row in runs.items():
            response = row['response']
            if (row['settings'] != expected[key]['settings'] or response['model'] != ALIAS
                    or response.get('prompt', row['settings']['prompt']) != row['settings']['prompt']):
                raise ValueError(f'Collected settings or reported alias differ for {dataset}/{key}')
        print(f'SmolLM2 {dataset}: validated every input and decoding setting for {len(runs)} runs.', flush=True)


def collect(args, reference, environment):
    dataset, scenarios, spec = evaluation_inputs()
    model, executable = args.model.resolve(strict=True), args.server.resolve(strict=True)
    weights = environment['model']
    runtime = environment['runtime']
    weights_digest, executable_digest = digest(model), digest(executable)
    if model.stat().st_size != weights['size'] or weights_digest != weights['sha256']:
        raise ValueError('GGUF does not match the pinned official SmolLM2 Q4_K_M file')
    if executable_digest != runtime['server_sha256']:
        raise ValueError('llama-server does not match the pinned b5046 Windows Vulkan build')
    output = args.output / ALIAS
    output.mkdir(parents=True, exist_ok=True)
    url = f'http://127.0.0.1:{args.port}'
    runtime_options = runtime['runtime_options']
    command = [str(executable), '--host', '127.0.0.1', '--port', str(args.port),
               *runtime_options, '--alias', ALIAS, '-m', str(model)]
    manifest = {'alias': ALIAS, 'weights': weights['path'], 'weights_sha256': weights_digest,
                'server_sha256': executable_digest, 'runtime_options': runtime_options}
    manifest_path = output / 'local-run.json'
    if manifest_path.exists():
        previous = json.loads(manifest_path.read_text(encoding='utf-8'))
        previous.pop('matched_native_prompts')
        if previous != manifest:
            raise ValueError('Existing run metadata differs from the requested runtime or weights')
    elif any(output.glob('*/runs.jsonl')):
        raise ValueError('Existing runs lack an environment record')

    with (output / 'server.log').open('ab') as log:
        server = subprocess.Popen(command, cwd=executable.parent, stdout=log, stderr=subprocess.STDOUT,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            wait_for_server(server, url)
            manifest['matched_native_prompts'] = check_native_template(url, reference)
            manifest_path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
            with collection_timeout(args.request_timeout):
                for name in ('heldout', 'api'):
                    (output / name).mkdir(exist_ok=True)
                pilot.collect(output / 'heldout', url, dataset=dataset, scenarios=scenarios, spec=spec,
                              cache_prompt=True)
                pilot.collect(output / 'api', url, cache_prompt=True)
        finally:
            if server.poll() is None:
                server.terminate()
                server.wait(timeout=15)


def score(results, output):
    replay(results, output, (ALIAS,))
    gold = pilot.read_json(pilot.HERE / 'semantic_gold.json')
    baseline = {(req, variant): set(gold[str(req)][variant])
                for req, variant in product(SCENARIOS, pilot.VARIANTS)}
    unanimous = {key: set() for key in baseline}
    for (req, variant, check), (rater_a, rater_b) in annotation.load_ratings().items():
        if rater_a != rater_b:
            raise ValueError(f'Annotation is not unanimous for {(req, variant, check)}')
        if rater_a:
            unanimous[req, variant].add(check)
    # Reuse the annotation scorer with the independent-family cohort for this call.
    original_models = annotation.MODELS
    annotation.MODELS = (ALIAS,)
    try:
        rows = list(annotation.rescore(output, {'baseline': baseline, 'human_consensus': unanimous}))
    finally:
        annotation.MODELS = original_models
    write_summary(output / 'fastapi-label-sensitivity.csv', rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('collect', 'score', 'all'))
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--results', type=Path, help='Run archive to score. Defaults to the published completions.')
    parser.add_argument('--server', type=Path)
    parser.add_argument('--model', type=Path)
    parser.add_argument('--port', type=int, default=18935)
    parser.add_argument('--request-timeout', type=float, default=240)
    args = parser.parse_args()
    if args.stage != 'score' and (args.server is None or args.model is None):
        parser.error('--server and --model are required for collection')
    if args.stage != 'score' and args.results:
        parser.error('--results applies only to score')
    if args.request_timeout <= 0:
        parser.error('--request-timeout must be positive')
    args.output = args.output.resolve()
    if args.output.is_relative_to(PUBLISHED):
        parser.error('--output must be outside the published results directory')
    results = (args.results or PUBLISHED).resolve() if args.stage == 'score' else args.output
    if args.stage == 'score' and results == args.output:
        parser.error('--output must differ from --results')
    verify_frozen()
    reference = archived_runs()
    environment = pilot.read_json(HERE / 'environment.json')
    if args.stage in ('collect', 'all'):
        collect(args, reference, environment)
    validate_collected(results, reference, environment)
    if args.stage in ('score', 'all'):
        score(results, args.output / 'replayed' if args.stage == 'all' else args.output)


if __name__ == '__main__':
    main()
