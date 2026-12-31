# Step-indexed TodoApp mutation study

This study evaluates seven precise/vague requirement pairs from the pinned RESTestBench TodoApp. R2, R3, R6 and R9 extend the archived status-only study. R4, R7 and R10 add scenarios on the same API. TodoApp was held out from lexical rule development. [RESTestBench revision](https://github.com/casablancahotelsoftware/RESTestBench/tree/4decc1e36ea3dd41b64ce3e3ac6a85bc72df36ae)

The frozen protocol contains 81 ordered candidates across seven menus, including 72 status, five response-body, and four externally observable state checks. Both wording variants receive the same menu and fixture. The primary support labels and alternatives record one pre-collection interpretation with rationale. Codex assisted in drafting the labels. In a separate audit, two people outside the author team independently rated the 162 TodoApp items and agreed on 161 before adjudication (Cohen’s κ = 0.9845). [Independent support audit](../external-rating/README.md) · [Protocol](protocol.json) · [Support](support.json) · [Label policies](support-policies.json) · [Design digests](SHA256SUMS.txt)

For R2 the response body can establish a title validation error and its text. For R3 it can establish properties of the retrieved item. R6 uses the follow-up GET status and checks the account list for the deleted ID. R9 compares the title and completion returned by a later GET. These state checks observe what the API exposes after an operation. The lexical baseline uses the frozen FastAPI rules on the visible requirement and maps only to primary-step predicates with the same meaning. The status-only comparison prunes each full sampled mask to status candidates on all observed steps.

## Reproduce the archived numbers

Run from the repository root with Python 3.12 or later.

```text
python followup/todoapp-mutation/run_todoapp_mutation.py score --repository . --study followup/todoapp-mutation --output todoapp-replay
```

This command uses the saved responses and the recorded reference and mutant observations. `verify_all.py` also runs it and compares the resulting files byte-for-byte. [Summary](results/todoapp-mutation-summary.csv) · [By requirement](results/todoapp-mutation-by-requirement.csv) · [By suite and seed](results/todoapp-mutation-suites.csv) · [Label sensitivity and digests](results/todoapp-mutation-replay.json)

## Generate fresh local evidence

To regenerate the model responses, use the pinned `llama-server` from llama.cpp b5046, the two Qwen2.5-7B-Instruct Q4_K_M GGUF shards listed in the original follow-up environment record, and a separate output directory.

```text
python followup/todoapp-mutation/run_todoapp_mutation.py collect --repository . --study followup/todoapp-mutation --output todoapp-model-replay --server PATH_TO_LLAMA_SERVER --model PATH_TO_FIRST_GGUF_SHARD
```

Collection uses the local Vulkan runtime and seeds 11, 23, and 47. `run-environment.json` records the runtime settings and digests. The released `runs.jsonl` contains the exact prompts, raw responses and parsed choices.

To collect fresh HTTP observations, obtain a local RESTestBench checkout containing the pinned Git revision and use Git, Python 3.12+ and .NET SDK 9. Restore the pinned TodoApp project into a local NuGet global-packages layout first. The harness only reads this local cached package feed and builds in a separate output directory. Use a new writable output directory for every execution campaign.

```text
python followup/todoapp-mutation/execute.py --upstream PATH_TO_RESTESTBENCH --cached-feed PATH_TO_NUGET_PACKAGES --protocol followup/todoapp-mutation/protocol.json --output todoapp-http-replay
```

Each measured repeat uses loopback, an isolated SQLite database and a synthetic ordinary test account. The archived traces omit setup credentials and login tokens. [Observations](observations.jsonl) · [Execution manifest](execution-manifest.json)
