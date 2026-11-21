# 05 · Lộ trình nâng cấp

## Thứ tự áp dụng sau AI-02

Cập nhật ngày 21/11/2026 theo quyết định nghiệm thu Identity, Ticketing và phân loại bằng mô hình học máy cục bộ có người duyệt trên cùng ứng viên. Ưu tiên xử lý các cổng an toàn P0 trước khi mở cho người dùng thật. Công việc AI, kiểm hợp đồng và chuẩn bị bằng chứng staging có thể tiến hành song song.

| Phần việc | Phụ thuộc và tiêu chí áp dụng |
| --- | --- |
| T-18 · Luồng AI tối thiểu trước `DEC-08` | Chốt `AI-01/03` và `DEC-09`. Nối caller, lưu gợi ý, quyền xem/duyệt và audit của Backend với Web. Phạm vi Impact/Urgency theo `AI-05`. Cấp người trực và quyền triage theo T-11 để kiểm cả ca suy giảm |
| Kiểm độ mới và lưu quyết định | Khi nhận phản hồi S2S, đối chiếu bốn trường tương quan. Khi duyệt, `inputHash` kiểm nội dung hiện hành, `expectedRevision` kiểm ghi đồng thời. Kiểm trường hợp chỉ đổi phân công, thay nội dung, thiếu quyền, từ chối chỉ ghi audit, `SEC` và fallback thủ công |
| T-12 và AI-07 · Ghim ứng viên và thu kết quả | Ghi SHA/digest, provider thực chạy, artifact và bộ dữ liệu có quyền sử dụng. Chọn mô hình và ngưỡng trên tập phát triển. Khóa mô hình, tiền xử lý, hiệu chuẩn, ngưỡng và phép đo trước khi mở test/challenge. Chạy ca Identity, Ticketing và AI trên một cấu hình staging |
| Mở rộng sau phần tối thiểu | Đánh giá Tier, tự động định tuyến và Knowledge theo các quyết định riêng. Nếu `AI-03` chọn yêu cầu theo thao tác người dùng, dùng kết quả pilot để xét đưa phân tích sang chạy nền |

