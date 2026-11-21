# Giai đoạn 3 · Kiểm toán bảo mật SupportFlow

**Phạm vi.** Ảnh chụp mã nguồn của Web, API ASP.NET Core, AI Service Python và Compose/NGINX trong cùng workspace. Phân tích tĩnh các ranh giới và chuỗi gọi. Mức độ và trạng thái ứng với phạm vi được ghi trong từng mục. Hai phát hiện High đã được xác nhận từ chuỗi gọi. Ba phát hiện High cần đối soát cấu hình thực tế trước khi quyết định triển khai.

## Mô hình đe dọa

| Tài sản và bất biến | Ranh giới và vòng đời | Tình huống rủi ro | Bán kính |
|---|---|---|---|
| JWT, vai trò và quyền thao tác còn hiệu lực | Browser → gateway → JwtBearer → policy → truy vấn và ghi DB. Vai trò cấp, đổi, thu hồi và hết hạn | Quyền cũ còn tồn tại sau khi đổi vai trò, khóa bí mật mẫu có thể đi vào staging, hoặc định danh trong yêu cầu đổi khi phiên Web thay | Người dùng đang thao tác, các phiếu và bài tri thức trong quyền cũ, phép quản trị nếu phiên có vai trò Admin. SEC-01, SEC-02, SEC-08 |
| Mật khẩu, email và mã đặt lại | Public API → DB Identity → hàng gửi SMTP. Tạo và xác minh danh tính, cấp rồi tiêu thụ mã | Email tự khai được đánh dấu xác minh, mã ngắn được giữ bằng digest dễ suy ra nếu phát sinh sự cố rò dữ liệu đọc | Requester mang nhãn định danh sai và các tài khoản có yêu cầu đặt lại còn hiệu lực. SEC-06, SEC-09 |
| Tệp phiếu và quyền download | Browser ↔ storage, API cấp grant rồi xác nhận và công bố. Dữ liệu qua vùng pending trước attachment | Metadata hợp lệ không bảo chứng nội dung, người nhận tải tệp do tài khoản khác đính kèm | Người có quyền đọc phiếu và hệ thống mở tệp. SEC-03 |
| Bí mật trên đường truyền, dịch vụ xác thực | Browser → edge bên ngoài repo nếu có → NGINX → hai API. Thu hồi theo thời hạn phiên và giới hạn theo nguồn | Gateway lắng nghe HTTP trong cấu hình được kiểm toán, cấu hình tin cậy proxy có thể làm gộp lưu lượng nhiều người | Người dùng từ một ingress, credential và tệp đi qua ingress đó. SEC-04, SEC-05 |
| Nội dung phiếu, văn bản Knowledge và năng lực CPU AI | API/Worker → FastAPI dùng bearer nội bộ. Schema nhận snapshot, phân loại hoặc tạo chunk/vector, đẩy kết quả về backend | Credential nội bộ bị lộ hoặc bên gọi hợp lệ gửi quá nhiều yêu cầu embedding. Giới hạn byte và định dạng hiện có chặn một phần | Dịch vụ inference và công việc liên quan. Với cấu hình hiện có, AI service không tự truy xuất kho phiếu hay kho tri thức theo yêu cầu bên ngoài |

**Mô hình phân quyền.** Workspace đơn tổ chức với phạm vi Requester sở hữu, Agent được phân công/thuộc nhóm hoạt động và Admin toàn hệ thống. Các truy vấn, DTO và API đã đối chiếu sử dụng quyền tài nguyên của mô hình này. Không thấy khái niệm `tenant_id` hoặc policy RLS xuyên tenant trong phần schema và mã được kiểm kê. Isolation đa tenant, OAuth/PKCE, webhook ký và LLM sinh nội dung là N/A đối với đường chạy hiện tại.

## Ma trận rủi ro

| Bề mặt | Critical | High | Medium | Low |
|---|---|---|---|---|
| 1. AuthN, phiên và token | — | SEC-01, SEC-02 | SEC-06, SEC-09 | — |
| 2. AuthZ và kiểm soát truy cập | — | SEC-01 (tác động quyền cũ) | — | — |
| 3. Input và xử lý dữ liệu | — | — | — | — |
| 4. Tệp và object storage | — | — | SEC-03 | — |
| 5. Secrets, cấu hình, hạ tầng | — | SEC-04, SEC-05, SEC-08 | — | — |
| 6. Dependencies và chuỗi cung ứng | — | — | SEC-07 (vùng mù) | — |
| 7. Bề mặt đặc thù, AI/S2S | — | — | — | — |

Mỗi ID được tính một lần trong sổ cái. Dấu `—` là ô không có phát hiện mang mức độ tương ứng. Bề mặt 3 và 7 có kết quả *Không phát hiện vấn đề trong phạm vi đã đọc*. Độ phủ của chúng được ghi dưới đây.

