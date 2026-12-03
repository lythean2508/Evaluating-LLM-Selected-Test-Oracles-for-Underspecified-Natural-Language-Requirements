# SmolLM2 independent-family pilot

This exploratory run evaluates SmolLM2-1.7B-Instruct Q4_K_M on the same six FastAPI pairs and four TodoApp status-only pairs as the Qwen size comparison. SmolLM2 differs from the Qwen models in parameter count and training. This comparison cannot isolate the effect of model family. [Pinned publisher model card](https://huggingface.co/HuggingFaceTB/SmolLM2-1.7B-Instruct-GGUF/tree/2d4a76a30b4af41ecd395c35725ac11688d4cfe4)

The local run used llama.cpp b5046 with Windows Vulkan and offloaded all 25 layers. The runner verified that the native model template rendered all 20 distinct prompts byte-for-byte as archived for Qwen. It kept the scenarios, candidate order, grammar, sampler settings, and seeds 11, 23, and 47. The 36 FastAPI responses and 24 TodoApp responses are archived with their request settings, raw responses, and parsed masks. FastAPI scoring reuses the recorded reference and mutant outcomes. TodoApp scoring uses the four-pair status menu from the original transfer study. [Model and runtime provenance](environment.json) · [Frozen TodoApp cases](../heldout-requirements.json) · [llama.cpp b5046](https://github.com/ggml-org/llama.cpp/releases/tag/b5046)

| Cohort | Wording | Supported choices retained | Unsupported choices after filtering | Empty suites after filtering | Qualified detections, raw to filtered |
| --- | --- | ---: | ---: | ---: | ---: |
| FastAPI | Precise | 26/26 | 0/26 | 9/18 | 4/51 to 16/51 |
| FastAPI | Vague | 8/21 | 0/8 | 11/18 | 0/51 to 8/51 |
| TodoApp | Precise | 5/6 | 0/5 | 8/12 | Unmeasured |
| TodoApp | Vague | 0/6 | Undefined | 12/12 | Unmeasured |

The table uses the original support labels. The qualified detection denominator counts mutant opportunities across seeds on the same 17 FastAPI mutants. Using the unanimous human labels, vague FastAPI support retention is 8/23 and filtered qualified detection is 8/51. On precise TodoApp R6, none of the three raw SmolLM2 responses selected the unsupported check that applied the follow-up GET status to DELETE. [FastAPI summary](results/api-summary.csv) · [FastAPI per-requirement counts](results/api-vague-filtered-by-requirement.csv) · [TodoApp summary](results/heldout-summary.csv) · [FastAPI label sensitivity](results/fastapi-label-sensitivity.csv)

## Offline replay

Run this command from the root of the replication package using Python 3.12 or later. It validates the unchanged rule files, all saved-prompt and decoding settings against the Qwen controls, and the hashes of the two published SmolLM2 archives. It scores the saved completions and writes four CSVs directly to `smollm2-replay/` plus per-model scorer details.

```text
python followup/multimodel/run-family-api.py score --output smollm2-replay
```

## Optional local regeneration

Download the pinned GGUF file and obtain `llama-server.exe` from the pinned Windows Vulkan release. The script verifies both SHA-256 values against the environment record and listens on loopback only. Use a fresh output directory. Exact masks may depend on the GPU and driver.

```text
python followup/multimodel/run-family-api.py all --output smollm2-rerun --server path/to/llama-server.exe --model path/to/smollm2-1.7b-instruct-q4_k_m.gguf
```

The `all` stage stores raw responses in `smollm2-rerun/smollm2-1.7b/` and scores in `smollm2-rerun/replayed/`. To replay a separate saved run, add `--results smollm2-rerun` to the `score` command and choose a distinct output directory.
