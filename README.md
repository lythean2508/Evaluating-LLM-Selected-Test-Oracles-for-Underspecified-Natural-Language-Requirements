# Evaluating LLM-Selected Test Oracles for Underspecified Natural-Language Requirements

[Read the current paper](paper.pdf) | [Download the full replication package (v1.2.0)](https://github.com/lythean2508/Evaluating-LLM-Selected-Test-Oracles-for-Underspecified-Natural-Language-Requirements/releases/tag/v1.2.0) | [Original pilots (v1.0.0)](https://github.com/lythean2508/Evaluating-LLM-Selected-Test-Oracles-for-Underspecified-Natural-Language-Requirements/releases/tag/v1.0.0)

This repository contains the manuscript and frozen evidence for a diagnostic pilot of requirement-supported assertion selection. Model selection, deterministic text rules, and their intersection are compared. It is not a full end-to-end test generation benchmark.

The current public edition includes the revised manuscript and the replication evidence. Version 1.0.0 preserves the two original pilots. Version 1.1.1 adds the paired API experiments and eight label policies. Version 1.2.0 adds diagnostic comparisons on the archived runs, the revised analysis, and an expanded reference register.

The [paired API follow-up](followup/README.md) adds Qwen2.5-7B-Instruct, a matched 0.5B run, and a frozen-rule evaluation on four held-out TodoApp requirement pairs. The manuscript includes both experiments. The follow-up directory includes the protocol, labels, model completions, and replay command.

The [annotated source guide in Vietnamese](SOURCES.md) lists 48 references and maps the study claims to replication evidence. The [comparison with closest work](RELATED-WORK.md) records the search scope and differences in evaluation design.

## Recompute the saved results

Use `python verify_all.py --output verification-run` to verify the published file digests and reproduce the archived pilots, the paired follow-up, support-policy sensitivity, and the additional diagnostic tables. The command uses saved completions and API observations.

The [validation record](VALIDATION.md) also documents regeneration of 120 model masks and live re-observation of all 23 FastAPI cases.

Use Python 3.12 or later. Keep these files together in one directory.

- `verify_paper_results.py`
- `replication-controlled-pilot.zip`
- `replication-restestbench-pilot.zip`

Open a terminal in that directory and run the following command.

```text
python verify_paper_results.py score
```

On Windows with a configured Python launcher, the command can also be written as follows.

```powershell
py -3.14 .\verify_paper_results.py score
```

The verifier extracts the archives into a temporary directory, reruns their scoring programs, and compares the recomputed summaries with the frozen summaries. Expected output includes 58/126, 0/126, 29/126, and 42/42 for the controlled study and all six rows of the API results table. The final PASS message confirms a successful replay. The script prints the replay location for inspection.

This command replays the original pilots. To score the paired model-size comparison and held-out transfer, use the [follow-up replay command](followup/README.md#recompute-the-results). Independent human annotation remains proposed work.

## Live HTTP demonstration

The complete local demonstration source is now included in `http-demo-source.zip`. The root launcher verifies its SHA-256 digest, extracts a local runtime directory and generates demo settings. It no longer needs a sibling `Research/HTTP-Demo` directory from the author's computer.

On Windows, use Python 3.12 or later (Python 3.14 was tested), Docker Desktop and the Linux Engine. From this repository directory, run:

```powershell
py -3.14 .\http_demo.py --interactive
```

Read [the Vietnamese HTTP demonstration guide](DEMO-HTTP.md) for Swagger, the two Enter-key pauses, missing-image setup and port conflicts. The demo sends real HTTP for requirement 4 and one message-changing mutant. It does not regenerate Qwen responses or rerun all aggregate experiments.

The original `verify_paper_results.py score` command and frozen data archives remain unchanged. Its legacy `live` mode still requires the original experiment-workspace layout; use `http_demo.py` for the packaged, portable demonstration.

## Manuscript source

Open `paper.tex` with XeLaTeX and the ACM `acmart` class. Keep `api-rates.pdf` beside the source and `followup/manuscript-results.tex` in the follow-up directory. Compile twice to resolve citations and cross-references. The reference list is embedded in the source. `references.bib` provides a separate reusable bibliography.

The figure was generated from the frozen API summary. The bibliography gives DOI links or source URLs, with checked metadata in `references.json`. `audit.json` records the pilot counts, the benchmark commit, the data hashes, and the English-named verifier hash. The two English-named archives have the same bytes as their original counterparts.

The archive-internal README files and data records retain their original provenance. Authors should review the scientific interpretation, annotations, and submission-specific formatting before publication.

## Scope and interpretation

The controlled pilot contains 12 complete/incomplete requirement pairs, seven probes, and 144 model completions. The API pilot contains six precise/vague pairs, 17 mutants, 36 completions, and 23 recorded API observations. The model is Qwen2.5-0.5B-Instruct (Q4_K_M), with seeds 11, 23, and 47. Repeated scoring across seeds does not create additional independent mutants.

On vague API requirements, filtering changes supported coverage from 28/48 to 17/48, unsupported selections from 56/84 to 0/17, and qualified mutant detections from 0/51 to 19/51. Rules alone yield 10/17 qualified detections in one deterministic pass. These are pilot measurements, limited by one small model, sample-informed rules, one annotation set, and fixed assertion menus.

The score command replays saved evidence; it does not call an LLM or rerun services. A successful replay demonstrates numerical consistency with the stored records, not independent validation of the annotations or generalization to other systems.

## Contents and third-party material

`SHA256SUMS.txt` identifies the release files. The two data archives preserve their original bytes and internal provenance. See `THIRD_PARTY_NOTICES.md` for upstream licensing. No new license for the authors' original work is granted by this repository.

## Inspect the original pilot tables

The extracted `controlled/` and `api/` directories contain the original pilot scripts and evidence. Use the commands below to work directly with those tables.

To recompute and inspect their CSV tables directly:

```powershell
py -3.14 .\controlled\study.py score
py -3.14 .\api\restest-extension\pilot.py score
```

The summary CSV files are `controlled/results/summary.csv` and `api/restest-extension/results/summary.csv`; the API per-case details are in `api/restest-extension/results/comparison.csv`. Docker images and model weights are external dependencies, not repository files. Repository access follows the owner's GitHub visibility settings.
