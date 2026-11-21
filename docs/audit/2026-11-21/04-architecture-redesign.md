# 04 · Nguyên nhân gốc và thiết kế mục tiêu

## Quyết định cần bảo tồn

| Giữ | Lý do và điểm bảo vệ khi nâng cấp |
|---|---|
| Modular monolith với HTTP host ghép module và kiểm thử biên | Có thể sửa từng use case và chạy song song hai API trên cùng một schema. Giữ các quy tắc cấu trúc của `ai-it-service-desk/tests/ServiceDesk.ArchitectureTests/CleanArchitectureTests.cs` và bề mặt công khai nhỏ của module. |
| Scope đọc ở câu truy vấn và DTO riêng theo loại tài nguyên | Quyền sở hữu/thành viên nhóm phải áp dụng trước khi phân trang. Giữ 404 ngoài scope và quy tắc lọc note nội bộ của `ai-it-service-desk/src/backend/Modules/Ticketing/Application/GetTicketTimeline/GetTicketTimelineUseCase.cs` khi thêm cursor. |
| PostgreSQL khóa và giao dịch cho những bất biến đã có | Giữ lock theo idempotency key, fingerprint và biên giao dịch tạo phiếu, cùng `xmin` cho thay đổi theo revision. Giữ phạm vi khóa OTP và thu hồi refresh token bên trong giao dịch khi đổi mật khẩu. |
| Kiểm tra lại attachment bên máy chủ, điều kiện ETag, đường dẫn pending/đích riêng | Tách quyền upload và quyền đọc. Giữ quota, binding theo actor/phiếu và quy tắc chưa xóa object khi kết quả commit chưa chắc chắn trong quá trình chuyển R2. |
| Adapter phân loại có ngân sách chung và trạng thái suy giảm, AI chỉ cung cấp đề xuất | Giữ NoOp mặc định, điều kiện timeout/circuit và việc kiểm tra hợp đồng. Các lỗi AI phải để hàng đợi thủ công tiếp tục phục vụ. Quyền đổi người, đổi mức ưu tiên và thực thi thao tác thuộc về nhân viên có thẩm quyền. |
| Migrator tách API, hai bản API và image phát hành theo digest | Giữ khả năng nâng schema có chủ đích và truy ngược artifact. Gắn thêm diễn tập khôi phục, khả năng tương thích phiên bản và kiểm tra hành trình trên đúng digest. |

## Phát hiện kỹ thuật

### [ARCH-01][Medium][CONFIRMED] Adapter phân loại chưa có đầu gọi trong nghiệp vụ

`ai-it-service-desk/src/backend/Hosts/Worker/WorkerServices.cs :: WorkerServices.AddWorkerServices:24`

```csharp
// Ticketing tra vai trò/tên hiển thị qua danh bạ người dùng do Identity công bố.
services.AddIdentityUserDirectory();
services.AddTicketingModule();
services.AddAIAssistanceModule(configuration);
services.AddScoped<ICurrentUser, AnonymousCurrentUser>();
return services;
```

**Phản biện.** Việc chuẩn bị contract và adapter tách biệt phù hợp lộ trình MVP. Đối chiếu entrypoint Worker, registrations API/Ticketing/AIAssistance và toàn bộ tham chiếu `ClassifyAsync` trong cây source và test. Chỉ có khai báo, implementation và test trực tiếp. `ai-it-service-desk/tests/ServiceDesk.IntegrationTests/WorkerRegistrationTests.cs` kiểm adapter resolve từ DI nhưng chủ đích không gọi AI. Hosted service reset OTP thuộc API. Việc bật `Ai:Enabled` thay adapter trong DI, nhưng không nối vào vòng đời ticket. **Tác động.** Thêm replica Worker hoặc FastAPI không làm bất kỳ phiếu nào có gợi ý. Chi phí và cảnh báo của các tiến trình này có thể khiến đội vận hành hiểu nhầm AI đã tích hợp. **Hướng xử lý.** Giữ giai đoạn pilot có cổng quyết định. Khi mở pilot, dùng một hàng tác vụ có ID theo phiên bản phiếu với giới hạn retry, ghi một kết quả idempotent và giữ fallback triage thủ công. Nếu pilot không đạt chất lượng hoặc tác vụ ảnh hưởng SLO ticket, dừng enqueue qua cờ cấu hình và giữ các kết quả đã lưu để đánh giá.

