# Transfer support rubric

The raters saw each item’s requirement variant, fixed scenario, request step, and candidate assertion. The packets withheld archived labels and model and rule outputs.

## English translation of the Vietnamese instructions

- Evaluate each condition using its displayed requirement and fixed scenario. Consider only the action or response in the specified step.
- **Supported** means the displayed requirement and scenario state the condition directly or support inferring it.
- **Unsupported** means the condition contradicts the requirement or lacks sufficient support. An exact HTTP code or an exact message requires sufficiently specific wording.
- General success corresponds to HTTP 2xx and general rejection to HTTP 4xx. In multi-step scenarios, use the step shown on the item.
- Enter one label and record a short reason, especially if uncertain. Preserve the item code and source text.
- Work independently on the supplied items. Submit the completed packet before discussing any item with the other rater.

## Adjudication of M095

The disputed TodoApp assertion requires the POST response body to contain a validation error associated with the title field. The vague requirement only calls for a validation error when the title is absent. A generic validation error satisfies the requirement and fixed scenario. The adjudicated label is **unsupported**, following a separate AI-assisted application of the rubric. The original labels remain in the two rating columns.
