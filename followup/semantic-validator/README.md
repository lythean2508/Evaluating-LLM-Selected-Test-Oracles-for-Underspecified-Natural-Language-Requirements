# Exploratory step-aware validator

This local follow-up pairs the previously archived Qwen2.5 raw suites with two alternative gates. The lexical gate uses the archived rules. The semantic gate uses one fresh greedy mask per unique requirement and variant from a separate Qwen2.5-7B-Instruct Q4_K_M inference. This mask is reused for each of the three archived selector seeds, so the semantic gate responses are not independent across seeds or models. For the archived Qwen2.5-7B selector, the validation stage reuses the same weights under different prompts. The check therefore does not assume model-family independence.

The 20 validator inputs comprise six FastAPI and four held-out TodoApp pairs with both precise and vague texts. Prompts contain the visible requirement, fixed scenario, measured method and route, and unchanged candidate menu. Reference labels, model selections, response observations, mutant descriptions, and OpenAPI schemas are omitted from the prompt. The input artifact was hashed before inference. The instructions explicitly bind candidate expectations to their request step, recognize clear paraphrases, and distinguish exact results from general outcome classes. The generic step-binding example is a synthetic checkout scenario. This prompt was developed after examining the benchmark's failure modes. The comparison is exploratory and evaluates the combination of the prompt and a second inference, rather than independently estimating the effect of step binding alone.

The validator ran locally in llama.cpp b5046 with four threads, a 2048-token context, all 29 layers offloaded to Vulkan, one slot, greedy sampling, prompt prefix caching enabled, and grammar-constrained Y/N output. Both 7B model shards and the executable were hashed against the archived metadata. `runtime.json` records the invocation with local paths replaced by placeholders, as well as the log lines that verify the runtime build, threads, and GPU offload. `provenance.json` records verified file digests and the model revision. `frozen-inputs.json` contains exact prompts and settings. `semantic-masks.jsonl` contains the model responses and selected assertions from the completed run. Earlier CPU and uncached Vulkan timing trials were interrupted before completion and excluded. Enabling prefix caching improved runtime. The prompt wording, sampling rules, and scoring were fixed across those trials.

After collection, `experiment.py score` intersects semantic and lexical masks separately with each saved raw mask. It scores requirement support using the same original labels, counting supported selections, unsupported selections, and empty suites. Supported retention divides the supported assertions retained by those selected by the raw selector. FastAPI qualified detections use archived original-service and mutant observations. The TodoApp analysis here measures label support on the four-pair status-only archive that predates the separate seven-pair TodoApp mutation study.

## Reproduce the archived results

From the root of the replication artifact, run the following command with Python 3.12 or later.

```text
python -B followup/semantic-validator/verify.py --output semantic-replay
```

The offline verifier checks the published digests, rebuilds the exact frozen input prompts from the archived requirements and menus, validates all 20 saved responses, and writes `summary.csv` and `per-suite.csv` to the output directory. The two regenerated files must match the archived CSVs byte-for-byte. The verifier also checks the raw and lexical summary rows against the prior FastAPI and TodoApp summaries. Offline replay reads the shared `followup/results/` and `api/restest-extension/` inputs shipped with the replication artifact. It requires no model or live service.

To regenerate validator responses with the binary and weights listed in `provenance.json`, use a separate output directory.

```text
python -B followup/semantic-validator/experiment.py collect --server LLAMA_SERVER_PATH --model FIRST_GGUF_SHARD_PATH --output semantic-fresh --port 18913 --threads 4 --gpu-layers 99
python -B followup/semantic-validator/experiment.py score --masks semantic-fresh/semantic-masks.jsonl --output semantic-fresh-score
```

## Results

The replay produced 540 method-by-suite rows and reproduced all 24 precise and vague raw and lexical summary rows in the archive. The comparison below uses the original support labels and the same archived selections for both gates. Arrows show lexical intersection followed by semantic intersection.

| Archived selector | Vague FastAPI retention | Vague FastAPI unsupported | Vague FastAPI qualified detections | Vague TodoApp empty suites | Vague TodoApp unsupported |
| --- | --- | --- | --- | --- | --- |
| Qwen2.5-0.5B | 18/31 → 17/31 | 0/18 → 12/29 | 22/51 → 9/51 | 12/12 → 7/12 | 0 selections → 8/10 |
| Qwen2.5-7B | 20/36 → 24/36 | 0/20 → 21/45 | 21/51 → 6/51 | 12/12 → 0/12 | 0 selections → 15/18 |
| Qwen2.5-14B | 24/42 → 21/42 | 0/24 → 18/39 | 24/51 → 6/51 | 12/12 → 6/12 | 0 selections → 5/8 |

On precise FastAPI, qualified detections also fall under semantic filtering (36/51 → 23/51, 37/51 → 18/51, and 48/51 → 30/51). On precise TodoApp deletion, the semantic mask selects `http_404` and `denied` even though the 404 expectation belongs to a follow-up GET. The semantic intersection yields an unsupported selection for all three seeds of the archived 0.5B and 7B selectors. All three 14B intersections are empty because the raw masks contain only `http_200` and `success` for this requirement. These outcomes describe one tested validator prompt and configuration. They show that reducing abstention can introduce unsupported checks and does not remove the need to score requirement support separately.
