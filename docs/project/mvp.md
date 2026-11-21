# Phạm vi, yêu cầu và luồng MVP

[Tài liệu chung](README.md) · [API và quyền truy cập](api-and-access.md)

Cập nhật phạm vi ngày 21/11/2026. Chủ dự án chọn `main` làm nhánh chuẩn. Theo **AI-02**, Identity, Ticketing và phân loại AI có người duyệt được nghiệm thu trên cùng một cấu hình ứng viên. Phần AI cần mô hình phân loại học máy cục bộ đã được đánh giá theo tiêu chí `AI-07`. Dùng `rule` để kiểm thử tích hợp.

Hiện trạng dưới đây đối chiếu từ Backend `3640c33`, Web `89eabc4`, AI Service `b35f08b` và Infra `df08561`. Đây là các mốc mã đã đọc. Biên bản nghiệm thu ghi mốc của ứng viên thực chạy.

| Nhóm | Quyết định phạm vi | Hiện trạng tại mốc đối chiếu |
| --- | --- | --- |
| Identity | MVP | Backend và Web có đăng ký, đăng nhập, hồ sơ hiện tại và quản lý phiên ở giao diện |
| Ticketing | MVP | Backend và Web có các luồng chính. Cần nghiệm thu phân công, quyền theo trạng thái và tệp trên môi trường demo |
| Phân loại AI và duyệt gợi ý | Nghiệm thu cùng Identity và Ticketing theo AI-02 | Có hợp đồng phân loại v1, adapter Backend và provider `rule`/`noop`. Còn thiếu mô hình phân loại học máy và luồng từ phiếu đã lưu đến người duyệt, ghi kết quả và audit |
| Knowledge | Cần xem xét riêng | Đã có API, lưu trữ bài viết và giao diện đọc, quản trị theo quyền |
| Chuẩn bị chỉ mục Knowledge | Mốc tích hợp riêng, chờ xác định thời điểm theo AI-09 | AI Service có endpoint chuẩn bị khối và vector. Backend chưa nối luồng tiêu thụ |
| Truy hồi ngữ nghĩa và RAG | Giai đoạn sau | Chưa có luồng truy hồi đầu cuối |
| SLA, thông báo, phân tích và quản trị đầy đủ | Giai đoạn sau | Route quản trị trên Web đang hiển thị trang chưa hỗ trợ |

## Yêu cầu và ca sử dụng