### [PERF-01][Medium][CONFIRMED] Timeline đọc và render toàn bộ lịch sử

`ai-it-service-desk/src/backend/Modules/Ticketing/Infrastructure/PostgresTicketTimelineStore.cs :: PostgresTicketTimelineStore.GetForTicketAsync:49`

```csharp
    c.TicketId,
    c.AuthorId,
    c.AuthorName,
    c.AuthorRole,
    c.Content,
    c.IsInternal,
    c.CreatedAt))
.ToListAsync(cancellationToken);
```

**Phản biện.** Timeline ngắn giúp UX đọc một lượt. Đã đối chiếu route `TicketEndpoints.Conversation.cs`, cổng use case, projection và `TicketTimeline.tsx`. Route/use case không có limit. Index `(TicketId, CreatedAt)` giảm tìm hàng nhưng không hạn chế số bản ghi, RAM, kích thước JSON hoặc node được render. **Tác động.** Một phiếu dài có chi phí theo số bản ghi và độ dài nội dung, kể cả một requester hợp lệ. Chưa kết luận có sự cố dưới tải thật. **Hướng xử lý.** API có cursor `(CreatedAt, Id)`, sắp thứ tự xác định, mặc định 50 và tối đa 100. Giữ filter visibility trước cursor. Giữ route cũ qua giai đoạn chuyển tiếp. Nếu instrument 30 ngày cho thấy mọi timeline <50 mục và p95 <200 ms, hoãn index bổ sung và công việc chuyển route cũ.

### [PERF-02][Medium][HYPOTHESIS] Hàng đợi Agent có thể chậm ở trang sâu hoặc scope rộng

`ai-it-service-desk/src/backend/Modules/Ticketing/Infrastructure/PostgresTicketQueries.cs :: PostgresTicketQueries.GetAgentQueueAsync:89`

```csharp
var totalCount = await query.CountAsync(cancellationToken);
var ordered = sortByPriority
    ? query.OrderBy(ticket => ticket.Priority).ThenByDescending(ticket => ticket.CreatedAt).ThenByDescending(ticket => ticket.Id)
    : query.OrderByDescending(ticket => ticket.CreatedAt).ThenByDescending(ticket => ticket.Id);
var tickets = await ordered
    .Skip((page - 1) * pageSize)
    .Take(pageSize)
```

**Phản biện.** Hai query có lợi khi UI cần tổng chính xác và nhảy trang. Kiểm tra use case chặn overflow và page size >100. EF projection tránh tải tập entity trước phân trang. Đã thấy index riêng cho status, assignee, priority và team, cùng index tổng hợp của requester. Chưa đủ để kết luận planner chọn scan hay chi phí vượt ngưỡng. **Thiếu:** phân bố ticket/trạng thái/team, kế hoạch truy vấn PostgreSQL và latency production. **Tác động nếu xảy ra.** Count và offset lớn làm tăng DB time của màn hình Agent. **Hướng xử lý.** Đo truy vấn thật trên staging với phân bố đại diện, trước và sau từng index. Thử cursor và bỏ total bắt buộc ở client mới nếu vượt ngưỡng. Giữ pagination cũ nếu p95 ≤250 ms tại tải mục tiêu và nhu cầu nhảy trang còn cao.

### [PERF-03][Medium][CONFIRMED] Tìm kiếm Knowledge dùng chứa từ và luôn đếm kết quả

`ai-it-service-desk/src/backend/Modules/Knowledge/Infrastructure/PostgresKnowledgeQueries.cs :: PostgresKnowledgeQueries.SearchPublishedAsync:50 / SearchStaffAsync:101`

```csharp
if (!string.IsNullOrWhiteSpace(query))
{
    var pattern = $"%{query.Trim()}%";
    queryable = queryable.Where(a => EF.Functions.ILike(a.Title, pattern) || EF.Functions.ILike(a.Content, pattern));
}

var totalCount = await queryable.CountAsync(cancellationToken);
```

