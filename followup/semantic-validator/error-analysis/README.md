# Semantic Gate unsupported approvals

Across 20 frozen Semantic Gate masks, 22 of 48 approved checks were unsupported by the primary reference labels. All 22 approval decisions survived at least one raw-selector intersection. They account for 112 of the 281 checks in the 180 intersected suites. The gate mask is shared across three archived selector sizes and three seeds for each requirement variant. [Frozen gate inputs](../frozen-inputs.json) · [Archived suite scores](../per-suite.csv)

| Cohort | Wording | Gate masks | Unsupported approvals / approvals | Unsupported instances / intersected checks |
| --- | --- | ---: | ---: | ---: |
| FastAPI | Precise | 6 | 1 / 14 | 8 / 97 |
| FastAPI | Vague | 6 | 8 / 17 | 51 / 113 |
| FastAPI | Both | 12 | 9 / 31 | 59 / 210 |
| Held-out TodoApp | Precise | 4 | 6 / 8 | 25 / 35 |
| Held-out TodoApp | Vague | 4 | 7 / 9 | 28 / 36 |
| Held-out TodoApp | Both | 8 | 13 / 17 | 53 / 71 |
| Both cohorts | Both | 20 | 22 / 48 | 112 / 281 |

An approval is keyed by cohort, requirement ID, wording variant and assertion ID. An intersection instance adds the raw selector model and seed and is counted only if that selector chose the approved assertion. A check can appear in up to nine intersections. The analysis uses the original FastAPI reference and the four status-only TodoApp pairs used for the Semantic Gate comparison. [FastAPI reference](../../../api/restest-extension/semantic_gold.json) · [TodoApp reference](../../heldout-support.json) · [TodoApp fixtures](../../heldout-requirements.json)

## Audit of the 22 approval decisions

Each row was coded from the visible requirement, fixed scenario, candidate wording and primary support labels. Categories are applied in the order below. A different-request-step code requires an explicit outcome on the other step. Where the wording gives only a successful outcome or a rejection for the measured step, an opposite status class is an outcome conflict. An ungrounded exact code within the expected class is coded as unspecified. Each count below gives unique approvals followed by intersection instances. [Per-assertion audit](unsupported-approvals.csv)

| Category | FastAPI | Held-out TodoApp | Both cohorts |
| --- | ---: | ---: | ---: |
| Different request step | 0 / 0 | 2 / 8 | 2 / 8 |
| Conflicts with the measured outcome | 4 / 23 | 10 / 44 | 14 / 67 |
| Exact HTTP code unspecified | 3 / 22 | 1 / 1 | 4 / 23 |
| Response field unspecified | 2 / 14 | 0 / 0 | 2 / 14 |

- **Different request step.** Precise TodoApp R6 explicitly assigns HTTP 200 to DELETE and HTTP 404 to the follow-up GET. Both exact 404 and any 4xx were approved for the measured DELETE. They appear in three and five intersection instances, respectively. The vague variant expects removal from the database and supplies no explicit status for a follow-up request.
- **Conflicts with the measured outcome.** FastAPI R4 assigns HTTP 400 to the measured GET in the precise text and requires denial in the vague text. The mask approves HTTP 200 for both variants, and the check appears in eight and nine intersection instances, respectively.
- **Exact HTTP code unspecified.** Vague FastAPI R6 requires a successful owner update. The primary labels support a 2xx status class while leaving the exact code open. HTTP 200 was approved and appears in seven intersection instances.
- **Response field unspecified.** Vague FastAPI R34 says registration should work as expected. The fixture supplies an email and full name, and the mask approves their exact equality in the signup response. The requirement leaves response fields unspecified and each check appears in seven intersection instances.

The categories are a descriptive, post hoc reading of these archived decisions. The saved outputs contain only Y/N masks. They provide no model rationale or causal evidence about why a particular check was approved. The masked approvals are the gate decision count. Intersection instances describe their frequency across the fixed selector runs and share the same gate result.

## Offline reproduction

From the repository root with Python 3.12 or later, run the following command to check the generated inventory and summary byte-for-byte.

```text
python -B followup/semantic-validator/error-analysis/analyze.py --check
```

To regenerate both files into a separate directory, pass `--output semantic-error-replay` in place of `--check`. The script checks the source input digests, verifies frozen prompts, reparses the 20 gate masks and 180 saved selector masks, and verifies every recomputed intersection against the archived suite scores. It joins the resulting unsupported approval keys to the manually coded evidence and checks that every key has exactly one audit entry. [Manual audit codes](audit-codes.csv) · [Generated inventory](unsupported-approvals.csv) · [Generated summary](summary.json)
