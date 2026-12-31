"""Extract the pinned RealWorld source for an isolated local trial."""

from hashlib import file_digest, sha256
import json
from pathlib import Path
import shutil
import tarfile


ROOT = Path(__file__).resolve().parent
ARCHIVE = ROOT / 'restestbench-pinned.tar.gz'
APP = ROOT / 'upstream-service'


def main():
    raw = (ROOT / 'protocol.json').read_bytes()
    assert sha256(raw).hexdigest() == (ROOT / 'protocol.sha256').read_text().split()[0]
    protocol = json.loads(raw)
    with ARCHIVE.open('rb') as source:
        assert file_digest(source, 'sha256').hexdigest() == protocol['source_archive_sha256']
    prefix = f'RESTestBench-{protocol["source_revision"]}/services/nestjs-realworld/original/'
    with tarfile.open(ARCHIVE) as archive:
        for member in archive.getmembers():
            if not member.isfile() or not member.name.startswith(prefix):
                continue
            relative = member.name.removeprefix(prefix)
            if not (relative.startswith('src/') or relative == 'tsconfig.json'):
                continue
            target = (APP / relative).resolve()
            assert target.is_relative_to(APP.resolve())
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.extractfile(member).read())
    for name in ('package.json', 'package-lock.json'):
        shutil.copy2(ROOT / 'runtime' / name, APP / name)
    print('Prepared the pinned application source and resolved npm lockfile.')


if __name__ == '__main__':
    main()