**Phản biện.** Hai cổng search cùng cách tìm trên title/content, scope và tag vẫn áp dụng tại query. Đã kiểm tra `ArticleConfiguration.cs` có B-tree status/author/created/title, chưa thấy migration `pg_trgm` hoặc index search cho đường chứa từ. Không suy từ đó rằng traffic thật vượt SLO. **Tác động.** Ưu tiên thấp với thư viện nhỏ. Kho lớn hoặc nhiều bản có nội dung dài làm tăng lượng văn bản cần xét ở cả count và trang dữ liệu. **Hướng xử lý.** Thử nghiệm `pg_trgm` hoặc PostgreSQL full-text trên bộ câu Việt trước khi thêm extension. Giữ hành vi contains hiện có nếu index không đạt giảm p95 ít nhất 20% hoặc độ đúng top-10 giảm quá 5 điểm phần trăm. Đo thêm chi phí ghi và dung lượng.

### [REL-01][Medium][CONFIRMED] Reset mật khẩu xác nhận chung dù công việc có thể mất

`ai-it-service-desk/src/backend/Modules/Identity/Application/ForgotPassword/ForgotPasswordUseCase.cs :: ForgotPasswordUseCase.ExecuteAsync:25`

```csharp

    cancellationToken.ThrowIfCancellationRequested();
    queue.TryEnqueue(request.Email.Trim().ToLowerInvariant());
    return Task.FromResult(IdentityOperationResult.Success());
}
```

**Phản biện.** Phản hồi chung và enqueue tách thời gian tra email giúp hạn chế dò tài khoản. Kênh 1.000 mục mỗi API tránh RAM không giới hạn. Đã kiểm tra kết quả `TryEnqueue`, processor dừng theo token, issuer, transaction OTP và SMTP. Hàng đợi trong RAM mất khi tiến trình dừng. OTP được ghi trước gửi. Processor chỉ ghi lỗi loại exception khi gửi thất bại. Không thấy công việc bền hay replay. **Tác động.** Người dùng chờ thư và thử lại; một số lỗi SMTP có thể tiêu ngân sách phát OTP trước khi có thư. **Hướng xử lý.** Đo queue drop, age và kết quả SMTP trước. Chuyển sang hàng công việc PostgreSQL có TTL ngắn, lease, dedup và retry có giới hạn khi cần cam kết phục hồi qua restart. Giữ phản hồi chung, OTP thô chỉ ở luồng phát/gửi. Khi lỗi ưu tiên ngắt producer/consumer mới và giữ các hàng còn hạn để xử lý theo runbook. Hoãn phần queue bền khi trong pilot 30 ngày drop bằng 0, tỷ lệ lỗi giao SMTP <0,1% và quy trình cứu hộ thủ công đạt yêu cầu.

### [REL-02][High][HYPOTHESIS] Khả năng khôi phục PostgreSQL theo release chưa được chứng minh

`supportflow-ai-infra/deploy/compose.release.yml :: services.postgres.volumes:18`

```yaml
    volumes:
    - postgres-data:/var/lib/postgresql/data
    healthcheck:
      test:
      - CMD-SHELL
      - pg_isready -U $${POSTGRES_USER} -d $${POSTGRES_DB}
```

**Phản biện.** Một PostgreSQL với volume riêng là lựa chọn hợp lý cho pilot. Compose có migration/seed trước API, pin digest và readiness. Runbook đã yêu cầu backup và restore trước release. Hướng dẫn backup thủ công trong repo trỏ đến container profile local và chưa kèm kết quả diễn tập ở system/release. Kiểm tra này chưa xác minh được cấu hình backup hay restore của nhà vận hành/VPS bên ngoài. **Thiếu:** tuổi snapshot, PITR hoặc cơ chế sao lưu ngoài máy, lần diễn tập restore trên digest đích, RPO/RTO và kết quả đối soát với object store. **Tác động nếu thiếu.** Mất host hoặc lỗi nâng schema có thể làm ngừng cả hai API và làm lệch DB với tệp. **Hướng xử lý.** SPIKE xác minh restore độc lập trên staging, đo RPO/RTO, chạy smoke Identity/Ticketing và đối chiếu object. Nếu đã đạt RPO ≤24 giờ và RTO ≤4 giờ cho pilot, giữ cách sao lưu hiện hữu và chỉ nối biên bản vào release. Chỉ mua PITR/HA khi mục tiêu sản phẩm vượt năng lực đã đo.

