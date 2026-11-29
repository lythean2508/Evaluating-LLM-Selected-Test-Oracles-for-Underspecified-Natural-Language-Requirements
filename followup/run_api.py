"""Run both API cohorts against one local llama.cpp server."""

import argparse
from contextlib import contextmanager, suppress
import json
from pathlib import Path
import subprocess
from time import monotonic, sleep
from urllib.request import ProxyHandler, build_opener

from heldout import collect, evaluation_inputs, verify_frozen
import pilot


def wait_for_server(server, url):
    opener = build_opener(ProxyHandler({}))
    deadline = monotonic() + 240
    while monotonic() < deadline and server.poll() is None:
        with suppress(OSError):
            with opener.open(url + '/health', timeout=4) as response:
                if json.load(response).get('status') == 'ok':
                    return
        sleep(1)
    raise RuntimeError('llama.cpp did not become ready. See server.log in the output directory.')


@contextmanager
def collection_timeout(seconds):
    """Adjust the local HTTP deadline while leaving the frozen collector unchanged."""
    original_builder = pilot.build_opener

    def build_client(*handlers):
        client = original_builder(*handlers)
        original_open = client.open

        def open_with_deadline(request, *, timeout):
            return original_open(request, timeout=seconds)

        client.open = open_with_deadline
        return client

    pilot.build_opener = build_client
    try:
        yield
    finally:
        pilot.build_opener = original_builder


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server', type=Path, required=True)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--alias', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--port', type=int, default=18862)
    parser.add_argument('--threads', type=int, default=4)
    parser.add_argument('--gpu-layers', type=int, default=0)
    parser.add_argument('--request-timeout', type=float, default=100,
                        help='Local HTTP read timeout per completion in seconds')
    args = parser.parse_args()
    if args.request_timeout <= 0:
        parser.error('--request-timeout must be positive')
    verify_frozen()
    dataset, scenarios, spec = evaluation_inputs()
    args.output.mkdir(parents=True, exist_ok=True)
    url = f'http://127.0.0.1:{args.port}'
    executable = args.server.resolve()
    command = [str(executable), '--host', '127.0.0.1', '--port', str(args.port),
               '-t', str(args.threads), '-c', '2048', '-ngl', str(args.gpu_layers), '-np', '1',
               '--alias', args.alias, '-m', str(args.model.resolve())]
    with (args.output / 'server.log').open('ab') as log:
        server = subprocess.Popen(command, cwd=executable.parent, stdout=log, stderr=subprocess.STDOUT,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            wait_for_server(server, url)
            with collection_timeout(args.request_timeout):
                heldout = args.output / 'heldout'
                heldout.mkdir(exist_ok=True)
                collect(heldout, url, dataset=dataset, scenarios=scenarios, spec=spec, cache_prompt=True)
                fastapi = args.output / 'api'
                fastapi.mkdir(exist_ok=True)
                collect(fastapi, url, cache_prompt=True)
        finally:
            if server.poll() is None:
                server.terminate()
                server.wait(timeout=15)


if __name__ == '__main__':
    main()