Dòng P3 và các ngưỡng số T-18 dưới đây lưu đề xuất lúc kiểm toán. Dùng `AI-07` để quyết định ngưỡng chất lượng hiện hành và bảng trên để xếp việc trước `DEC-08`. [MVP](../../project/mvp.md#ghi-nhận-nghiệm-thu) · [Tích hợp Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/architecture/ai-integration-plan.md) · [TL05](chuan-hoa-tai-lieu-ai-service.md#tl05--thực-nghiệm-và-tiêu-chí-nghiệm-thu) · [Bàn giao](ban-giao-tai-lieu-d6.md)

## Phương án và dự kiến tại mốc kiểm toán

Chọn phương án A. Các ngưỡng và thời gian dưới đây dùng để lập kế hoạch pilot cho một tổ chức, với giả định đội 2–3 người và có một staging riêng. Mốc thử ban đầu đề xuất gồm 100 người dùng đồng thời, 20 req/s API trong 30 phút, 50.000 phiếu lịch sử và ít nhất một timeline 1.000 mục. Các con số này là tải thử để so sánh phương án, chưa phải dự báo 12 tháng. Trước khi cam kết go-live, đo trên dữ liệu đại diện và chốt lại SLO với chủ sản phẩm. Dùng cùng digest, migration đầu-cuối và cấu hình từng môi trường làm định danh biên bản. Thay đổi DB bắt đầu bằng cột/bảng/index bổ sung. Hai phiên bản ứng dụng phải cùng chạy được cho đến khi dữ liệu, client và rollback đã kiểm chứng.

## Quick Wins trong 1–2 ngày

1. Chụp lại digest, mốc migration và topology hiệu lực từ hồ sơ release có sẵn. Gắn bằng chứng TLS cả web lẫn attachment vào checklist T-03.
2. Khoanh quyền của token cũ bằng cách rút ngắn TTL ở canary. Quan sát tỷ lệ refresh và 401 trước khi mở rộng. Cấu hình mới chỉ đổi TTL khi phát token mới. Phần vô hiệu token đã phát xuyên replica thuộc T-01.
3. Chặn commit refresh muộn trong SPA bằng so sánh generation/actor và test refresh đang chờ khi logout hoặc đổi user. Đưa vào T-02.
4. Bổ sung phép đếm queue drop/SMTP failure và thời lượng DB theo route, dùng nhãn có cardinality thấp. Lấy baseline cho T-09, T-14 và T-15.
5. Chốt kịch bản nghiệm thu fresh DB có Admin cấp Triage, Agent thấy phiếu, Requester đọc timeline công khai. Chạy tại T-11/T-12.

## Đồ thị công việc

P0 là điều kiện mở pilot public. P1 xác nhận bất biến và luồng Must-have trước nghiệm thu. P2/P3 chạy theo số đo hoặc quyết định pilot. Cột phụ thuộc ghi các việc phải hoàn thành hoặc có quyết định đóng spike. S tương đương 1–2 ngày-kỹ-sư, M khoảng 3–7, L khoảng 8–15. Các khoảng là ước lượng sau khi chia nhỏ, chưa tính việc chờ môi trường hoặc quyết định ADR.

| Task ID | Loại | Hạng mục | RC & Finding IDs | Phase & Depends On | Độ phức tạp |
|---|---|---|---|---|---|
| T-01 | FIX | Vô hiệu phiên access và quyền cũ | RC-01, SEC-01 | 1 · P0 · — | M |
| T-02 | FIX | Ràng buộc refresh/replay vào cùng phiên SPA | RC-01, SEC-02 | 1 · P0 · — | S |
| T-03 | SPIKE | Xác thực TLS và giới hạn ingress web/API/storage | RC-04, SEC-04 | 1 · P0 · — | S |
| T-04 | SPIKE | Kiểm tra trusted proxy và rate limit giữa hai API | RC-04, SEC-05 | 1 · P0 · T-03 | S |
| T-05 | SPIKE | Diễn tập restore PostgreSQL và đối soát object | RC-04, REL-02 | 1 · P0 · — | M |
| T-19 | SPIKE | Xác minh khóa triển khai và từ chối khóa JWT mẫu | RC-04, SEC-08 | 1 · P0 · — | S |
| T-06 | FIX | Cưỡng chế DEC-05 tại Domain và UI | RC-02, BIZ-01 | 2 · P1 · — | S |
| T-07 | FIX | Bổ sung biên kiểm nội dung và chế độ tải xuống | RC-03, SEC-03 | 2 · P1 · T-03 | M |
| T-08 | FIX | Dùng OTP hash có khóa với chuyển tiếp ngắn hạn | RC-01, SEC-06 | 2 · P1 · T-01 | M |
| T-09 | FIX | Hàng reset bền có TTL và phép đo giao thư | RC-05, REL-01 | 2 · P1 · T-05, T-08 | M |
| T-10 | FIX | Khử trùng comment và note có idempotency key | RC-05, BIZ-02 | 2 · P1 · T-05 | M |
| T-11 | FEAT | Cấp/thu hồi thành viên triage có audit | RC-02, BIZ-03 | 3 · P1 · T-01, T-05, T-06 | M |
| T-20 | FIX | Xác minh email trước kích hoạt đăng ký public | RC-01, SEC-09 | 3 · P1 · T-01, T-08 | M |
| T-12 | FIX | Buộc smoke tích hợp đúng bộ digest và source | RC-04, DRIFT-02 | 3 · P1 · T-02, T-04, T-05, T-07, T-11, T-19, T-20 | M |
| T-13 | SPIKE | Đo advisory direct/transitive và SBOM image | RC-04, SEC-07 | 3 · P2 · T-12 | S |
| T-14 | FIX | Timeline phân trang cursor, giữ quyền nội bộ | RC-06, PERF-01 | 4 · P2 · T-12 | M |
| T-15 | SPIKE | Đo kế hoạch truy vấn Agent Queue | RC-06, PERF-02 | 4 · P2 · T-12 | S |
| T-16 | FIX | Đối soát object đích và điều phối dọn an toàn | RC-03, REL-03 | 4 · P2 · T-05, T-07 | M |
| T-17 | FIX | Cutover R2 theo ADR-017 và kiểm tra tệp cũ | RC-03, DRIFT-01 | 4 · P2 · T-03, T-07, T-12, T-16 | L |
| T-18 | FEAT | Pilot AI và duyệt thủ công tại mốc kiểm toán | RC-05, ARCH-01, BIZ-05 | P3 ở mốc gốc. Dùng [thứ tự theo AI-02](#thứ-tự-áp-dụng-sau-ai-02) khi triển khai | L |

## Thẻ triển khai P0 và P1

### T-01 · Vô hiệu phiên access và quyền cũ

- **Phạm vi.** `ai-it-service-desk/src/backend/Modules/Identity/IdentityModule.cs`, `ai-it-service-desk/src/backend/Modules/Identity/Infrastructure/IdentityAccountGateway.cs`, `ai-it-service-desk/src/backend/Modules/Identity/Infrastructure/JwtTokenGenerator.cs` và hai Compose triển khai.
- **Triển khai và rollback.** Giảm TTL bằng cấu hình, rồi thêm binding phiên hoặc phiên bản từ DB vào phát và xác thực. Tăng version/thu hồi trong cùng giao dịch đổi quyền hoặc mật khẩu. Nếu đổi schema, add cột nullable, backfill, triển khai reader hiểu hai dạng, phát token mới rồi chặn dạng cũ theo cửa sổ chuyển đổi có đo. Khi rollback, giữ trường mới và ngưỡng TTL an toàn, duy trì lớp từ chối token cũ hoặc dùng bản tương thích có sửa bảo mật.
- **Hệ quả và điều kiện đảo.** Đọc trạng thái làm tăng tải DB, cache làm chậm thu hồi. Nếu p95 auth tăng >20% ở canary, đổi cách đọc bằng index hoặc cache theo version có TTL đã đo. Giữ bất biến thu hồi và ngừng rollout nếu tỷ lệ refresh hợp lệ lỗi >0,5% trong 30 phút.
- **Nghiệm thu.** Bộ test PostgreSQL và HTTP trên cả hai replica kiểm quyền mới có hiệu lực, access token cũ bị từ chối trong ≤60 giây sau đổi vai trò/reset/logout theo chính sách. Đăng nhập và refresh hợp lệ vẫn chạy. JWT thiếu issuer/audience, sai thuật toán hoặc hết hạn vẫn bị từ chối.

### T-02 · Ràng buộc refresh/replay vào phiên SPA

- **Phạm vi.** `ai-it-service-desk-web/src/shared/api/apiClient.ts`, `ai-it-service-desk-web/src/app/bootstrap.ts`, `ai-it-service-desk-web/src/features/auth/hooks/AuthProvider.tsx`, `ai-it-service-desk-web/src/features/auth/lib/sessionStore.ts`.
- **Triển khai và rollback.** Capture generation/actor trước khi refresh, đối chiếu lại trước commit session, clear hoặc replay. Đổi generation khi logout/login, hủy replay mutation khi không còn phiên gốc. Rollback bằng tắt tự replay và yêu cầu hành động lại trong phiên mới.
- **Hệ quả và điều kiện đảo.** Request đang chờ có thể thất bại khi đổi tài khoản, đúng hành vi fail-closed. Nếu logout/đổi vai trò làm tăng lỗi client hợp lệ >0,5% trong canary, tắt tự replay và giữ generation check cho đến khi chỉnh UX.
- **Nghiệm thu.** Test có refresh promise hoàn tất muộn ở ca logout, đổi user và refresh thành công cùng user. Có 0 lần ghi đè phiên mới và 0 mutation gửi với actor khác. Ca cùng phiên trả đúng response mà không refresh lặp.

### T-03 · Xác minh TLS và phạm vi ingress

- **Phạm vi.** `supportflow-ai-infra/deploy/compose.release.yml`, `supportflow-ai-infra/deploy/compose.system.yml`, `supportflow-ai-infra/nginx/conf.d/default.conf` và cấu hình edge thật do người vận hành cung cấp.
- **Triển khai và rollback.** Đọc cấu hình, chứng thư và sơ đồ publish hiệu lực. Kiểm tra tại staging do owner cấp, dùng origin hợp lệ và xác nhận API/SMTP/storage theo sơ đồ. Nếu thiếu TLS hoặc có listener bypass, phát hành thay đổi ingress riêng có canary. Rollback về cấu hình TLS đã chứng minh; nếu chưa có cấu hình an toàn, giữ kênh nội bộ tới khi sửa forward.
- **Hệ quả và điều kiện đảo.** Sai Host/cổng có thể làm chữ ký tệp hết hiệu lực. Dừng chuyển ingress nếu có bất kỳ lỗi chữ ký trong bài kiểm chứng hoặc 5xx tăng hơn 1 điểm phần trăm trong 15 phút. Nếu edge đã đáp ứng, đóng spike bằng bằng chứng và giữ cấu hình.
- **Nghiệm thu.** 100% origin web/API/storage công khai có TLS hợp lệ, tất cả HTTP công khai chuyển hướng hoặc bị chặn ngay tại biên. 0 listener backend riêng truy cập từ ngoài trong ma trận được cấp, upload/download hợp lệ qua HTTPS và không ghi URL ký trong log.

### T-04 · Đo trusted proxy và rate limit hai replica

- **Phạm vi.** `ai-it-service-desk/src/backend/Hosts/Api/Program.cs`, `ai-it-service-desk/src/backend/Modules/Identity/Presentation/AuthRateLimiting.cs`, `supportflow-ai-infra/nginx/conf.d/default.conf` và cấu hình ingress từ T-03.
- **Triển khai và rollback.** Đối chiếu chuỗi proxy, trusted IP/network và hành vi 429 trên cả hai replica bằng test kiểm soát. Nếu sai, chọn một lớp ingress thực thi ngân sách tổng, giữ lockout/quota tài khoản ở backend. Rollback cấu hình ingress theo phiên bản và giữ quota phân vùng cũ cho tới khi chính sách mới đạt nghiệm thu.
- **Hệ quả và điều kiện đảo.** Người dùng chung NAT có thể cùng chạm ngưỡng. Nếu hơn 1% login hợp lệ bị 429 trong canary, điều chỉnh burst hợp lý và giữ giới hạn tổng của nhóm route. Nếu trace cho thấy ingress hiện có đã cưỡng chế trần tổng, giữ thiết kế hiện hữu và pin cấu hình.
- **Nghiệm thu.** Với 2 replica, cùng một nguồn vượt ngân sách nhận 429 theo ngưỡng đã cấu hình. Hai nguồn thử độc lập không ăn chung quota ngoài các kiểm soát chủ đích. Chuỗi proxy không tin metadata forwarding do client cung cấp.

### T-05 · Diễn tập restore và đối soát tệp

- **Phạm vi.** Release Compose, hồ sơ điểm phục hồi, runbook Backend và quy trình [phục hồi PostgreSQL cùng object](../../infra/operations-runbook.md#sao-lưu-và-phục-hồi-object-cùng-postgresql).
- **Triển khai và rollback.** Chọn dump và bộ object cùng ID điểm phục hồi. Phục hồi vào DB rỗng và bucket cách ly. Đối soát inventory trước khi chạy thử ứng dụng. Diễn tập migration tương thích digest cũ/mới trên đích đó. Giữ snapshot/digest cũ và quay lui image khi schema, metadata và storage còn tương thích. Khi dữ liệu lệch, dừng ghi tại đích diễn tập và thử phương án phục hồi hoặc bản sửa tiếp.
- **Hệ quả và điều kiện đảo.** Backup tách môi trường tăng chi phí và cần kiểm soát truy cập. Nếu hai lần diễn tập đạt mục tiêu, giữ giải pháp hiện có và lưu evidence. Nếu RTO/RPO trượt hai lần, áp dụng N-01 và chặn mở rộng.
- **Nghiệm thu.** Đối soát toàn bộ tệp đã xác nhận trong phạm vi điểm phục hồi, với số object thiếu hoặc sai nội dung bằng 0. Chọn 20 tệp đại diện hoặc toàn bộ nếu ít hơn để thử tải qua API. Ghi ID điểm phục hồi, thời điểm, digest và mốc migration. Đo RPO và RTO theo ngưỡng đã chốt. Mốc đề xuất của kiểm toán là RPO ≤24 giờ và RTO ≤4 giờ.

### T-06 · Cưỡng chế DEC-05

- **Phạm vi.** `ai-it-service-desk/src/backend/Modules/Ticketing/Domain/Ticket.cs`, `ai-it-service-desk/src/backend/Modules/Ticketing/Presentation/TicketEndpoints.Assignment.cs`, `ai-it-service-desk/tests/ServiceDesk.IntegrationTests/TicketLifecycleEndpointTests.cs` và capability/nút thao tác ticket Web.
- **Triển khai và rollback.** Dùng một guard Domain cho các entrypoint phân công bị DEC-05 ràng buộc, căn chỉnh hiển thị và lỗi nghiệp vụ theo contract. Giữ schema và hợp đồng revision, giữ ứng dụng cũ đọc được. Khi lỗi UI có thể quay lại renderer cũ và vẫn giữ guard. Trường hợp chính sách thay đổi cần DEC mới và test tương ứng.
- **Hệ quả và điều kiện đảo.** Agent phải reopen một số phiếu để điều phối lại. Nếu >5% phiếu Resolved thật cần chuyển người trước khi close trong 30 ngày, Product review ngoại lệ có audit, giữ guard hiện tại trong khi chưa có quyết định mới.
- **Nghiệm thu.** Bảng kiểm trạng thái bao gồm Open, In Progress, Resolved, Closed, Cancelled và đúng mọi transition cho phép trong DEC-05. Mọi thao tác cấm không đổi owner/revision hoặc tạo sự kiện thành công. UI ẩn hoặc disable hành động theo đúng capability.

### T-07 · Kiểm nội dung và download cho attachment

- **Phạm vi.** `ai-it-service-desk/src/backend/Modules/Ticketing/Application/ConfirmAttachmentUpload/ConfirmAttachmentUploadUseCase.cs`, `ai-it-service-desk/src/backend/Platform/Storage/MinioObjectStorageService.cs` và DTO upload/download hiện hữu.
- **Triển khai và rollback.** Kiểm loại nội dung của tệp cho phép trước trạng thái available, giới hạn thời gian/bytes, giữ ETag trong promote. Dùng `Content-Disposition: attachment` tại storage/edge phù hợp. Nếu cần trường trạng thái, add trước và giữ đường đọc metadata cũ. Rollback engine/adapter bằng khóa upload loại chưa được xác minh, giữ đường tải an toàn cho tệp cũ.
- **Hệ quả và điều kiện đảo.** Kiểm tra file làm tăng latency và có thể từ chối tệp hợp lệ loại hiếm. Nếu false reject >1% mẫu hợp lệ hoặc p95 confirm tăng >500 ms, chuyển phần kiểm nặng sang quarantine async khi vẫn chặn download trước khi đạt.
- **Nghiệm thu.** Bộ fixture hợp lệ và MIME sai nội dung. 100% sai bị từ chối trước publish. 0 tệp chưa xác nhận có URL tải. Tệp hợp lệ và tệp legacy đúng quyền tải với disposition phù hợp, quota và binding của grant vẫn có test.

### T-08 · Hash OTP có khóa

- **Phạm vi.** `ai-it-service-desk/src/backend/Modules/Identity/Application/ForgotPassword/PasswordResetCodeIssuer.cs`, `ai-it-service-desk/src/backend/Modules/Identity/Infrastructure/PasswordResetGateway.cs` và cấu hình secret theo môi trường.
- **Triển khai và rollback.** Thêm version key cho OTP hash hoặc biểu diễn tương đương có thể phân biệt. Writer mới dùng HMAC với secret riêng ngoài DB, gắn mục đích và định danh lần phát mã. Reader chấp nhận hash legacy trong TTL tối đa hiện hành rồi bỏ. Khi rollback reader phải hiểu bản đã phát hoặc buộc phát lại OTP, giữ secret tương ứng qua cửa sổ chuyển.
- **Hệ quả và điều kiện đảo.** Mất secret làm OTP đang hoạt động vô hiệu. Nếu rotation rehearsal làm >0,5% reset hợp lệ lỗi, dừng chuyển và giữ key ring có TTL ngắn. Nếu giải pháp provider có verifier và giới hạn tương đương, dùng provider khi đã kiểm soát dữ liệu và hành vi phiên.
- **Nghiệm thu.** Cùng OTP cho hai context tạo digest khác, mã dùng một lần và giới hạn đoán vẫn giữ cả hai replica. Sau TTL không xác thực legacy. 0 OTP, email hoặc secret ghi log trái chính sách.

### T-09 · Xử lý reset qua restart và lỗi SMTP

- **Phạm vi.** `ai-it-service-desk/src/backend/Modules/Identity/Infrastructure/PasswordResetQueue.cs`, `ai-it-service-desk/src/backend/Modules/Identity/Application/ForgotPassword/ForgotPasswordUseCase.cs`, `ai-it-service-desk/src/backend/Modules/Identity/Application/ForgotPassword/PasswordResetCodeIssuer.cs`, `ai-it-service-desk/src/backend/Hosts/Worker/WorkerServices.cs`.
- **Triển khai và rollback.** Đo drop, age và delivery trước. Mở queue PostgreSQL nếu không qua ngưỡng trong 04. Expand schema bằng bảng TTL, lease, dedup theo job ổn định. Hạn chế access email và thời hạn lưu. Khi một lần gửi có kết quả chưa xác định, không tạo OTP khác chỉ để retry. Nếu transport không hỗ trợ idempotency, quy định xử lý unknown bằng trạng thái và một lần phát lại có kiểm soát sau TTL. Khi rollback, dừng producer mới, drain hàng TTL hoặc để hết hạn theo policy rồi dùng đường cũ.
- **Hệ quả và điều kiện đảo.** DB nhận thêm write, lease có thể expire trong khi SMTP chậm. Khi p95 reset tăng >100 ms hoặc mẫu 100 yêu cầu hợp lệ có >1 tác vụ gửi quá hạn, giữ processor cũ trong pilot và chỉnh lease/backoff. Với baseline 30 ngày drop bằng 0 và lỗi SMTP <0,1%, hoàn thành telemetry và hoãn bật queue bền cho tới khi có cam kết sản phẩm.
- **Nghiệm thu.** Mô phỏng restart sau accept, SMTP tạm lỗi và timeout trên staging. Với queue bền đã bật, 100% tác vụ hợp lệ được xử lý đến trạng thái cuối trước TTL, không vượt quota, có cảnh báo drop/dead và dữ liệu hết hạn được dọn. Kiểm tra phản hồi đồng nhất cho email tồn tại và không tồn tại.

### T-10 · Idempotency cho bình luận và ghi chú

- **Phạm vi.** `ai-it-service-desk/src/backend/Modules/Ticketing/Presentation/TicketEndpoints.Conversation.cs`, `ai-it-service-desk/src/backend/Modules/Ticketing/Infrastructure/PostgresTicketTimelineStore.cs` và client ticket.
- **Triển khai và rollback.** Thêm header tùy chọn và receipt theo actor/operation/phiếu/key, fingerprint gắn nội dung. Commit receipt và comment cùng giao dịch giữ row lock hiện tại, replay vẫn kiểm scope. Đưa client mới phát key; giữ client cũ. Khi rollback tắt feature trên client, giữ ledger và schema cho tới hết TTL.
- **Hệ quả và điều kiện đảo.** Key mới cần giới hạn size/TTL, receipt có thể tăng lock wait. Nếu p95 ghi tăng >20%, chỉnh chỉ mục/cleanup hoặc áp dụng dần cho các caller sửa được. Giữ semantics replay cho key đã chấp nhận.
- **Nghiệm thu.** Mất phản hồi và retry song song trên hai API tạo đúng một timeline item cho cùng key và fingerprint. Cùng key khác payload trả xung đột. Kiểm quyền và atomicity, gồm trạng thái terminal.

### T-11 · Cấp và thu hồi quyền Triage

- **Phạm vi.** `ai-it-service-desk/src/backend/Modules/Ticketing/Infrastructure/TicketScopeQuery.cs`, `ai-it-service-desk/src/backend/Modules/Ticketing/TicketingModule.cs`, `ai-it-service-desk/tests/ServiceDesk.IntegrationTests/SupportTeamTriageAndMembershipTests.cs` và hành trình quản trị.
- **Triển khai và rollback.** Tái sử dụng schema membership/MANUAL_TRIAGE và quyền Admin. Thêm thao tác nhỏ, validate Agent active, FK/group, có actor và audit add/remove. Bổ sung API/CLI quản trị có version tách biệt khi cần, giữ endpoint hiện hữu. Giữ membership/audit dữ liệu cũ khi rollback API, thu hồi quyền bằng nghiệp vụ nếu phân công nhầm.
- **Hệ quả và điều kiện đảo.** Cấp nhóm mở khả năng đọc ticket và note theo chính sách. Dừng giao diện bulk nếu sai scope >0 hoặc use case chỉ có một quản trị cần chạy mỗi tháng; khi đó dùng đường quản trị tối thiểu có audit.
- **Nghiệm thu.** Fresh DB sau migrate/seed và bootstrap, Admin cấp nhóm cho Agent đúng vai trò. Agent thấy ticket mới, thu hồi membership mất quyền ở request tiếp theo trừ quyền trực tiếp/chủ sở hữu đã định nghĩa. 0 sự kiện ghi quyền bởi non-Admin. Audit đủ actor, đích, lúc, hành động.

### T-12 · Smoke trên đúng artifact liên kho

- **Phạm vi.** `supportflow-ai-infra/.github/workflows/ci.yml`, `supportflow-ai-infra/sources.lock.json`, `supportflow-ai-infra/scripts/assemble_release.py`, `supportflow-ai-infra/deploy/compose.release.yml`.
- **Triển khai và rollback.** Giữ lane fixture nhanh và thêm lượt kiểm trên đúng manifest ứng viên. Ghim năm digest, SHA nguồn và ID migration. Đối chiếu hash OpenAPI AI v1 riêng với cặp HTTP Backend và snapshot Web. Khi lượt kiểm lỗi, giữ digest đã nghiệm thu và hoãn phát hành cho tới khi có kết quả đạt. [Ghép manifest](../../release-and-storage.md#tạo-manifest)
- **Hệ quả và điều kiện đảo.** Hành trình dài làm CI tốn thời gian. Nếu lane thêm >20 phút hoặc flake >2% trên 20 lượt, tách thành cổng promote theo artifact, giữ lane PR nhanh và vẫn bắt buộc bằng chứng trước release.
- **Nghiệm thu.** Xác minh digest, nguồn hợp đồng, migration và kết quả đối chiếu HTTP Backend–Web. Trên cùng ứng viên chạy login/refresh, quyền triage, tạo và xử lý phiếu, upload/confirm/download, và AI `AI-02` với model thực, quyền duyệt, audit và fallback. Kiểm migration lỗi chặn khởi động và ghi kết quả quay lui. [Biên bản `DEC-08`](ban-giao-tai-lieu-d6.md#biên-bản-dec-08-cần-điền-khi-có-ứng-viên)

### T-19 · Xác minh khóa triển khai và khóa mẫu

- **Phạm vi.** `supportflow-ai-infra/deploy/example.env`, `supportflow-ai-infra/deploy/.env.example`, `ai-it-service-desk/src/backend/Modules/Identity/Infrastructure/Options/JwtOptionsValidator.cs` và kho bí mật do vận hành quản lý.
- **Triển khai và rollback.** Owner so sánh giá trị mẫu với secret deployment tại chỗ và chỉ báo trùng/khác. Nếu trùng, rotate có chủ đích, buộc đăng nhập lại theo chính sách và dùng cơ chế thay khóa tương thích trong cửa sổ ngắn chỉ cho khóa được xác minh mạnh. Thêm regression test từ chối giá trị mẫu nhưng che giá trị trong log. Khi đổi cấu hình thất bại, giữ khóa mới hoặc môi trường nội bộ và sửa tiếp.
- **Hệ quả và điều kiện đảo.** Đổi khóa ký có thể đăng xuất hàng loạt. Nếu deployment đã dùng khóa tạo ngẫu nhiên và bộ validator fail closed với mẫu, giữ cơ chế ký hiện hành và đóng spike. Nếu lỗi đăng nhập sau rotation >1% trong 15 phút, điều tra cấu hình và phát token mới, giữ nguyên việc loại khóa mẫu.
- **Nghiệm thu.** 100% environment public có bằng chứng kiểm khóa riêng, 0 khóa mẫu hoặc secret được in. Startup staging từ chối config mẫu. Nếu phát hiện trùng, mọi token do khóa bị thay ký không còn được chấp nhận sau cửa sổ cho phép.

### T-20 · Xác minh email trước kích hoạt

- **Phạm vi.** `ai-it-service-desk/src/backend/Modules/Identity/Infrastructure/IdentityAccountGateway.cs`, `ai-it-service-desk/src/backend/Modules/Identity/IdentityModule.cs`, mẫu thư và các trang đăng ký/đăng nhập của web.
- **Triển khai và rollback.** Dùng trường `EmailConfirmed` của Identity với mã dùng một lần có TTL và chính sách resend. Tách đường test/demo theo môi trường. Nếu cần metadata provisioning, add trường trước, đánh giá tài khoản hiện hữu và tránh bulk đánh dấu xác minh mới. Khi lỗi SMTP ảnh hưởng activation, chuyển đăng ký công khai sang invite có audit cho đến khi sửa.
- **Hệ quả và điều kiện đảo.** Thêm ma sát và tải SMTP. Nếu có ≥2 tuần mà delivery failure >1%, ưu tiên invite nội bộ và giữ yêu cầu chứng minh mailbox. Nếu sản phẩm chỉ dùng cấp tài khoản tập trung, tắt self-register và dùng provisioning admin.
- **Nghiệm thu.** 0 phiên của tài khoản mới chưa xác minh, mã chỉ dùng một lần và hết hạn. Đăng ký lại/resend không làm lộ tài khoản ngoài chính sách. Tài khoản cũ hợp lệ tiếp tục đăng nhập theo quy tắc chuyển đổi đã kiểm thử.

## Điều kiện thực hiện P2/P3

- **T-13.** Quét dependency đã resolve trên CI tin cậy, đối chiếu cả image digest và tạo SBOM lưu cùng release. Advisory có bằng chứng affected cần owner và mức xử lý. False positive tăng công triage, nên chỉ chặn theo package/version đã xác minh và chính sách được duyệt.
- **T-14.** Giữ API cũ trong cửa sổ tương thích. Đo 50/100 mục mỗi trang, không trùng/mất mục khi timestamp bằng nhau và 0 note sai phạm vi. Tắt UI cursor nếu phát hiện mất item, giữ route cũ và kiểm lại thứ tự.
- **T-15.** Benchmark ba biến thể requester/Agent/Admin ở tải đại diện và hai trang sâu. Nếu p95 ≤250 ms giữ query/API hiện tại. Khi thêm index theo plan, dừng nếu p95 ghi tăng >20% hoặc latency đọc không cải thiện đáng kể.
- **T-16.** Dry-run trước, kiểm DB/version ngay trước xóa. Nếu 30 ngày có 0 object mồ côi, giữ dry-run. Nếu có object hợp lệ nằm trong danh sách xóa, dừng tự động hóa và sửa tiêu chí trước.
- **T-17.** Định danh provider, giữ dual-read và bảo vệ legacy POST/shape API khi client mới chuyển sang cơ chế ký mới. Rehearse import, CORS và lifecycle từng provider. Kiểm tra tải mọi tệp mẫu, rollback writer khi có mismatch checksum hoặc download error >1% trong canary.
- **T-18 · Điều kiện tại mốc kiểm toán.** Đề xuất ban đầu dùng bộ shadow ≥100 phiếu, gồm ≥20 phiếu nhóm nhạy cảm, ≥90% khớp nhãn và 0 ca SEC tự áp dụng. Đề xuất đó dùng revision cho độ mới, timeout qua triage thủ công và theo dõi thời gian triage. Dùng [thứ tự áp dụng sau AI-02](#thứ-tự-áp-dụng-sau-ai-02) cho cổng hiện hành, gồm `inputHash`, `expectedRevision` và ngưỡng được duyệt theo `AI-07`.

## Hạng mục hoãn và ngưỡng mở lại

| ID | RC & Finding IDs | Điều kiện mở lại |
|---|---|---|
| N-01 | RC-04, DRIFT-04 | HA đa host/managed PostgreSQL. Mở khi khôi phục thử vượt RTO 4 giờ hoặc RPO 24 giờ 2 lần liên tiếp, hoặc có SLA ký đòi RTO ≤1 giờ. Đo thêm chi phí và lịch trực. |
| N-02 | RC-05, DRIFT-03 | Chỉ mục semantic Knowledge và dọn bản cũ. Mở khi Knowledge vào phạm vi release và top-10 của lexical search <80% trên ít nhất 100 câu hỏi Việt đã gán nhãn. Thử offline trước, dữ liệu cũ được giữ theo profile/version. |
| N-03 | RC-02, BIZ-04 | SLA calendar, timers và thông báo quá hạn. Mở khi có cam kết ký hoặc ≥100 ticket/tháng trong 2 tháng. Giữ cấu hình giờ làm làm điều kiện trước khi tính tín hiệu quá hạn. |
| N-04 | RC-06, PERF-03 | Đổi bộ máy tìm Knowledge. Chạy thử trigram/full-text khi ≥5.000 bài Published hoặc p95 search >300 ms trong 2 tuần với query thực. Giữ API hiện tại qua shadow benchmark. |
| N-05 | — | Multi-tenant, SSO liên tổ chức và billing. Mở nghiên cứu khi ≥2 tổ chức độc lập yêu cầu cô lập theo hợp đồng. Chỉ xây billing khi mô hình thu phí/tính hạn mức đã chốt. |
| N-06 | — | Dịch vụ độc lập và broker riêng. Dùng điều kiện chuyển A → B ở 04, đo dữ liệu thật sau tối ưu pool/query trước khi tách. |
| N-07 | — | CMDB, license và discovery tự động. Mở khi ≥2 nguồn inventory có owner, dữ liệu mẫu có ≥95% thiết bị ghép được với người dùng và có ≥30 ticket/tháng cần tra tài sản. |
| N-08 | — | Bot tự xử lý, marketplace và tích hợp đa kênh. Mở bot khi ≥30% ticket cùng nhóm lặp trong 3 tháng và false positive nghiệp vụ <1% qua 300 case shadow. Mở kênh mới khi ≥25% yêu cầu đến qua kênh đó trong 2 tháng và đã có owner chống trùng. Mở marketplace khi ≥3 tích hợp độc lập cần vòng đời plugin. |

<!-- PHASE_COMPLETE -->