### [REL-03][Medium][CONFIRMED] Có cửa sổ tạo object mồ côi khi commit DB không chắc chắn

`ai-it-service-desk/src/backend/Modules/Ticketing/Application/ConfirmAttachmentUpload/ConfirmAttachmentUploadUseCase.cs :: ConfirmAttachmentUploadUseCase.ExecuteAsync:77`

```csharp
var attachment = TicketAttachment.Create(command.TicketId, upload.FileName, upload.FileSizeBytes,
    upload.ContentType, finalKey, actorId, clock.UtcNow.UtcDateTime);
// Không xóa finalKey khi commit báo lỗi: kết quả commit có thể chưa xác định do mất kết nối.
// Tác vụ dọn object mồ côi phải kiểm tra metadata và thời hạn trước khi xóa.
TicketAttachmentDto result;
try
{
    result = await attachmentStore.ConfirmAsync(upload.Id, attachment, clock.UtcNow.UtcDateTime, cancellationToken);
```

**Phản biện.** Không xóa khi chưa biết commit thành công là cách bảo toàn attachment. PostgreSQL khóa và recovery của grant chống nhiều lần xác nhận chính thức. `supportflow-ai-infra/storage/pending-upload-lifecycle.json` giới hạn theo prefix pending. Không thấy xử lý object đích trong Worker hoặc lifecycle và chính runbook kho storage ghi cần đối soát. **Tác động.** Lỗi giữa copy đích và commit có thể tăng dung lượng, chi phí và thời gian lưu dữ liệu ngoài metadata chính thức. **Hướng xử lý.** Đối soát chỉ đọc theo prefix trước, danh sách ứng viên có tuổi tối thiểu 72 giờ, kiểm tra lại DB và điều kiện version/ETag trước xóa. Dừng xóa ngay khi có mismatch, giữ bản ghi kiểm toán. Nếu 30 ngày có 0 object đích thiếu metadata, giữ báo cáo và hoãn tự xóa.

## Các nghi vấn kỹ thuật đã loại trừ

- Nghi dịch vụ AI không có deadline. Adapter cấu hình `HttpClient.Timeout` vô hạn vì dùng một linked budget xuyên cả hai lần gọi, backoff và đọc body. Caller cancellation vẫn được truyền tiếp. Không ghi lỗi timeout thiếu hoàn toàn.
- Nghi phía Agent trả toàn bộ bảng ticket. Route có giới hạn kích thước trang, EF query có `Take`, còn điểm cần đo là count/offset ở phía DB.
- Nghi hai API có thể tạo hai phiếu với cùng idempotency key khi chạy đồng thời. Writer lấy advisory lock theo key, kiểm tra biên nhận trong giao dịch và có unique index theo scope. Nhận định này áp dụng riêng cho create ticket, không mở rộng đến bình luận.
- Không thấy vòng tham chiếu project trực tiếp ở các csproj đã kiểm. `AIAssistance` tham chiếu `Ticketing` một chiều. Các luật kiểm thử kiến trúc là bằng chứng thiết kế, không phải kết quả chạy test của phiên kiểm toán.

## Nguyên nhân gốc

Một phát hiện có một nguyên nhân chính trong sổ cái để tránh đếm trùng. Phụ thuộc triển khai giữa nhiều nguyên nhân được thể hiện ở 05.

