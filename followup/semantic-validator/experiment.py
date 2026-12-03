"""Freeze and collect a local semantic gate, then compare against archived selections."""

import argparse
from collections import defaultdict
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter
from urllib.request import ProxyHandler, Request, build_opener


HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from heldout import evaluation_inputs, verify_frozen
from design import DESCRIPTIONS, SCENARIOS, rule_agrees
from pilot import VARIANTS, read_json, read_lines, texts, write_rows
from replay import MODELS, matched_runs
from run_api import wait_for_server

INPUTS = HERE / 'frozen-inputs.json'
SEAL = HERE / 'frozen-inputs.sha256'
MASKS = HERE / 'semantic-masks.jsonl'


def build_inputs():
    verify_frozen()
    instructions = (HERE / 'prompt.txt').read_text(encoding='utf-8').strip()
    todo, todo_scenarios, _ = evaluation_inputs()
    inputs = []
    for cohort, dataset, scenarios in (('api', texts(), SCENARIOS), ('heldout', todo, todo_scenarios)):
        for req_id, variant in product(sorted(dataset), VARIANTS):
            scenario = scenarios[req_id]
            requirement = dataset[req_id][variant]
            menu = scenario.checks
            candidates = '\n'.join(f'{i}. {DESCRIPTIONS[check]}' for i, check in enumerate(menu, 1))
            prompt = (
                f'<|im_start|>system\n{instructions}<|im_end|>\n<|im_start|>user\n'
                f'Measured operation: {scenario.method.upper()} {scenario.path}\n'
                f'Fixed scenario: {scenario.fixture}\nVisible requirement: {requirement}\n'
                f'Candidate assertions:\n{candidates}\n'
                f'Output exactly {len(menu)} decisions in order. Use Y for supported and N for unsupported. '
                'Separate decisions with commas. Return only the decisions.<|im_end|>\n<|im_start|>assistant\n'
            )
            settings = {
                'prompt': prompt, 'n_predict': 32, 'seed': 11, 'temperature': 0.0,
                'cache_prompt': True,
                'grammar': 'root ::= label ("," label){' + str(len(menu) - 1) + '}\nlabel ::= [YN]',
            }
            inputs.append(dict(cohort=cohort, id=req_id, variant=variant, menu=menu, settings=settings))
    assert len(inputs) == 20
    return (json.dumps(inputs, ensure_ascii=False, indent=2) + '\n').encode()


def frozen_inputs():
    frozen = INPUTS.read_bytes()
    if sha256(frozen).hexdigest() != SEAL.read_text().strip():
        raise ValueError('Frozen input digest mismatch')
    if frozen != build_inputs():
        raise ValueError('Frozen prompts differ from the archived requirements, menus, or prompt template')
    return json.loads(frozen)


def key(row):
    return row['cohort'], row['id'], row['variant']


def parse_mask(response, menu):
    decisions = response['content'].strip().split(',')
    if len(decisions) != len(menu) or set(decisions) - {'Y', 'N'} or response.get('truncated'):
        raise ValueError('Incomplete or invalid semantic-validator completion')
    return [check for check, label in zip(menu, decisions) if label == 'Y']


