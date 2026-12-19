# Sổ tay vận hành hạ tầng

Đối chiếu ngày 21/11/2026 với Infra `df08561`, Backend `3640c33` và AI Service `b35f08b`. Quy trình dưới đây dùng để kiểm tra đích, sao lưu, diễn tập phục hồi và chẩn đoán. Kết quả vận hành gắn với môi trường và ứng viên cụ thể. [Tạo ứng viên phát hành](../release-and-storage.md) · [Chạy hệ thống](../../deploy/README.md) · [AWS S3 offsite backup](aws-s3-offsite-backup.md)

## Chọn đúng stack

Chạy từ gốc `supportflow-ai-infra`. Đặt `stack_context` bằng tên Docker context đã xác minh cho đích. Chọn **một** trong ba khối Bash theo stack đang vận hành.

**Phụ trợ local**

```bash
stack=(docker --context "${stack_context:?Cần context đã xác minh}" compose --env-file .env -f docker-compose.yml -p supportflow-infra)
```

**Toàn hệ thống build từ checkout**

```bash
stack=(docker --context "${stack_context:?Cần context đã xác minh}" compose --env-file deploy/.env -f deploy/compose.system.yml -p supportflow-system)
```

**Release theo digest**

Thay `RELEASE_ID` bằng ID đang dùng ở đích trước khi chọn khối này.

```bash
release_id='RELEASE_ID'
stack=(docker --context "${stack_context:?Cần context đã xác minh}" compose --env-file deploy/.env --env-file "releases/$release_id/images.env" -f deploy/compose.release.yml)
```

Release mặc định theo tên project `supportflow-staging` hoặc `supportflow-production` từ `DEPLOY_ENV`. Nếu đã dùng `-p` khi tạo stack, thêm đúng tên đó vào mảng `stack`. Xác nhận đích từ hồ sơ vận hành và `ps`. Volume và network đã đặt tên tường minh vẫn dùng tên đó khi đổi project. Stack CI dùng cặp tệp và vòng đời riêng. [Phân loại cấu hình](../release-and-storage.md)

```bash
docker --context "$stack_context" context show
"${stack[@]}" config --quiet
"${stack[@]}" ps --all
```

Output cấu hình được render có thể chứa bí mật. Dùng `config --quiet` để kiểm cú pháp. Khi cần ghi log, ghi mốc, dịch vụ, mã lỗi và định danh tương quan đã rà.

## Vai trò cơ sở dữ liệu khi phát hành

`compose.release.yml` dùng `MIGRATOR_DATABASE_CONNECTION_STRING` cho `migration`/`seed-roles` và `APP_DATABASE_CONNECTION_STRING` cho hai API cùng Worker. `POSTGRES_USER`/`POSTGRES_PASSWORD` chỉ khởi tạo tài khoản quản trị ban đầu của container PostgreSQL; không dùng chúng cho ứng dụng. `DEPLOY_ENV` tách tên hạ tầng và dữ liệu.

