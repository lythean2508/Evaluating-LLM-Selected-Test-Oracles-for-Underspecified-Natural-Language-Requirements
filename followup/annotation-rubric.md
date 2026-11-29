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
