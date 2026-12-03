# Model size and frozen rules results

This follow-up runs Qwen2.5-Instruct at 0.5B, 7B, and 14B on paired API tasks. Each model has 36 completions on the six original FastAPI pairs and 24 on four held-out TodoApp pairs. FastAPI scoring reuses the original service and mutant observations. The archived TodoApp stage evaluates status assertions. The [separate TodoApp mutation study](todoapp-mutation/README.md) adds seven pairs with executed reference and mutant observations and step-indexed status, response-body, and state checks.

The [SmolLM2 comparison](multimodel/README.md) repeats the six FastAPI and four TodoApp status-only tasks with another local model family. The [hosted Gemini comparison](multimodel/commercial/README.md) repeats the same cases through the Gemini API. The [semantic-validator comparison](semantic-validator/README.md) applies a second gate to the archived Qwen choices on those same cases.

## Scope and evidence

- [Protocol freeze](https://github.com/lythean2508/Evaluating-LLM-Selected-Test-Oracles-for-Underspecified-Natural-Language-Requirements/commit/54e9872988ad72da2082a1e876759c48decfb5b0) records SHA-256 digests for `api/restest-extension/design.py` and `controlled/study.py` and the selection criteria before the TodoApp text was screened.
- [Held-out sample and label freeze](https://github.com/lythean2508/Evaluating-LLM-Selected-Test-Oracles-for-Underspecified-Natural-Language-Requirements/commit/e1b68ea26fe7b2c71eb56fac7f21096e577a19b9) records the text, fixed fixture, and one set of support labels before TodoApp inference. Screening all 14 requirements produced four eligible distinct method–route pairs under the six-pair cap. The files record the ten exclusions and the rationale for each support label.
- The paired size comparison covers both API cohorts. The archived controlled-language pilot remains a separate 0.5B experiment. A CPU-only 7B trial exceeded the existing request timeout, so all models in the paired API comparison use the Vulkan build on the same machine. The API collectors reuse prompt prefixes to reduce execution time. The original prompt text, seed schedule, sampling parameters, output grammar, and assertion order remain in use on FastAPI. The runner and replay verifier check that prompts, grammars, cache flags, and sampling settings match per case. The 14B run offloads 28 of 49 layers to Vulkan and leaves the other layers on the CPU. The two smaller models use full layer offload.
- The held-out status task uses one annotation set and excludes requirements for which the outcome of the measured operation is an authentication, authorization, or security property. Field values and persistence are outside its status-only assertion menu. The rule freeze controls tuning on the new texts. Upstream exposure in model training and label disagreement remain unmeasured.

## Recompute the results

Run from the repository root with Python 3.11 or later. The replay checks the frozen rules and paired parameters and scores the saved completions against the archived FastAPI responses or the TodoApp labels. It also writes the comparison by requirement for the filtered vague FastAPI runs.

```text
python followup/replay.py --output followup-replay
```

[FastAPI summaries](results/api-summary.csv) · [FastAPI vague results by requirement](results/api-vague-filtered-by-requirement.csv) · [TodoApp summaries](results/heldout-summary.csv) · [Execution provenance](environment.json)

## Label sensitivity and selector omissions

Run the following command to rebuild the [eight policy results](results/label-sensitivity.csv) and the [partition of supported candidates](results/support-partition.csv).

```text
python followup/sensitivity.py --output sensitivity-replay
```

The [policy file](label-policies.json) gives the six checks affected by three interpretation choices that emerged in an exploratory AI-assisted review. The script sweeps their eight combinations, rescoring the same filtered masks with the original observations. It checks that policy `000` exactly reproduces the published scoring. The switches are assumptions for sensitivity analysis.

The [anonymized human ratings](annotation-labels.csv) contain both original binary decisions on each of 88 FastAPI items. The original instructions and English translation appear in the [annotation rubric](annotation-rubric.md), which also includes both [anonymized evidence notes on vague R34](annotation-rubric.md#vague-r34-and-the-follow-up-login-check). The coordinator confirmed that the two coauthor raters submitted their worksheets independently before discussion and had not seen the frozen labels or AI ratings. [Agreement](results/diagnostic-human-annotation-agreement.csv) records 88/88 matches and Cohen’s κ of 1.000. [Consensus rescoring](results/diagnostic-human-annotation-fastapi.csv) uses one additional supported assertion for vague R34. For 0.5B, 7B, and 14B, filtering retains 18/32, 20/39, and 24/43 of the vague supported assertions selected by the raw models. The filtered detection counts stay at 22/51, 21/51, and 24/51. The archived baseline labels and outputs remain the primary comparison.

The same command writes 12 diagnostic CSVs. The [FastAPI diagnostics](results/diagnostic-fastapi.csv) give per-requirement and per-seed counts for original-compatible but unsupported selections, reference-pruned detections and attribution of detections from unqualified suites. The reference-pruned baseline uses the support labels for diagnosis. On vague FastAPI the archived 0.5B and 7B runs reach 29/51 under this baseline. Of the 18 original-compatible but unqualified detections at 7B, 11 are also detected by supported checks and seven are detected only by unsupported checks. The [relaxed-policy check](results/diagnostic-relaxed-policy.csv) admits HTTP 200 for vague R2 and complements the original policy and its seven stricter variants.

The [distinct-mutant summary](results/diagnostic-distinct-mutants.csv) counts each of the 17 FastAPI mutants once. The [paired cluster bootstrap](results/diagnostic-paired-cluster-bootstrap.csv) enumerates all 46,656 ways to resample the six requirements with replacement, preserving the pairing and each requirement's seeds and mutants. The [menu inventory](results/diagnostic-menu-inventory.csv) records supported and unsupported candidates for each variant. The [menu sensitivity](results/diagnostic-fixed-mask-menu-sensitivity.csv) averages across subsets after deleting zero, half (rounded down), or all unsupported candidates per scenario. It keeps the remaining model selections fixed.

The [requirement omission analysis](results/diagnostic-leave-one-requirement-out.csv) removes one requirement together with all its mutant and seed repetitions. This sensitivity check describes the six selected FastAPI requirements.

The remaining diagnostics cover [threshold abstention](results/diagnostic-threshold-abstention.csv), the [TodoApp deletion case by seed](results/diagnostic-todoapp-delete.csv), and [exploratory select-all, size-matched random and majority-vote baselines](results/diagnostic-exploratory-baselines.csv). Random expectations come from exact enumeration. Majority voting reuses all three saved completions for each requirement. Replication of the deterministic vote across seed rows is a counting convention.

## Regenerate model completions

Use [llama.cpp b5046](https://github.com/ggml-org/llama.cpp/releases/tag/b5046) and the GGUF revisions and checksums recorded in [environment.json](environment.json). Use the first shard for each sharded model and keep all other shards beside it. The original run used the Windows Vulkan build and the following commands. Replace the executable and weight paths with yours. The `--gpu-layers` default of `0` also supports a local CPU run on suitable hardware.

```powershell
python followup/run_api.py --server C:\llama\llama-server.exe --model C:\models\qwen2.5-0.5b-instruct-q4_k_m.gguf --alias qwen-0.5b --output new-runs/qwen-0.5b --gpu-layers 99
python followup/run_api.py --server C:\llama\llama-server.exe --model C:\models\qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf --alias qwen-7b --output new-runs/qwen-7b --gpu-layers 99
python followup/run_api.py --server C:\llama\llama-server.exe --model C:\models\qwen2.5-14b-instruct-q4_k_m-00001-of-00003.gguf --alias qwen-14b --output new-runs/qwen-14b --gpu-layers 28 --request-timeout 240
python followup/replay.py --results new-runs --output new-scores
```

The [held-out requirements](heldout-requirements.json) include excerpts and a minimal response contract from [RESTestBench](https://github.com/casablancahotelsoftware/RESTestBench) at its pinned revision. The upstream material is available under [the preserved AGPL-3.0 license](../api/RESTestBench/LICENSE).

## Findings

| Cohort and variant | Filtered supported coverage at 0.5B → 7B → 14B | Qualified detections at 0.5B → 7B → 14B |
| --- | --- | --- |
| FastAPI precise | 50/81 → 47/81 → 72/81 | 36/51 → 37/51 → 48/51 |
| FastAPI vague | 18/48 → 20/48 → 24/48 | 22/51 → 21/51 → 24/51 |
| TodoApp precise | 7/24 → 10/24 → 21/24 | Outside the TodoApp outcome set |
| TodoApp vague | 0/12 → 0/12 → 0/12 | Outside the TodoApp outcome set |

On vague FastAPI, 7B selects 36/48 supported opportunities before filtering and preserves 20 of those 36. The 0.5B model selects 31/48 and preserves 18 of those 31. The fraction of raw supported choices retained therefore moves from 58.1% to 55.6%, despite the larger absolute count. On vague TodoApp, the frozen rules contribute no candidates, so all three models produce 12 empty filtered suites apiece. On precise TodoApp, the rules cover 7/8 supported status candidates and also choose one unsupported check for the deletion scenario. A status mentioned for a follow-up GET is picked as an assertion about DELETE. The unsupported assertion survives the intersection in 2 out of 9 selected checks at 0.5B and 3 out of 13 at 7B.

The matched Vulkan 0.5B FastAPI run agrees with 16/36 archived CPU masks. A separate 0.5B CPU rerun with the original configurations reproduced all 36 FastAPI and all 144 controlled completions. The results above use the archived Vulkan 0.5B/7B runs as controls for the 14B extension.
