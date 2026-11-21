# Đối chiếu API và quyền truy cập

[Tài liệu chung](README.md) · [Phạm vi MVP](mvp.md)

## Quyền hiện hành

Đối chiếu ngày 21/11/2026 tại Backend `dev@3640c33` và Web `dev@89eabc4`.

| Luồng | Được gọi API | Có route trên Web |
| --- | --- | --- |
| Tạo phiếu | `POST /api/tickets` nhận Requester, Agent và Admin | `/tickets/new` hiện chỉ mở cho Requester |
| Đọc và xử lý phiếu | Admin có phạm vi toàn hệ thống. Agent theo đội đang hoạt động mà mình là thành viên hoặc theo phân công trực tiếp. Chủ phiếu có quyền trên phần công khai, kể cả khi giữ vai trò Agent | Hàng đợi và trang xử lý dành cho Agent và Admin. Chi tiết phiếu, timeline và ghi chú tuân theo quyền do Backend kiểm |
| Phân công | Người gọi là Agent trong phạm vi xử lý hoặc Admin. API nhận người có vai trò Agent hoặc Admin. Membership đội đích còn thuộc thiết kế chuyển đội | Danh bạ chọn người mặc định lọc Agent. Admin có thể tự gán khi thỏa điều kiện của Web |
| Đọc Kho tri thức | Cả ba vai trò đọc bài đã xuất bản. Agent có thêm bài do mình viết. Admin đọc mọi bài | `/knowledge` và `/knowledge/:id` hiển thị bài đã xuất bản cho người đăng nhập |
| Soạn và xuất bản bài | Agent hoặc Admin tạo bản nháp. Agent là tác giả hoặc Admin sửa bản nháp, xuất bản và lưu trữ theo trạng thái và revision | Nhánh `/knowledge/manage` dành cho Agent và Admin |

Phiếu ngoài phạm vi thao tác trả `404`. Phiếu mới vào `MANUAL_TRIAGE`. Agent trực cần được cấp thành viên hàng đợi để thấy phiếu mới chưa gán. Luồng xác nhận đội nhận, chuyển đội và điều phối Lead còn chờ triển khai.

