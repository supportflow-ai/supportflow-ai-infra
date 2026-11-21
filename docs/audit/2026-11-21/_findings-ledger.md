# Sổ cái phát hiện

Các vị trí dẫn đến mã nguồn tại snapshot mô tả ở 01. Mỗi ID đại diện cho đúng một phát hiện.

| ID | Phase | Severity | Epistemic Status | RootCause | Location (File::Symbol) | Tóm tắt 1 dòng |
|---|---:|---|---|---|---|---|
| DRIFT-01 | 1 | Medium | [CONFIRMED] | RC-03 | `ai-it-service-desk/src/backend/Platform/DependencyInjection.cs :: DependencyInjection.AddStorage` | ADR-017 chọn R2, runtime và cấu hình vẫn dùng MinIO. |
| DRIFT-02 | 1 | Medium | [CONFIRMED] | RC-04 | `supportflow-ai-infra/.github/workflows/ci.yml :: jobs.smoke` | Smoke theo SHA ghim hoặc mốc fixture, chưa xác nhận release liên kho đang kiểm. |
| DRIFT-03 | 1 | Medium | [CONFIRMED] | RC-05 | `supportflow-ai-infra/deploy/compose.system.yml :: services.api-1.environment` | Các biến KnowledgeIndex trên 6 block deployment chưa nối luồng lưu chỉ mục. |
| DRIFT-04 | 1 | Medium | [CONFIRMED] | RC-04 | `supportflow-ai-infra/deploy/compose.system.yml :: services.gateway` | Hai API cùng phụ thuộc một gateway, PostgreSQL và MinIO trong một stack Compose. |
| BIZ-01 | 2 | High | [CONFIRMED] | RC-02 | `ai-it-service-desk/src/backend/Modules/Ticketing/Domain/Ticket.cs :: Ticket.Assign` | Domain vẫn cho phân công phiếu đã Resolved, trái DEC-05. |
| BIZ-02 | 2 | Medium | [CONFIRMED] | RC-05 | `ai-it-service-desk/src/backend/Modules/Ticketing/Infrastructure/PostgresTicketTimelineStore.cs :: PostgresTicketTimelineStore.AddAsync` | Retry bình luận hoặc ghi chú sau khi mất phản hồi có thể tạo bản sao. |
| BIZ-03 | 2 | High | [CONFIRMED] | RC-02 | `ai-it-service-desk/src/backend/Modules/Ticketing/Infrastructure/TicketScopeQuery.cs :: TicketScopeQuery.Apply` | Fresh install chưa có đường cấp thành viên triage qua sản phẩm, Agent mới không thấy phiếu mới theo mặc định. |
| BIZ-04 | 2 | Medium | [CONFIRMED] | RC-02 | `ai-it-service-desk/src/backend/Modules/Ticketing/Domain/Ticket.cs :: Ticket.Resolve` | Chưa có mốc và audit có cấu trúc cho SLA phản hồi/xử lý. |
| BIZ-05 | 2 | Medium | [CONFIRMED] | RC-05 | `ai-it-service-desk-web/src/features/ai-assistance/components/WorkspaceTriagePanel.tsx :: WorkspaceTriagePanel` | Chưa có luồng quyết định của người duyệt theo phiên bản gợi ý. |
| SEC-01 | 3 | High | [CONFIRMED] | RC-01 | `ai-it-service-desk/src/backend/Modules/Identity/IdentityModule.cs :: IdentityModule.AddIdentityAuthentication` | JWT access giữ hiệu lực sau thay đổi quyền, mật khẩu hoặc thu hồi phiên. |
| SEC-02 | 3 | High | [CONFIRMED] | RC-01 | `ai-it-service-desk-web/src/shared/api/apiClient.ts :: response interceptor` | Hoàn tất refresh/replay của phiên cũ có thể can thiệp phiên mới. |
| SEC-03 | 3 | Medium | [CONFIRMED] | RC-03 | `ai-it-service-desk/src/backend/Modules/Ticketing/Application/ConfirmAttachmentUpload/ConfirmAttachmentUploadUseCase.cs :: ConfirmAttachmentUploadUseCase.VerifyObject` | Xác minh dựa trên metadata, chưa kiểm nội dung hoặc ép chế độ tải xuống. |
| SEC-04 | 3 | High | [HYPOTHESIS] | RC-04 | `supportflow-ai-infra/nginx/conf.d/default.conf :: server (web/API)` | TLS, bind và đường tin cậy upstream tại public edge chưa kiểm chứng. |
| SEC-05 | 3 | High | [HYPOTHESIS] | RC-04 | `ai-it-service-desk/src/backend/Modules/Identity/Presentation/AuthRateLimiting.cs :: AuthRateLimiting.IpPartition` | Chưa biết phân vùng IP/giới hạn ở hai replica và reverse proxy thực tế. |
| SEC-06 | 3 | Medium | [CONFIRMED] | RC-01 | `ai-it-service-desk/src/backend/Modules/Identity/Application/ForgotPassword/PasswordResetCodeIssuer.cs :: PasswordResetCodeIssuer.IssueAsync` | OTP không có secret riêng khi băm nên yếu nếu đã lộ snapshot DB. |
| SEC-07 | 3 | Medium | [BLIND_SPOT] | RC-04 | `ai-it-service-desk-web/.github/workflows/ci.yml :: jobs.frontend` | Chưa có kết quả đối chiếu advisory transitive và image trên artifact phát hành. |
| SEC-08 | 3 | High | [HYPOTHESIS] | RC-04 | `supportflow-ai-infra/deploy/example.env :: JWT_SECRET_KEY` | Khóa JWT mẫu vượt validator. Chưa biết bản triển khai có dùng giá trị mẫu. |
| SEC-09 | 3 | Medium | [CONFIRMED] | RC-01 | `ai-it-service-desk/src/backend/Modules/Identity/Infrastructure/IdentityAccountGateway.cs :: IdentityAccountGateway.CreateRequesterAsync` | Đăng ký đánh dấu email đã xác nhận mà chưa chứng minh quyền kiểm soát hộp thư. |
| ARCH-01 | 4 | Medium | [CONFIRMED] | RC-05 | `ai-it-service-desk/src/backend/Hosts/Worker/WorkerServices.cs :: WorkerServices.AddWorkerServices` | Đăng ký adapter phân loại chưa gắn với thao tác ticket hay tác vụ chạy nền. |
| PERF-01 | 4 | Medium | [CONFIRMED] | RC-06 | `ai-it-service-desk/src/backend/Modules/Ticketing/Infrastructure/PostgresTicketTimelineStore.cs :: PostgresTicketTimelineStore.GetForTicketAsync` | Một lần đọc timeline nạp toàn bộ nội dung được phép của phiếu. |
| PERF-02 | 4 | Medium | [HYPOTHESIS] | RC-06 | `ai-it-service-desk/src/backend/Modules/Ticketing/Infrastructure/PostgresTicketQueries.cs :: PostgresTicketQueries.GetAgentQueueAsync` | Count trong luồng request và trang sâu có thể vượt ngân sách đọc hàng đợi. |
| PERF-03 | 4 | Medium | [CONFIRMED] | RC-06 | `ai-it-service-desk/src/backend/Modules/Knowledge/Infrastructure/PostgresKnowledgeQueries.cs :: PostgresKnowledgeQueries.SearchPublishedAsync / SearchStaffAsync` | Tìm kiếm chứa từ trên hai cột văn bản và đếm kết quả ở cả hai đường đọc. |
| REL-01 | 4 | Medium | [CONFIRMED] | RC-05 | `ai-it-service-desk/src/backend/Modules/Identity/Application/ForgotPassword/ForgotPasswordUseCase.cs :: ForgotPasswordUseCase.ExecuteAsync` | Yêu cầu reset có thể mất hoặc lỗi gửi sau khi API đã xác nhận chung. |
| REL-02 | 4 | High | [HYPOTHESIS] | RC-04 | `supportflow-ai-infra/deploy/compose.release.yml :: services.postgres.volumes` | Chưa có bằng chứng đạt RTO/RPO khi mất PostgreSQL hoặc phải khôi phục sau release lỗi. |
| REL-03 | 4 | Medium | [CONFIRMED] | RC-03 | `ai-it-service-desk/src/backend/Modules/Ticketing/Application/ConfirmAttachmentUpload/ConfirmAttachmentUploadUseCase.cs :: ConfirmAttachmentUploadUseCase.ExecuteAsync` | Tệp đích có thể mồ côi khi trạng thái commit không xác định. |
