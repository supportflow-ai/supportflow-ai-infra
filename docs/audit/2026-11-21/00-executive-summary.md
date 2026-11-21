# 00 · Tổng hợp kiểm toán SupportFlow AI

> **Cập nhật phạm vi ngày 21/11/2026.** Phần kiểm toán dưới đây ghi mốc nguồn và phạm vi trước khi đồng bộ `AI-02`. Kế hoạch hiện hành đưa Identity, Ticketing và phân loại AI có người duyệt vào cùng một ứng viên. Các cổng an toàn trước phát hành và kết quả đối soát gốc giữ nguyên. [Điều chỉnh lộ trình AI-02](05-upgrade-roadmap.md#thứ-tự-áp-dụng-sau-ai-02) · [Tiêu chí MVP](../../project/mvp.md)

**Phán quyết.** Chọn phương án A, nâng cấp dần trên modular monolith ASP.NET Core và PostgreSQL. Ưu tiên đóng hai lỗi bảo mật High đã xác nhận về hiệu lực quyền và đổi phiên trên Web. Cùng lúc, xác minh bốn giả thuyết High ở ingress, phân vùng rate limit, khóa triển khai và khả năng phục hồi DB. Khi chuẩn bị cho người dùng thật, coi P0 là cổng quyết định phát hành. Tiếp nối P1 bằng việc chốt quy tắc gán phiếu Resolved và bổ sung đường cấp quyền Triage có audit.

## Phạm vi và bằng chứng

Phiên **NEW ngày 21/11/2026** đọc bốn repo tại backend `3640c33`, Web `89eabc4`, AI `b35f08b` và infra `df08561`. Web đã có thay đổi cục bộ ở `.gitignore` trước kiểm toán. Từ tài liệu dự án, baseline là **MVP hỗ trợ IT nội bộ một tổ chức**, với Identity và Ticketing trong phạm vi nghiệm thu. Quy mô 12 tháng, ngân sách, SLO/SLA và năng lực đội chưa được cung cấp. Lộ trình giả định 2–3 người và một staging, kèm mốc tải thử đề xuất 100 người dùng đồng thời và 20 req/s API.

Đã đọc 26 tệp migration/model snapshot, 14 tệp runtime model EF, các lớp xác thực/phân quyền nhận diện được, 44 route backend và 5 route FastAPI. Đọc 37 tệp cấu hình runtime/CI và 6 script vận hành/smoke theo phạm vi ở 01. Lấy mẫu 13/20 trang Web và truy sâu 5 luồng. Đối chiếu tài liệu chính thức của Jira Service Management Cloud, Freshservice và ManageEngine ServiceDesk Plus Cloud để đặt chuẩn cho hàng đợi, quyền, audit và SLA. Giữ CMDB, billing đa tenant và bot tự xử lý sau các ngưỡng ở lộ trình.

## Quyết định theo nhóm rủi ro

| Ưu tiên | Kết luận và điều kiện đóng |
|---|---|
| P0 · Bảo mật đã xác nhận | **SEC-01** token access giữ quyền cũ sau thu hồi và **SEC-02** refresh/replay của phiên cũ có thể giao thoa khi đổi tài khoản trên cùng trình duyệt. Đóng khi tái kiểm quyền qua hai API và bộ test đổi tài khoản đạt, với 0 mutation gửi dưới actor sai. |
| P0 · Xác minh tại đích phát hành | **SEC-04/05/08** cần bằng chứng TLS, trusted proxy/quota giữa hai API và xác nhận khóa thật độc lập với mẫu. **REL-02** cần restore staging có digest, mốc migration, RTO/RPO và đối soát object. |
| P1 · Bất biến và vận hành Agent | **BIZ-01** Domain/UI cho phép phân công phiếu Resolved trái DEC-05. **BIZ-03** Agent trên môi trường dựng sạch cần được cấp thành viên Triage mới thấy phiếu mới. Giữ scope hiện có và thêm đường cấp/thu hồi có audit. |
| P1/P2 · Dữ liệu và độ tin cậy | Giữ giao dịch, khóa và replay đã có khi tạo phiếu. Mở rộng receipt cho bình luận/ghi chú, bảo vệ tệp trước công bố và kiểm đường khôi phục. Thực hiện R2 với khả năng đọc tệp cũ, đánh giá query và timeline bằng tải đại diện. |
| P3 · AI có điều kiện | Gắn việc áp dụng gợi ý với người duyệt và revision hiện hành. Bật qua pilot khi có DEC-09 và bộ đánh giá. Luồng xử lý thủ công vẫn phục vụ khi AI suy giảm. |

Tái cấu trúc sâu chỉ được mở lại khi có owner vận hành dự phòng và số liệu cho thấy tranh tài nguyên kéo dài, phát hành liên tục bị chặn bởi coupling triển khai, hoặc có yêu cầu cô lập dữ liệu cụ thể. Các cổng P0/P1 trong phương án A giúp kiểm chứng tính khả thi trước khi tăng số dịch vụ.

## Hồ sơ kiểm toán

1. [Mô hình hiện tại, ranh giới tin cậy và độ phủ](01-as-is-system.md)
2. [Kiểm toán nghiệp vụ và ma trận đối chiếu thị trường](02-business-gap.md)
3. [Mô hình đe dọa và kiểm toán 7 bề mặt](03-security-audit.md)
4. [Sáu nguyên nhân gốc và hai phương án kiến trúc](04-architecture-redesign.md)
5. [Lộ trình 4 phase, 20 đầu việc và 14 thẻ P0/P1](05-upgrade-roadmap.md)
6. [Sổ cái và vị trí bằng chứng](_findings-ledger.md)

## Cổng đối soát định lượng

Số liệu được tính bằng cách đọc sổ cái và các dòng công việc/hoãn trong 05. Mỗi phát hiện có một cách xử lý chính. Cả 20 task tạo thành đồ thị phụ thuộc không chu trình. Đã kiểm dấu kết thúc các giai đoạn, tiêu đề, vị trí dẫn nguồn trong ledger và độ dài đoạn bằng chứng.

| Nhóm phát hiện | Trong Ledger | Map vào FIX/FEAT Task | Map vào SPIKE xác minh | Hoãn (Non-Goals) | Độ lệch |
|---|---:|---:|---:|---:|---:|
| Critical [CONFIRMED] | 0 | 0 | 0 | 0 | 0 |
| Critical [HYPOTHESIS] | 0 | 0 | 0 | 0 | 0 |
| High [CONFIRMED] | 4 | 4 | 0 | 0 | 0 |
| High [HYPOTHESIS] | 4 | 0 | 4 | 0 | 0 |
| Medium / Low | 17 | 11 | 2 | 4 | 0 |
| Nguyên nhân gốc (`RC-xx`) | 6 | 6 | 0 | 0 | 0 |

**Danh sách Critical/High chưa được map đúng loại task:** `[]`. Tổng **25 phát hiện**. High đã xác nhận có FIX/FEAT, High giả thuyết có SPIKE. Cả sáu nguyên nhân gốc đã được map.

**Nghi vấn đã kiểm tra và bác bỏ.** Có **14 nhóm**, tính một lần cho idempotency tạo phiếu. Tám nhóm ở 03 gồm tự nâng vai trò khi đăng ký, thu hồi quyền Admin cuối theo đường gán vai trò, quyền đọc phiếu ngoài phạm vi, quyền ghi/đọc ghi chú nội bộ, tải tệp xuyên phiếu, dùng lại OTP đã tiêu thụ hoặc đoán online không bị giới hạn, HTML thô Knowledge chạy trực tiếp và gọi AI ẩn danh ở Production. Bốn nhóm ở 02 gồm ghi đè hoặc tách audit khỏi giao dịch tài nguyên, replay tạo phiếu, race đóng phiếu với bình luận và tranh quota tệp khi xác nhận đồng thời. Hai nhóm còn lại ở 04 là không có deadline ở adapter AI và hàng đợi Agent trả toàn bộ bảng. Các kết luận giữ phạm vi guard và đường gọi đã đọc.

**An toàn và giới hạn.** Chỉ tạo hoặc sửa tài liệu trong `docs/audit/2026-11-21/`. Đối chiếu Git cho thấy HEAD và trạng thái của bốn repo khớp baseline. Không chạy migration, ghi DB, cài package, chạy load test hoặc gửi yêu cầu kiểm thử vào mục tiêu. Đã che khóa mẫu và kiểm các giá trị credential mẫu để tránh trùng nguyên văn trong báo cáo. Audit dependency chưa có kết quả do DNS registry và thiếu `pip-audit`. SDK .NET báo cài chứng chỉ phát triển ở lần đầu khởi chạy CLI, nhưng kiểm tra chỉ đọc không tìm thấy chứng chỉ tương ứng trong các kho người dùng truy cập được. Trạng thái production, số đo hiệu năng, backup và triển khai qua edge vẫn cần evidence thực tế.

<!-- PHASE_COMPLETE -->
