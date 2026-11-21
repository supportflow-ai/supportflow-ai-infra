# SupportFlow AI · Bộ tài liệu tham chiếu AI Service TL01–TL06

**Bản hiệu đính D4 ngày 21/11/2026.** Nội dung này cập nhật bộ TL01–TL06 ngày 20/11 và sơ đồ tổng quan đi kèm. Hiện trạng đối chiếu tại Backend `3640c33`, AI Service `b35f08b`, Web `89eabc4` và Infra `df08561`. Phần đã chốt mô tả yêu cầu của chủ dự án. Phần đề xuất cần thêm quyết định hoặc triển khai. Kết quả của mô hình trên tập đánh giá tiếng Việt hiện **CHƯA ĐO**.

[TL01 · Phạm vi](#tl01--phạm-vi-và-luồng-nghiệp-vụ) · [TL02 · Cơ sở chọn mô hình](#tl02--cơ-sở-chọn-mô-hình) · [TL03 · Hợp đồng và duyệt](#tl03--kiến-trúc-v1-và-duyệt-gợi-ý) · [TL04 · Dữ liệu và nhãn](#tl04--taxonomy-quyền-dữ-liệu-và-chia-tập) · [TL05 · Thực nghiệm](#tl05--thực-nghiệm-và-tiêu-chí-nghiệm-thu) · [TL06 · Triển khai](#tl06--hướng-dẫn-triển-khai) · [Sơ đồ duyệt có nhánh từ chối](#sơ-đồ-tổng-quan)

## TL01 · Phạm vi và luồng nghiệp vụ

### 1–3. Bài toán và vai trò của AI

SupportFlow tiếp nhận phiếu hỗ trợ IT tiếng Việt. AI Service giúp nhân viên xác định chuyên môn và mức độ cần xử lý từ tiêu đề, mô tả đã lưu. Hợp đồng v1 cho phép gợi ý Category, Impact và Urgency. Provider đang có `rule` chỉ gợi ý Category. Hướng mốc đầu là phân loại bằng mô hình học máy cục bộ, với rubric Impact/Urgency được đánh giá riêng theo `AI-05`.

Luồng mục tiêu đi từ gửi phiếu → Backend lưu → yêu cầu phân tích theo chính sách đã chọn → AI Service trả gợi ý → người có quyền duyệt → Backend áp dụng, ghi audit và tính Priority khi có đủ Impact/Urgency. `AI-03` còn mở giữa nhân viên yêu cầu sau khi lưu và Worker chạy sau commit khi tạo hoặc đổi nội dung `Submitted`. Thao tác theo yêu cầu là phương án thử pilot. Cả hai phương án giữ việc lưu phiếu độc lập với thời gian gọi AI.

### 4. Người duyệt và xử lý thủ công

Backend kiểm quyền trên phiếu và giữ quyết định cuối. Người có quyền chấp nhận, sửa hoặc từ chối gợi ý. Phiếu `SEC` qua phân loại thủ công. Khi AI tắt, lỗi, hết thời gian hoặc không có gợi ý phù hợp, nhân viên tiếp tục xử lý phiếu. Quyền xem gợi ý, thời điểm gọi và trạng thái triage lần lượt phụ thuộc `AI-01`, `AI-03` và `DEC-09`.

### 5. Các mốc triển khai và nghiệm thu

| Mốc | Phạm vi |
| --- | --- |
| Nghiệm thu chung `AI-02` | Identity, Ticketing và phân loại bằng mô hình học máy cục bộ có người duyệt, trên cùng cấu hình ứng viên. Ghi SHA hoặc digest, kết quả, ngày nghiệm thu và người ký theo `DEC-08` |
| Thử tích hợp | Dùng `rule` để kiểm đường chạy và quyền trong quá trình phát triển. Chất lượng mô hình nghiệm thu theo `AI-07`. Hiện có adapter và panel khung, luồng từ phiếu tới ghi quyết định còn thiếu |
| Mở rộng định tuyến | Dùng Category để đề xuất đội và mở các đội có người trực. Thời điểm đưa Tier vào điều phối thuộc `AI-08` |
| Knowledge | Phạm vi phát hành bài viết xét riêng. AI Service đã có API prepare. Backend tiêu thụ và lưu chỉ mục ở mốc `AI-09`. Truy hồi ngữ nghĩa và RAG là bước sau |

### Quyết định SupportTeam

**Đã chốt ngày 21/11/2026.** Sáu đội mục tiêu gồm IT Helpdesk, Network Support, Software Support, Hardware Support, Access Support và Security & Infrastructure Support. Kích hoạt theo nhân sự trực thực tế.

1. Backend lấy Category để đề xuất đội. Người có quyền xác nhận đội nhận trước khi gán Agent.
2. Chưa có đội đích thì giữ `MANUAL_TRIAGE`. Đã có đội nhưng đang chờ Agent thì giữ `SupportTeamId` và để `AssignedToId` trống.
3. Khi chuyển đội, kiểm lại điều kiện giữ, gỡ hoặc gán lại người phụ trách cũ. Quyền từ nhóm và phân công trực tiếp được kiểm riêng.
4. Chỉ đưa Tier vào luật khi cấp kỹ thuật làm thay đổi đội nhận hoặc điều kiện chọn Agent. Ranh giới Category, nhân sự trực, quyền chuyển liên đội và thứ tự thực hiện còn chờ `TEAM-02/03/05/06`.

Luồng trên là đích. Tại mốc rà, phiếu mới vào `MANUAL_TRIAGE` và quyền Agent đã theo nhóm hoạt động hoặc phân công trực tiếp. Quy tắc định tuyến và chuyển đội còn chờ triển khai. [ADR-016 và ca bàn giao](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/adr/ADR-016-support-team-routing-and-agent-scope.md#phương-án-supportteam-đã-chốt) · [Phiếu chốt SupportTeam](phieu-chot-nghiep-vu.html#support-team)

### 6–7. Thuật ngữ và bản đồ đọc

Category mô tả lĩnh vực chuyên môn. Impact mô tả phạm vi hoặc hậu quả của sự cố, Urgency mô tả thời gian có thể chờ. Priority là thứ tự xử lý do Backend tính theo `PriorityMatrix`. Department là phòng ban của người gửi. SupportTeam là đội kỹ thuật. Tier chỉ cấp chuyên môn xử lý, chẳng hạn L1 theo quy trình có sẵn, L2 theo chuyên môn và L3 cho ca phức tạp. Các ranh giới Tier cụ thể còn mở. TL02 giải thích chọn phương pháp, TL03 giữ hợp đồng, TL04 quy định dữ liệu, TL05 quy định thực nghiệm và TL06 tổng hợp cách triển khai.

[Phạm vi MVP](../../project/mvp.md) · [PriorityMatrix](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Domain/PriorityMatrix.cs)

## TL02 · Cơ sở chọn mô hình

### 1–3. Căn cứ và giới hạn của nghiên cứu

Tách dữ liệu và kết quả do nghiên cứu bên ngoài công bố khỏi số đo của nhóm. Nguồn ngoài giúp đặt giả thuyết và thiết kế phép đo. Quyết định về mô hình của SupportFlow cần dữ liệu phiếu tiếng Việt, đúng 11 mã v1 và cùng điều kiện máy đích.

| Nguồn | Ý có thể kiểm chứng trong SupportFlow | Giới hạn |
| --- | --- | --- |
| Gupta, 2026 | Chọn ngưỡng từ chối trên dữ liệu hiệu chuẩn rồi đo trên tập giữ kín. Tách chi phí triage khỏi chi phí gợi ý sai | Bản tiền ấn phẩm dùng dữ liệu và chi phí minh họa khác SupportFlow. [Bài của tác giả](https://arxiv.org/abs/2610.31657) |
| Razma và Jurkus, 2026 | So phương án tuyến tính và mô hình ngôn ngữ trên các tập có cùng mục tiêu. Báo kết quả từng lớp và đo trên ca độc lập theo thời gian khi có dữ liệu | Bài toán có mô hình hai bước và thông tin Request Type. V1 của SupportFlow chỉ lấy nội dung phiếu làm đặc trưng. [Bài báo gốc](https://doi.org/10.3390/systems14020223) |
| PhoBERT, 2020 | Có thể thử biểu diễn tiếng Việt với từ đã tách. Đo lợi ích trên ca viết tắt, mơ hồ hoặc ít mẫu | Kết quả bài gốc thuộc các nhiệm vụ NLP tiếng Việt khác. Hiệu quả phân loại phiếu cần đo riêng. [Bài báo gốc](https://aclanthology.org/2020.findings-emnlp.92/) |

Bộ ngày 20/11 còn nêu các khảo sát của Fuchs (2022, 2025, 2026), Shanmugalingam và Phan Thị Hà. Giữ các điểm tham khảo về nhãn sạch, ngữ cảnh, ca mơ hồ và lớp hiếm. Số liệu của các bài này chưa được đối chiếu đầy đủ trong đợt D4, nên để ở hồ sơ tham khảo ngoài bảng nghiệm thu. Các điểm của bộ ngày 20/11 không được dùng đặt ngưỡng chất lượng của nhóm.

### 4–7. Phương án và điều kiện lựa chọn

| Phương án | Đo gì | Vai trò |
| --- | --- | --- |
| E0 · `rule` | Một Category và `score: null`. Trả `OTHER` khi không khớp | Baseline Category và smoke tích hợp. Rubric Impact/Urgency là thí nghiệm riêng |
| E1 · TF-IDF + tuyến tính | N-gram từ và ký tự, Logistic Regression hoặc LinearSVC. Chọn bằng dữ liệu phát triển có nhóm tách biệt | Ứng viên học máy đầu tiên để đo trên CPU. Có thể nghiệm thu nếu đạt `AI-07` |
| E2 · PhoBERT | Dùng tiền xử lý tách từ đúng checkpoint. Đo lại ca sai quan trọng, chất lượng từng lớp, thời gian và bộ nhớ cùng điều kiện | Chỉ mở khi E1 hụt tiêu chí trên tập phát triển, có giả thuyết sai số cụ thể, đủ dữ liệu và tài nguyên |

Ghim model ID, revision, giấy phép và cách tách từ nếu mở E2. Thẻ nhà phát hành ghi `vinai/phobert-base` là MIT và `vinai/phobert-base-v2` là AGPL-3.0. Kiểm các điều khoản cho cách dùng của nhóm trước khi chọn checkpoint. Kết quả SupportFlow hiện **CHƯA ĐO**. [PhoBERT-base](https://huggingface.co/vinai/phobert-base) · [PhoBERT-base-v2](https://huggingface.co/vinai/phobert-base-v2) · [Kế hoạch phân loại](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/ml-classifier-plan.md)

## TL03 · Kiến trúc, v1 và duyệt gợi ý

### §1–3. Kiến trúc và ranh giới trách nhiệm

| Thành phần | Hiện có | Thiết kế cần triển khai |
| --- | --- | --- |
| Backend | Cổng phân loại, HTTP adapter hoặc NoOp theo `Ai:Enabled`, kiểm tương quan và giá trị phản hồi | Lấy snapshot theo quyền, gọi từ luồng phiếu, lưu kết quả, cho xem và duyệt. Backend sở hữu quyền, Priority và audit |
| AI Service | FastAPI, hai provider phân loại `rule`/`noop`, API prepare riêng với `local-e5` | Provider học máy cục bộ và rubric Impact/Urgency đã duyệt |
| Web | Khung panel duyệt, workspace đang truyền kết quả rỗng | Gọi Backend để xem và quyết định trên phiếu được cấp quyền, cho tải lại khi xung đột |
| Knowledge | AI Service có prepare nhận snapshot và trả khối/vector. Backend có bài viết và tìm kiếm từ khóa | Consumer, job và lưu vector thuộc `AI-09`. Truy hồi ngữ nghĩa và RAG là phạm vi sau |

Route FastAPI gọi Application qua cổng `TicketClassifier`. Provider nằm ở adapter và được ghép bằng `bootstrap.py`. Hợp đồng phân loại v1 và hợp đồng prepare Knowledge có phạm vi riêng. [Kiến trúc AI](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/architecture.md) · [ADR-012](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/adr/ADR-012-ai-contract-and-future-transport.md) · [Kế hoạch Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/architecture/ai-integration-plan.md)

### §4. Hai phép kiểm lúc áp dụng

| Kiểm tra | Ý nghĩa |
| --- | --- |
| Tương quan phản hồi | AI trả lại `requestId`, `ticketId`, `ticketRevision` và `inputHash`. HTTP adapter đối chiếu cả bốn của snapshot đã gửi |
| Độ mới của nội dung | Khi áp dụng, Backend đối chiếu `inputHash` của tiêu đề và mô tả hiện hành. Một lần phân công làm đổi revision nhưng không đổi hash nếu nội dung giữ nguyên. Gợi ý vẫn có thể dùng |
| Ghi đồng thời | Lệnh duyệt dự kiến dùng `expectedRevision` hiện tại của Ticketing. Nếu ghi trên revision cũ hoặc hash nội dung đã đổi, thiết kế trả `409`. Web tải lại phiếu trước khi thử lại. Yêu cầu phân tích mới khi hash đã đổi hoặc gợi ý hết hiệu lực |
| Quyền và audit | Quyền và trạng thái được kiểm lại khi ghi. Khi chấp nhận hoặc sửa, cập nhật dữ liệu phiếu và audit cùng giao dịch. Từ chối giữ nguyên dữ liệu phân loại cuối, ghi quyết định qua Backend. Tên endpoint, yêu cầu lý do khi sửa và xử lý trạng thái là phần đặc tả cần duyệt |

### §5. Giao diện phân loại v1

`POST /v1/ticket-classifications` dùng Bearer dịch vụ. Cặp dưới đây lấy từ fixture v1. ID là UUID, revision là số nguyên không âm và `inputHash` là 64 ký tự hex thường. Backend tính lại hash từ tiêu đề và mô tả nếu sửa ví dụ.

```json
{
  "requestId": "00000000-0000-0000-0000-000000000001",
  "ticketId": "00000000-0000-0000-0000-000000000002",
  "ticketRevision": 1,
  "inputHash": "e737e044b7ef976a6f2f2e97f1f2aaee633a2205cc16d051316bf2139d5dc02c",
  "title": "VPN issue",
  "description": "Cannot connect"
}
```

```json
{
  "requestId": "00000000-0000-0000-0000-000000000001",
  "ticketId": "00000000-0000-0000-0000-000000000002",
  "ticketRevision": 1,
  "inputHash": "e737e044b7ef976a6f2f2e97f1f2aaee633a2205cc16d051316bf2139d5dc02c",
  "suggestions": [
    {
      "field": "category",
      "value": "VPN",
      "score": null
    }
  ]
}
```

Mỗi gợi ý có `field/value/score`, tối đa một phần tử cho mỗi `category`, `impact` và `urgency`. Impact/Urgency dùng `Low`, `Medium`, `High`. Điểm hữu hạn trong [0, 1] hoặc `null`. Khi thiếu căn cứ, bỏ gợi ý cho trường đó. Khi không có trường nào thì trả `suggestions: []`. `OTHER` là mã Category hợp lệ. `unknown` và top-k chỉ dùng ngoại tuyến. `ModelVersion` và thông tin truy vết artifact thuộc manifest hoặc thiết kế riêng, ngoài JSON v1 hiện hành.

[OpenAPI v1](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/contracts/ai/v1/openapi.yaml) · [Fixture v1](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/contracts/ai/v1/fixtures.json) · [Bản ghim](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/contract.lock.json)

Khi kiểm môi trường, đối chiếu phản hồi runtime với hợp đồng ghim. Giới hạn payload thực tế có thể trả `413`. Phạm vi `403` và `429` cần bằng chứng theo cấu hình ứng viên. [Đối chiếu HTTP của AI Service](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/backend-alignment.md#đối-chiếu-phản-hồi-http-phân-loại)

### §6–8. Cấu hình, quyền riêng tư và đường suy giảm

`SUPPORTFLOW_AI_CLASSIFIER_PROVIDER` hiện nhận `noop` hoặc `rule`. `local-e5` thuộc cấu hình embedding. `/health/live` kiểm tiến trình, `/health/ready` kiểm phân loại và trả `503` với `noop`, `/health/embedding` kiểm prepare. Giữ Bearer nội bộ và chỉ gửi tiêu đề, mô tả cùng trường tương quan sau khi Backend kiểm quyền. Log giữ định danh, thời lượng và loại kết quả. Việc lưu dữ liệu phân tích và thời hạn giữ chờ `AI-06`. Khi tắt, hết thời gian hoặc thiếu đề xuất, giao diện tiếp tục hỗ trợ xử lý thủ công. [Cấu hình và lệnh chạy](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/README.md#chạy-local) · [Timeout, retry và ngắt mạch](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/adr/ADR-012-ai-contract-and-future-transport.md#adapter-http-tại-mốc-đối-chiếu)

## TL04 · Taxonomy, quyền dữ liệu và chia tập

### §1–2. Nguồn dữ liệu và quyền sử dụng

Nhóm tự viết tình huống tiếng Việt theo thẻ kịch bản, gồm ca có dấu, không dấu, câu cụt, viết tắt và nhiều vấn đề. Với tập đánh giá, dùng người viết độc lập và hai người gán nhãn. Dữ liệu dịch, biến thể và dữ liệu tổng hợp chỉ bổ trợ train sau khi xác minh quyền. Ticket thật cần chủ dữ liệu duyệt mục đích, người truy cập, thời hạn giữ và cách xóa ở `AI-06`. Che PII tự động rồi rà thủ công tên riêng, thông tin liên hệ, mã nội bộ, định danh thiết bị và dữ liệu nhạy cảm. Nếu chưa có phê duyệt, giữ dữ liệu ngoài pipeline.

Bộ `tasksource/it-support-tickets` dẫn bản ghi gốc 2.229 ca thuộc 7 lớp, chủ yếu tiếng Anh, Đức, Bồ Đào Nha và Tây Ban Nha. Thẻ bản phân phối ghi CC BY 4.0. Nếu dùng lại, ghi tác giả, nguồn, giấy phép và thay đổi khi dịch hoặc gán nhãn. Ca chọn lọc từ nguồn này dùng làm tham khảo kịch bản hoặc train sau khi rà quyền và dữ liệu. Các bộ dữ liệu Kaggle và CSConDa trong bản tham chiếu còn chờ kiểm quyền sử dụng. [Bản ghi Zenodo](https://zenodo.org/records/7648117) · [Thẻ bản phân phối](https://huggingface.co/datasets/tasksource/it-support-tickets#source-and-license)

### §3. Bộ nhãn và rubric dự kiến

Giữ 11 mã Category của v1. `ACC` tài khoản và phân quyền theo danh mục Backend. `NET` mạng, `VPN` kết nối VPN, `MAIL` thư, `SW` phần mềm, `HW` phần cứng, `PRINT` in ấn, `ACCESS` truy cập vật lý theo mô tả Backend, `EQUIP` yêu cầu thiết bị, `SEC` an toàn thông tin, `OTHER` vấn đề đã hiểu nhưng ngoài các nhóm còn lại. Ranh giới `ACC/ACCESS` cần đối chiếu nhãn hiển thị Web và chốt qua `TEAM-03`. Mở mã hạ tầng riêng nếu được phê duyệt ở `AI-04`.

| Ca pilot cần kiểm | Cách gán hoặc chuyển tay để thử |
| --- | --- |
| Quên mật khẩu của mình | `ACC`, ưu tiên xác minh danh tính. IT Helpdesk là đội gợi ý |
| Xin cấp quyền mới vào thư mục mạng | `ACC` theo nghĩa Backend. Cần chủ tài nguyên duyệt quyền. Thử Access Support khi đã có người xác nhận. Nếu mất kết nối tới thư mục đã được cấp quyền, kiểm nguyên nhân trước khi xét `NET`/`VPN` |
| Xin cấp thẻ ra vào | `ACCESS` theo nghĩa truy cập vật lý. Xác minh đầu mối có quyền. Nếu thiếu đầu mối, giữ triage |
| Máy chủ nội bộ không phản hồi | Chỉ thử `OTHER` cho lỗi hạ tầng đã xác định ngoài taxonomy. Ghi `infra_domain=server` ngoại tuyến. Lỗi kết nối đã xác minh xem `NET`/`VPN`, lỗi ứng dụng xem `SW`. `OTHER` chung vẫn cần triage |

| Mức | Impact theo phạm vi hoặc hậu quả | Urgency theo thời gian chịu được |
| --- | --- | --- |
| Low | Ít người hoặc tác vụ phụ, hậu quả hạn chế | Có thể chờ lịch hoặc có cách làm thay thế ổn định |
| Medium | Ảnh hưởng nhóm hoặc một quy trình quan trọng bị giảm khả năng phục vụ | Có mốc công việc gần hoặc cách làm tạm có giới hạn |
| High | Nhiều người, dịch vụ trọng yếu hoặc hậu quả lớn | Hoạt động đang bị chặn, có thời hạn sát hoặc hậu quả tăng nhanh nếu chờ |

Rubric trên là đề xuất `AI-05`. Hai trường gán độc lập. Ví dụ “cả phòng không truy cập được hệ thống” cung cấp căn cứ Impact, còn Urgency cần hạn hoặc bằng chứng bị chặn. Ca thiếu thông tin được ghi `null` và lý do `needs-context` ngoại tuyến. Khi gửi v1, bỏ trường chưa đủ căn cứ. Tier để sau mốc `AI-08`. `SEC` tiếp tục qua triage thủ công.

[Danh mục Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Domain/TicketCategories.cs) · [Ca vận hành đội hỗ trợ](reports/V%E1%BA%ADn%20h%C3%A0nh%20%C4%91%E1%BB%99i%20h%E1%BB%97%20tr%E1%BB%A3.md)

### §4–5. Schema gán nhãn, manifest và quy trình

Mỗi mẫu có `id`, `split_group_id`, nguồn và phiên bản, `title`, `description` đã rà, nhãn tham chiếu cho từng trường và lý do khi thiếu dữ liệu. `id` định danh từng mẫu, còn `split_group_id` giữ các mẫu cùng nhóm trong một tập. Tách nhãn người gửi, gợi ý AI, nhãn vận hành cuối và nhãn gold do đánh giá viên phân xử. Lưu phiên bản guideline và bất đồng. Tập gold dùng hai người gán độc lập, sau đó phân xử. Phản hồi vận hành và metadata sau xử lý chỉ dùng theo quyền đã duyệt và không đưa vào đặc trưng huấn luyện của v1.

Manifest ghi nguồn/revision, giấy phép hoặc căn cứ phê duyệt, người chịu trách nhiệm, quyền truy cập, thời hạn giữ/xóa, bước khử định danh, phiên bản dữ liệu và guideline, số mẫu theo lớp, SHA-256 từng tệp và checksum bảng chia tập. Bằng chứng phê duyệt lưu theo quy định của chủ dữ liệu. Tránh để thông tin định danh thật trong manifest được chia sẻ.

### §6–8. Tiền xử lý và tách tập

Chuẩn hóa văn bản giữ thông tin về mã lỗi và cách viết ngắn. Tạo biến thể chính tả và viết tắt cho train sau khi xác định nhóm. Gom ca cùng kịch bản, bản dịch, bản tăng cường hoặc bản gần trùng vào một `split_group_id`. Bảng `split_group_id → split` gán mỗi nhóm đúng một tập. Kiểm giao nhau theo nhóm lẫn nội dung gần trùng và thống kê support từng lớp sau khi tách. Thiếu ca hiếm thì bổ sung nhóm mới.

Tập phát triển gồm train và phần validation/calibration hoặc dự đoán out-of-fold theo nhóm. Tập test/challenge do người viết độc lập, khóa nhóm và checksum trước chọn model. Chỉ thêm lát ticket thật nếu có quyền `AI-06` và nguồn rõ. Tập `sample-classification.jsonl` là smoke để kiểm đường chạy. [Hướng dẫn dữ liệu trong kho](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/evaluation/DATASET.md)

## TL05 · Thực nghiệm và tiêu chí nghiệm thu

### §1–3. Thiết kế và huấn luyện

Dùng cùng taxonomy, đầu vào và tập chia theo nhóm cho E0 và E1. E0 đo Category theo luật hiện có. E1 thử TF-IDF từ/ký tự với Logistic Regression và LinearSVC. Fit toàn bộ vectorizer và estimator trên train của mỗi lượt. Chọn n-gram, siêu tham số và xử lý mất cân bằng lớp trên tập phát triển. Khi đủ điều kiện từ TL02, chạy E2 trên cùng giao thức. Nếu thử rubric Impact/Urgency, báo theo từng trục với nhãn tham chiếu, tách khỏi điểm E0.

### §4. Hiệu chuẩn, ngưỡng và chuyển tay

Chọn ứng viên trên validation hoặc dự đoán out-of-fold theo nhóm. Dùng mẫu hiệu chuẩn và mẫu chọn ngưỡng riêng nếu đủ dữ liệu. Nếu phải dùng fold lồng, lưu sơ đồ fold và cách tạo dự đoán ngoài fold. Điểm `predict_proba` thô của Logistic Regression cần kiểm hiệu chuẩn. LinearSVC cần bước hiệu chuẩn trước khi coi đầu ra là xác suất. Dùng cùng estimator đã hiệu chuẩn khi quét ngưỡng và phát score. Nếu chưa có căn cứ cho một trường, bỏ gợi ý và chuyển phần đó cho người xử lý. `score: null` của E0 cố định. [Tài liệu hiệu chuẩn scikit-learn](https://scikit-learn.org/stable/modules/calibration.html)

### §5–7. Đo, khóa ứng viên và báo kết quả

Khóa quy trình, artifact, ngưỡng, taxonomy và tiêu chí `AI-07` trước khi mở sealed test/challenge. Chạy đối chứng E0 và ứng viên đã khóa trên tập giữ kín. Nếu phải chỉnh sau khi xem kết quả, đưa thay đổi về tập phát triển và chuẩn bị tập nghiệm thu giữ kín mới.

| Chỉ số | Cách ghi trong báo cáo |
| --- | --- |
| Chất lượng Category | Macro-F1 và precision/recall/F1 từng lớp, số mẫu theo lớp, ma trận nhầm lẫn và loại ca thiếu căn cứ. Ghi quy ước tính từ chối vào chỉ số trước khi khóa |
| Recall `SEC` | Số ca SEC đoán đúng chia số ca SEC có nhãn chuẩn, tính cả ca bị từ chối vào mẫu số. Báo đường triage thủ công riêng |
| Coverage và lỗi trong gợi ý | Coverage là số phiếu có gợi ý đủ ngưỡng chia số phiếu được đánh giá. Lỗi trong gợi ý là số gợi ý sai chia số gợi ý đã phát. Ghi mẫu số cho từng lớp hoặc trường khi áp dụng, báo trạng thái không có mẫu |
| Hiệu năng | p95 và RSS trên máy đích. Ghi CPU/RAM, số luồng, warm-up, số mẫu, điều kiện tải và phép đo cold start riêng |
| Tái lập | Ghi SHA mã, dataset/split/guideline, model digest, cách hiệu chuẩn, ngưỡng, số mẫu và seed |

`OTHER` là nhãn v1 hợp lệ và khác với bỏ trường ở ranh giới hợp đồng. Khi đo E0, ghi rõ tỷ lệ gợi ý Category và các ca trả `OTHER`, vì provider hiện luôn phát một Category. Quy ước abstain của smoke runner chỉ phục vụ kiểm đường chạy. Cách tính độ phủ và chuyển tay trong tập đánh giá chờ chốt ở `AI-07`.

| Thí nghiệm | Chỉ số chất lượng và vận hành của SupportFlow | Trạng thái |
| --- | --- | --- |
| E0 · `rule`, Category trên tập test đã khóa | **CHƯA ĐO** | Có smoke đang dùng. Chờ tập đánh giá tiếng Việt |
| E1 · TF-IDF + LR/LinearSVC | **CHƯA ĐO** | Ứng viên học máy, chờ tập dữ liệu và tiêu chí `AI-07` |
| E2 · PhoBERT | **CHƯA ĐO** | Có điều kiện theo TL02 |
| Rubric Impact/Urgency | **CHƯA ĐO** | Thử riêng sau khi rubric `AI-05` được duyệt |

Quyết định chọn model và ngưỡng dựa trên tập phát triển. Kết quả giữ kín chỉ đánh giá ứng viên đã khóa với cổng `AI-07` do nhóm duyệt. Luồng người duyệt nghiệm thu cùng nền tảng theo `AI-02`. [Kế hoạch đánh giá trong kho](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/ml-classifier-plan.md)

## TL06 · Hướng dẫn triển khai

### §1–2. Chạy phiên bản hiện hành và kiểm thử khói

Ghi SHA bốn kho và dùng môi trường Python 3.12 theo README. Dùng phụ thuộc runtime đã ghim. Chi phí API model ngoài không thuộc thiết kế chạy cục bộ. Khi lập kế hoạch, ghi riêng thời gian gán nhãn và tài nguyên huấn luyện/phát hành. Từ gốc `ai-service` với venv đã chuẩn bị, các lệnh kiểm hiện hành gồm:

```text
ruff check .
pytest
python scripts/validate_ai_contract.py
python -m evaluation.run_classification
```

Dùng `SUPPORTFLOW_AI_CLASSIFIER_PROVIDER=rule` và Bearer từ cấu hình riêng để kiểm khói endpoint v1 theo fixture trong TL03. Kiểm `/health/live` và `/health/ready`. Kho chạy local bằng factory `supportflow_ai.main:create_app` theo README. `/health/embedding` thuộc prepare Knowledge. Kiểm khói `rule` xác nhận đường gọi và cấu trúc kết quả. Chất lượng mô hình tiếng Việt được đo riêng theo TL05. [README AI Service](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/README.md#chạy-local) · [Lệnh kiểm thử](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/README.md#kiểm-thử)

### §3–4. Dữ liệu, huấn luyện và artifact

Dùng manifest và bảng tách nhóm của TL04 để kiểm quyền, nguồn, khử định danh, nhóm trùng và hash trước khi huấn luyện. Fit và chọn model trên tập phát triển, khóa ứng viên rồi đo test/challenge theo TL05. Nếu chưa đủ dữ liệu hoặc quyền, ghi trạng thái và giữ các ô kết quả ở `CHƯA ĐO`.

Mẫu manifest của ứng viên được điền sau khi khóa cấu hình và có kết quả. Các trường dưới đây dùng để truy vết, ngoài JSON v1.

```yaml
source_sha: "<SHA mã nguồn>"
classification_contract_sha256: "<SHA-256 OpenAPI v1>"
environment: "<Python, thư viện, CPU/RAM, số luồng>"
dataset: { version: "<phiên bản>", sha256: "<SHA-256>" }
split_sha256: "<SHA-256 bảng chia nhóm>"
guideline_version: "<phiên bản guideline và taxonomy>"
preprocessing: "<cấu hình hoặc digest tiền xử lý>"
model: { family: "<estimator hoặc checkpoint>", revision: "<revision>", seed: "<seed>" }
calibration: { method: "<phương pháp>", split_or_folds: "<nguồn hiệu chuẩn>" }
thresholds: "<ngưỡng đã khóa theo trường>"
artifact: { path: "<đường dẫn>", sha256: "<digest>" }
evaluation: { development: "<báo cáo phát triển>", sealed: "CHƯA ĐO" }
```

### §5. Nối provider và môi trường thử

Provider mới triển khai `supportflow_ai.ports.classifier.TicketClassifier`. Phương thức `async classify(*, title, description)` trả `ClassificationPrediction`, sau đó đăng ký ở `bootstrap.py`. Thiết kế giới hạn tác vụ CPU đồng thời. Chỉ cấu hình tên provider ML khi mã đã nhận tên và readiness xác minh được artifact. Giữ API nội bộ và dùng adapter Backend đã kiểm hợp đồng. Thời điểm gọi theo `AI-03` và quyền duyệt theo chính sách Backend. [Cổng phân loại](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/src/supportflow_ai/ports/classifier.py) · [Đăng ký provider](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/src/supportflow_ai/bootstrap.py)

### §6. Kiểm chứng tích hợp, quay lui và ký

1. Khi có luồng duyệt, kiểm quyền theo phiếu, kết quả đã cũ do hash đổi, revision ghi đồng thời, từ chối, audit cùng giao dịch, timeout và không có gợi ý. Kiểm riêng ca chỉ đổi revision nhưng giữ nội dung. Phiếu `SEC` tiếp tục qua phân loại thủ công.
2. Khi quay lui, tắt gợi ý ở Backend để người dùng tiếp tục xử lý phiếu. Dùng bản `rule` đã ghim để kiểm khói ở môi trường thử. Ghi lại cấu hình và kết quả của lần quay lui.
3. Ký nghiệm thu Identity, Ticketing và phân loại bằng mô hình học máy cục bộ có người duyệt trên cùng ứng viên theo `AI-02`. Kèm báo cáo `AI-07`, cấu hình, artifact, SHA/digest, kết quả HITL/audit, ngày và người ký theo `DEC-08`.

## Sơ đồ tổng quan

Sơ đồ dưới đây dùng để đặc tả và kiểm luồng mục tiêu theo `AI-02`. Trigger chờ `AI-03`, quyền xem chờ `AI-01` và cách biểu diễn triage chờ `DEC-09`.

```mermaid
flowchart TD
    Save["Backend lưu phiếu vào MANUAL_TRIAGE"] --> Eligible{"AI bật và phiếu đủ điều kiện phân tích?"}
    Eligible -->|"AI tắt hoặc phiếu đã xác định SEC"| Manual["Tiếp tục phân loại thủ công"]
    Eligible -->|"Đủ điều kiện"| Trigger["Yêu cầu phân tích theo AI-03"]
    Trigger --> Guard{"Backend kiểm điều kiện gọi, gồm quyền khi yêu cầu thủ công"}
    Guard -->|"Đạt"| AI["AI Service trả gợi ý theo hợp đồng v1"]
    Guard -->|"Không đạt"| Deny["Backend từ chối thao tác"]
    AI --> Ready{"Có gợi ý dùng được?"}
    Ready -->|"Gợi ý SEC, AI lỗi, quá hạn hoặc kết quả rỗng"| Manual
    Ready -->|Có| View{"Backend kiểm quyền xem gợi ý"}
    View -->|"Có quyền"| Review["Người duyệt chọn chấp nhận, sửa hoặc từ chối"]
    View -->|"Thiếu quyền"| Deny
    Review --> Check{"Backend kiểm quyền, trạng thái, inputHash và expectedRevision"}
    Check -->|"Hợp lệ và chấp nhận hoặc sửa"| Apply["Cập nhật phiếu cùng audit. Tính Priority khi đủ Impact và Urgency"]
    Check -->|"Hợp lệ và từ chối"| Reject["Giữ dữ liệu phiếu. Backend ghi audit quyết định"]
    Check -->|"Gợi ý cũ hoặc xung đột"| Stale["Tải lại dữ liệu. Phân tích lại nếu nội dung đổi"]
    Check -->|"Thiếu quyền hoặc trạng thái không phù hợp"| Deny
    Reject --> Manual
```

Phương án SupportTeam giữ sáu đội mục tiêu, hai tình huống chờ và điều kiện dùng Tier theo [quyết định SupportTeam](#quyết-định-supportteam). [Ảnh tổng quan D4 trước lần tách nhánh duyệt](so-do-tong-quan-ai-service-d4.png)

### Bản dùng để phối hợp

Trang TL01–TL06 này và sơ đồ Mermaid là bản tham chiếu trong workspace. Các bản `AI_Service.docx`, `Plan.docx`, TL01–TL06 ngày 20/11 và PNG ban đầu lưu bối cảnh thiết kế. Khi phát hành bản chính thức của nhóm, ghi đường dẫn, người sở hữu và mốc đã áp dụng hiệu đính. Tình trạng cập nhật ngoài workspace còn chờ xác nhận.

## Hồ sơ cần cập nhật khi có quyết định

| Quyết định | Tài liệu cần đồng bộ |
| --- | --- |
| `AI-01/03`, `DEC-09` | TL01, TL03, TL06, sơ đồ, kế hoạch tích hợp Backend và luồng Web |
| `AI-04/05/06/07` | TL02, TL04–TL06, guideline nhãn, manifest, kế hoạch phân loại và biên bản đánh giá |
| `AI-08/09` | TL01, TL03, sơ đồ và mốc liên kho cho định tuyến hoặc prepare Knowledge |
| `TEAM-02/03/05/06` | ADR-016, TL01, TL04 và ca nghiệm thu bàn giao |
| `DEC-08` | Biên bản nghiệm thu ứng viên theo phạm vi `AI-02` |

[Phiếu chốt nghiệp vụ AI](phieu-chot-nghiep-vu.html#ai) · [Brief D4](brief-chinh-sua-tai-lieu.md#d4--hiệu-đính-bộ-thiết-kế-ai-và-kế-hoạch-thực-nghiệm)