| Ca sử dụng | Người thực hiện | Luồng thành công | Tiêu chí đề xuất để nghiệm thu |
| --- | --- | --- | --- |
| UC-01–03 · Tạo tài khoản, đăng nhập, khôi phục phiên | Khách và người đã đăng nhập | Đăng ký cấp `Requester`. Đăng nhập cấp JWT, Web lấy hồ sơ qua `/api/auth/me` | Thử tự gán quyền cao, đăng nhập sai, token hết hạn và truy cập route staff bằng tài khoản Requester |
| UC-04 · Chọn người xử lý | Agent trong phạm vi xử lý, Admin | Web dùng danh bạ mặc định lọc Agent. API hiện nhận người có vai trò Agent hoặc Admin | Kiểm gán từ danh bạ, ca Admin được gán và ca người nhận thiếu vai trò. Kiểm phạm vi của người gọi riêng |
| UC-05–07 · Tạo, liệt kê và xem chi tiết phiếu | Requester, Agent, Admin | Tạo phiếu ở `Submitted`. Danh sách cá nhân lọc theo người đăng nhập. Chi tiết tuân theo phạm vi đọc | Replay cùng khóa và dữ liệu không nhân đôi phiếu. Đổi dữ liệu cùng khóa trả `409`. Requester khác nhận `404` khi đọc phiếu ngoài phạm vi |
| UC-08 · Sửa phiếu mới | Chủ phiếu, Admin | Cập nhật trường được phép khi phiếu còn `Submitted` | API dùng revision hiện tại. Xác nhận màn hình sửa trước khi đưa vào kịch bản Web |
| UC-09–12 · Hàng đợi và vòng đời phiếu | Agent, Admin hoặc chủ phiếu tùy thao tác | Lọc hàng đợi, phân công, nhận, giải quyết, mở lại, đóng hoặc hủy theo trạng thái | Kiểm tra cả quyền, trạng thái và revision. Gửi hai lệnh cùng revision để xác nhận chỉ một thay đổi thành công |
| UC-13–15 · Bình luận, ghi chú và lịch sử | Người có quyền truy cập phiếu | Bình luận công khai hiển thị trong phạm vi đọc. Ghi chú nội bộ dành cho staff | Dùng token Requester gọi thẳng API để xác nhận không thể ghi hoặc đọc ghi chú nội bộ |
| UC-16 · Đính kèm và tải xuống | Người có quyền truy cập phiếu | Xin quyền tải lên, gửi tệp tới storage, xác nhận với backend rồi tải lại danh sách | Kiểm tra đúng quyền, tệp chỉ hiện sau xác nhận, xác nhận lặp và từ chối truy cập tệp ngoài phạm vi |
| AI-02 · Phân loại có người duyệt | Nhân viên có quyền theo chính sách của phiếu | Backend lưu phiếu, nhận gợi ý từ mô hình học máy cục bộ và cho người có quyền chấp nhận, sửa hoặc từ chối. Backend áp dụng quyết định, tính Priority khi có đủ Impact và Urgency, đồng thời ghi audit | Xác nhận người có quyền duyệt được, kết quả bị từ chối giữ nguyên dữ liệu nghiệp vụ và audit phản ánh quyết định. Khi AI lỗi, quá thời hạn hoặc trả mảng gợi ý rỗng, luồng xử lý thủ công vẫn tiếp tục |

Luồng AI trong bảng là tiêu chí cần kiểm chứng cho ứng viên. Quyền xem và thời điểm gọi gợi ý còn chờ `AI-01` và `AI-03`. Cách biểu diễn triage còn chờ `DEC-09`. Phiếu `SEC` qua phân loại thủ công.

```mermaid
flowchart TD
    Create["Tạo phiếu"] --> Submitted["Submitted"]
    Submitted -->|"Phân công"| Assigned["Assigned"]
    Assigned -->|"Hủy phân công"| Submitted
    Submitted -->|"Nhận xử lý"| Progress["InProgress"]
    Assigned -->|"Nhận xử lý"| Progress
    Progress -->|"Giải quyết"| Resolved["Resolved"]
    Resolved -->|"Mở lại"| Progress
    Resolved -->|"Đóng"| Closed["Closed"]
    Submitted -->|"Hủy"| Cancelled["Cancelled"]
```

