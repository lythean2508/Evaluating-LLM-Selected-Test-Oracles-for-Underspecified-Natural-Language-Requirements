# Evaluating LLM-Selected Test Oracles for Underspecified Natural-Language Requirements

The study evaluates transfer of the frozen lexical filter across four services. Two raters outside the author team independently assessed 248 items from the additional FastAPI and TodoApp cohorts and agreed on 247/248 before adjudication (99.60%, Cohen’s κ = 0.9906). The package includes executable replays for NestJS RealWorld, PocketBase, and the support audit. [Service studies](followup/service-transfer/README.md) · [Support audit](followup/external-rating/README.md).

[Manuscript source (`paper.tex`)](paper.tex) | [Compiled manuscript PDF (`paper.pdf`)](paper.pdf) | [Current replication release (v1.9.1)](https://github.com/lythean2508/Evaluating-LLM-Selected-Test-Oracles-for-Underspecified-Natural-Language-Requirements/releases/tag/v1.9.1) | [Original pilots (v1.0.0)](https://github.com/lythean2508/Evaluating-LLM-Selected-Test-Oracles-for-Underspecified-Natural-Language-Requirements/releases/tag/v1.0.0)

This repository contains the manuscript and frozen evidence for a diagnostic study of requirement-supported assertion selection. The primary comparison uses Qwen2.5-7B-Instruct, frozen lexical rules, and their intersection on fixed REST API assertion menus with saved HTTP observations. The additional model sizes and gates remain available for sensitivity and exploratory comparisons. The archived CPU and threshold pilots remain available as supplemental checks.

The repository and release ZIP are publicly accessible on GitHub. Release v1.7.1 places Table 13 under the Appendix B heading and explains how to read the counts. Release v1.7.0 adds model-family comparisons with SmolLM2 and hosted Gemini 3.5 Flash-Lite and the exploratory semantic-gate experiment. Release v1.6.6 described AI-assisted analysis and label drafting in generic terms in the public PDF. Release v1.6.5 removed the separate AI-use paragraph from the public PDF's reproducibility section. Release v1.6.4 added the funding acknowledgment. Release v1.6.3 updated the names and typography in the author affiliation. Release v1.6.2 moved email addresses below the affiliation. Release v1.6.1 condensed the AI-use disclosure. Release v1.6.0 added the execution-backed TodoApp study with step-indexed response-body and state assertions. Release v1.5.4 clarified the API information visible to the models for vague R34. Release v1.5.3 fixed offline verification under Windows short paths, documented the raters' reasoning for vague R34, and named the two rule files frozen before TodoApp screening. Release v1.5.2 added the original annotation rubric, its English translation, and retention under the unanimous labels. The paired Qwen2.5-14B run and the anonymized ratings were introduced in v1.5.0 and v1.5.1, respectively.

Release v1.8.2 adds horizontal and vertical borders to the manuscript tables. Release v1.8.1 clarifies RQ3 and updates the gate cost table layout. Its data compare incremental gate latency and token counts, document unsupported semantic approvals, and evaluate six additional FastAPI requirement pairs with Qwen2.5-7B and the frozen lexical gate.

Version 1.0.0 preserves the two original pilots as published on 20 November 2026. Version 1.1.1 added the paired Qwen 0.5B/7B Vulkan experiments, held-out TodoApp frozen-rule transfer, and eight-policy label sensitivity analysis. The **v1.2.0 release** (25 November 2026) preserves all frozen experimental archives byte-for-byte while harmonizing CPU vs. Vulkan reporting across Abstract/Results/Conclusion, tabulating all 144 controlled completions (including complete `exact` mutation kills and structural ambiguity breakdowns), adding unvetted compatible-kill and four-part partition tables for RQ4, analyzing cross-step scope leakage on TodoApp `DELETE`, upgrading Figure 1 to vector TikZ, and expanding the bibliography to 48 entries. Version 1.3.0 adds reference-pruned detection, diagnostic baselines, and the revised analysis of support and suite qualification.

- [Paired API follow-up (`followup/README.md`)](followup/README.md) documents Qwen2.5-Instruct at 0.5B, 7B, and 14B, the archived four-pair TodoApp status study, and eight-policy sensitivity replay.
- [TodoApp mutation study](followup/todoapp-mutation/README.md) documents frozen fixtures and labels, local observations, step-indexed results and offline replay.
- The comparisons with SmolLM2, hosted Gemini, and the semantic validator document the exploratory runs and offline replay. [SmolLM2](followup/multimodel/README.md) · [Hosted model](followup/multimodel/commercial/README.md) · [Semantic validator](followup/semantic-validator/README.md)
- [Gate costs](followup/semantic-validator/cost/README.md) · [Unsupported approvals](followup/semantic-validator/error-analysis/README.md) · [Additional FastAPI pairs](followup/fastapi-extension/README.md)
- [Annotated source guide in Vietnamese (`SOURCES.md`)](SOURCES.md) maps the study claims to replication files and indexes references from earlier versions.
- [Comparison with closest work (`RELATED-WORK.md`)](RELATED-WORK.md): contrasts selective assertion gating with closest 2024–2026 oracle, abstention, and requirements-gating studies.
- [Validation record (`VALIDATION.md`)](VALIDATION.md): documents regeneration of 120 model masks and live Docker re-observation of all 23 FastAPI cases.

## Recompute all saved results

Use Python 3.12 or later from the repository root:

```text
python verify_all.py --output verification-run
```

This command verifies the published SHA-256 manifest and reproduces the follow-up tables and both pilot scores from saved observations and model responses.

It also reproduces the pre-adjudication agreement and the sensitivity analysis that applies the external judgments to the archived FastAPI extension and TodoApp suites. [Independent support audit](followup/external-rating/README.md).

To replay only the original v1.0.0 archives (`verify_paper_results.py`, `replication-controlled-pilot.zip`, and `replication-restestbench-pilot.zip`):

```text
python verify_paper_results.py score
```

## Live HTTP demonstration

With Python 3.12+ and Docker Desktop (Linux Engine), run:

```powershell
py -3.14 .\http_demo.py --interactive
```

See [DEMO-HTTP.md](DEMO-HTTP.md) for Swagger inspection, interactive pauses, and image building (`--build-images`).

## Compiling the manuscript

Compile `paper.tex` twice with **XeLaTeX** and the ACM `acmart` class (`xelatex -interaction=nonstopmode -halt-on-error paper.tex` via MiKTeX/TeX Live, or on Overleaf with XeLaTeX selected), keeping `api-rates.pdf` in the root directory and `followup/manuscript-results.tex` in `followup/`. After recompiling `paper.tex`, refresh the `paper.pdf` entry in `SHA256SUMS.txt` so `verify_all.py` matches the new PDF digest.

## Contents and third-party material

`SHA256SUMS.txt` records SHA-256 digests for the published artifacts listed in the manifest. Both pilot archives preserve their original v1.0.0 bytes and provenance. The archived CPU records use the llama.cpp server's default response alias. Pinned launch configurations and weight digests identify Qwen2.5. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for upstream AGPL-3.0 licensing of RESTestBench excerpts and [CITATION.cff](CITATION.cff) for citation metadata.