1. Khởi tạo PostgreSQL 17 + pgvector 0.8.1 sạch và chạy `scripts/sql/provision_postgres_roles.sql` (từ repo `ai-it-service-desk`) bằng tài khoản admin `POSTGRES_USER` (`servicedesk`), truyền biến `-v migrator_password=...` và `-v app_password=...`. Role `servicedesk_migrator` làm owner của schema `public`, còn role runtime `servicedesk_app` chỉ có `CONNECT` (không `TEMP`, không `CREATE`), `USAGE` trên `public`, `SELECT/INSERT/UPDATE/DELETE` trên bảng ứng dụng, `USAGE/SELECT` trên sequence, `EXECUTE` trên function và nhận quyền mặc định qua `ALTER DEFAULT PRIVILEGES FOR ROLE servicedesk_migrator`. Giữ chuỗi kết nối trong file env/kho bí mật ngoài Git.
2. Trước khi bật API/Worker, chạy `migration` bằng `servicedesk_migrator`, sau đó chạy `scripts/sql/lockdown_post_migrate.sql` (khóa bảng `public."__EFMigrationsHistory"`, thu hồi `PUBLIC` và quyền `TRUNCATE/REFERENCES/TRIGGER`/`UPDATE` sequence), tiếp theo chạy `seed-roles` + `bootstrap-admin` (khi khởi tạo) bằng `servicedesk_migrator`, rồi xác minh bằng `scripts/sql/verify_postgres_roles.sql` (dưới `servicedesk_migrator`) và `scripts/sql/verify_app_runtime_boundaries.sql` (dưới `servicedesk_app`).
3. Chỉ mở lưu lượng khi cả hai script đều báo `ALL ... CHECKS PASSED` trên Staging/Production và smoke test API + Worker với `servicedesk_app` thông suốt. [Runbook tách quyền PostgreSQL (Backend)](https://github.com/supportflow-ai/ai-it-service-desk/blob/main/docs/runbooks/postgresql-role-provisioning.md) · [Compose release](../../deploy/compose.release.yml) · [Quyền trong PostgreSQL 17](https://www.postgresql.org/docs/17/ddl-priv.html)

## 1. Sao lưu và phục hồi cơ sở dữ liệu (PostgreSQL)

### Sao lưu

Kiểm tra Docker context, project, dịch vụ `postgres`, host và tên database trước khi lấy bản sao. Chọn đường dẫn mới ngoài kho mã trong thư mục bảo vệ của môi trường. Các lệnh dùng Bash/WSL để giữ luồng byte của archive. Biến `POSTGRES_USER` và `POSTGRES_DB` được đọc trong container từ cấu hình đã nạp.

```bash
backup='/duong-dan-duoc-bao-ve/servicedesk-YYYYMMDDTHHMMSSZ.dump'
(
  umask 077
  set -o noclobber
  "${stack[@]}" exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$backup"
) &&
test -s "$backup" &&
"${stack[@]}" exec -T postgres pg_restore --list < "$backup" > /dev/null &&
sha256sum "$backup"
```

Chỉ ghi archive vào hồ sơ sau khi toàn bộ chuỗi thành công. Ghi thời điểm, SHA-256, phiên bản PostgreSQL, mốc migration và ứng viên. `pg_dump` bao phủ một database. Bản phục hồi còn cần quy trình role/quyền cấp ở cấp cụm, cùng bản sao object storage tương ứng với metadata đính kèm. Nếu hệ thống vẫn ghi phiếu hoặc tệp trong lúc sao lưu, ghi cách đảm bảo cùng mốc phục hồi, hoặc lập cửa sổ ngừng ghi theo kế hoạch đã duyệt. [Tài liệu PostgreSQL 17 về pg_dump](https://www.postgresql.org/docs/17/app-pgdump.html)

### Backup offsite lên Cloudflare R2

Quy trình mã hóa PostgreSQL custom archive, upload vào bucket backup riêng, tải lại kiểm SHA-256 và restore vào database disposable được mô tả tại [R2 backup/restore runbook](r2-backup-restore.md). Đây hiện chỉ là backup database; chưa bao gồm attachment objects. Không coi là recovery point đầy đủ cho tới khi có inventory và bản sao object R2 cùng điểm phục hồi.

### Diễn tập phục hồi

Dùng một cụm PostgreSQL cách ly mới, volume riêng, bản tương thích có extension cần dùng và database rỗng. Cấu hình đích không có API, Worker hay tác vụ nền đang ghi. Dùng biến `restore_context`, `restore_env`, `restore_file` và `restore_project` của đích diễn tập đã chuẩn bị. Hai đường dẫn env và Compose là đường dẫn tuyệt đối. Kiểm project và volume theo cấu hình của cụm đó, rồi đối chiếu tên DB, role và phiên bản từ kết quả truy vấn trước khi phục hồi.

```bash
restore_stack=(docker --context "${restore_context:?Cần context diễn tập}" compose --env-file "${restore_env:?Cần env diễn tập}" -f "${restore_file:?Cần Compose diễn tập}" -p "${restore_project:?Cần project diễn tập}")
"${restore_stack[@]}" ps postgres
"${restore_stack[@]}" exec -T postgres sh -c \
  'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "SELECT current_database(), current_user, version()"'
```

Sau khi checksum khớp bản đã ghi và xác nhận đích trống, phục hồi theo giao dịch. Thiết lập quyền và owner của đích thử theo chính sách của môi trường đó.

```bash
"${restore_stack[@]}" exec -T postgres sh -c \
  'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --single-transaction --no-owner --no-privileges' \
  < "$backup"
```

Đối chiếu lịch sử migration, số liệu nghiệp vụ đại diện và quyền. Thiết lập lại owner, grant và thông tin kết nối của đích trước khi chạy với role ứng dụng. Đo RPO/RTO sau khi đã đối chiếu cả DB và tệp theo phần dưới. Nếu cần phục hồi phục vụ sự cố thật, làm theo runbook Backend và ngừng tiến trình ghi ở đích trong cửa sổ đã duyệt. [pg_restore của PostgreSQL 17](https://www.postgresql.org/docs/17/app-pgrestore.html) · [Runbook Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/dev/docs/runbooks/backend-refactor-rollout.md)

### Sao lưu và phục hồi object cùng PostgreSQL

Infra sở hữu bản sao và đích storage. Backend cung cấp danh sách metadata tệp đã xác nhận cùng khóa object mà bản ứng viên đọc. Dùng cùng một **ID điểm phục hồi** cho dump PostgreSQL và bộ object tương ứng.

1. **Chốt điểm lấy bản sao.** Ghi ID ứng viên, thời điểm UTC, đích DB và storage nguồn đã kiểm. Với diễn tập dùng cửa sổ ngừng ghi, dừng cả xác nhận tệp và tác vụ sửa/xóa object trước khi chốt inventory và lấy dump. Nếu dùng snapshot trong lúc có ghi, ghi cách đảm bảo inventory và dump cùng điểm dữ liệu. Tách object pending và grant còn hạn theo chính sách lưu giữ của ứng viên.
2. **Lưu danh sách và bản sao.** Từ mốc dump, lấy inventory của các object được metadata tệp đã xác nhận tham chiếu. Ghi khóa, phiên bản object nếu có, kích thước, checksum nội dung có thể kiểm và checksum của dump/inventory. Dùng quyền đọc nguồn để sao sang nơi giữ backup được cấp phép và kiểm bản sao trước khi đóng lượt. Giữ manifest chi tiết trong kênh bảo vệ của môi trường.
3. **Diễn tập vào đích cách ly.** Chuẩn bị DB rỗng và bucket riêng của môi trường diễn tập. Xác nhận bản ứng viên sẽ dùng đúng bucket đích và giữ đúng object key mà metadata tham chiếu. Phục hồi DB cùng các object đã chốt. Dùng quyền ghi chỉ ở đích diễn tập, dừng nếu đích hoặc phạm vi bản sao chưa đúng.
4. **Đối soát trước khi mở ứng dụng.** Kiểm inventory có đủ object được metadata tham chiếu, trùng kích thước và checksum trong phạm vi đã ghi. Ghi rõ số thiếu, dư hoặc sai nội dung. Khi đã khớp, mở stack cách ly và kiểm tải xuống qua API bởi người có quyền, quyền bị từ chối và ca upload → confirm → tải xuống trên storage của ứng viên. Đo RPO từ điểm gián đoạn giả lập đến mốc dữ liệu khôi phục được và RTO đến lúc luồng nghiệp vụ đạt. Lưu kết quả, thời điểm và người xác nhận vào biên bản ứng viên.

Khi cắt chuyển sang R2, kiểm cách xử lý metadata cũ theo ADR-017 và kế hoạch cutover. Khôi phục cặp dữ liệu MinIO dùng bản sao và cấu hình tương thích của giai đoạn cũ. Sau khi ứng viên đã ghi R2, cần phương án cho cả metadata và object mới trước khi quay lui. [Kế hoạch R2](r2-storage-plan.md) · [Quay lui bản phát hành](../release-and-storage.md#quay-lui-bản-phát-hành)

## 2. Quản lý lưu trữ tệp hiện hành

**Hiện hành là Cloudflare R2 duy nhất.** Bucket, token S3, CORS và lifecycle được tạo ngoài Compose. Kiểm endpoint HTTPS, token giới hạn đúng bucket, bucket private và origin Web trước khi chạy attachment smoke. Không có MinIO service hoặc initializer trong bất kỳ profile nào.

R2 lifecycle phải xóa riêng prefix `uploads/pending/` sau một ngày; cấu hình trên bucket Cloudflare, không áp dụng cho prefix `tickets/`. Không bật public access. Đối soát metadata và object mồ côi trước khi dọn; xoay token bằng cách cấp token mới, cập nhật env/secret, kiểm tra truy cập rồi thu hồi token cũ. [Lifecycle mẫu](../../storage/pending-upload-lifecycle.json) · [Lưu trữ theo ứng viên](../release-and-storage.md)

## 3. HTTPS tại điểm vào thực tế

Cấu hình NGINX chỉ nhận Web/API trên listener ứng dụng. Trình duyệt gọi trực tiếp endpoint R2 bằng presigned URL HTTPS; không proxy qua NGINX và không mở cổng storage riêng. [Cấu hình gateway](../../nginx/conf.d/default.conf) · [Compose release](../../deploy/compose.release.yml)

Trước nghiệm thu, ghi kết quả DNS, chuỗi chứng chỉ, chuyển hướng HTTP, origin thật và quyền truy cập từ mạng đã định. Kiểm chuỗi proxy để Backend nhận đúng scheme/host trong phạm vi proxy tin cậy. Kiểm trình duyệt tải tệp thật bằng URL ký trên HTTPS, gồm CORS, xác nhận và tải xuống. Kiểm khả năng truy cập cổng trong phạm vi cấu hình được duyệt. Smoke HTTP nội bộ và kiểm cú pháp Compose chỉ là bằng chứng riêng.

## Shared AI Runtime trên Backend EC2

AI Runtime chạy trong Compose project `supportflow-ai-runtime`, tách khỏi Backend Staging/Production release stack. Runtime chỉ tham gia Docker network internal `supportflow-ai-network`, không publish port 8000, không nối database và không nhận database credentials. Backend API/Worker của mỗi môi trường gọi `http://ai-service:8000`.

Trước mỗi lần thay AI image, đối chiếu image digest đang chạy với `.deploy-state/ai-runtime/current-images.env`; không deploy nếu state file thiếu hoặc không khớp vì script rollback cần `current-images.env` để khôi phục image trước đó. Xác nhận `deploy/.env.ai-runtime` có hai token độc lập, file permission `600`, Staging token khớp Backend Staging và Production token được giữ an toàn cho Backend Production. Kiểm tra quyền đọc GHCR từ Docker daemon EC2; đăng nhập GHCR trên GitHub Actions runner không tự cấp quyền pull cho EC2.

Workflow AI-only là `.github/workflows/ai-service-deploy.yml`, dispatch trên branch `staging`, dùng immutable digest và approval GitHub Environment `production`. Đây là approval cho shared AI runtime; không phải lệnh deploy Backend Production. Backend release workflow không tự cập nhật AI runtime.

Health gate của container kiểm `/health/ready` và `/health/embedding`. Sau health gate, cần smoke request có xác thực từ từng Backend environment đang được phép hoạt động; container healthy không chứng minh Backend adapter, S2S mapping hoặc luồng ticket đã chạy thành công. Giữ classifier `rule` và embedding `local-e5` theo cấu hình hiện hành trừ khi có release/evaluation riêng được duyệt.

Runbook triển khai, preflight chỉ đọc và lệnh kiểm tra không tiết lộ secret nằm tại [Triển khai AI Service cùng Backend trên EC2](../../deploy/README.md#triển-khai-ai-service-cùng-backend-trên-ec2).

## 4. Chẩn đoán theo lớp

| Triệu chứng | Kiểm tra tại đúng cấu hình |
| --- | --- |
| Gateway trả `502` | Xem `ps --all` và nhật ký `migration`, `seed-roles`, rồi `api-1`, `api-2` và `gateway`. Xử lý lỗi job hoặc cấu hình ứng dụng trước khi tiếp tục. Readiness ở gateway có thể chỉ phản ánh API được chọn, cần kiểm từng instance |
| Trùng cổng ở máy host | Kiểm nhà cung cấp dịch vụ đang chiếm cổng. Với local, đổi cổng công bố qua env của đúng stack và cập nhật cấu hình client trên host. Với system/release, kiểm `GATEWAY_PORT` và bind address. Port mặc định trong mạng Compose giữ nguyên |
| Backend ready nhưng luồng tệp lỗi | Kiểm trạng thái storage/init, origin mà trình duyệt thật truy cập, quyền cấp URL và policy/CORS. Readiness Backend chỉ kiểm PostgreSQL |
| AI Service trả `401` | Xác nhận Bearer qua tham chiếu secret, không in token. Với system profile, Backend `Ai__BearerToken` và AI `SUPPORTFLOW_AI_SERVICE_TOKEN` cùng lấy từ `AI_S2S_BEARER_TOKEN`. Với shared AI runtime trên Backend EC2, env Staging `AI_S2S_BEARER_TOKEN` phải khớp `AI_STAGING_S2S_TOKEN` → `SUPPORTFLOW_AI_SERVICE_TOKEN`; env Production phải khớp `AI_PRODUCTION_S2S_TOKEN` → `SUPPORTFLOW_AI_ADDITIONAL_SERVICE_TOKEN`. Kiểm runtime đã nạp đủ hai token và Backend gọi `http://ai-service:8000` qua `supportflow-ai-network`. |
| AI Service trả `400` hoặc `413` | Kiểm schema v1, kiểu số nguyên của `ticketRevision` và `inputHash` với 64 ký tự hex thường. Kiểm kích thước request khi `413`. Backend tính `inputHash` từ nội dung và AI trả lại giá trị đã nhận |
| Backend loại phản hồi phân loại | Kiểm phiên bản hợp đồng và tương quan `requestId`, `ticketId`, `ticketRevision`, `inputHash`. AI Service kiểm định dạng hash. Adapter Backend kiểm giá trị trả về và schema phản hồi trước khi sử dụng |
| AI trả `503` hoặc quá hạn | Kiểm `/health/live` để xác nhận tiến trình, `/health/ready` cho classifier và `/health/embedding` nếu thử prepare Knowledge. `noop` trả `503` ở readiness phân loại. Kiểm provider, timeout và kết quả tương quan theo môi trường. Phân loại đang dùng `rule` ở Compose system/release |

Dùng `"${stack[@]}" logs --tail 80 <tên-dịch-vụ>` với tên trong Compose đã chọn. Kiểm AI qua mạng nội bộ của stack. Mã lỗi và readiness tách khỏi việc nối luồng phiếu, lưu kết quả và duyệt. [Kiến trúc AI Service](https://github.com/supportflow-ai/ai-service/blob/main/docs/architecture.md) · [Đối chiếu transport Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/dev/docs/adr/ADR-012-ai-contract-and-future-transport.md)