Trong bộ checkout liên kho, xem [ma trận quyền Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/architecture/rbac-permission-matrix.md) và [phương án SupportTeam](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/adr/ADR-016-support-team-routing-and-agent-scope.md#phương-án-supportteam-đã-chốt). Các tài liệu trên GitHub theo mốc hợp nhất của [kho Backend](https://github.com/supportflow-ai/ai-it-service-desk/tree/main/docs).

## Bản chụp ngày 05/11/2026

Các bảng trong bản chụp dùng Backend `main@bf38ef9` và Web `main@ade7af4`. Các giá trị về phạm vi nhân viên giữ theo thời điểm đó. Backend sở hữu hợp đồng HTTP và chính sách truy cập. [OpenAPI tại bản chụp](https://github.com/supportflow-ai/ai-it-service-desk/blob/bf38ef903f46f6ea21f80da44c11d437391a9efb/contracts/backend/openapi-baseline.json) · [Điểm vào Ticketing tại bản chụp](https://github.com/supportflow-ai/ai-it-service-desk/blob/bf38ef903f46f6ea21f80da44c11d437391a9efb/src/backend/ServiceDesk.Api/Endpoints/TicketEndpoints.cs)

Hàng `assign` trong bản chụp mô tả người nhận là Agent. Đối chiếu lại cho thấy `AgentDirectory` tại `bf38ef9` đã chấp nhận cả Agent và Admin. [Mã tại bản chụp](https://github.com/supportflow-ai/ai-it-service-desk/blob/bf38ef903f46f6ea21f80da44c11d437391a9efb/src/backend/ServiceDesk.Infrastructure/Ticketing/AgentDirectory.cs) · [Quyền hiện hành](#quyền-hiện-hành)

## API và quyền theo thao tác

Các đường dẫn trong bảng dùng tiền tố `/api`. Staff gồm Agent và Admin. Backend kết hợp vai trò với phạm vi dữ liệu, chủ sở hữu, trạng thái và revision. Web phản ánh các điều kiện để hiển thị thao tác.

| Phương thức và đường dẫn | Người gọi | Ràng buộc chính |
| --- | --- | --- |
| `POST /auth/register`, `POST /auth/login` | Khách hoặc người đã đăng nhập | Đăng ký `201`, đăng nhập `200`. Đăng ký cấp `Requester` |
| `GET /auth/me` | Đã xác thực | Lấy hồ sơ của chính người gọi |
| `GET /users?role=Agent` | Staff | Mặc định lọc Agent, có thể yêu cầu Admin. Phản hồi thực tế gồm `userId`, `fullName` |
| `POST /tickets`, `GET /tickets/me` | Requester, Agent, Admin | Tạo và liệt kê theo người gọi. Tạo `201` có `Location`. `Idempotency-Key` tùy chọn trên thao tác tạo |
| `GET /tickets/{id}` | Requester xem phiếu của mình, staff xem toàn hệ thống | Phiếu ngoài phạm vi đọc hoặc thiếu trả `404` |
| `GET /tickets/queue` | Staff | Phân trang và lọc theo tham số OpenAPI. Backend có `priority` và `sortByPriority` |
| `POST /tickets/{id}/update` | Chủ phiếu hoặc Admin | Chỉ khi `Submitted`. `expectedRevision` nằm trong body |
| `POST /tickets/{id}/assign` | Staff | Người nhận có vai trò Agent. `expectedRevision` nằm trong body |
| `POST /tickets/{id}/unassign` | Staff | Chỉ khi `Assigned` và có người nhận. `expectedRevision` nằm trong query |
| `POST /tickets/{id}/claim`, `POST /tickets/{id}/resolve` | Staff | Claim từ `Submitted` hoặc `Assigned`. Nếu đã phân cho Agent khác, Admin có ngoại lệ. Resolve từ `InProgress`. Revision nằm trong query |
| `POST /tickets/{id}/reopen`, `POST /tickets/{id}/close`, `POST /tickets/{id}/cancel` | Chủ phiếu hoặc Admin | Mở lại hoặc đóng từ `Resolved`, hủy từ `Submitted`. Revision nằm trong query |
| `POST /tickets/{id}/comments`, `POST /tickets/{id}/internal-notes`, `GET /tickets/{id}/timeline` | Bình luận và đọc theo quyền phiếu. Ghi chú chỉ cho staff | Backend lọc ghi chú nội bộ khi Requester đọc timeline |
| `POST /tickets/{id}/attachments/upload-url`, `POST /tickets/{id}/attachments/confirm` | Theo quyền phiếu và grant | Upload theo chỉ dẫn từ API. Grant gắn người gọi, phiếu và metadata. Backend kiểm tra object khi confirm |
| `GET /tickets/{id}/attachments`, `GET /tickets/{id}/attachments/download-url` | Theo quyền phiếu và tệp | Backend cấp URL tải xuống cho tệp đã có metadata hợp lệ |

Revision dương là điều kiện của các lệnh cập nhật, phân công và chuyển trạng thái ở backend hiện tại. Revision cũ trả `409`. Một số tham số và thuộc tính OpenAPI vẫn thể hiện tùy chọn. `TicketStatus` dùng số nguyên, trong đó phiếu mới là `Submitted (1)`. Phản hồi lỗi nghiệp vụ dùng `{ "error": "..." }` theo bộ lọc hiện hành. Đọc tài nguyên ngoài phạm vi thường nhận `404`. Tệp có key ngoài tiền tố của một phiếu đã đọc được trả `403`. [Bộ lọc lỗi](https://github.com/supportflow-ai/ai-it-service-desk/blob/bf38ef903f46f6ea21f80da44c11d437391a9efb/src/backend/ServiceDesk.Api/Endpoints/LegacyErrorFilter.cs) · [Quyền tải tệp](https://github.com/supportflow-ai/ai-it-service-desk/blob/bf38ef903f46f6ea21f80da44c11d437391a9efb/src/backend/ServiceDesk.Application/Ticketing/GetAttachmentDownloadUrl/GetAttachmentDownloadUrlUseCase.cs)

## Kiểm tra phối hợp trước demo

| Chủ đề | Bằng chứng tại các mốc đã ghim | Tác động và trạng thái |
| --- | --- | --- |
| Danh bạ Agent | Backend trả `userId` và `fullName`. Web đọc hai trường này, với `fullName` có thể rỗng | Thử phân công với danh bạ có kỹ thuật viên từ backend thật. [Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/bf38ef903f46f6ea21f80da44c11d437391a9efb/src/backend/ServiceDesk.Api/Endpoints/AuthEndpoints.cs) · [Web](https://github.com/supportflow-ai/ai-it-service-desk-web/blob/ade7af4e1b88e7834c8d9b225f68eb7ebd75f9fe/src/features/tickets/api/ticketContract.ts) |
| Nhận xử lý và hủy phân công | Web hiển thị nhận phiếu cho Agent và Admin theo trạng thái và người phụ trách. Web chỉ hiển thị hủy phân công ở trạng thái `Assigned` | Nghiệm thu quyền cho Agent được giao, Agent khác và Admin. [Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/bf38ef903f46f6ea21f80da44c11d437391a9efb/src/backend/ServiceDesk.Application/Ticketing/ClaimTicket/ClaimTicketUseCase.cs) · [Web](https://github.com/supportflow-ai/ai-it-service-desk-web/blob/ade7af4e1b88e7834c8d9b225f68eb7ebd75f9fe/src/features/tickets/model/ticketPermissions.ts) |
| Ưu tiên trong hàng đợi | Backend và Web hỗ trợ lọc và sắp xếp theo ưu tiên | Thử bộ lọc với các phiếu có mức ưu tiên khác nhau. [Web](https://github.com/supportflow-ai/ai-it-service-desk-web/blob/ade7af4e1b88e7834c8d9b225f68eb7ebd75f9fe/src/features/tickets/components/AgentQueueToolbar.tsx) |
| Snapshot OpenAPI của Web | Snapshot ghim Backend `dev@febb4d7` và khớp từng byte với OpenAPI của Backend `main@bf38ef9` | Khi phát hành chung, kiểm thêm với đúng bản Backend dùng để chạy demo. [Nguồn snapshot](https://github.com/supportflow-ai/ai-it-service-desk-web/blob/ade7af4e1b88e7834c8d9b225f68eb7ebd75f9fe/tests/contracts/backend-source.json) |
| Hợp đồng revision | Use case bắt buộc revision dương ở các lệnh trên. Một số khai báo trong OpenAPI còn cho phép bỏ qua | Client sinh tự động có thể gửi request bị backend từ chối. [OpenAPI](https://github.com/supportflow-ai/ai-it-service-desk/blob/bf38ef903f46f6ea21f80da44c11d437391a9efb/contracts/backend/openapi-baseline.json) |

## Cập nhật sau bản chụp (13/11/2026)

Các bảng ở trên mô tả mốc 05/11/2026. Những thay đổi sau đó ở backend, đối chiếu với `dev@07ce07a`:

- **Phạm vi xử lý của Agent** theo B1-PR3 (Backend #64) là phiếu thuộc nhóm đang hoạt động mà mình là thành viên hoặc phiếu được phân công trực tiếp. Trang [quyền hiện hành](#quyền-hiện-hành) bổ sung quyền công khai của chủ phiếu và điều kiện của người nhận phân công. Phiếu ngoài phạm vi từng thao tác trả `404`. Admin đọc toàn hệ thống. Vì vậy cụm "staff xem toàn hệ thống" và hàng đợi "mọi phiếu" trong các bảng trên chỉ đúng với Admin ở mốc hiện tại. Chưa có API quản trị nhóm hỗ trợ.
- **Tệp đính kèm** (backend #65): hạn mức tệp theo phiếu và xử lý lock timeout khi xác nhận; `POST /tickets/{id}/attachments/confirm` đổi chi tiết phản hồi trong OpenAPI.
- **Endpoint ngoài bảng MVP:** `POST /auth/refresh`, `/auth/revoke`, `/auth/change-password`, `/auth/forgot-password`, `/auth/reset-password`, `GET /departments`, `PUT /users/{id}/roles` và nhóm `/knowledge/articles` (nháp, xuất bản, lưu trữ, chi tiết, tìm kiếm) đã có ở backend. Đường dẫn đầy đủ nằm trong [OpenAPI backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/main/contracts/backend/openapi-baseline.json).

Snapshot OpenAPI của web chưa theo kịp các thay đổi này; xem mục "Lệch còn mở" ở [tài liệu chung](README.md#rà-soát-lại-ngày-13112026).

## Giao tiếp Backend–AI

Backend công bố [hợp đồng phân loại v1](https://github.com/supportflow-ai/ai-it-service-desk/blob/bf38ef903f46f6ea21f80da44c11d437391a9efb/contracts/ai/v1/openapi.yaml). Hai bản hợp đồng ở Backend và AI Service khớp từng byte tại mốc rà soát. `POST /v1/ticket-classifications` dùng Bearer riêng giữa các dịch vụ. Backend tính `inputHash`. AI Service kiểm tra định dạng và trả lại nguyên giá trị cùng `requestId`, `ticketId`, `ticketRevision`. Phản hồi chỉ gồm gợi ý phân loại theo hợp đồng. Quyền thay đổi ticket thuộc backend. [Bản ghim AI](https://github.com/supportflow-ai/ai-service/blob/7c0910298c35150cb28ed2a71605b8c4e03a3938/contract.lock.json) · [Căn chỉnh backend–AI](https://github.com/supportflow-ai/ai-service/blob/7c0910298c35150cb28ed2a71605b8c4e03a3938/docs/backend-alignment.md)
