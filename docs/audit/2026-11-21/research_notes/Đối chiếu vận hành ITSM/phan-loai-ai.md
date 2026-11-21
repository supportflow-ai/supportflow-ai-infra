# Phân loại AI, duyệt và bằng chứng phát hành

Đối chiếu tài liệu chính thức ngày 21/11/2026. Các mục suy luận là đề xuất cho đợt theo dõi D1–D6.

## 1. Sản phẩm nào cho người đọc và sửa gợi ý trước khi ghi?

### Kết luận chính

Jira Service Management Cloud có luồng duyệt trước khi áp dụng ở tính năng phân loại hàng loạt. Rovo Request Router, ServiceNow Predictive Intelligence và Zammad AI Agents còn có chế độ tự cập nhật theo cấu hình, nên cần nêu rõ tính năng được đem ra đối chiếu.

### Phát hiện có nguồn

- **Jira Service Management Cloud.** Trong hàng đợi, nhân viên chọn phiếu, bấm Triage, xem các request type được đề xuất, có thể đổi sang request type hợp lệ, chọn phiếu sẽ cập nhật, rồi bấm Apply. Khi áp dụng, hệ thống điền các trường thuộc request type mới từ nội dung phiếu. Tính năng cần Atlassian Intelligence được bật và tài liệu loại trừ môi trường Atlassian Government. [Atlassian · AI triage trong hàng đợi](https://support.atlassian.com/jira-service-management-cloud/docs/update-the-request-types-of-issues-using-atlassian-intelligence)
- **Rovo Request Router.** Đây là tác nhân từng mang tên Service Triage Agent, hỗ trợ gợi ý request type, độ khẩn, mức ưu tiên hoặc escalation. Có thể gọi từ Rovo Chat hoặc dùng đầu ra trong automation để cập nhật trường. Rovo dùng các LLM do Atlassian và bên thứ ba vận hành theo tùy chọn của tổ chức. Chế độ LLM do Atlassian lưu trữ vẫn chạy trong Atlassian Cloud và tài liệu còn ghi phạm vi tính năng Jira Service Management đang được xác minh. [Atlassian · Request Router](https://support.atlassian.com/rovo/docs/work-with-request-router-agent/) · [Atlassian · Atlassian-hosted LLMs](https://support.atlassian.com/organization-administration/docs/atlassian-hosted-llms/)
- **ServiceNow Predictive Intelligence.** Các mô hình được huấn luyện từ dữ liệu lịch sử, có thể dự đoán trường phân loại và tự điền nhóm xử lý theo flow hoặc business rule nếu vượt ngưỡng. Service Operations Workspace (Brazil) còn có Advanced Recommended Actions cho các trường như Assignment Group, Configuration Item và Service. Các gợi ý Predictive Intelligence có sẵn cần được kích hoạt. Tài liệu thao tác cho thấy Workspace sau 4.2 hiển thị gợi ý trong danh sách chọn, còn trước 4.2 trường có thể tự điền hoặc hiện gợi ý tùy cấu hình. [ServiceNow · Using Predictive Intelligence](https://www.servicenow.com/docs/r/intelligent-experiences/predictive-intelligence/using-predictive-intelligence.html) · [ServiceNow · Ví dụ tự phân loại](https://www.servicenow.com/content/dam/servicenow-assets/public/en-us/doc-type/success/playbook/machine-learning-predictive-intelligence.pdf) · [ServiceNow · Cấu hình gợi ý trường](https://www.servicenow.com/docs/r/it-service-management/service-operations-workspace/configuring-recommended-actions-for-itsm-in-service-operations-workspace.html) · [ServiceNow · Get field recommendations](https://www.servicenow.com/docs/r/it-service-management/service-operations-workspace/get-field-recommendations.html)
- **Zammad từ 7.0.** AI Agents có thể phân loại vào custom field, chuyển group hoặc đặt priority. Tác nhân chạy qua trigger, scheduler hoặc macro và ghi tên tác nhân vào lịch sử khi sửa phiếu. Macro cho nhân viên quyền kích hoạt theo yêu cầu. Admin cấu hình LLM provider, có lựa chọn Ollama trên máy do đơn vị kiểm soát và Zammad AI do hãng lưu trữ. Có thể tắt toàn bộ AI call từ trang cấu hình provider. [Zammad · Phát hành 7.0](https://zammad.com/en/product/releases/7-0) · [Zammad · AI Agents](https://admin-docs.zammad.org/en/latest/ai/ai-agents.html) · [Zammad · Providers](https://admin-docs.zammad.org/en/latest/ai/provider.html)

### Suy luận cho SupportFlow

- Dùng luồng JSM để minh họa hành động duyệt rõ ràng và có thể sửa. Trong `AI-02`, lưu phiếu trước, cho người có quyền chấp nhận, chỉnh hoặc từ chối, Backend ghi quyết định và audit, chỉ tính Priority khi có đủ Impact và Urgency. `SEC` qua triage thủ công. Giữ lựa chọn theo yêu cầu cho pilot là đề xuất `AI-03`. Quyền xem, quyền dùng và phần Requester được thấy chờ `AI-01`. Cách biểu diễn kết quả triage trong vòng đời chờ `DEC-09`. [Tiêu chí MVP](../../../../project/mvp.md) · [Phiếu chốt nghiệp vụ](../../phieu-chot-nghiep-vu.html#ai)
- Phạm vi đầu tiên có thể dùng Category để chứng minh luồng nếu phương án đó được chốt ở `AI-05`. OpenAPI v1 cho phép Impact và Urgency nhưng hai trường cần rubric và tiêu chí riêng. Tùy chọn Ollama của Zammad gợi ý cách xác minh nơi chạy và cơ chế tắt provider. Mô hình bắt buộc trong `AI-02` là bộ phân loại ML cục bộ của SupportFlow. [TL01 và TL04](../../chuan-hoa-tai-lieu-ai-service.md) · [Tiêu chí MVP](../../../../project/mvp.md)

### Khoảng trống

- Tài liệu đã rà chưa xác lập cổng chấp nhận, chỉnh hoặc từ chối bắt buộc trước mọi lần AI ghi đối với Rovo automation, ServiceNow automation hoặc Zammad AI Agents. Một lần bấm macro Zammad chỉ chứng minh người khởi chạy. Hành vi khi AI lỗi hoặc timeout cần đo trên ứng viên SupportFlow.

## 2. Đo chất lượng, độ phủ và ranh giới công bố thế nào?

### Kết luận chính

ServiceNow cho thấy một ngưỡng có thể đổi tỷ lệ đưa được gợi ý và chất lượng của các gợi ý đã đưa. SupportFlow có thể dùng nguyên tắc này để thiết kế phép đo `AI-07` trên tập tiếng Việt và chứng minh đường xử lý thủ công ở staging.

### Phát hiện có nguồn

- **Ngưỡng và chỉ số.** ServiceNow ghi nhận dự đoán có thể hiện khi thử API nhưng chưa được áp dụng vào bản ghi nếu dưới ngưỡng cấu hình. Dashboard báo độ phủ theo số lần có kết quả trên số lần thử và theo dõi dự đoán trùng giá trị trường lúc đóng phiếu. Hãng chỉ ra thay đổi mục tiêu precision, coverage hay recall sẽ ảnh hưởng các chỉ số còn lại. Cách tính dashboard là định nghĩa vận hành của hãng. [ServiceNow · Ngưỡng](https://www.servicenow.com/docs/r/intelligent-experiences/predictive-intelligence/troubleshooting-predictive-intelligence.html) · [ServiceNow · Target metrics](https://www.servicenow.com/docs/r/intelligent-experiences/predictive-intelligence/configuring-target-metrics-trained-classification-solution.html) · [ServiceNow · Theo dõi kết quả](https://www.servicenow.com/docs/r/intelligent-experiences/predictive-intelligence/review-prediction-results.html)
- **So đo trước và sau triển khai.** Tài liệu ServiceNow mô tả huấn luyện và thử mô hình trên môi trường phi sản xuất, xác nhận trước khi vận hành và theo dõi kết quả sau khi triển khai. [ServiceNow · Using Predictive Intelligence](https://www.servicenow.com/docs/r/intelligent-experiences/predictive-intelligence/using-predictive-intelligence.html)
- **Nháp Knowledge là một luồng riêng.** Zammad 7.2 có tính năng cho người có quyền biên tập tạo nội dung Knowledge từ phiếu đã giải quyết. Ghi chú phát hành mô tả nội dung do AI tạo dưới dạng bản nháp để đọc và chỉnh. Trong SupportFlow, việc phát hành bài viết được xét riêng. Endpoint chuẩn bị chỉ mục đã có, phần tiêu thụ/lưu ở Backend thuộc `AI-09`, truy hồi ngữ nghĩa và RAG ở bước sau. [Zammad · Phát hành 7.2](https://zammad.com/en/product/releases/7-2#knowledge-base) · [SupportFlow · TL01 và TL02](../../chuan-hoa-tai-lieu-ai-service.md)

### Suy luận cho SupportFlow

- Khóa phiên bản tập tiếng Việt, split theo nhóm tình huống, rubric, mô hình/preprocess, artifact, cách hiệu chuẩn nếu dùng, ngưỡng theo trường và cách tính trước khi mở test/challenge. Nếu sửa ứng viên sau khi xem test, dùng tập đánh giá độc lập mới. Báo số mẫu và mẫu số, Macro-F1, precision/recall/F1 theo lớp, confusion matrix, recall `SEC` có tính ca bị bỏ gợi ý vào mẫu số, độ phủ và tỷ lệ sai trong số gợi ý đưa cho người duyệt theo từng trường, p95 và RAM trên máy đích. Khi không có gợi ý nào, ghi độ phủ bằng 0 và tỷ lệ sai chưa xác định. `OTHER` là nhãn có nghĩa, còn trường thiếu căn cứ hoặc dưới ngưỡng có thể bỏ khỏi mảng. Báo tỷ lệ chấp nhận/chỉnh/từ chối riêng nếu pilot có dữ liệu. [Tập đánh giá](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/evaluation/DATASET.md) · [TL05](../../chuan-hoa-tai-lieu-ai-service.md#tl05--thực-nghiệm-và-tiêu-chí-nghiệm-thu)
- Dùng dữ liệu tự viết nếu chưa có phê duyệt `AI-06`. Khi đã có quyền dùng phiếu thật, ghi chủ sở hữu, mục đích, người truy cập, nơi xử lý, cách xóa và thời hạn của phiếu thô, tập đã rà, gợi ý và audit. Rà PII bằng công cụ rồi kiểm lại thủ công. Công bố báo cáo tổng hợp theo phiên bản ứng viên và hạn chế quyền trên dữ liệu phiếu thô đã lưu ngoài Git. Trước phát hành, báo cáo nên ghi mã model, SHA-256 artifact, image digest, provider staging và một kết quả truy vết xác nhận request thực sự gọi artifact đó. [Quy tắc dữ liệu](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/evaluation/DATASET.md) · [Biên bản D6](../../ban-giao-tai-lieu-d6.md)
- Ký `DEC-08` sau khi có kết quả Identity, Ticketing và ML cục bộ có người duyệt trên cùng ứng viên. `rule` kiểm đường chạy; `local-e5` là embedding. Đưa ca AI tắt, timeout, lỗi và mảng gợi ý rỗng vào staging, với bằng chứng lưu phiếu và xử lý thủ công vẫn tiếp tục. Ghi ca người thiếu quyền, ca từ chối giữ dữ liệu nghiệp vụ và ca `SEC` duyệt tay. [Biên bản D6](../../ban-giao-tai-lieu-d6.md) · [README AI Service](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/README.md)

### Khoảng trống

- Chưa có điểm chất lượng ML và ngưỡng `AI-07` đã chốt cho SupportFlow, cũng chưa có ứng viên staging đã ký. Các số liệu và cỡ mẫu minh họa từ ServiceNow áp dụng cho tài liệu của hãng. [TL05](../../chuan-hoa-tai-lieu-ai-service.md#tl05--thực-nghiệm-và-tiêu-chí-nghiệm-thu) · [Biên bản D6](../../ban-giao-tai-lieu-d6.md)

## 3. Bản hợp đồng ghim và hệ thống đang chạy khác nhau ở đâu?

### Kết luận chính

Bản ghim cho biết hai bên dùng chung một mô tả API. Để ký nghiệm thu, cần thêm bằng chứng runtime trên đúng bản ghép với đúng provider và artifact.

### Phát hiện có nguồn

- OpenAPI Specification 3.1.0 §4.8.16 (AI v1) và 3.0.1 §4.7.16 (Backend baseline) đều kỳ vọng tài liệu bao phủ phản hồi thành công và các lỗi đã biết. `default` có thể mô tả phản hồi chưa liệt kê riêng. [OpenAPI 3.1.0 · Responses Object](https://spec.openapis.org/oas/v3.1.0.html#responses-object) · [OpenAPI 3.0.1 · Responses Object](https://spec.openapis.org/oas/v3.0.1.html#responses-object)
- AI v1 đang ghim mô tả còn ở mức thiết kế và liệt kê `200/400/401/403/429/503`. Middleware kiểm giới hạn body có thể trả `413` với `detail.code=payload_too_large`. Mã đã có ca kiểm cho Content-Length và body chunked. D6 ghi nhận AI v1 và fixture hai kho khớp byte. Hai chứng cứ trả lời hai câu hỏi khác nhau. [AI OpenAPI v1](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/contracts/ai/v1/openapi.yaml) · [Middleware](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/src/supportflow_ai/api/middleware.py) · [Ca kiểm HTTP](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/tests/integration/test_classification_security.py) · [Biên bản D6](../../ban-giao-tai-lieu-d6.md)
- Snapshot Web ghim Backend `0f189b5`. D6 ghi nhận baseline Backend mới thêm `429` ở năm thao tác Identity và `503` ở xác nhận tệp, giữ 40 đường dẫn, 41 thao tác và schema. D6 yêu cầu ghép đúng snapshot, chạy `contract:check` với baseline ứng viên và kiểm Web xử lý hai nhóm phản hồi. [Biên bản D6](../../ban-giao-tai-lieu-d6.md) · [Backend baseline](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/contracts/backend/openapi-baseline.json)
- `inputHash`/`InputHash` đối chiếu nội dung gợi ý theo ảnh chụp. `ticketRevision` là revision ảnh chụp trả kèm để đối chiếu. `expectedRevision` là revision dùng để kiểm đồng thời khi lệnh duyệt ghi vào phiếu. [ADR-012](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/adr/ADR-012-ai-contract-and-future-transport.md) · [TL03](../../chuan-hoa-tai-lieu-ai-service.md)

### Suy luận cho SupportFlow

- Ghi `413` và mô tả thiết kế cũ vào danh mục sai lệch, giữ hai bản ghim và fixture cho đợt đối chiếu, xử lý thay đổi hợp đồng có chủ đích nếu cần. Ghi rõ `403/429` của AI là mã đã khai báo, khả năng xuất hiện còn tùy cấu hình và cần có bằng chứng. Trong staging kiểm phản hồi HTTP, payload lỗi và hành vi fallback của bên gọi. [Hợp đồng AI v1](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/contracts/ai/v1/openapi.yaml) · [Biên bản D6](../../ban-giao-tai-lieu-d6.md)
- Tách ba ca duyệt. Đổi tiêu đề/mô tả làm hash khác thì yêu cầu phân tích lại. Chỉ đổi revision, giữ hash thì tải lại phiếu và xác nhận theo quyền/chính sách với revision hiện tại. Nếu lệnh duyệt vẫn gửi `expectedRevision` cũ thì xử lý xung đột, tải lại phiếu rồi mới thử lại. Thiết kế hiện dự kiến `409` cho hash đổi hoặc revision ghi cũ. [ADR-012](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/adr/ADR-012-ai-contract-and-future-transport.md) · [TL03 và TL06](../../chuan-hoa-tai-lieu-ai-service.md)

### Khoảng trống

- Còn thiếu trace staging ghim release và trường hợp `403/429` của endpoint nội bộ AI trên cấu hình ứng viên. Endpoint duyệt, hợp đồng lỗi của luồng Web và việc ký `DEC-08` đang chờ quyết định và bằng chứng. [Biên bản D6](../../ban-giao-tai-lieu-d6.md)