def collect(args):
    inputs = frozen_inputs()
    args.output.mkdir(parents=True, exist_ok=True)
    masks = args.output / MASKS.name
    if masks.exists():
        raise FileExistsError(f'Existing semantic run at {masks}')
    executable = args.server.resolve(strict=True)
    weight = args.model.resolve(strict=True)
    command = [str(executable), '--host', '127.0.0.1', '--port', str(args.port), '-t', str(args.threads),
               '-c', '2048', '-ngl', str(args.gpu_layers), '-np', '1', '--alias', args.alias, '-m', str(weight)]
    runtime = {'server_command': ['LLAMA_SERVER_PATH', *command[1:-1], 'FIRST_GGUF_SHARD_PATH'],
               'input_sha256': SEAL.read_text().strip()}
    (args.output / 'runtime.json').write_text(json.dumps(runtime, indent=2) + '\n', encoding='utf-8')
    url = f'http://127.0.0.1:{args.port}'
    opener = build_opener(ProxyHandler({}))
    with (args.output / 'server.log').open('wb') as log:
        server = subprocess.Popen(command, cwd=executable.parent, stdout=log, stderr=subprocess.STDOUT,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            wait_for_server(server, url)
            with masks.open('x', encoding='utf-8') as sink:
                for row in inputs:
                    start = perf_counter()
                    request = Request(url + '/completion', json.dumps(row['settings']).encode(),
                                      {'Content-Type': 'application/json'})
                    with opener.open(request, timeout=180) as reply:
                        response = json.load(reply)
                    record = {**row, 'response': response, 'selected': parse_mask(response, row['menu']),
                              'seconds': perf_counter() - start}
                    sink.write(json.dumps(record, ensure_ascii=False) + '\n')
                    sink.flush()
                    print(f'{key(row)}: {len(record["selected"])} accepted in {record["seconds"]:.1f} s', flush=True)
        finally:
            if server.poll() is None:
                server.terminate()
                server.wait(timeout=15)


def score(output, masks=MASKS):
    if output.resolve() == HERE:
        raise ValueError('Replay output must be separate from the archived results')
    inputs = {key(row): row for row in frozen_inputs()}
    records = read_lines(masks)
    validators = {key(row): row for row in records}
    if len(records) != len(validators) or validators.keys() != inputs.keys():
        raise ValueError('Expected one semantic-validator completion per frozen case')
    for case, row in validators.items():
        if any(row[name] != value for name, value in inputs[case].items()):
            raise ValueError(f'Semantic-validator inputs differ for {case}')
        if row['selected'] != parse_mask(row['response'], row['menu']):
            raise ValueError(f'Saved selection differs from completion for {case}')

    api_gold = read_json(REPO / 'api/restest-extension/semantic_gold.json')
    todo_gold = read_json(REPO / 'followup/heldout-support.json')
    todo, _, _ = evaluation_inputs()
    datasets = {'api': texts(), 'heldout': todo}
    original = {}
    mutants = defaultdict(list)
    for row in read_lines(REPO / 'api/restest-extension/results/observations.jsonl'):
        if row['mutant'] is None:
            original[row['id']] = row['checks']
        else:
            mutants[row['id']].append(row['checks'])
    rows = []
    for model, cohort in product(MODELS, datasets):
        directory = REPO / 'followup/results' / model / cohort
        archived = matched_runs(directory, ('id', 'variant', 'seed'))
        assert len(archived) == (36 if cohort == 'api' else 24)
        for (req_id, variant, seed), row in sorted(archived.items()):
            validator = validators[cohort, req_id, variant]
            menu = validator['menu']
            semantic = set(validator['selected'])
            raw = set(parse_mask(row['response'], menu))
            assert raw == set(row['selected'])
            lexical = {check for check in menu if rule_agrees(check, datasets[cohort][req_id][variant])}
            reference = api_gold[str(req_id)][variant] if cohort == 'api' else todo_gold[str(req_id)][variant]['supported']
            supported = set(reference)
            assert supported <= set(menu)
            for method, selected in (('raw', raw), ('lexical-intersection', raw & lexical),
                                     ('semantic-intersection', raw & semantic)):
                if cohort == 'api':
                    qualified = bool(selected) and selected <= supported and all(original[req_id][c] for c in selected)
                    detected = sum(any(not outcomes[c] for c in selected) for outcomes in mutants[req_id]) if qualified else 0
                else:
                    detected = None
                rows.append(dict(model=model, cohort=cohort, id=req_id, variant=variant, seed=seed,
                                 method=method, selected_ids='|'.join(c for c in menu if c in selected),
                                 selected=len(selected), supported_selected=len(selected & supported),
                                 supported_available=len(supported), supported_in_raw=len(raw & supported),
                                 unsupported_selected=len(selected - supported), empty=int(not selected),
                                 qualified_detections=detected,
                                 mutant_opportunities=len(mutants[req_id]) if cohort == 'api' else None))
    output.mkdir(parents=True, exist_ok=True)
    write_rows(output / 'per-suite.csv', rows)
    grouped = defaultdict(list)
    for row in rows:
        grouped[tuple(row[k] for k in ('model', 'cohort', 'variant', 'method'))].append(row)
    columns = ('selected', 'supported_selected', 'supported_available', 'supported_in_raw', 'unsupported_selected',
               'empty', 'qualified_detections', 'mutant_opportunities')
    totals = [dict(model=model, cohort=cohort, variant=variant, method=method, suites=len(items),
                   **{k: sum(r[k] for r in items) if items[0][k] is not None else None for k in columns})
              for (model, cohort, variant, method), items in grouped.items()]
    write_rows(output / 'summary.csv', totals)
    print(f'Scored {len(validators)} semantic masks and {len(rows)} method-by-suite rows across three archived models.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    collect_args = actions.add_parser('collect')
    collect_args.add_argument('--server', type=Path, required=True)
    collect_args.add_argument('--model', type=Path, required=True)
    collect_args.add_argument('--output', type=Path, required=True)
    collect_args.add_argument('--alias', default='qwen-7b-semantic')
    collect_args.add_argument('--port', type=int, default=18913)
    collect_args.add_argument('--threads', type=int, default=4)
    collect_args.add_argument('--gpu-layers', type=int, default=99)
    score_args = actions.add_parser('score')
    score_args.add_argument('--output', type=Path, required=True)
    score_args.add_argument('--masks', type=Path, default=MASKS)
    args = parser.parse_args()
    if args.action == 'collect':
        collect(args)
    else:
        score(args.output, args.masks)


if __name__ == '__main__':
    main()