| RC ID | Nguyên nhân tại tầng thiết kế/quy trình | Phát hiện | Cơ chế lan truyền | Đòn bẩy khắc phục |
|---|---|---|---|---|
| RC-01 | Hiệu lực phiên và danh tính gọi được quyết định riêng ở JWT, trạng thái user và trình duyệt. | SEC-01, SEC-02, SEC-06, SEC-09 | Quyền thu hồi tại DB có thể không tới phiên access. Tác vụ bất đồng bộ của tab có thể trộn phiên khi tài khoản thay đổi. | Phiên có phiên bản hoặc session state có thẩm quyền. Gắn refresh/replay với phiên gốc, cấm replay giữa hai tài khoản. |
| RC-02 | Các quyết định về vòng đời ticket, nghiệp vụ điều phối và quyền cấp nhóm chưa được cưỡng chế qua một hành trình hoàn chỉnh. | BIZ-01, BIZ-03, BIZ-04 | Domain, hành động UI và dữ liệu bootstrap có thể đưa ra kết quả khác nhau cho cùng một trạng thái hoặc cùng một vai trò. | Bảng chuyển trạng thái tại Domain, quy trình cấp nhóm có audit, test từ fresh DB tới UI và hành vi khi quyền thay đổi. |
| RC-03 | Giao dịch PostgreSQL và lưu trữ đối tượng có vòng đời độc lập với mức xác minh khác nhau. | DRIFT-01, SEC-03, REL-03 | Xác nhận metadata có thể xảy ra khác thời điểm kiểm tra bytes, copy object và commit. Rollback ứng dụng không tự đảo side-effect ngoài DB. | Quản lý trạng thái pending/verified/available, định danh object bất biến, đối soát trước dọn và cutover R2 có kiểm chứng. |
| RC-04 | Pipeline build và cấu hình kiểm thử chưa đủ ràng buộc với digest, trạng thái hạ tầng và bằng chứng vận hành nơi phát hành. | DRIFT-02, DRIFT-04, SEC-04, SEC-05, SEC-07, SEC-08, REL-02 | Máy build có thể xanh khi origin, giới hạn tài nguyên, DB, phục hồi hoặc luồng liên kho khác với đích chạy. | Gói release ghim digest và migration, smoke đúng cấu hình, kèm bằng chứng TLS, restore, quyền, dependency và chỉ số tối thiểu. |
| RC-05 | Một số tác vụ có thể mất hoặc lặp vì chưa có định danh và trạng thái bền ở ranh giới xử lý. | DRIFT-03, BIZ-02, BIZ-05, ARCH-01, REL-01 | Retry, mất phản hồi, restart và lỗi bên ngoài làm lệch trạng thái quan sát. Tách service thêm trước khi chốt semantics tăng số trạng thái lỗi. | Chọn biên bền theo giá trị nghiệp vụ. Dùng unique receipt, lease và retry có hạn trên PostgreSQL khi cần, giữ manual fallback. |
| RC-06 | Ngân sách dữ liệu theo một lần đọc và hợp đồng pagination chưa nhất quán giữa query, API và UI. | PERF-01, PERF-02, PERF-03 | Lịch sử dài và filter rộng kéo tăng chi phí DB, mạng và browser. Thiếu phép đo khiến khó chọn index hoặc thay API. | Giới hạn kết quả trước serialize, cursor có thứ tự ổn định, theo dõi query cost rồi thêm index theo workload. |

## Thiết kế mục tiêu theo phương án A

```mermaid
flowchart LR
  subgraph PUB["Biên public"]
    U["React SPA"]
    GW["Ingress TLS + NGINX"]
    U -->|HTTPS sync| GW
  end
  subgraph APP["Biên ứng dụng đã xác thực · phạm vi người dùng/nhóm"]
    API["Hai bản ASP.NET Core API"]
    ID["Identity · phiên và vai trò"]
    T["Ticketing · guard + trạng thái + receipt"]
    K["Knowledge · scope và lịch sử bản"]
    API --> ID
    API --> T
    API --> K
  end
  subgraph DATA["Biên dữ liệu"]
    PG[("PostgreSQL · constraint, transaction, version, lease")]
  end
  subgraph INTERNAL["Biên service nội bộ"]
    W["Worker có lease · khi có tác vụ bền"]
    AI["FastAPI pilot · phân loại và chuẩn bị index"]
  end
  subgraph EXTERNAL["Bên thứ ba"]
    OBJ[("Object store riêng · MinIO → R2")]
    MAIL["SMTP"]
  end
  GW -->|API sync| API
  ID --> PG
  T --> PG
  K --> PG
  PG -. "claim async · TTL / dedup" .-> W
  W -. "S2S có hạn thời gian · pilot" .-> AI
  W -. "kết quả đã xác thực" .-> PG
  W -. "gửi OTP · nếu mở queue bền" .-> MAIL
  ID -. "SMTP hiện tại qua processor bên API" .-> MAIL
  T -->|kiểm tra object + chữ ký giới hạn| OBJ
  U -->|HTTPS ký ngắn hạn| OBJ
```

