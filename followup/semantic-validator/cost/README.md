# Semantic Gate and Lexical Gate cost

This comparison measures the added work of producing one gate mask for each of the same 20 frozen requirement variants. The inputs cover 12 FastAPI variants and eight held-out TodoApp variants, with 152 candidate decisions. TodoApp uses the four-pair status-only cohort from the semantic-validator experiment. The cost unit is one requirement variant and its full candidate menu. Each gate mask was reused across three selector models and three seeds per model in the quality comparison.

| Gate stage | Median per variant | p95 per variant | Total across 20 variants |
| --- | ---: | ---: | ---: |
| Lexical mask, warm rules | 138.45 µs | 356.49 µs | 3.670 ms |
| Semantic mask, cached local client requests | 14.816 s | 22.158 s | 339.444 s |

The archived semantic run spent 299.007 s evaluating prompts and 39.943 s decoding. The unallocated difference totaled 0.494 s, with a per-request median of 23.317 ms. Across the 20 calls, the full prompts contained 9,574 tokens, of which the server evaluated 4,111 and reused 5,463 from the prefix cache. The server reported 172 generated tokens. The first call evaluated its full 495-token prompt in a loaded server and took 33.080 s wall time. These timing observations describe the local configuration and request sequence. Energy and monetary costs were unmeasured.

## Measurement boundaries

- **Lexical Gate.** Use the archived FastAPI and TodoApp entry points to load the frozen texts and menus. Both use the same `design.rule_agrees` predicate. Measure the complete set comprehension used by the published semantic comparison. Check the resulting masks against all 180 published raw-to-lexical intersections. After 200 untimed calls per case, measure 31 batches of 2,000 calls per case. Rotate case order between rounds. Python `timeit.Timer` uses `perf_counter_ns` here and temporarily disables cyclic garbage collection during each batch. Dividing the batch duration by 2,000 gives its per-call average, including loop and call overhead. The warm, single-process benchmark used a populated regex cache, CPython 3.14.4 on Windows 11, and an Intel Core i7-13620H. It made zero model calls. File reads, imports, validation, and output are outside the timing window.
- **Semantic Gate.** Use the 20 successful recorded requests in [`semantic-masks.jsonl`](../semantic-masks.jsonl). The run used Qwen2.5-7B-Instruct Q4_K_M, llama.cpp b5046, one server slot, four threads, 29 of 29 layers offloaded to Intel UHD Graphics through Vulkan, and prompt-prefix caching enabled. Client wall time includes request JSON encoding, the loopback HTTP request and response, response JSON decoding, and mask parsing. Server-reported prompt evaluation and decoding are included in client wall time. The unallocated difference includes transport, serialization, scheduling, and any other client and server work outside the two reported timing fields. Its components were not individually instrumented.
- **Shared pipeline work.** The initial model selector, final intersection, file reads, and API test execution are outside both gate timings. The semantic request timer starts after server readiness and after frozen prompt construction. The archive contains no elapsed server startup measurement. `summary.json` lists the shared selector's own client timing from its 180 archived requests by model and cohort. The selector used a different prompt and cache schedule. Selector timings are presented separately from gate timings.

The semantic response's `tokens_evaluated` gives the full prompt length in this build. The smaller `timings.prompt_n` counts prompt tokens actually processed with prefix reuse. Their difference gives the reused prefix length. `tokens_predicted` is the runtime's generated-token count and agrees with `timings.predicted_n`. A fully uncached comparison would require a separate completed run. The existing archive supports a cache-enabled run whose first request evaluated its full prompt.

## Timing records and replay

- [`lexical-timing.json`](lexical-timing.json) records each raw batch duration in integer nanoseconds together with the gate mask and benchmark environment.
- [`per-case.csv`](per-case.csv) pairs each case's lexical timing with its archived semantic timing and token counts. The lexical minimum, median, and p95 are calculated over the 31 batch averages for that case.
- [`summary.json`](summary.json) aggregates by cohort and across all 20 variants. Cross-case lexical statistics are calculated over the case medians. Semantic statistics use one observation per case. The p95 uses the nearest-rank method. A cross-case lexical total sums the case medians. A semantic total sums the recorded requests.

From the replication artifact root, use Python 3.12 or later. The verification and remeasurement commands use only the standard library and local files.

```text
python -B followup/semantic-validator/cost/measure.py verify
python -B followup/semantic-validator/cost/measure.py collect-lexical --output cost-replay/lexical-timing.json
python -B followup/semantic-validator/cost/measure.py summarize --lexical cost-replay/lexical-timing.json --output cost-replay
```

Verification checks the sealed semantic responses and suite selections, reconstructs the frozen input prompts and lexical masks, verifies all saved semantic masks and lexical intersections, and regenerates the two cost tables byte-for-byte. Remeasurement yields new timing observations on the current machine.
