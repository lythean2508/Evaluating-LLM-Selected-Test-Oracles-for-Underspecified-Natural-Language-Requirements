# Independent rating replay

Two raters independently evaluated the same 248 requirement–assertion items and saved their judgments before discussion. `paired-labels.csv` records their original binary decisions as `rating_a` and `rating_b` and the final label in `adjudicated`. A value of `1` means the requirement supports the assertion. The final label retains each agreed rating and resolves the one disagreement, M095, as unsupported. The TodoApp requirement calls for a validation error when the title is absent. Its wording leaves the response-body field association unspecified.

The [rubric and adjudication record](RUBRIC.md) document the decision and its basis.

From the artifact root, run with Python 3.12 or later:

```text
python -B followup/external-rating/replay.py --check
```

The check runs offline using the `api/restest-extension`, `followup/fastapi-extension`, and `followup/todoapp-mutation` data and scripts in their original relative layout. It verifies the anonymized pairing against both frozen candidate menus, reproduces agreement from the two original label columns, and rescores the saved model selections and observations under the frozen and adjudicated support sets. Run without `--check` to print the recomputed JSON. Use `--repository <path>` when this directory is outside the artifact tree.

`replay.json` gives the aggregated scores under each support set. The adjudicated labels are a sensitivity analysis. Use the original commands to reproduce the archived primary results.
