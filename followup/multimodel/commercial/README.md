# Hosted API comparisons

## GPT-4o mini

The collector is prepared for `gpt-4o-mini-2024-07-18`. OpenAI documents this snapshot and its support for strict structured outputs. The announced shutdown date is 14 January 2027. Access depends on the API project and the collector requires the requested snapshot in the returned completion metadata. [Model documentation](https://developers.openai.com/api/docs/models/gpt-4o-mini) · [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs#supported-schemas) · [Deprecations](https://developers.openai.com/api/docs/deprecations)

This exploratory protocol covers the archived six FastAPI and four TodoApp status-selection pairs, with precise and vague wording and three separate requests per combination. It uses the archived fixture, API context, assertion descriptions and menu order. The adapter separates the original system and user text into provider roles and directs the completion to wrap the same `Y,N,...` mask in a single JSON `mask` field. OpenAI receives a strict JSON schema and the scorer independently verifies the exact number and alphabet of the stored decisions. [Chat Completions reference](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)

Requests set temperature `0.3`, top-p `0.95` and a 64-token output limit. The original Qwen protocol used a 32-token limit, GBNF, top-k `40`, a local prefix-cache setting and fixed seeds. The hosted comparison uses provider tokenization, server-side schema enforcement and three repeat ordinals. It supplies no provider seed. The three ordinals label repeated observations of each requirement variant. The frozen lexical rules and support labels remain in the scoring path. The comparison uses two systems with different decoding conditions.

## Run and replay

Use Python 3.11 or later at the repository root. The program uses the standard library. Inspect the schedule before making API requests.

```powershell
python followup/multimodel/commercial/openai_pilot.py plan
```

With `OPENAI_API_KEY` already configured in the environment of your shell, collect to a dedicated directory. The key is used for authorization and the run log stores only the request body and selected completion metadata.

```powershell
python followup/multimodel/commercial/openai_pilot.py collect --runs commercial-run/runs.jsonl
python followup/multimodel/commercial/openai_pilot.py score --runs commercial-run/runs.jsonl --output commercial-score
```

The planned total is 60 validated completions. The collector saves each accepted completion and skips validated rows when restarted. If a forced termination leaves a `.lock` marker, check that the corresponding collector PID has exited before removing the marker. Transient transport or provider errors receive bounded retries. Authentication errors, incomplete answers, refusals and malformed decisions stop the collection with prior accepted rows saved. A network failure can occur after a request was processed by the provider, so actual billable requests can exceed 60.

Offline scoring requires 60 unique records with uniform settings. It uses the archived FastAPI original and mutant observations for qualified detection counts. The TodoApp scores here concern the status-only selection task. Both summaries include the gated count of selected supported assertions and the corresponding raw supported denominator for retention. Zero denominators indicate an undefined retention rate. When writing the comparison CSVs, the wrapper restores the original repeat ordinals after using the existing scorers' internal indexing.

This directory contains the collector and scorer. Configuration availability and local format/scoring checks are separate from commercial runs. Model results require real provider completions and a complete run log.

## Gemini 3.5 Flash-Lite

The saved Gemini run contains 60 valid responses with distinct response IDs, all reporting `gemini-3.5-flash-lite`. The table uses the frozen support labels. Counts pool separate requests, including repeated mutant opportunities for FastAPI.

| Cohort | Supported selections retained | Empty suites after filtering | Raw → filtered qualified detections |
| --- | ---: | ---: | ---: |
| FastAPI precise | 71/71 | 0/18 | 36/51 → 45/51 |
| FastAPI vague | 26/47 | 1/18 | 14/51 → 29/51 |
| TodoApp precise, status only | 20/23 | 0/12 | Unmeasured |
| TodoApp vague, status only | 0/12 | 12/12 | Unmeasured |

No unsupported assertion survives lexical filtering in the 60 Gemini suites. On precise TodoApp R6 all three raw and filtered masks select only `http_200` and `success`, the checks supported for DELETE. On vague FastAPI, 29 filtered detections cover 10 distinct mutants. The unanimous human labels add `can_login` on vague R34. The FastAPI comparison CSV records it in all three raw R34 masks and none of their intersections. This raises the retention denominator from 47 to 50 and leaves the numerator at 26. Scoring the same masks using the unanimous labels produces the same 29 qualified detections after filtering.

The Gemini adapter uses the same archived schedule of 36 FastAPI and 24 TodoApp requests. It sends the archived system and user text in the provider’s corresponding fields and adapts the output instruction to a single JSON `mask` array. The schema requires one `Y` or `N` string per candidate in the original menu order. Collection separately validates each answer before saving it. [Model documentation](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite) · [Structured outputs](https://aistudio.google.com/docs/structured-output#json-schema-support)

Requests use the Gemini Developer API’s nonstreaming `generateContent` endpoint, `MINIMAL` thinking, a 1,024-token output limit and `store: false`. The API uses model-default sampling because this model deprecates temperature, top-p and top-k. Each repeat is a separate request with no explicit seed. The log records the visible candidate text, finish reason, selected assertions and provider metadata when issued. [GenerateContent reference](https://aistudio.google.com/api-reference/generate-content/generate-content) · [Thinking levels](https://aistudio.google.com/docs/thinking#thinking-levels) · [Sampling controls](https://aistudio.google.com/docs/whats-new-gemini-3.6#api-changes-and-parameter-updates)

From the repository root, use Python 3.11 or later. Configure `GEMINI_API_KEY` in the environment for `collect`. Planning and scoring run offline.

```powershell
python followup/multimodel/commercial/gemini_pilot.py plan
python followup/multimodel/commercial/gemini_pilot.py collect --runs gemini-run/runs.jsonl
python followup/multimodel/commercial/gemini_pilot.py score --runs gemini-run/runs.jsonl --output gemini-score
```

The collector waits at least 6.2 seconds between request starts by default. Use `--interval` in seconds to match the available project quota. The collector saves each accepted response and resumes using the same run path. It retries transient failures within a bounded budget and stops on authentication errors, exhausted daily quota, or invalid completions. If a forced termination leaves a `.lock` marker, check that the collector has exited before removing it. [Gemini API rate limits](https://aistudio.google.com/docs/rate-limits)

The scorer requires all 60 validated records. It writes comparison and summary CSVs for both datasets and records hashes of the Gemini run and archived input logs, the returned model versions, and the counts of rows with and without provider identifiers.