| Bề mặt | Đối soát biện pháp đang có và giới hạn kết luận |
|---|---|
| AuthN | `JwtTokenGenerator.GenerateToken` ký HS256. `IdentityModule.AddIdentityAuthentication` kiểm tra issuer, audience, chữ ký và lifetime, áp dụng sai số thời gian mặc định IdentityModel. Chưa thấy `ValidAlgorithms` đặt riêng theo chính sách HS256. Login có khóa dòng người dùng và lockout trong DB, OTP có số lượt sai và hạn phát theo địa chỉ, refresh xoay token có transaction và thu hồi theo family. Access và refresh token hiện đi qua JSON và được lưu trong `localStorage`, nên cần giữ origin Web sạch mã thực thi ngoài chỉ định. [Microsoft IdentityModel về sai số thời gian mặc định](https://learn.microsoft.com/en-us/dotnet/api/microsoft.identitymodel.tokens.tokenvalidationparameters.defaultclockskew) |
| AuthZ | `TicketScopeQuery.Apply` áp owner, assignee và active membership ở query. Scope gắn với `PostgresTicketQueries` và `PostgresTicketWriter`. `GetTicketTimelineUseCase` đo quyền nội dung nội bộ sau khi xác nhận quyền trên ticket. `PostgresKnowledgeQueries` áp publication/author trước projection. `AuthEndpoints` giới hạn kết quả danh bạ theo `UserId` và `FullName`. Đọc độ phủ guard tại [giai đoạn 1](01-as-is-system.md). |
| Input | SQL viết tay ở các dòng khóa Identity, OTP và ticket dùng EF API nhận câu lệnh nội suy có tham số. Knowledge tìm kiếm dùng LINQ `EF.Functions.ILike`. Các DTO command use case lấy owner/role từ principal. Markdown render qua React với URL transform, raw HTML không được truyền sang DOM parser. URL gọi AI lấy từ cấu hình máy chủ. Luồng hiện tại gắn bearer bằng header do JavaScript quản lý, không dùng credential cookie tự gửi. CORS dùng `WithOrigins`, có `AllowCredentials` và không bật wildcard origins trong source. Chưa đánh giá bằng DAST, headless browser hoặc đầu vào gây quá tải biểu thức. |
| Storage | Upload kiểm extension, kích thước tối đa 10 MiB, grant theo actor/ticket/key, quota tối đa 20 grant pending chưa hết hạn theo actor và 10 tệp đã xác nhận theo phiếu. POST policy ở adapter khóa metadata và size. Confirm dùng `Stat` và copy có điều kiện ETag, cấp download sau query scope và membership attachment. Tệp pending có lifecycle do init MinIO cấu hình. Bucket hiện tại được init riêng tư; trạng thái bucket đang chạy và R2 nằm ngoài phạm vi quan sát. |
| Infra | Production API dùng `UseExceptionHandler`, developer exception page trong nhánh Development. NGINX app mặc định có `nosniff`, `X-Frame-Options` và `Referrer-Policy`. Chưa thấy CSP/HSTS tại gateway checked-in. API/.NET Worker/Migrator có `USER $APP_UID`, AI image cuối dùng `USER app`. Cấu hình edge/reverse proxy sau khi áp dụng override và bản release thực tế chưa được cung cấp. |
| Chuỗi cung ứng | Có lockfile phục vụ build và restore locked mode, ảnh ứng dụng được tham chiếu qua biến yêu cầu digest theo quy trình release. CI hiện dùng major tag cho GitHub Actions. Chưa xác minh advisory đầy đủ hoặc digest của ảnh thực sự đang chạy. |
| AI/S2S | Cả phân loại và chuẩn bị chỉ mục gắn `Depends(authorize_service)`, so bearer theo `secrets.compare_digest`, Production từ chối chạy với auth tắt và token yếu theo validator. FastAPI từ chối body quá ngưỡng, kể cả streaming không khai báo độ dài, và che body trong lỗi validation. Backend gửi tiêu đề/mô tả cần cho phân loại. Log có ID, provider, kết quả, thời lượng tại luồng đã đọc. Rule-based/noop và embedding Local E5 không thực thi chỉ thị trong văn bản và không chuyển yêu cầu tới nhà cung cấp LLM có phí theo token. Hạn mức tần suất/tài nguyên cần đánh giá ở đường chỉ mục nội bộ khi mở rộng. |

## Phát hiện

### [SEC-01][High][CONFIRMED] JWT vẫn giữ quyền đã thu hồi

**Vị trí.** `ai-it-service-desk/src/backend/Modules/Identity/IdentityModule.cs :: AddIdentityAuthentication:58`.

```csharp
                    ValidateIssuer = true,
                    ValidateAudience = true,
                    ValidateLifetime = true,
                    ValidateIssuerSigningKey = true,
                    ValidIssuer = jwt.Issuer,
                    ValidAudience = jwt.Audience,
                    RoleClaimType = ClaimTypes.Role,
                    IssuerSigningKey = new SymmetricSecurityKey(Encoding.UTF8.GetBytes(jwt.SecretKey))
```

**Kiểm chứng phản biện.** JWT tự chứa giúp từng replica xác thực độc lập. `IdentityAccountGateway.AssignRolesAsync` cập nhật security stamp và thu hồi refresh token trong cùng giao dịch. Đổi/đặt lại mật khẩu cũng thu hồi refresh, còn `RevokeTokenUseCase` thu hồi family của phiên logout. `JwtTokenGenerator.GenerateToken` đưa role vào access JWT và cấu hình bearer không kiểm tra security stamp, session hoặc phiên bản quyền từ DB. `Program.cs` dựng policy theo role claim. `HttpCurrentUser` đọc roles từ principal. Hai tầng này cùng thấy quyền cũ. Query ticket vẫn áp scope và membership thật, còn nhánh Admin tạo `AllTickets` theo role claim, nên scope tài nguyên không sửa được trạng thái đăng nhập. Giá trị mặc định của API là 60 phút, còn cả `supportflow-ai-infra/deploy/compose.release.yml:98` và `supportflow-ai-infra/deploy/compose.system.yml:109` chọn 1.440 phút nếu môi trường không ghi đè.

**Điều kiện rủi ro và tác động.** Access token hợp lệ được cấp trước thay đổi quyền vẫn được dùng trong cửa sổ thời hạn còn lại. Một phiên đã bị thu hồi refresh vẫn mang đặc quyền trên API. Với phiên Admin, ảnh hưởng tới đọc phiếu toàn hệ thống và endpoint thay đổi vai trò. Quyền quản trị trước thời điểm bị hạ, hoặc quyền truy cập token hợp lệ trước sự cố, là tiền đề.

**Vá và kiểm chứng.** Bổ sung epoch quyền theo tài khoản và định danh phiên theo session/family vào access token khi cấp/phát lại. Tại `JwtBearerEvents.OnTokenValidated`, đối chiếu trạng thái đang hoạt động và epoch từ một nguồn chính thức dùng chung cho các replica. Thay đổi role/password bump epoch trong giao dịch chứa thay đổi. Logout thu hồi theo phiên. Hạ TTL access về 10–15 phút và đặt sai số theo đồng hồ cụm. Regression test trên hai replica xác nhận token trước hạ quyền/reset/logout không còn dùng được sau commit khi policy yêu cầu phiên hoạt động.

**Hệ quả và điều kiện đảo ngược.** Đọc DB theo xác thực tăng tải và có thể làm 503 khi phụ thuộc chung lỗi. Đo p95 overhead ≤ 20 ms dưới tải mục tiêu thử nghiệm và độ trễ phát hiện thu hồi ≤ 5 giây. Khi overhead vượt ngưỡng liên tục trong 15 phút, dùng cache epoch có invalidation liên replica với cửa sổ stale đã chấp nhận bằng bài kiểm thử tương đương, hoặc duy trì tra cứu authoritative cho thao tác đặc quyền trong khi giảm truy vấn trên đường đọc phổ thông. Khi dữ liệu phiên hiện tại chưa đủ để backfill, dùng thời hạn chuyển tiếp có điểm cắt rõ rồi buộc tái đăng nhập.

### [SEC-02][High][CONFIRMED] Kết quả refresh cũ có thể thay thế phiên hiện hành hoặc phát lại yêu cầu dưới tài khoản khác

**Vị trí.** `ai-it-service-desk-web/src/shared/api/apiClient.ts :: response interceptor:76`.

```ts
          if (!refreshPromise) {
            refreshPromise = configuration
              .refreshAccessToken(refreshToken)
              .then((result) => {
                if (result?.token) {
                  configuration?.onTokenRefreshed?.(result.token, result.refreshToken);
                  return result.token;
                }
```

**Kiểm chứng phản biện.** Single-flight trong một tab có dụng ý tốt, giảm refresh trùng trong gia đình token xoay. Request interceptor lưu phiên đã gửi, `sessionStore.expire` so token/version, `AuthProvider` hủy truy vấn và xóa cache khi session đổi. Response interceptor lấy refresh token theo phiên hiện hành sau 401, dùng `refreshPromise` toàn module, ghi token trả về vô điều kiện qua `app/bootstrap.ts :: bootstrap:13` và gọi lại `apiClient(config)` ở dòng 96. `useTicketWrite` và `useArticleWrite` có kiểm tra phiên khi nhận kết quả. Kiểm tra đó nằm sau chỗ gửi lại HTTP, nên không đảm bảo state chưa được ghi. API, JWT và DB sẽ bảo vệ tài nguyên theo đúng danh tính trên request tới trung tâm. Chúng không thấy danh tính của ý định UI trước khi phiên đổi.

**Điều kiện rủi ro và tác động.** Hai sự kiện trùng thời gian gồm refresh hoặc phản hồi 401 đang xử lý và logout/chuyển tài khoản ở trình duyệt, kể cả đồng bộ storage giữa các tab. Phiên cũ có thể tái xuất hiện trên trình duyệt đang dùng chung. Với thao tác mà danh tính mới được phép làm, backend có thể ghi dưới actor sai so với ý định. Khi danh tính mới không có quyền trên tài nguyên, policy và query scope phía server vẫn từ chối.

**Vá và kiểm chứng.** Dùng định danh thế hệ đăng nhập riêng, giữ ổn định qua refresh của cùng phiên và đổi khi login/logout/chuyển tài khoản. Việc chia sẻ promise, cập nhật kết quả bằng so-sánh-rồi-ghi và replay đều phải ràng buộc với thế hệ gốc. Hủy yêu cầu cũ hoặc báo hết phiên khi không còn khớp. Đặt kiểm thử với promise trì hoãn và hai danh tính giả lập, kiểm rằng token phiên hiện hành không bị thay, không phát request mới từ mutation cũ, và lỗi 401 đồng thời trong cùng phiên vẫn chỉ gọi refresh một lần. Kiểm thêm hai tab dùng refresh rotation để không biến retry hợp lệ thành tự thu hồi family.

**Hệ quả và điều kiện đảo ngược.** Hủy hành động khi account switch có thể mất form đang soạn. Auth/client cần giữ chính sách xóa cache dữ liệu riêng tư và phân biệt refresh nội bộ với thay actor. Nếu telemetry cho thấy cùng phiên có >1% refresh phải buộc đăng nhập lại trong 7 ngày vì xoay đồng thời giữa tab, bổ sung điều phối kiểu Web Locks/BroadcastChannel hoặc tăng tính chịu lặp trong refresh theo mô hình session đã review. Kiểm đầy đủ browser mục tiêu trước khi chọn Web Locks.

### [SEC-03][Medium][CONFIRMED] Tệp được công bố theo MIME khai báo và metadata

**Vị trí.** `ai-it-service-desk/src/backend/Modules/Ticketing/Application/ConfirmAttachmentUpload/ConfirmAttachmentUploadUseCase.cs :: VerifyObject:97`.

```csharp
    private static void VerifyObject(StoredObject? value, AttachmentUploadGrant upload)
    {
        if (value is null) throw new ArgumentException("Chưa tìm thấy tệp đã tải lên.");
        if (value.Size != upload.FileSizeBytes || value.Size <= 0 || value.Size > 10 * 1024 * 1024 ||
            string.IsNullOrWhiteSpace(value.ContentType) ||
            !string.Equals(value.ContentType.Split(';')[0].Trim(), upload.ContentType.Split(';')[0].Trim(), StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("Kích thước hoặc loại tệp thực tế không khớp yêu cầu upload.");
    }
```

**Kiểm chứng phản biện.** Ký POST policy giảm traffic qua API, giới hạn kích thước và ràng buộc key/Content-Type. `GenerateAttachmentUploadUrlUseCase` kiểm extension; `ConfirmAttachmentUploadUseCase` kiểm ETag, actor, grant, scope, kích thước và metadata, sau đó lưu attachment. Không có bước đọc và nhận dạng nội dung tại bước xác nhận đó. `MinioObjectStorageService.GetPresignedDownloadUrlAsync` ký bucket/key/expiry. `openDownloadUrl.ts :: openDownloadUrl` thêm `download` vào thẻ a, một thuộc tính trình duyệt không đảm bảo lời hứa tải tệp khác origin. Không có kết luận thực thi tại origin Web. [Quy tắc điều hướng và download của chuẩn HTML](https://html.spec.whatwg.org/multipage/links.html#downloading-resources)

**Điều kiện rủi ro và tác động.** Một tài khoản có quyền đính kèm cung cấp nội dung không tương ứng với thuộc tính khai báo, người đọc phiếu mở tập tin. Uploader vẫn phải có đúng quyền tài nguyên. Điểm xử lý tệp của Agent và Requester cùng phiếu tiếp nhận nội dung chưa xác minh. URL tải có hiệu lực 3.600 giây theo `GetAttachmentDownloadUrlUseCase`, tiếp tục là bearer capability cho đúng object trong thời hạn.

**Vá và kiểm chứng.** Tập trung policy ở biên `pending → attachment`, ràng buộc extension với MIME do server nhận biết, dùng đọc đầu tệp có giới hạn cùng validation chuyên định dạng khi magic bytes không đủ. Với ZIP và DOCX, đặt giới hạn số entry và lượng giải nén trước kiểm tra sâu. Scanner nếu bắt buộc thì giữ trạng thái quarantine và chặn ký download cho đến verdict đạt. Dùng `Content-Disposition: attachment` phía response và storage origin riêng. Kiểm bằng fixture sạch và fixture metadata không khớp, đồng thời xác nhận tệp giữ nguyên scope, idempotency, quota và khóa ETag.

**Hệ quả và điều kiện đảo ngược.** Scanner đồng bộ làm tăng độ trễ và tệp container nặng dễ gây backlog. Nếu p95 confirm vượt 2 giây trong 15 phút ở tải pilot, chuyển phần scan chậm sang worker có deadline và fail-closed, giữ kiểm magic bytes nhanh ở biên. Nếu quy trình sử dụng chỉ cần ảnh/txt, thu hẹp allowlist trước khi đầu tư scanner đa định dạng.

### [SEC-04][High][HYPOTHESIS] Bảo vệ TLS của bề mặt công khai chưa được chứng minh

**Vị trí.** `supportflow-ai-infra/nginx/conf.d/default.conf :: server (web/API):12`.

```nginx
server {
    listen 80;
    server_name localhost;

    # Security headers
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "SAMEORIGIN" always;
```

**Kiểm chứng phản biện.** HTTP từ reverse proxy đến container là lựa chọn hợp lệ khi TLS terminate ở lớp ngoài và cổng đúng bind. `deploy/compose.release.yml:215` công bố cổng Web/API, listener storage mặc định loopback ở dòng 216. `default.conf` ghi rõ cần terminate HTTPS ở ngoài cho listener storage. Cấu hình Kestrel không có HTTPS enforcement trong `Program.cs`. Header cứng hóa hiện tại có tác dụng nhưng chưa xác minh mã hóa nối trình duyệt. Tình huống liên quan tới nơi triển khai thực sự còn mở.

**Thiếu.** Cấu hình/manifest ingress của môi trường thật, TLS certificate chain và redirect, ACL/port mapping, origin công khai mà Web/API/MinIO (hoặc R2 khi chuyển đổi) sử dụng, và cấu hình tin proxy sau TLS termination.

**Điều kiện rủi ro và tác động.** Client thực tế truy cập qua HTTP trên mạng dùng chung sẽ đưa credential phiên hoặc nội dung tệp qua chặng chưa mã hóa. Browser và dịch vụ storage đều thuộc ranh giới này.

**Vá và kiểm chứng sau spike.** Chứng minh sơ đồ hop và đòi HTTPS ở đúng edge, chỉ bind backend vào mạng riêng, chuyển HTTP công khai sang HTTPS hoặc từ chối, ngăn mixed content, kiểm tra thu hồi chứng thư và chọn HSTS ngắn trong đợt đầu. Kiểm chặng tải tệp riêng bằng cấu hình đã redact, hợp đồng URL ký và smoke chức năng được phê duyệt trong staging.

**Hệ quả và điều kiện đảo ngược.** HTTPS/HSTS sai origin có thể chặn đăng nhập hoặc chữ ký tải tệp do host/protocol lệch. Nếu production đã hạn chế toàn bộ HTTP vào loopback/mạng riêng, TLS public và test origin đều đạt, hạ mục này khỏi backlog vá, giữ baseline ingress trong release gate. Nếu một khách hàng dùng host dev nội bộ HTTP, giữ profile riêng và dữ liệu giả.

### [SEC-05][High][HYPOTHESIS] Khóa rate limit của bản đóng gói có thể là IP gateway dùng chung

**Vị trí.** `ai-it-service-desk/src/backend/Modules/Identity/Presentation/AuthRateLimiting.cs :: IpPartition:114`.

```csharp
    private static RateLimitPartition<string> IpPartition(HttpContext context, Func<AuthRateLimitOptions, int> permitLimit)
    {
        var options = context.RequestServices.GetRequiredService<IOptions<AuthRateLimitOptions>>().Value;
        var address = context.Connection.RemoteIpAddress;
        if (!options.Enabled || address is null)
            return RateLimitPartition.GetNoLimiter("unlimited");
        return RateLimitPartition.GetFixedWindowLimiter(address.ToString(), _ => new FixedWindowRateLimiterOptions
        {
```

**Kiểm chứng phản biện.** Tách hạn mức IP và email giúp chống lạm dụng dù một lớp có sai cấu hình. `Program.cs` cấu hình `KnownProxies/KnownIPNetworks` và chạy forwarded headers trước limiter. `supportflow-ai-infra/compose.yaml:111` và `:138` khai báo reverse proxy network. Hai manifest trong `supportflow-ai-infra/deploy` và các appsettings đang xét không khai báo trust tương tự, dù NGINX truyền `X-Forwarded-For`. ASP.NET Core mặc định chỉ tin loopback cho forwarded headers. Limit theo IP mặc định 60/60 giây cho nhóm đăng ký/đăng nhập/quên/reset, refresh dùng policy riêng 120/60 giây. Bộ đếm cục bộ theo tiến trình. Lockout password và OTP quota trong DB giảm brute force theo mục tiêu, chưa sửa gộp IP khiến người dùng hợp lệ cùng thấy 429. Bốn điểm dùng policy IP chung là register, login, forgot-password và reset-password ở `AuthEndpoints.MapAuthEndpoints`. [Microsoft về proxy tin cậy trong ASP.NET Core 10](https://learn.microsoft.com/en-gb/aspnet/core/host-and-deploy/proxy-load-balancer?view=aspnetcore-10.0)

**Thiếu.** Compose sau overlay của môi trường chạy, địa chỉ gateway đã resolve, hop count và trusted proxies, dữ liệu định danh phân vùng limiter đã ẩn PII trên hai replica. Nếu release dùng profile khác thì kiểm tra đúng digest đang phát hành.

**Điều kiện rủi ro và tác động.** Nếu hai client từ nguồn khác nhau bị tính chung địa chỉ gateway thì đụng quota ngay cả khi họ không chia sẻ IP công khai. Đứt đăng nhập/khôi phục của nhiều người vào cùng thời điểm, hoặc khi gateway và replica đổi cấu hình làm hạn mức tăng ngoài dự tính.

**Vá và kiểm chứng sau spike.** Tạo cấu hình trusted proxies/narrow CIDR từ deployment, chỉ cho phép route qua gateway ở biên mạng. Đo phân vùng từ hai nguồn hợp lệ, xác nhận header bên ngoài phạm vi tin cậy không đổi IP hữu hiệu, chịu NAT của đội vận hành. Khi cần giá trị chung theo cụm, đánh giá thêm limiter tại edge trước khi thêm phụ thuộc phân tán.

**Hệ quả và điều kiện đảo ngược.** Tin dải mạng quá rộng làm sai ranh giới nguồn, dải tĩnh quá hẹp có thể làm hỏng luồng khi thay gateway. Khi overlay chứng minh phân vùng đúng qua hai replica và 429 ở tải hợp lệ <0,1% trong 7 ngày, chỉ giữ regression test hồ sơ phát hành. Nếu traffic đi qua một reverse proxy chung mà client IP thực không khả dụng, đặt limiter cho đường xác thực tại edge có danh tính nguồn và giữ lớp account trong DB.

### [SEC-06][Medium][CONFIRMED] Digest OTP không chứa bí mật riêng của máy chủ

**Vị trí.** `ai-it-service-desk/src/backend/Modules/Identity/Application/ForgotPassword/PasswordResetCodeIssuer.cs :: IssueAsync:28`.

```csharp
        var now = clock.UtcNow.UtcDateTime;
        var rawOtp = RandomNumberGenerator.GetInt32(100000, 1000000).ToString(System.Globalization.CultureInfo.InvariantCulture);
        var otp = OtpCode.Issue(normalizedEmail, OtpCode.ResetPasswordPurpose, TokenHasher.Hash(rawOtp), now);
        if (!await otpStore.TryIssueAsync(otp, OtpCode.MaxIssuedPerHour, now.AddHours(-1), cancellationToken))
        {
            return;
        }
```

**Kiểm chứng phản biện.** Cách lưu hash cùng helper cho refresh token tránh plaintext và hợp lý với refresh entropy cao. `TokenHasher.Hash` là SHA-256 trực tiếp. OTP 6 chữ số có không gian nhỏ. `OtpCode.Matches` dùng fixed-time, `PasswordResetGateway` khóa dòng và đếm sai tối đa 5 lần, TTL 15 phút, `PostgresOtpCodeStore` hạn chế cấp và chỉ để một mã hợp lệ. Các lớp này chặn chạy online nhưng không thay đổi thuộc tính digest khi kho dữ liệu đọc bị lộ.

**Điều kiện rủi ro và tác động.** Lộ bản sao DB chứa digest OTP còn hiệu lực và actor có khả năng gọi luồng reset. Tài khoản có yêu cầu đặt lại đang mở chịu rủi ro cao hơn tài khoản còn lại. Điều kiện tiên quyết là sự cố truy cập dữ liệu, do đó xếp Medium.

**Vá và kiểm chứng.** Giữ `TokenHasher.Hash` cho refresh. Dùng HMAC cho OTP với pepper riêng lấy từ secret manager, tách mục đích và đích email, thêm version khóa. Khi rollout, xác thực digest cũ trong thời gian ≤ TTL hoặc hủy mã cũ cho phép phát lại mã mới. Kiểm với hai địa chỉ, mục đích và hai phiên bản khóa, xác nhận số lượt sai và tính tiêu thụ một lần qua hai replica.

**Hệ quả và điều kiện đảo ngược.** Lỗi cung cấp/rotate pepper làm khách hàng không reset được. Nếu secret manager chưa thể đồng bộ khóa liên replica, giữ vận hành reset có giám sát lỗi và chuẩn bị phối hợp rotate trước khi chuyển toàn bộ OTP. Nếu chuyển kênh reset sang token ngẫu nhiên ít nhất 128 bit và retire OTP nhỏ, tiêu chí HMAC cho mã 6 chữ số hết áp dụng.

### [SEC-07][Medium][BLIND_SPOT] Trạng thái advisory của dependency và ảnh runtime chưa có kết quả đối soát

**Vị trí.** `ai-it-service-desk-web/.github/workflows/ci.yml :: jobs.frontend:25`.

```yaml
          cache: npm
      - run: npm ci
      - run: npm run contract:check
      - run: npm run lint
      - run: npm run typecheck
      - run: npm run build
      - run: npm test
```

**Bằng chứng phạm vi.** Đã đối chiếu manifest Web, Python, các `.csproj` runtime và các workflow CI bốn kho. Web dùng `npm ci`, backend restore `--locked-mode` và Python dùng requirements runtime theo môi trường build. Đã xem chuỗi provider/npm/package/platform trong manifest. Nguồn advisory theo phiên này:

| Lệnh | Kết quả |
|---|---|
| `npm audit --json` với registry chính thức, cache trong thư mục kiểm toán | `[CLI_UNAVAILABLE: ENOTFOUND registry.npmjs.org]` |
| `dotnet list … package --vulnerable --include-transitive --no-restore` với nguồn NuGet chính thức | `[CLI_UNAVAILABLE: api.nuget.org không phân giải được tên miền]` |
| `python -B -m pip_audit --version` | `[CLI_UNAVAILABLE: No module named pip_audit]` |

**Điều kiện rủi ro và tác động.** Cần biết chính xác dependency theo ảnh/digest chạy và dữ liệu advisory tương ứng trước khi gán ảnh hưởng có thể vươn tới production. Lệnh CLI chưa có kết quả bao phủ runtime hoặc package hệ điều hành của container.

**SPIKE và hệ quả.** Dùng runner có dữ liệu advisory tin cậy, danh sách resolved dependencies được tái lập từ lock và SBOM theo từng digest đang phát hành. Tách phát hiện runtime và dev/build, kiểm tra khả năng đi tới đường mã bị ảnh hưởng trước khi sắp ưu tiên vá. Ngưỡng kích hoạt xử lý riêng là advisory High/Critical với đường chạy được xác nhận hoặc không thể chứng minh giảm thiểu. Nếu runner offline, đánh giá từ snapshot DB advisory có ngày cập nhật, hạn chế dùng mức độ để chặn release khi feed hết hạn hoặc kết quả chỉ thiếu metadata.

### [SEC-08][High][HYPOTHESIS] Mẫu triển khai chứa khóa ký JWT được validator chấp nhận

**Vị trí.** `supportflow-ai-infra/deploy/example.env :: JWT_SECRET_KEY:19`, cùng cấu hình ở `supportflow-ai-infra/deploy/.env.example:19`. Giá trị bí mật đã che trong trích đoạn.

```dotenv
# Security & JWT (Ít nhất 32 bytes UTF-8)
JWT_SECRET_KEY=[REDACTED]
JWT_ISSUER=supportflow-auth
JWT_AUDIENCE=supportflow-api
JWT_EXPIRY_MINUTES=1440
```

**Kiểm chứng phản biện.** `deploy/README.md:20` chỉ dẫn sao chép mẫu rồi cấu hình khóa ngẫu nhiên và mật khẩu mạnh. Compose kiểm biến có mặt và truyền vào validator. So sánh tại chỗ, chỉ lấy boolean, cho thấy hai mẫu đồng giá trị, đáp ứng tối thiểu 32 byte và không chứa marker bị từ chối bởi `JwtOptionsValidator.Validate`. Khi đã cấp khóa ngẫu nhiên riêng, bằng chứng ở mẫu không chứng minh khóa của môi trường bị lộ.

**Thiếu.** Kết quả đối chiếu chỉ trả đạt/trượt trong secret store của từng môi trường, cấu hình nguồn cấp khóa, lịch sử rotation và thói quen dùng mẫu copy. Cần kiểm cả DB, MinIO và bearer AI trong nhóm cấu hình mẫu với phạm vi ảnh hưởng riêng theo từng bí mật.

**Điều kiện rủi ro và tác động.** Môi trường nào nhận khóa public nằm ngay trong file mẫu sẽ đánh mất chốt xác thực issuer/signature hiện có. Tác động có thể ra toàn workspace và thao tác của Admin, tùy nơi nạp khóa và quyền tiếp cận hệ thống.

**Vá và kiểm chứng sau spike.** Đổi mẫu thành giá trị trống/chỗ giữ chỗ khiến Compose hoặc validator fail-closed. Kiểm định mẫu và môi trường theo fingerprint chỉ ở trong runner của chủ sở hữu. Nếu phát hiện khóa trùng, rotate tất cả replica đồng bộ trong thời gian chuyển tiếp đã định, đánh giá thu hồi các phiên và xem audit trail theo chính sách sự cố. Nghiệm thu gồm release mới khởi động với khóa được cấp riêng, mẫu công khai bị từ chối và không có raw secret đi vào log/report.

**Hệ quả và điều kiện đảo ngược.** Reject mẫu làm các môi trường demo đang dùng nó dừng khởi động, rotate khóa ảnh hưởng toàn bộ access token. Nếu phạm vi ảnh hưởng hiện trường rỗng và mọi môi trường đã có khóa độc lập, giữ guardrail validate mẫu và chuyển phần xoay khẩn khỏi backlog. Nếu đường rollback buộc dùng khóa đã biết hoặc cùng khóa mẫu, rollback binary với khóa mới hoặc tạm cô lập môi trường.

### [SEC-09][Medium][CONFIRMED] Email tự khai được đánh dấu đã xác minh khi tạo Requester

**Vị trí.** `ai-it-service-desk/src/backend/Modules/Identity/Infrastructure/IdentityAccountGateway.cs :: CreateRequesterAsync:19`.

```csharp
        if (await users.FindByEmailAsync(email) is not null)
            return new(null, ["Email is already registered."]);
        await using var transaction = await context.Database.BeginTransactionAsync(cancellationToken);
        var user = new IdentityUser { UserName = email, Email = email, EmailConfirmed = true };
        var created = await users.CreateAsync(user, password);
        if (!created.Succeeded) return new(null, created.Errors.Select(e => e.Description).ToArray());
        var assigned = await users.AddToRoleAsync(user, RoleNames.Requester);
```

**Kiểm chứng phản biện.** Self-service Requester là mục tiêu luồng demo và API ép role bằng code. `AuthEndpoints.MapAuthEndpoints` cho đăng ký anonymous có IP limit. `RegisterUserUseCase.ExecuteAsync` cấp access JWT sau khi tạo, không có trạng thái chờ chứng minh sở hữu hộp thư. Email trùng trả lỗi khác ngay trong gateway nên còn làm lộ việc đã tồn tại account. OTP reset gửi về hộp thư sau đăng ký không chứng minh ai đã sở hữu hộp thư tại thời điểm tạo. Scoped ticket tránh lộ dữ liệu ticket của account đã tồn tại.

**Điều kiện rủi ro và tác động.** Người chưa có tài khoản có thể khai một địa chỉ chưa được dùng và hoạt động dưới nhãn email đó. Điều này làm sai danh tính trên luồng hỗ trợ và có thể gây từ chối đăng ký của chủ hộp thư thật. Khả năng thăng Agent/Admin bằng bước đăng ký đã bị loại trừ.

**Vá và kiểm chứng.** Production nội bộ chọn bước mời/kích hoạt hoặc trạng thái pending verification, xác minh một lần trước khi cấp phiên có quyền tạo phiếu. Chuẩn hóa email ở DB và phản hồi đăng ký/đăng ký lại chung cho account active và pending. Kiểm unique normalized email, mã xác minh hết hạn/single-use và việc một address chưa xác minh không tạo được phiếu trên production profile. Giữ profile demo riêng theo quyết định sản phẩm.

**Hệ quả và điều kiện đảo ngược.** Phụ thuộc vào kênh email có thể chặn onboarding và sinh chi phí trợ giúp. Nếu ≥2% lời mời hợp lệ chưa tới trong 15 phút suốt 7 ngày, ưu tiên vận hành SMTP/queue và cung cấp đường mời thủ công đã được phân quyền. Thay xác minh email bằng SSO/invitation đã chứng minh địa chỉ khi mô hình định danh doanh nghiệp được chốt.

## Nghi vấn đã kiểm tra và bác bỏ · 8

| Nghi vấn | Điểm bác bỏ trong mã nguồn |
|---|---|
| Tự nâng thành Agent/Admin khi đăng ký | `ai-it-service-desk/src/backend/Modules/Identity/Infrastructure/IdentityAccountGateway.cs :: CreateRequesterAsync` chỉ gán `RoleNames.Requester` và use case chỉ đưa các trường email, mật khẩu và họ tên tới gateway. |
| Bỏ role Admin của tài khoản quản trị cuối cùng | `ai-it-service-desk/src/backend/Modules/Identity/Infrastructure/IdentityAccountGateway.cs :: AssignRolesAsync` khóa hàng role Admin trong transaction để kiểm lại số Admin trước khi bỏ vai trò. |
| Requester truy xuất phiếu người khác bằng ID | `ai-it-service-desk/src/backend/Modules/Ticketing/Infrastructure/TicketScopeQuery.cs :: Apply` áp `RequesterId` cho `OwnTickets` trước khi `PostgresTicketQueries` trả dữ liệu. |
| Dùng bình luận công khai để ghi hoặc đọc ghi chú nội bộ | `ai-it-service-desk/src/backend/Modules/Ticketing/Presentation/TicketEndpoints.Conversation.cs :: MapTicketConversation` dùng command/route riêng và RequireAgent cho nội bộ. `ai-it-service-desk/src/backend/Modules/Ticketing/Application/AddComment/AddCommentUseCase.cs :: ExecuteAsync` luôn tạo public và `ai-it-service-desk/src/backend/Modules/Ticketing/Application/GetTicketTimeline/GetTicketTimelineUseCase.cs :: ExecuteAsync` áp cờ cần lọc trước khi đọc timeline. |
| Xin URL tải chéo ticket dựa vào StorageKey đơn lẻ | `ai-it-service-desk/src/backend/Modules/Ticketing/Application/GetAttachmentDownloadUrl/GetAttachmentDownloadUrlUseCase.cs :: ExecuteAsync` kiểm actor/scope, prefix và quan hệ tệp–phiếu trong DB trước khi ký. |
| Dùng lại OTP đã tiêu thụ hoặc không bị giới hạn số lần sai ở API | `ai-it-service-desk/src/backend/Modules/Identity/Infrastructure/PasswordResetGateway.cs :: ResetWithOtpAsync` khóa dòng, tăng bộ đếm, đánh dấu đã dùng và commit cùng đổi mật khẩu. `ai-it-service-desk/src/backend/Modules/Identity/Domain/OtpCode.cs :: IsValid` biết trạng thái, expiry và ngưỡng sai. |
| Raw HTML trong Knowledge trực tiếp chạy trong DOM | `ai-it-service-desk-web/src/features/knowledge/components/MarkdownPreview.tsx :: MarkdownPreview` render React Markdown với URL transform, không bật HTML thô. |
| Dịch vụ AI production nhận route xử lý mà không cần thông tin xác thực | `ai-service/src/supportflow_ai/api/routes/classification.py :: classify_ticket` và `ai-service/src/supportflow_ai/api/routes/knowledge.py :: prepare_index` gắn dependency auth. `ai-service/src/supportflow_ai/api/auth.py :: require_service_bearer` kiểm token. `ai-service/src/supportflow_ai/config.py :: Settings.validate_security` từ chối vô hiệu auth ngoài development/test. |

## Giới hạn thực thi

Mô hình bảo mật lấy từ mã và cấu hình đã đọc, chưa có xác nhận runtime, log, kho bí mật hoặc dữ liệu của các môi trường đang triển khai. Các tình huống rủi ro được ghi bằng tiền đề, tác động và điều kiện nghiệm thu phòng thủ. CLI .NET báo thông điệp cài chứng chỉ phát triển khi khởi chạy profile audit lần đầu. Kiểm tra chỉ đọc sau đó không thấy chứng chỉ trong `Cert:\CurrentUser\My` và không thấy localhost trong `Cert:\CurrentUser\Root` của môi trường truy cập được. Không có lệnh trust được chạy. [Hành vi first-run của CLI .NET](https://learn.microsoft.com/en-us/dotnet/core/tools/dotnet-environment-variables#dotnet_generate_aspnet_certificate)

<!-- PHASE_COMPLETE -->
