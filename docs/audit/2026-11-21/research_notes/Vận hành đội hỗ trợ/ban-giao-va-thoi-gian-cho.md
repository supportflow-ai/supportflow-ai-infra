# Bàn giao giữa đội và đo thời gian chờ

Đối chiếu nguồn công khai ngày 21/11/2026.

## Chuyển đội thì ai tiếp nhận và người phụ trách cũ còn quyền gì?

### Takeaway

Bàn giao cần ghi lý do, điều chuyển quyền xử lý theo đích đến và cho đội nhận thấy các ticket đang chờ gán Agent. Xác định quyền xem theo từng quyền còn hiệu lực của người phụ trách cũ.

### Cited Findings

- **Boston University IS&T** yêu cầu chọn `Assignment group` mới và ghi lý do vào `Work Notes`. Nếu chưa biết đội đích, trả về IS&T Service Desk kèm ghi chú để định tuyến. `Assigned to` dùng để giao cho một người trong đội của mình. [Hướng dẫn vận hành của BU](https://www.bu.edu/tech/about/service/incident-management/managing-tickets/how-to-basics/updating/).
- **GitLab Support** dùng macro ghi tóm tắt, bỏ gán và đánh dấu `Need Handover` ở luồng bàn giao chuẩn. Agent nhận đọc tóm tắt, kiểm thời hạn phản hồi và xác nhận tiếp nhận theo luồng tương ứng. Luồng chuyển vùng khi đang chờ khách có thể giữ Agent cũ đến lúc khách phản hồi. [Sổ tay chuyển ticket của GitLab Support](https://handbook.gitlab.com/handbook/support/workflows/ticket-transfers/).
- **ServiceNow** ghi rõ trường `Assigned to` được xóa khi đổi `Assignment group` trên form Incident chuẩn. Với thao tác `Reassign` cụ thể trong Service Operations Workspace, khi người thao tác chính là Agent hiện tại và thuộc nhiều nhóm, trường được giữ nếu người đó thuộc nhóm đích, hoặc để trống nếu không thuộc. [Form Incident](https://www.servicenow.com/docs/r/it-service-management/incident-management/create-an-incident.html), [Service Operations Workspace](https://www.servicenow.com/docs/r/it-service-management/service-operations-workspace/work-on-incident-sow.html).

### Inferences

- **SupportFlow pilot.** Người có quyền xác nhận chuyển đội. Backend lưu nhóm đích, xóa hoặc đổi Agent không còn hợp lệ trong cùng giao dịch, ghi người chuyển, thời điểm, lý do, đội cũ/mới và Agent cũ/mới. Giữ Agent cũ khi họ vẫn hợp lệ ở đội đích và được xác nhận tiếp tục phụ trách. Đội chưa có Agent theo dõi ticket trong hàng chờ của đội. Trường hợp chưa xác định đội tiếp tục ở `MANUAL_TRIAGE`.
- **Nghiệm thu quyền.** Sau bàn giao, chạy với Agent cũ từng có quyền nhờ được gán và hiện không còn căn cứ truy cập. Xác minh ticket, danh sách, ghi chú nội bộ và truy cập tệp theo quyền Backend, cùng các thao tác thay đổi ticket. Kiểm riêng Agent cũ vẫn thuộc đội mới, Admin và requester theo quyền hiện hành. Trong code đã đọc, được giao trực tiếp và thành viên SupportTeam là hai nhánh cấp phạm vi đọc riêng. [TicketScopeQuery.cs](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Infrastructure/TicketScopeQuery.cs#L20), [GetTicketTimelineUseCase.cs](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Application/GetTicketTimeline/GetTicketTimelineUseCase.cs#L28).

### Gaps

Các hướng dẫn chuyển ticket công khai chưa xác nhận quyền xem, truy cập tệp hay ghi chú của Agent cũ trong từng triển khai. Cần kiểm thử trên cấu hình pilot SupportFlow.

## Đo chờ triage, chờ Agent và số lần chuyển đội như thế nào?

### Takeaway

Có tiền lệ vận hành cho đồng hồ gán Agent riêng. Có thể dùng lịch sử sự kiện để xác định ba chỉ số pilot với điểm bắt đầu và kết thúc rõ ràng.

### Cited Findings

- **University of Maryland DIT** công bố các SLE riêng cho Assignment, Response và Resolution. Assignment đo việc gán cho cá nhân, đặt lại đồng hồ khi thêm assignment group và tiếp tục chạy trong trạng thái chờ. [Mức phục vụ Help Desk của UMD](https://itsupport.umd.edu/itsupport/?id=kb_article_view&sysparm_article=KB0017717).
- **ServiceNow** mô tả theo dõi lịch sử nhóm để tính thời gian mỗi nhóm giữ công việc và cấu hình `Field value duration` cho `Assigned to`. Trường cần bật audit để cho kết quả đáng tin cậy. [Metrics](https://www.servicenow.com/docs/r/platform-administration/c_MetricDefinitionSupport.html), [Ví dụ cấu hình](https://www.servicenow.com/docs/r/platform-administration/create-metric.html).
- **Freshservice** hỗ trợ báo cáo thời gian theo Agent, nhóm và trạng thái, bằng giờ lịch hoặc giờ làm việc. Tài liệu phân biệt `Group Reassign Count` với `Agent Reassign Count` và thời gian phản hồi. [Time Spent Reports](https://support.freshservice.com/support/solutions/articles/50000000665-setting-up-time-spent-reports), [Analytics Glossary](https://support.freshservice.com/support/solutions/articles/50000004099-analytics-glossary).

### Inferences

| Số đo đề xuất | Quy ước tính trong pilot |
|---|---|
| Chờ triage ban đầu | Từ lúc lưu ticket đến lần đầu Backend ghi nhận đội chuyên môn đã được xác nhận. AI gợi ý và `MANUAL_TRIAGE` chưa kết thúc đồng hồ. Theo dõi riêng các lần quay lại triage. |
| Chờ đội gán Agent | Từ lúc xác nhận đội đến lần gán đầu tiên cho Agent hợp lệ của chính đội đó. Gán hoặc xác nhận giữ Agent trong cùng giao dịch cho kết quả 0. Nếu đổi đội trước khi gán, ghi kết quả chuyển khi chưa gán và mở kỳ mới khi đội tiếp theo được xác nhận. |
| Số lần chuyển đội | Sau lần xác nhận đội đầu tiên, đếm mỗi lần đội chuyên môn được xác nhận khác đội chuyên môn gần nhất. A → triage → B tính một lần đổi đội và một lượt quay lại triage. Đổi Agent trong cùng đội bỏ qua. |

Báo tuổi các trường hợp đang chờ tại mốc chốt số liệu và số trường hợp chuyển khi chưa gán riêng. Dùng cùng một đơn vị phút theo giờ lịch trong pilot. Ví dụ, tạo lúc 08:00, xác nhận Network lúc 08:12, gán Agent lúc 08:20 rồi chuyển Software lúc 08:45. Đến 09:00 Software chưa có Agent. Kết quả là 12 phút triage, 8 phút chờ Agent ở Network, đang chờ 15 phút ở Software và 1 lần đổi đội.

Ghi lý do chuyển để phân biệt sai Category, thiếu người trực và chênh lệch năng lực. Xem xét đưa Tier vào luật khi các ca lặp đã kiểm chứng cho thấy cấp độ kỹ thuật làm thay đổi đội hoặc Agent đủ điều kiện. Tắc nghẽn do thiếu người trực ưu tiên xử lý bằng lịch trực và người dự phòng.

### Gaps

Chưa tìm thấy bộ số liệu công khai dùng cùng định nghĩa cho cả ba chỉ số. Chỉ tiêu SLE của UMD là chuẩn vận hành tại đơn vị đó. Chuẩn thời gian và ngưỡng ra quyết định Tier của SupportFlow cần dữ liệu pilot.