PostgreSQL là nguồn trạng thái chuẩn. Phạm vi phân quyền là actor/role/team trong một tổ chức. Cache trình duyệt tiếp tục dùng cho UX và phải xóa khi đổi phiên. Mặc định không thêm cache quyền phân tán. Nếu p95 mới quá ngưỡng, đo trước và chỉ cache kết quả theo phiên/phiên bản có TTL đo được. Cache quyền có thể kéo dài hiệu lực thu hồi, vì vậy tắt khi kiểm tra revoke không đạt.

| Biên | Thay đổi cụ thể | Hệ quả bậc hai và điều kiện đổi hướng |
|---|---|---|
| Identity và client | Phát access token ngắn hơn. Đối chiếu phiên hoặc version phía server cho thay đổi quyền/revoke cần hiệu lực ngay. Gắn refresh/replay với generation và user đã tạo request, bump generation khi logout hoặc switch account. | Tăng tra cứu DB và refresh. Theo dõi 401 và lỗi refresh trong canary. Khi p95 API tăng quá 20% vì tra phiên, đổi cách đọc hoặc dùng cache version có giới hạn đã chứng minh SLA revoke. Giữ khả năng vô hiệu theo người dùng trong mọi biến thể. |
| Ticketing và audit | Cưỡng chế bảng chuyển trạng thái tại Domain và contract UI. Cấp hoặc thu hồi thành viên Triage bằng quyền quản trị, actor và audit event. Giữ expected revision với mutation đã dùng. Dùng receipt theo actor/operation/resource/key hash và fingerprint cho thao tác retry có giá trị. | Membership sống phải phản ánh ngay trên scope đọc. Receipt làm tăng ghi và cần thời hạn dọn. Nếu p95 write tăng >20% hoặc lock wait vượt 50 ms p95, tách index theo workload và giảm phạm vi receipt theo loại thao tác, giữ những guarantee đã công bố. |
| Dữ liệu và API đọc | Cursor additive với `(CreatedAt, Id)` cho timeline. Dùng index `(TicketId, CreatedAt, Id)` nếu phép đo cần. Chỉ thêm index queue theo query plan cho team hoặc assignee. Giữ total hiện tại cho client cũ. Tìm kiếm KB chỉ thêm index khi benchmark chứng minh. | Index mới tăng WAL và chi phí ghi. Giữ v1 tới khi client hiện hữu nâng xong. Dừng rollout index nếu p95 ghi tăng >20% trong canary hoặc autovacuum/lag vượt ngưỡng đã chốt cho môi trường. |
| Object storage | Coi pending và final là hai trạng thái. Kiểm tra loại tệp theo nội dung và chính sách download trước khi phát hành. Thêm provider locator khi cần dual-read lúc chuyển MinIO → R2. Attachments cũ vẫn đọc được theo nguồn và metadata cũ. Chỉ contract sau đối soát DB/object. | Dual-read tăng công vận hành. Dừng cutover hoặc chuyển writer về adapter cũ khi mismatch checksum >0 hoặc download error >1% trong canary. Cơ chế reconcile phải chạy báo cáo trước, có điều kiện dừng và không xóa object còn được tham chiếu. |
| Tác vụ và AI | Giữ OTP processor hiện tại đến khi spike chứng minh cần chuyển. Nếu có hàng bền, thêm trạng thái pending/leased/succeeded/dead, `available_at`, `lease_until`, TTL và key duy nhất, với index theo trạng thái và giờ sẵn sàng. AI pilot chỉ đọc snapshot tối thiểu theo revision. Ghi đề xuất riêng, staff xác nhận với revision hiện hành. Knowledge index nếu bật thì dùng article version + profile + source hash, bỏ kết quả stale. | At-least-once cần consumer idempotent, thêm thao tác đối soát và deadline. Nếu lỗi job ảnh hưởng ticket hoặc gợi ý không đạt tiêu chí pilot thì tắt enqueue và tiếp tục thủ công. Chỉ tách broker khi PostgreSQL job pool qua tuning vẫn tranh tài nguyên với giao dịch sản phẩm. |
| Bản phát hành và quan sát | Giữ manifest digest, bổ sung ma trận nâng từ phiên bản cũ, smoke hành trình, readiness DB và cảnh báo riêng theo dependency. Nối request ID giữa gateway/API/AI khi mở pilot. Metrics tối thiểu gồm stale auth, drop/age mail, thời gian DB và lỗi attachment. | Tránh dependency tùy chọn gây fail readiness chung. Đặt retention và sampling log. Nếu telemetry làm tăng p95 >5% hoặc log vượt ngân sách đã chốt, giảm sampling và cardinality, giữ chỉ số diễn tập cùng alert theo chức năng. |

