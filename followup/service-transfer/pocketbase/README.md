# PocketBase catalog study

This fixture uses the native records API in PocketBase v0.25.9. The catalog migration creates one sample record and defines the response fields under test. The reference runs through the native handlers. The eight faulty variants use scoped request hooks for ordinary record errors such as a changed title or a deletion that leaves the record in storage. Each variant runs locally with fresh SQLite data. Both independent executions per case produced the same normalized observations.

The four pair definitions, assertion menus, and initial support interpretations are frozen in `protocol.json`. `execution.json` records the migration, executable, hook and trace digests. The HTTP observations preserve only status, body emptiness, and relevant catalog fields.

## Verify the archived evidence

Run `python -B observe.py --verify` from this directory. The script reconstructs every assertion value from the stored HTTP observations.

## Collect fresh observations on Windows

Use a working copy of the study directory because the live run rewrites `observations.jsonl` and `execution.json`. Download the Windows amd64 binary from [PocketBase v0.25.9](https://github.com/pocketbase/pocketbase/releases/tag/v0.25.9). After extraction, run `python -B observe.py --binary PATH_TO_POCKETBASE.EXE`. The collector verifies the executable digest and runs the service on a fresh loopback port for each case. It runs every case twice and checks that the normalized traces agree.
