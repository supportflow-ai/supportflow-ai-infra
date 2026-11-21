# 01 · Mô hình hệ thống hiện tại

> **Mốc quyết định sau lần kiểm toán.** Phạm vi nghiệm thu hiện hành theo `AI-02` bao gồm phân loại AI có người duyệt cùng Identity và Ticketing. Các mô tả hành vi bên dưới giữ theo SHA đã đọc. [Phạm vi MVP](../../project/mvp.md) · [Điều chỉnh lộ trình](05-upgrade-roadmap.md#thứ-tự-áp-dụng-sau-ai-02)

## Phạm vi và giả định phiên

**NEW · 21/11/2026, Asia/Bangkok.** SupportFlow AI tiếp nhận và xử lý yêu cầu hỗ trợ IT nội bộ. Người gửi theo dõi phiếu, kỹ thuật viên xử lý theo quyền và nhóm hỗ trợ, quản trị viên kiểm soát vai trò. Kho tri thức đã có luồng đọc và biên soạn. AI có dịch vụ suy luận riêng để thử nghiệm phân loại và chuẩn bị chỉ mục bài viết.

| Đầu vào | Căn cứ được dùng |
|---|---|
| Mục đích, mô hình, mức trưởng thành | MVP nội bộ một tổ chức, chuẩn bị nghiệm thu Identity và Ticketing. Knowledge có mã nhưng phạm vi nghiệm thu tách riêng. AI, SLA và tự động hóa mở rộng nằm sau MVP. Căn cứ: `supportflow-ai-infra/docs/project/mvp.md` và `supportflow-ai-infra/docs/project/README.md`. Số tổ chức thực dùng và mốc go-live chưa được xác nhận. |
| Ưu tiên | Giả định ưu tiên nghiệm thu luồng cốt lõi, sau đó tăng độ tin cậy triển khai. |
| Công nghệ | React 19, Vite 6, Ant Design 5 → NGINX → ASP.NET Core/.NET 10; EF Core/Npgsql → PostgreSQL. Python ≥3.12/FastAPI cho AI. Docker Compose cho các profile. Giá trị trong manifest là ràng buộc khai báo, không xác nhận phiên bản container ngoài repo. |
| Mục tiêu 12 tháng và ràng buộc | Chưa có người dùng đồng thời, req/s, SLO, SLA, ngân sách, số dev, giới hạn downtime hoặc khối lượng dữ liệu được xác nhận. Các ngưỡng ở lộ trình là ngưỡng đánh giá đề xuất. |
| Đánh đổi đã ghi nhận | Module nghiệp vụ chung một API và một schema EF; AI tách riêng, luồng phiếu mặc định xử lý thủ công. ADR-017 đã chốt Cloudflare R2 ở mọi môi trường. Cấu hình đang kiểm toán vẫn dùng MinIO. |

Thư mục chung chứa bốn Git repo độc lập. Mốc kiểm toán là bảng dưới đây. Báo cáo nguồn của Graphify ngày 17/11/2026 có 7.880 node, dùng để định hướng trước khi kiểm lại tệp thật. `graphify.exe` bị Windows Application Control chặn và lệnh tương đương qua module Python đã đọc được graph hiện có.

| Repo | HEAD | Trạng thái ban đầu quan sát được |
|---|---|---|
| `ai-it-service-desk` | `3640c33` | Sạch |
| `ai-it-service-desk-web` | `89eabc4` | Có thay đổi sẵn ở `.gitignore` |
| `ai-service` | `b35f08b` | Sạch |
| `supportflow-ai-infra` | `df08561` | Sạch |

## Độ phủ kiểm toán

Tỷ lệ dùng bộ tiêu chí chọn tệp của từng hàng. Đọc bằng công cụ bao gồm nạp toàn văn và đối chiếu cấu trúc dành cho tệp lặp hoặc mã tự sinh. Kiểm thử và môi trường chạy nằm ngoài số đếm đọc tĩnh.

| Thành phần | Độ phủ | Tệp và tiêu chí |
|---|---:|---|
| PostgreSQL · DDL, migration, ràng buộc | 26/26 migration files, 9.425 dòng | Toàn bộ `ai-it-service-desk/src/backend/Platform/Persistence/Migrations/`. Rà `Up/Down` của 15 migration. Đối chiếu 10 `*.Designer.cs` và 1 snapshot theo bảng, index, FK, check. Thân designer cuối khớp snapshot sau chỉ thị `#pragma`. |
| EF runtime model | 14/14 | `Platform/Persistence/ApplicationDbContext.cs` và 13 `*Configuration.cs` trong `Modules/{Identity,Ticketing,Knowledge}/Infrastructure/Configurations/`. Đọc thêm `DatabaseMaintenance.cs` theo luồng công cụ Migrator. |
| AuthN/AuthZ | 100% lớp middleware, guard và policy nhận diện được trong mã | Backend: `Hosts/Api/{Program.cs,Authentication/HttpCurrentUser.cs}`, `BuildingBlocks/SharedKernel/Authorization/*.cs`, `AuthenticatedActor.cs`, `ICurrentUser.cs`, `Identity/{IdentityModule.cs,Presentation/*.cs,Infrastructure/Options/*.cs,Infrastructure/JwtTokenGenerator.cs}`, `Ticketing/Application/Authorization/*.cs`, `TicketCommandGuard.cs`, `TicketScopeQuery.cs`, `Knowledge/Application/Authorization/*.cs`. Trong 61 tệp C# dưới `Modules/Identity/`, đối chiếu trực tiếp DI, presentation, hạ tầng và use case bảo mật. DTO, port và domain được đối chiếu ở kiểu dữ liệu và caller. Web: 4 tệp router, `AuthProvider.tsx`, `permissions.ts`, `sessionStore.ts`, `authApi.ts`, `app/bootstrap.ts`, `shared/api/apiClient.ts`. AI: 11/11 tệp Python dưới `api/`, cùng `main.py`, `config.py`, `bootstrap.py`. |
| Entrypoint/routing · Backend | 14/14 tệp điểm vào và routing | `Hosts/{Api,Migrator,Worker}/Program.cs`, `WorkerServices.cs` và 10 `*Endpoints*.cs`. Kiểm kê 44 route khai báo trực tiếp, kể health. Swagger chỉ bật ở Development. |
| Entrypoint/routing · Web | 7/7 tệp khởi tạo và routing | `src/{main.tsx,App.tsx}`, `src/app/bootstrap.ts`, toàn bộ `src/app/router/` (4). Bảng route và guard đầy đủ, phần triển khai trang tính riêng. |
| Entrypoint/routing · AI | 5/5 tệp khởi tạo và router | `src/supportflow_ai/main.py` và 4 tệp trong `src/supportflow_ai/api/routes/`, gồm `__init__.py`. Có 5 route nghiệp vụ/health, kèm docs/OpenAPI tùy môi trường. Xem thêm `bootstrap.py` và adapters để xác định provider. |
| Hạ tầng/CI-CD | 37/37 tệp cấu hình và 6/6 script infra vận hành/smoke | Bộ 37 gồm 4 workflow GitHub Actions, 6 Dockerfile, 6 Compose kể tệp test, 4 cấu hình NGINX, 3 `.dockerignore`, 4 appsettings/launch, 8 env mẫu, lifecycle và `sources.lock.json`. 6 script tại `supportflow-ai-infra/scripts/` và `deploy/smoke/`. CI, Dockerfile và script được đọc theo tác dụng, gồm cô lập nguồn kiểm tra, cấu hình gateway, trình tự migration, digest và kiểm thử. |
| Use case backend | 36/36 định nghĩa use case, truy sâu 5 luồng trọng yếu | Toàn bộ `*UseCase.cs` trong `Modules/{Identity,Ticketing,Knowledge}/Application/` theo thứ tự 11, 19, 6. Ở các tệp hỗ trợ còn lại, chọn theo điểm qua quyền, truy cập store, ghi đồng thời và side-effect. Rà theo luồng các adapter PostgreSQL của Identity, Ticketing, Knowledge, lớp tích hợp MinIO và AI. |
| Web · triển khai màn hình | 13/20 trang, 65% | Chọn cả 4 trang Identity, cả 5 trang Ticketing, 4/6 trang Knowledge và đọc riêng lớp AI slot, API, hook và quyền của các luồng chính. Danh sách bên dưới. |
| Test, hợp đồng, tài liệu | Mẫu có chủ đích | Kiểm tra tồn tại và luồng phủ của smoke tại infra, kiểm thử route/Identity/Ticketing/Knowledge, cùng README bốn repo, ADR-017, phạm vi MVP, API/quyền và lệch môi trường. Không lấy pass CI từ việc đọc khai báo. |

**Mẫu trang Web** tính theo `ai-it-service-desk-web/src/`:

- Đã đọc `features/auth/pages/{AdminUsersPage,ForgotPasswordPage,LoginPage,RegisterPage}.tsx`, `features/tickets/pages/{AgentQueuePage,CreateTicketPage,TicketDetailPage,TicketListPage,TicketWorkspacePage}.tsx`, `features/knowledge/pages/{EditArticlePage,KnowledgeAdminPage,KnowledgeSearchPage,PublishedArticlePage}.tsx`.
- Ngoài mẫu `app/pages/{ForbiddenPage,HomePage,LandingPage,NotFoundPage,UnavailablePage}.tsx` và `features/knowledge/pages/{ArticleDetailPage,NewArticlePage}.tsx`. Các route tương ứng đã được kiểm kê.
- Theo luồng chọn thêm `features/tickets/api/ticketApi.ts`, `model/ticketPermissions.ts`, `hooks/{useCreateTicket,useTicketWrite,useAddComment,useAddInternalNote,useUploadNewTicketFiles}.ts`, `components/{TicketAssignmentPanel,TicketTimeline,TicketCommentComposer,TicketCommandPanel}.tsx` trong Ticketing, và `features/ai-assistance/components/WorkspaceTriagePanel.tsx`, `features/ai-assistance/hooks/useSuggestionDecision.ts`.

### Vùng mù của suy luận từ mã

| Vùng | Giới hạn xác nhận |
|---|---|
| Môi trường đã chạy | Thiếu inventory, digest đang chạy, biến môi trường triển khai, cấu hình TLS/DNS/LB bên ngoài repo, phân quyền DB thực, log, lịch sử restore và số liệu tải. Kiến trúc bên dưới là topology từ cấu hình, có phân biệt profile. |
| Dữ liệu lịch sử | Chưa lập hồ sơ số hàng theo trạng thái, cấp nhóm, grant cũ hay dữ liệu MinIO. Việc tồn tại enum, bảng hoặc bucket không chứng minh có dữ liệu đang dùng. |
| Dữ liệu được loại khỏi phạm vi | Build/cache/vendor, assets tĩnh, file khóa phụ thuộc lớn, credentials thật và artifact lịch sử. `sources.lock.json` được đọc vì quyết định phiên bản mỗi image được smoke. |
| Hành vi vận hành | Không chạy ứng dụng, migration, bộ kiểm thử tích hợp, cấu hình khởi tạo hay gọi hệ thống thật. Phát hiện hiệu năng là đánh giá cơ chế ở mức mã, chưa có đo tải. |

## Kiến trúc và ranh giới tin cậy

Sơ đồ cho `supportflow-ai-infra/deploy/compose.system.yml` và `deploy/compose.release.yml`. Cả hai dùng gateway chung và có hai container API trên cùng mạng. Nét đứt mô tả nhánh tùy cấu hình, bootstrap hoặc capability sẵn có nhưng luồng sản phẩm chưa gọi. TLS phía ngoài các listener HTTP không hiện diện trong Compose đã đọc.

```mermaid
flowchart LR
  subgraph P["Public · trình duyệt và cổng vào"]
    Visitor["Trình duyệt: khách hoặc người dùng"]
    Gateway["NGINX gateway · HTTP 80"]
    BlobEdge["NGINX listener 9000 · mặc định bind loopback"]
    Web["Web NGINX · phục vụ React SPA"]
  end
  subgraph A["Authenticated · danh tính JWT và phạm vi một tổ chức"]
    Guards["Role policy → chủ phiếu, người được gán, nhóm trực, tác giả"]
  end
  subgraph T["Tenant · không có ranh giới tenant riêng"]
    Scope["Một workspace · department và support team là phạm vi nghiệp vụ"]
  end
  subgraph I["Internal Service · mạng Compose"]
    Api["API-1 và API-2 · Identity, Ticketing, Knowledge, AIAssistance"]
    OtpQueue["Hàng đợi OTP trong mỗi tiến trình API"]
    Migrator["Migrator một lần · migrate rồi seed-roles"]
    Init["MinIO init một lần · bucket và lifecycle"]
    Worker["Worker host · không có job được đăng ký"]
    Ai["FastAPI :8000 · rule classifier, E5 tùy image/cấu hình"]
  end
  subgraph D["Data Store"]
    PG["Một PostgreSQL 17 · schema public / EF Core"]
    Minio["Một MinIO · object tạm và object đã xác nhận"]
  end
  subgraph E["External Third-Party"]
    Smtp["SMTP tùy cấu hình · Mailpit ở profile phụ trợ local"]
  end
  Visitor --> Gateway
  Gateway -->|"SPA"| Web
  Gateway -->|"/api và health"| Api
  Visitor -. "multipart POST hoặc GET đã ký qua storage origin đã cấu hình" .-> BlobEdge
  BlobEdge --> Minio
  Api --> Guards --> Scope --> PG
  Api -->|"cấp URL, xác nhận, ký tải xuống"| Minio
  Api --> OtpQueue
  OtpQueue -->|"lưu hash OTP"| PG
  OtpQueue -. "gửi OTP nếu có SMTP" .-> Smtp
  Migrator --> PG
  Migrator -. "khởi tạo trước API/Worker" .-> Api
  Migrator -.-> Worker
  Init --> Minio
  Api -. "adapter HTTP có sẵn, luồng phiếu chưa gọi" .-> Ai
```

| Profile | Điểm vào và khác biệt |
|---|---|
| Phụ trợ local | `supportflow-ai-infra/docker-compose.yml` chạy PostgreSQL, MinIO, khởi tạo bucket và Mailpit. Port phụ trợ mặc định bind loopback, Web/API được chạy riêng. |
| Smoke Compose | `supportflow-ai-infra/compose.yaml` + `compose.local.yaml`: 2 API, Migrator, Worker, Frontend, PostgreSQL, MinIO và NGINX. NGINX dùng `deploy/nginx/nginx.conf`, backend và frontend checkout ghim SHA. Profile này thiếu AI Service. |
| System / release | `deploy/compose.system.yml` build kho anh em. `deploy/compose.release.yml` nhận 5 image sản phẩm theo digest qua môi trường. Cả hai dùng `nginx/nginx.conf` và `nginx/conf.d/default.conf`, có AI Service nội bộ và listener lưu trữ. Chỉ PostgreSQL tham gia readiness API. |

### Bảng điểm vào và routing

| Bề mặt | Route và cưỡng chế theo mã |
|---|---|
| Backend · Identity / Directory, 11 | `/api/auth/{register,login,refresh,revoke,forgot-password,reset-password}` công khai với guard từng hành động. `change-password` và `me` cần danh tính. `GET /api/users` Agent/Admin, `PUT /api/users/{id}/roles` Admin, `GET /api/departments/` cần danh tính. |
| Backend · Ticketing, 19 | Gốc `/api/tickets`. CRUD/read gồm gốc, `me`, `queue`, `{id}`, `{id}/update`. Nhánh gán: `claim, assign, unassign`. Nhánh trạng thái: `resolve, reopen, close, cancel`. Trao đổi: `comments, internal-notes, timeline`. Tệp: `attachments`, `attachments/{upload-url,confirm,download-url}`. Vai trò ở endpoint và quyền tài nguyên ở use case/query có ý nghĩa độc lập. |
| Backend · Knowledge, 7 | Gốc `/api/knowledge/articles`. Đọc `GET /`, `GET /search`, `GET /{id}` cần đăng nhập theo policy. Tạo `POST /`, sửa `PUT /{id}/draft`, `POST /{id}/publish`, `POST /{id}/archive` cần Agent/Admin. Tác giả/Admin quyết định quyền trên bản ghi. |
| Backend · hệ thống, 7 | `GET /api`, `/health`, `/health/live`, `/health/ready`. `/api/diag/{protected,agent-only,admin-only}` theo mức vai trò. `Program.cs` khai báo pipeline forwarded headers → CORS → rate limit → JWT → authorization. |
| Web | Public `/` cho khách, `/login`, `/register`, `/forgot-password`. Người đăng nhập vào overview và nhóm phiếu `/requester-dashboard/tickets[/:id]`. Form `/tickets/new` chỉ dành Requester trên UI. `/agent-workspace` và nhánh chi tiết dành staff. Kho tri thức `/knowledge[/:id]`, vùng biên soạn `/knowledge/manage` và nhánh bài dành staff. `/admin-panel` dành Admin. `/403` và fallback `*` xử lý điều hướng. |
| FastAPI | Health `/health/{live,ready,embedding}`. Token riêng service-to-service cho `POST /v1/ticket-classifications` và `POST /v1/knowledge-indexes:prepare`. Cấu hình Production tắt docs/OpenAPI. Profile system/release chỉ mở AI trên mạng Docker. |

### Mô hình dữ liệu

| Sở hữu | Bảng và ràng buộc đáng kể |
|---|---|
| Identity | 7 bảng `AspNet*` do ASP.NET Identity quản lý, cộng `departments`, `otp_codes`, `refresh_tokens`. Email chuẩn hóa có index, tên người dùng chuẩn hóa có unique. OTP có cặp dữ liệu target/purpose và trạng thái dùng. Refresh token có index hash, user, family, và trigger tương thích writer cũ. |
| Ticketing | `tickets`, `ticket_idempotency`, `ticket_comments`, `ticket_attachments`, `attachment_upload_grants`, `support_teams`, `support_team_members`. Số phiếu unique sinh từ sequence qua `public.next_ticket_number()`. `xmin` giữ concurrency. Scope idempotency unique và có check expiry. Grant unique theo storage key, và unique link đến attachment. Chỉ mục lọc bảo đảm tối đa một hàng triage. FK nối team, grant–attachment và idempotency–ticket theo snapshot. |
| Knowledge | `articles`, `article_tags`, `article_versions`. `xmin` giữ concurrency bài. PK tag ghép article + name. Version có index (article, version number). Các quan hệ bài–tag/version xóa cascade theo mô hình. Không có schema vector, bảng chunk, job hoặc RAG trong migration đang đọc. |
| Ranh giới DB | 20 bảng trong snapshot, schema chung `public`. Quyền phiếu và bài ở API/application/query. Không thấy cột tenant, bộ lọc tenant hay RLS được tạo bởi migration. PostgreSQL image kèm pgvector chưa đủ để cấp cho sản phẩm khả năng lưu/chạy truy vấn vector. |

### Bất biến và bán kính ảnh hưởng

| Bất biến nghiệp vụ | Tài sản và trạng thái | Cưỡng chế quan sát được | Khi sai |
|---|---|---|---|
| I-01 Chỉ danh tính hợp lệ có phiên và quyền phù hợp với thao tác | Credential → phiên phát hành → refresh vòng đời family → thu hồi/hết hạn | API Identity JWT + role policy, use case và store khóa/rotate/revoke, UI phục hồi phiên. Xem `IdentityModule.cs :: AddIdentityAuthentication`, `RefreshAuthUseCase.cs :: ExecuteAsync`. | Thao tác sai danh tính có thể lan đến mọi tài nguyên mà vai trò đó đọc/ghi. |
| I-02 Phiếu và dữ liệu phụ chỉ hiển thị trong phạm vi được cấp | Phiếu của chủ, Agent được gán/nhóm hoạt động, Admin toàn hệ thống | `TicketPermissions.cs :: ReadScopeFor`, `TicketScopeQuery.cs :: Apply`, các use case dùng scope; timeline quyết định thêm cờ ghi chú nội bộ. Cưỡng chế tại API, application và query. | Ticket, trao đổi và thông tin tệp có thể lộ ngoài phạm vi actor. |
| I-03 Tạo một phiếu cho một lần gửi lại hợp lệ | Idempotency key → receipt theo requester/method/resource → hết hạn sau 10 phút | `PostgresTicketWriter.cs :: CreateAsync` giao dịch và advisory lock dùng chung replica, kiểm hash payload, unique index và expiry check. Chỉ có hiệu lực khi client gửi khóa trong cửa sổ. | Phiếu trùng, xử lý hai lần, số liệu méo. |
| I-04 Chuyển trạng thái phiếu theo quyền, revision và quy tắc nghiệp vụ | Submitted → Assigned/InProgress → Resolved → Closed; hủy từ Submitted, mở lại từ Resolved | `Ticket.cs :: Assign,Claim,Resolve,Reopen,Close,Cancel,Unassign`, `TicketCommandGuard.cs :: RequireCurrentRevision`, revision DB `xmin`. Các hành động lifecycle và assignment ghi timeline trong cùng `SaveChanges`. Lệch đặc tả ở trạng thái Resolved được phân tích tại Giai đoạn 2. | Hai người quyết định gần nhau có thể ghi đè nếu bỏ revision hoặc tách timeline khỏi giao dịch. |
| I-05 Tệp được xác nhận phải khớp grant, phiếu và người nhận quyền | Pending grant → object tạm → copy object cuối → attachment xác nhận | `GenerateAttachmentUploadUrlUseCase.cs :: ExecuteAsync`, `ConfirmAttachmentUploadUseCase.cs :: ExecuteAsync`, `PostgresTicketAttachmentStore.cs`. API kiểm scope, actor, expiry và metadata, copy có ETag và DB gắn grant/attachment. Chi tiết kiểm nội dung ở Giai đoạn 3. | Tệp sai có thể được gắn vào luồng xử lý. Ranh giới DB/object store cần xử lý lỗi giữa các bước. |
| I-06 Bản nháp và phiên bản xuất bản tuân thủ quyền tác giả và revision | Draft → Published có snapshot → Archived | `KnowledgePermissions.cs :: CanManage,ReadScope`, `PublishArticleUseCase.cs :: ExecuteAsync`, `Article.cs :: Publish`, `ArticleConfiguration.cs :: Configure`. Requester chỉ đọc published. Agent đọc published và bài của mình. Sửa, xuất bản và lưu trữ kiểm expectedRevision và `xmin`; tạo bản nháp trả revision mới. | Bản nháp lộ, bài cũ bị ghi đè, lịch sử xuất bản thiếu bản snapshot. |
| I-07 AI chỉ sinh kết quả đề xuất, quyền quyết định và lưu trạng thái thuộc backend | Input DTO → kết quả dự đoán/chunk → bước áp dụng bởi người có quyền trong thiết kế | FastAPI khóa biên bằng token dịch vụ, trả DTO. Phiếu hiện khởi tạo hàng triage thủ công và P3. UI hiển thị AI slot chưa bật. Schema chưa có đường ghi đề xuất. | Khi nối AI, mọi tự động ghi thẳng lên phiếu hoặc bỏ kiểm revision sẽ mở rộng tác động lên phân nhóm và ưu tiên. |

### Năm luồng chính

1. **Đăng ký, đăng nhập, phiên và lấy lại mật khẩu.** Web `AuthProvider` và `apiClient` → `AuthEndpoints.MapAuthEndpoints` → quota theo action/IP/email và các kiểm tra Identity → `IdentityAccountGateway` kiểm mật khẩu/lockout và lưu refresh hash trong giao dịch. LoginUserUseCase gọi issuer để phát JWT; refresh đổi token trong cùng family qua `PostgresRefreshTokenStore`. RegisterUserUseCase gọi issuer để cấp access token sau khi tạo vai trò Requester. Forgot-password trả phản hồi chung và đẩy vào `PasswordResetQueue` trong API. Processor tạo OTP có hạn mức và gửi SMTP nếu cấu hình. Reset kiểm OTP rồi đổi mật khẩu/thu hồi session trong gateway. Side-effect gửi email nằm ngoài giao dịch ghi OTP.
2. **Tạo và đọc phiếu.** `CreateTicketPage` → `useCreateTicket` → `POST /api/tickets` → JWT/policy → `CreateTicketUseCase.ExecuteAsync` nhận actor từ phiên → `Ticket.Create` chuẩn hóa, gắn Manual Triage + P3 → `PostgresTicketWriter.CreateAsync` ghi phiếu và receipt có khóa nếu gửi Idempotency-Key → UI tiến hành tải tệp nếu có rồi điều hướng tới chi tiết. Danh sách của mình đọc theo requester và chi tiết đi qua `TicketScopeQuery`.
3. **Tiếp nhận, trao đổi, giải quyết, nghiệm thu.** Workspace gọi `GET /api/tickets/queue`, sau đó các route claim/assign, timeline và lifecycle. Endpoint giới hạn staff ở nhóm hành động tương ứng. Use case kiểm scope, actor, trạng thái và revision. Domain lưu bước thay đổi cùng bản ghi hệ thống với cùng `SaveChanges` cho lệnh assignment/lifecycle. Requester đóng hoặc mở lại sau Resolved. Ghi chú nội bộ chỉ chảy tới staff có scope tương ứng. Public comment chặn phiếu đã kết thúc.
4. **Tệp đính kèm.** `POST .../attachments/upload-url` → policy + scope phiếu + allowlist và 10 MiB → grant PostgreSQL và presigned POST policy → trình duyệt gửi multipart đến storage origin → `POST .../attachments/confirm` kiểm grant của actor, xác minh metadata, copy theo ETag sang key cuối, ghi transaction grant/attachment và dọn pending → API cấp URL GET đã ký cho key nằm trong phiếu được phép đọc. Quyền mạng của browser và biên storage tách riêng với JWT của API.
5. **Soạn, xuất bản và đọc tri thức.** Staff vào vùng `/knowledge/manage` → `KnowledgeEndpoints` kiểm role → tác giả/Admin sửa/đăng với revision → `Article.Publish` lưu snapshot version qua `PostgresKnowledgeWriter` → `SearchKnowledgeUseCase` và `PostgresKnowledgeQueries` tìm theo scope hiện hành. FastAPI chuẩn bị chunk/embedding qua route token nội bộ, hiện không tham gia vào transaction xuất bản hay truy vấn tìm kiếm.

## Điểm gãy và độ lệch

### [DRIFT-01][Medium][CONFIRMED] Quyết định chuyển R2 đã được chốt, triển khai hiện vẫn là MinIO

Vị trí `ai-it-service-desk/src/backend/Platform/DependencyInjection.cs :: AddStorage:64`. ADR chấp nhận 16/11/2026 và ghi rõ hiện trạng cùng thứ tự triển khai tại `ai-it-service-desk/docs/adr/ADR-017-cloudflare-r2-object-storage.md`.

```csharp
            var options = sp.GetRequiredService<IOptions<MinioOptions>>().Value;
            return new MinioClient().WithEndpoint(options.Endpoint).WithCredentials(options.AccessKey, options.SecretKey)
                .WithSSL(options.UseSsl).Build();
        });
        services.AddSingleton<IObjectStorageService, MinioObjectStorageService>();
        return services;
```

Tiếp tục MinIO trước khi đổi toàn tuyến cho phép duy trì baseline hiện tại. Đối chiếu DI, hợp đồng `FormData`, Web uploader và cả profile CI/release cho thấy chỉ báo tài liệu không đồng nghĩa đổi adapter. Cần cổng nghiệm thu provider và quy trình xử lý attachment mẫu trước đổi. ADR đã định dữ liệu MinIO cũ không chuyển, nên cần xác nhận dữ liệu thực và việc chấp nhận mất khả năng truy cập dữ liệu cũ ở môi trường liên quan.

### [DRIFT-02][Medium][CONFIRMED] Smoke tích hợp kiểm SHA ghim và profile không có AI

Vị trí `supportflow-ai-infra/.github/workflows/ci.yml :: jobs.smoke:63`.

```yaml
      - uses: actions/checkout@v4
        with:
          repository: supportflow-ai/ai-it-service-desk
          ref: ${{ steps.sources.outputs.backend }}
          path: _sources/backend
```

Workflow kiểm backend `51b16fb` và Web `3c7d31b` từ `supportflow-ai-infra/sources.lock.json`, khác hai HEAD hiện tại. Workflow có bước xác thực cấu hình system và khởi động `compose.yaml` + `compose.local.yaml` cho smoke thật. Hai profile có topology khác nhau, smoke không có AI. Ghim SHA cho khả năng tái lập, nhưng kết quả chỉ chứng nhận đúng cặp và profile đó. Dùng một gate riêng trên bộ digest ứng viên đồng bộ các dịch vụ trước khi công nhận tích hợp release.

### [DRIFT-03][Medium][CONFIRMED] Cấu hình KnowledgeIndex báo bật nhưng backend không tạo chỉ mục

Vị trí `supportflow-ai-infra/deploy/compose.system.yml :: services.api-1.environment:117`. Gốc cấu hình lặp tại 6 block `api-1`, `api-2`, `worker`, trong system (117, 153, 184) và release (107, 145, 178).

```csharp
        services.AddSingleton<NoOpTicketClassificationService>();
        services.AddScoped<ITicketClassificationService>(sp => sp.GetRequiredService<IOptions<AiOptions>>().Value.Enabled
            ? sp.GetRequiredService<HttpTicketClassificationService>() : sp.GetRequiredService<NoOpTicketClassificationService>());
        services.AddSingleton<IEmbeddingService, NoOpEmbeddingService>();
        return services;
```

Đoạn trên nằm tại `ai-it-service-desk/src/backend/Modules/AIAssistance/AIAssistanceModule.cs :: AddAIAssistanceInfrastructure:30`. Tìm tên section và ráp module cho thấy API/Worker không bind `KnowledgeIndex`. `PublishArticleUseCase` cập nhật bài/snapshot mà không tạo job, không có bảng chunk/vector hay caller đến endpoint prepare. FastAPI và pgvector image giúp chuẩn bị cho giai đoạn sau. Gắn nhãn khả năng thực tế trong release để vận hành không kỳ vọng chỉ mục tự cập nhật khi bật biến.

### [DRIFT-04][Medium][CONFIRMED] Hai API chia tải chung các điểm lỗi đơn của profile Compose

Vị trí `supportflow-ai-infra/deploy/compose.system.yml :: services.gateway:216`.

```yaml
  gateway:
    <<: *defaults
    image: nginx:1.27-alpine
    container_name: supportflow-system-gateway
    ports:
      - "${GATEWAY_PORT:-80}:80"
      - "${STORAGE_BIND_ADDRESS:-127.0.0.1}:${STORAGE_GATEWAY_PORT:-9000}:9000"
```

Đếm trực tiếp trong system/release cho thấy một gateway, một PostgreSQL và một MinIO. Hai API có ích với lỗi tiến trình đơn. Mất gateway làm gián đoạn điểm vào web/API và lưu trữ qua listener, mất PostgreSQL làm cả hai API mất đường ghi/đọc dữ liệu, mất MinIO làm luồng tệp lỗi. Kết luận giới hạn ở profile trong repo. Hạ tầng HA ngoài Compose là vùng mù. Đo khả năng hồi phục trên staging và chỉ tăng topology theo SLO/RTO/RPO được chủ sản phẩm chọn.

**Mục chưa xác nhận là mồ côi.** `TicketStatus` chứa Draft, PendingUser, PendingExternal và Triaged, trong khi các chuyển trạng thái đang expose đi qua Submitted, Assigned, InProgress, Resolved, Closed, Cancelled. Đây là tín hiệu cần hỏi về dữ liệu lịch sử/contract trước khi gỡ enum. Các bảng `AspNet*` do Identity tạo theo framework. Việc một luồng nghiệp vụ hiện hành không đọc trực tiếp bảng chuẩn không đủ để kết luận bảng bỏ được. Các route diagnostic có caller trong kiểm thử/policy. Quét `TODO/FIXME` trong các thư mục mã chạy được liệt kê không tìm thấy kết quả khớp sau khi loại migrations, tests và tài liệu. Khoảng trống đã được chỉ ra bằng code/route thay cho việc suy từ comment.

<!-- PHASE_COMPLETE -->
