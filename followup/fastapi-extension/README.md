# FastAPI requirement extension

This follow-up adds six previously unscored precise/vague FastAPI requirement pairs to the six in the archived pilot. The purposive sample covers valid creation (R1), listing (R5), an update to a missing item (R7), successful deletion (R9), deletion of a missing item (R10), and rejection of an empty title (R53). Both variants receive the same fixture and ordered assertion menu. The protocol records the exact upstream text, the candidate assertions, one interpretation of semantic support, source hashes, and zero-based indexes for 14 selected upstream functional mutants. [Pinned RESTestBench revision](https://github.com/casablancahotelsoftware/RESTestBench/tree/4decc1e36ea3dd41b64ce3e3ac6a85bc72df36ae) · [Frozen protocol](protocol.json) · [Protocol digest](protocol.sha256)

The mutant sample omits R1 index 2, which changes the returned owner identifier, and R7 index 0, which returns an invented item after a missing-item update. Listing membership is defined by item ID. The more specific checks on each listed item's title and description, the list count, and the exact length of the response array were candidate assertions outside the primary R5 labels. For vague R7, the primary labels treat “item-not-found error” as support for HTTP 404 as well as a general rejection. For vague R10, the wording explicitly supplies the response text and a general rejection. The archived lexical rule function applies to matching candidate IDs and abstains on IDs outside its original dictionary.

## Verify the recorded observations

From the repository root, run the standard-library verifier with Python 3.12 or later.

```text
python followup/fastapi-extension/observe.py --verify
```

The verifier recomputes each assertion from recorded HTTP status codes and the small projection of response fields needed for the checks. It checks the observation inventory against the frozen selection and requires all supported assertions to hold on the reference observations. [Observation data](observations.jsonl)

## Rescore the saved completions

```text
python followup/fastapi-extension/model_study.py score --output fastapi-extension-replay
```

The scorer validates all 36 saved Qwen2.5-7B responses and their ordered assertion menus. It regenerates the per-requirement, aggregate, and label-sensitivity tables. The intersection retains 26 of 37 supported precise selections and leaves all 18 vague suites empty. On the vague pairs, the raw model detects 3 of 42 mutant opportunities with qualified suites under the primary labels. The stricter R7 label requires an explicit HTTP 404 and reduces the raw count to zero. The alternate R53 label leaves the raw count unchanged. [Model completions](runs.jsonl) · [Model runtime](model-runtime.json) · [Per-requirement results](comparison.csv) · [Aggregate results](summary.csv) · [Label sensitivity](label-sensitivity.csv)

## Collect fresh API observations

Create a Git archive of the pinned revision from a local RESTestBench checkout. Supply absolute paths for the archive and the output if running these commands from another directory.

```text
git -C PATH_TO_RESTESTBENCH archive --format=tar --output=ABSOLUTE_UPSTREAM_TAR 4decc1e36ea3dd41b64ce3e3ac6a85bc72df36ae
python -m pip install -r followup/fastapi-extension/requirements-asgi.txt
python followup/fastapi-extension/observe.py ABSOLUTE_UPSTREAM_TAR --output fastapi-observations-rerun.jsonl
python followup/fastapi-extension/observe.py --verify --output fastapi-observations-rerun.jsonl
```

The collector verifies the Git archive commit marker and the requirement, OpenAPI, and relevant implementation hashes in the frozen protocol. Each observation imports a fresh copy of the pinned FastAPI app and uses the upstream signup and token routes with disposable test accounts. The HTTPX test client sends requests to the actual application through ASGI. Each subprocess uses a fresh SQLite in-memory database with foreign keys enabled and the upstream SQLModel table definitions. A database type adapter converts the verified token subject string to a UUID for SQLite lookups. This preserves the upstream route implementation and authentication logic under the alternate database. A functional mutant is applied once to the fresh source copy and identified by the resulting source-file SHA-256. The observations retain response fields and request-phase status codes, with fixture authentication material omitted.

The collection used Windows x64, CPython 3.12.16, SQLite 3.53.1, FastAPI 0.115.0, SQLModel 0.0.24, and SQLAlchemy 2.0.35. See the package lock for the remaining versions. An independent rerun reproduced every assertion result, request-phase HTTP status, and mutation source digest across the 20 observations. UUIDs and the R1 description mutation generate different textual values on fresh runs. The original six-pair pilot ran under Docker with PostgreSQL. The SQLite extension is a separate stratum and samples ordinary item behavior only. [ASGI dependency versions](requirements-asgi.txt) · [Original six-pair pilot](../../api/README.md)