## So sánh và quyết định

Ước lượng sơ bộ cho kịch bản hai kỹ sư, một môi trường staging và được cấp quyền vận hành theo lộ trình. Khoảng thời gian tính công kỹ sư, chưa có dữ liệu công suất thực tế hoặc phụ thuộc mua dịch vụ.

| Tiêu chí | A · Tiến hóa dần | B · Tái cấu trúc sâu |
|---|---|---|
| Thời gian | Khoảng 6–10 tuần-kỹ-sư tới pilot sau P0/P1 | Khoảng 16–26 tuần-kỹ-sư cho tách deployment, data ownership và kiểm thử nhiều dịch vụ |
| Rủi ro regression | Thấp đến vừa nếu giữ endpoint cũ và có canary theo bất biến | Cao hơn do đồng bộ schema, auth, consumer và fault mode mới |
| Chi phí hạ tầng | Dùng Compose/PostgreSQL hiện có, thêm object store và backup khi có yêu cầu | Thêm broker, deployment/telemetry theo dịch vụ và môi trường kiểm thử nhiều hop |
| Khả năng mở rộng | Mở rộng API ngang, tối ưu query trước, thêm worker theo tải | Mở rộng riêng từng dịch vụ và tài nguyên, thêm độ trễ và eventual consistency |
| Tương thích ngược DB/API | Expand-and-contract trên một nguồn dữ liệu | Cần ACL tích hợp, backfill, dual-read/write và thêm phiên bản schema nếu đổi chủ sở hữu dữ liệu |
| Hệ quả bậc hai / vận hành | Lock/pool dùng chung, phải đo regression DB | Cần owner trực, lệch dữ liệu, phối hợp rollout và khôi phục từng dịch vụ |
| Độ khớp ràng buộc team | Phù hợp giả định team nhỏ, dùng lại test và công cụ hiện hữu | Chỉ phù hợp khi có năng lực vận hành nhiều dịch vụ và yêu cầu cô lập rõ |

**Chọn A.** Chốt bất biến, quyền phiên và bằng chứng release trước. Chuyển sang B theo từng biên khi có owner vận hành dự phòng và ít nhất một điều kiện tồn tại sau tuning: hai chu kỳ release liên tiếp nghẽn do module cần triển khai độc lập, p95 API >300 ms trong ba lần thử ở tải mục tiêu do tranh tài nguyên workload có thể tách, hoặc hợp đồng yêu cầu cô lập dữ liệu/tài nguyên mà thiết kế đơn DB không thể đáp ứng. Với lỗi phụ thuộc nằm ở một tác vụ, tách chính tác vụ đó trước khi xem xét chia dữ liệu.

<!-- PHASE_COMPLETE -->
