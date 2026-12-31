# Held-out REST service transfer

This draft extends the frozen FastAPI lexical selector to NestJS RealWorld and PocketBase. Each service directory contains the protocol and its SHA-256 digest, saved local Qwen2.5-7B selections with the exact prompts, HTTP observations, and scored per-case and aggregate tables. The primary support labels use documented author interpretations. Blinded outside-team ratings for the earlier additional FastAPI and TodoApp cohorts are pending in this draft.

- NestJS RealWorld uses five purposively selected pairs from RESTestBench commit `4decc1e36ea3dd41b64ce3e3ac6a85bc72df36ae` and ten upstream functional mutants. The local run uses native NestJS handlers and an alternative SQL.js/SQLite test database. [RESTestBench](https://github.com/casablancahotelsoftware/RESTestBench/tree/4decc1e36ea3dd41b64ce3e3ac6a85bc72df36ae)
- PocketBase uses four authored requirements for a small catalog collection implemented by the native records API from v0.25.9, with eight functionally scoped faults injected through request hooks. The reference collection and each individual mutant are run with fresh SQLite state. [PocketBase v0.25.9](https://github.com/pocketbase/pocketbase/releases/tag/v0.25.9)

The original rule function is reused directly. Only matching candidate IDs enter the lexical gate. IDs for checks outside its vocabulary cause abstention. Prompts use the original Y/N mask structure. The pinned local Vulkan run used Qwen2.5-7B Q4_K_M with seeds 11, 23 and 47 in each requirement variant. The model runtime record includes binary and weights digests.

## Recompute the archived scores

From the package root, run `python -B verify_all.py --output verification-draft`. This verifies the manifest, checks the reported observations, and regenerates both pilots and the older and new result tables. To replay only the two service additions, run:

```powershell
py -3 -B .\followup\service-transfer\verify.py --output service-transfer-replay
```

See the service-specific notes for live reproduction. The package contains the evidence and code for replay and does not bundle model weights, the PocketBase executable, Node modules, or the full upstream RESTestBench archive.