Sơ đồ giữ các chuyển trạng thái chính từ bản chụp 05/11/2026 ở Backend `bf38ef9`. Khi chọn ứng viên nghiệm thu, đối chiếu quyền và lệnh chuyển trạng thái ở mốc ứng viên. Theo `DEC-05`, chính sách đã chốt là chặn phân công lại khi phiếu ở `Resolved` và không tự đóng trong MVP. Tại mốc rà, mã vẫn cho phân công lại khi `Resolved`. [Mô hình Ticket tại bản chụp](https://github.com/supportflow-ai/ai-it-service-desk/blob/bf38ef903f46f6ea21f80da44c11d437391a9efb/src/backend/ServiceDesk.Domain/Ticketing/Ticket.cs) · [Mã trạng thái tại bản chụp](https://github.com/supportflow-ai/ai-it-service-desk/blob/bf38ef903f46f6ea21f80da44c11d437391a9efb/src/backend/ServiceDesk.Domain/Ticketing/TicketStatus.cs)

## Ghi nhận nghiệm thu

Ghi kết quả Identity, Ticketing và AI trên cùng cấu hình ứng viên. Biên bản `DEC-08` cần môi trường, SHA hoặc digest của từng thành phần, kết quả từng ca, liên kết tới bằng chứng, ngày nghiệm thu và người ký. Các mục dưới đây là yêu cầu bằng chứng.

| Lớp | Bằng chứng cần có |
| --- | --- |
| Hợp đồng | Snapshot Web đối chiếu với đúng SHA backend, có kiểm tra schema và phản hồi thực tế cho những luồng tích hợp |
| Phân quyền và tính đồng thời | Kiểm thử trực tiếp với ba vai trò, hai Requester khác nhau và hai yêu cầu ghi cạnh tranh trên PostgreSQL |
| Tệp đính kèm | Kiểm thử từ trình duyệt qua storage thật, gồm lỗi confirm, thử lại confirm và quyền tải xuống |
| Demo | Chạy hành trình đăng ký hoặc đăng nhập, tạo phiếu, phân công, trao đổi và hoàn tất trên cùng môi trường. Ghi SHA, cấu hình và kết quả từng luồng |
| Phân loại AI | Ghim phiên bản model, tập đánh giá và kết quả theo tiêu chí `AI-07`. Ghi kết quả từ phiếu đã lưu đến người có quyền duyệt, cập nhật Priority và audit. Lưu kết quả ca thiếu quyền, từ chối gợi ý và xử lý thủ công khi AI không trả gợi ý dùng được |
| Vận hành ứng viên | Xác minh role DB của migration và API/Worker. Nếu nâng qua B1-PR3, ghi kết quả kiểm dữ liệu thiếu đội trước khi bật phạm vi mới. Diễn tập phục hồi database và object cùng điểm dữ liệu. [Kiểm trước khi bật ứng viên](../release-and-storage.md#kiểm-trước-khi-bật-ứng-viên) |

**Trạng thái biên bản:** chờ chạy ứng viên, ngày nghiệm thu và người ký.

Web cần phân biệt đang tải, rỗng, lỗi phiên, thiếu quyền và lỗi kết nối. Với `409`, giữ dữ liệu đã nhập và cho tải lại revision. Nếu tệp đã lên storage nhưng confirm lỗi, cho xác nhận lại grant thay vì gửi lại tệp. Khi xét mở Knowledge, cập nhật quyết định phạm vi và ghi rõ hành vi của các API Knowledge trong môi trường demo.

## Phạm vi đọc đã chốt

Theo `DEC-02`, phạm vi xử lý của Agent gồm phiếu thuộc nhóm hỗ trợ đang hoạt động mà mình là thành viên hoặc phiếu được phân công trực tiếp. Chủ phiếu giữ quyền công khai trên phiếu mình tạo, kể cả khi có vai trò Agent. Admin đọc toàn hệ thống. Các quyền theo từng thao tác và mốc áp dụng nằm trong [đối chiếu API và quyền](api-and-access.md) và [ADR-016](https://github.com/supportflow-ai/ai-it-service-desk/blob/main/docs/adr/ADR-016-support-team-routing-and-agent-scope.md).

## Quyết định còn mở

| Chủ đề | Điểm cần chốt |
| --- | --- |
| Trạng thái và mở lại | Chốt Draft/Submit, các trạng thái chờ, thời hạn mở lại và cách xử lý người phụ trách, lý do và lịch sử khi mở lại |
| Tệp đính kèm | Chốt thời hạn và yêu cầu thu hồi URL đã cấp, hạn mức grant đang chờ, quét tệp, lưu giữ và xóa |
| Phân loại AI | Chốt quyền hiển thị, thời điểm gọi, cách biểu diễn triage, mô hình và tiêu chí đánh giá theo `AI-01`, `AI-03`, `DEC-09` và `AI-07` |
| Knowledge | Quyết định phạm vi sản phẩm và cách xử lý các endpoint đã có trong bản demo |
| Biên bản nghiệm thu | QA ghi kết quả cùng ID ứng viên. Chốt người có thẩm quyền ký và ghi ngày, chữ ký trên biên bản theo `DEC-08` |

Ghi quyết định, người duyệt và tác động trong nguồn nghiệp vụ ở kho sở hữu. [Bảng quyết định backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/main/docs/architecture/pending-business-decisions.md)
