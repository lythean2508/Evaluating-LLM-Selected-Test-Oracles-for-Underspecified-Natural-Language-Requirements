# FastAPI annotation rubric

The same rubric appeared in both worksheets for both raters. The Vietnamese text below reproduces the four instruction rows. The English translation is included for replication.

## Original instructions

| Mục | Hướng dẫn |
| --- | --- |
| Có căn cứ | Assertion được nêu trực tiếp hoặc suy ra từ yêu cầu đang hiển thị và kịch bản tương ứng. |
| Thiếu căn cứ | Yêu cầu chưa đủ để kết luận, hoặc assertion trái với yêu cầu. Mã HTTP và thông báo chính xác cần câu chữ đủ cụ thể. |
| Quy ước chung | Trong phiếu này, thành công chung tương ứng 2xx và yêu cầu từ chối tương ứng 4xx. Chỉ chấm phản hồi hoặc bước được assertion nhắc đến. |
| Chấm riêng | Đọc từng yêu cầu và kịch bản, rồi điền cột Nhãn. Dùng cột Bằng chứng để ghi đoạn văn hoặc lý do, nhất là khi phân vân. Nộp phiếu trước khi trao đổi với người còn lại. |

## English translation

| Item | Instruction |
| --- | --- |
| Supported | The assertion is stated directly or follows from the visible requirement and its corresponding scenario. |
| Unsupported | The requirement provides insufficient grounds for the assertion, or the assertion conflicts with the requirement. An exact HTTP status code or message requires sufficiently specific wording. |
| Shared conventions | General success corresponds to 2xx and a requirement to reject corresponds to 4xx. Judge only the response or step to which the assertion refers. |
| Independent rating | Read each requirement and scenario, then enter the label in the rating column. In the evidence column, record the relevant passage or reasoning, especially when uncertain. Submit the worksheet before discussing the items with the other rater. |

The two worksheets contain 44 candidate assertions for each requirement variant. Both raters labeled all 88 items. The [anonymized ratings](annotation-labels.csv) record the resulting binary decisions by requirement ID, variant, and assertion ID.

## Vague R34 and the follow-up login check

Both raters marked `V-R34.can_login` as supported. This is the only item on which their unanimous labels differ from the frozen reference. The two evidence cells read as follows, with English translations below each original note.

- “Suy ra từ kịch bản 'Observe the signup response and whether the credentials work' kết hợp yêu cầu đăng ký hoạt động đúng mong đợi.”
  “Inferred from the scenario ‘Observe the signup response and whether the credentials work’ together with the requirement that registration work as expected.”
- “Suy ra từ yêu cầu "registering a new user works as expected" kết hợp kịch bản "whether the credentials work": tài khoản mới đăng ký phải đăng nhập được và nhận token.”
  “Inferred from the requirement that ‘registering a new user works as expected’ and the scenario ‘whether the credentials work.’ The newly registered account must be able to log in and receive a token.”

The notes connect the vague expectation that registration work to the scenario’s follow-up check of the submitted credentials. The second note also explicitly infers token receipt. The assertion applies to the follow-up login response. Its token component has a basis in the API contract, where the successful login endpoint returns a `Token` object with a required `access_token` field. The vague requirement and scenario leave token receipt implicit. This distinction explains how the compound check can be supported under a scenario-based inference and omitted under a stricter reading of the requirement. [Requirement](../api/RESTestBench/data/requirements/fastapi/requirement_34.json) · [Scenario, assertion and gate](../api/restest-extension/design.py) · [FastAPI contract](../api/RESTestBench/services/fastapi/spec.json)

In the saved prompts, candidate 5 mentions token receipt and the OpenAPI excerpt covers only `POST /api/v1/users/signup`. The response schema that requires `access_token` belongs to `POST /api/v1/login/access-token` in the full API specification. [Saved R34 prompts](results/qwen-14b/api/runs.jsonl#L34-L36)

The frozen gate looks for the phrase “can login with the generated credentials,” allowing a space in “log in.” The vague text lacks that phrase, so the gate drops `can_login` whenever a model selects it for this variant. The consensus replay increases the supported-coverage denominator from 48 to 51 across the three seeds. Filtered supported counts and qualified detections stay the same. [Frozen reference labels](../api/restest-extension/semantic_gold.json) · [Consensus replay](results/diagnostic-human-annotation-fastapi.csv)
