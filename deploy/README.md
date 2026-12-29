# Chạy thử toàn hệ thống và triển khai bản phát hành

## Vai trò PostgreSQL của release

`deploy/compose.release.yml` nhận hai chuỗi kết nối riêng: `MIGRATOR_DATABASE_CONNECTION_STRING` cho migrate/seed roles và `APP_DATABASE_CONNECTION_STRING` cho API/Worker. `POSTGRES_USER` cùng `POSTGRES_PASSWORD` chỉ dùng để khởi tạo tài khoản quản trị của container PostgreSQL. Tạo trước hai role riêng bằng quy trình quản trị database đã duyệt; role ứng dụng không được sở hữu schema hoặc có quyền DDL. Cấp quyền mặc định để migration tạo bảng/sequence mới mà ứng dụng vẫn dùng được. Đặt các chuỗi kết nối và mật khẩu trong secret manager hoặc env file được bảo vệ, không dùng placeholder trong môi trường triển khai.

Backend Staging, Backend Production, AI Staging và AI Production chạy trên cùng một EC2 nhưng là **bốn khối runtime độc lập**. Mỗi khối có Compose project/container namespace riêng; hai Backend có database/volume/env/ingress riêng; hai AI có image state/env/network riêng. AI Staging chỉ nối với Backend Staging qua `supportflow-ai-staging-network`; AI Production chỉ nối với Backend Production qua `supportflow-ai-production-network`. Không có network dùng chung giữa Staging và Production. AI không publish port, không tham gia public ingress, không nối PostgreSQL và không nhận DB credentials. Giữ `AI_ENABLED=false` cho đến khi từng cặp Backend/AI được kiểm tra readiness, embedding, Bearer và luồng nghiệp vụ.

## Cấu hình danh tính và hàng đợi OTP

Access token mặc định 60 phút (`JWT_EXPIRY_MINUTES=60`), refresh token 7 ngày theo quyết định ngày 28/11/2026. Kiểm tra biến môi trường thực tế khi chuẩn bị ứng viên; sửa template không đổi cấu hình đang chạy hay token đã phát.

Hai API bắt buộc dùng cùng `OTP_KEY`: 32 byte ngẫu nhiên dạng Base64, riêng với khóa JWT và ổn định qua restart. Tạo khóa trong terminal cá nhân bằng `python -c "import base64,secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())"`, lưu ở kho bí mật hoặc env riêng, không đưa khóa thật vào Git/log/chat. Mẫu env chỉ có placeholder; CI tự tạo khóa cho stack dùng một lần mà không in giá trị. Xoay khóa làm OTP và payload đang chờ theo khóa cũ mất hiệu lực; người dùng yêu cầu mã mới.

Ứng viên có migration `AddDurablePasswordResetJobs` cần chạy migrate và seed vai trò thành công trước API/Worker theo thứ tự Compose hiện hành. Không chạy Down sau khi có yêu cầu OTP đang chờ. Queue/worker OTP nằm trong hai API và phối hợp qua PostgreSQL; không cần thêm dịch vụ. Production yêu cầu `SMTP_HOST` và `SMTP_FROM_ADDRESS`; hai API nhận cùng cấu hình `SMTP_PORT`, `SMTP_ENABLE_SSL`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_NAME`. Giữ thông tin xác thực trong env riêng hoặc kho bí mật; placeholder không gửi được thư. Backend dừng khởi động nếu thiếu SMTP ở Production. Lỗi gửi vĩnh viễn được ghi thành job thất bại, không coi phản hồi tiếp nhận là email đã gửi. SMTP có thể nhận thư hai lần nếu process chết sau khi nhận thư và trước ACK; retry giữ nguyên OTP còn hiệu lực.

Các thay đổi này chỉ chuẩn bị cấu hình nguồn; không cập nhật `sources.lock.json`, digest hoặc triển khai. Smoke toàn hệ thống cần cùng SHA backend/image đã được duyệt.

Đối chiếu ngày 21/11/2026 tại Infra `df08561`. Chạy lệnh trong trang này từ gốc kho `supportflow-ai-infra`. Mỗi lượt dùng cùng Docker context, file Compose, tệp môi trường và project. Xem bảng chọn bốn hồ sơ ở [README Infra](../README.md#3-chọn-cách-chạy).

## Thử toàn hệ thống từ checkout

Dùng `deploy/compose.system.yml` khi đang phát triển hoặc cần thử đồng thời các checkout. Đặt `ai-it-service-desk`, `ai-it-service-desk-web` và `ai-service` cạnh repo Infra. Ghi SHA của cả bốn kho và thay đổi chưa commit có thể ảnh hưởng bản build. System dùng các tệp đó làm build context và cấu hình Web gọi `/api`.

Tạo `deploy/.env` từ `deploy/example.env` nếu chưa có. Điền cấu hình và bí mật cho đích thử. Mặc định Dockerfile Backend ở `src/backend/Hosts/{Api,Worker,Migrator}/Dockerfile`. Nếu thử checkout cũ, đối chiếu vị trí thực rồi dùng `BACKEND_API_DOCKERFILE`, `BACKEND_WORKER_DOCKERFILE` hoặc `BACKEND_MIGRATOR_DOCKERFILE`. Cấu trúc cũ có `src/backend/ServiceDesk.<Api|Worker|Migrator>/Dockerfile` và công cụ Database ở mốc trước đó có `src/backend/ServiceDesk.Database/Dockerfile`.

```bash
docker context show
docker compose --env-file deploy/.env -f deploy/compose.system.yml -p supportflow-system config --quiet
docker compose --env-file deploy/.env -f deploy/compose.system.yml -p supportflow-system up -d --build
docker compose --env-file deploy/.env -f deploy/compose.system.yml -p supportflow-system ps -a
docker compose --env-file deploy/.env -f deploy/compose.system.yml -p supportflow-system logs migration seed-roles
```

`up` có các tác vụ ghi schema, seed vai trò và khởi tạo storage. Xác minh đúng dữ liệu đích trước khi chạy. Kiểm mã thoát của hai tác vụ DB, trạng thái hai API và gateway. Nếu cần dừng stack thử, dùng cùng tham số với `down` để giữ volume. Tên container và volume của system có chỗ được đặt cố định trong Compose. Khi thử song song, kiểm cổng và tên tài nguyên. [Compose system](compose.system.yml) · [Sổ tay vận hành](../docs/infra/operations-runbook.md)

Gateway dùng `GATEWAY_PORT` và mặc định là 80. Với mặc định trên máy phát triển, chạy kiểm thử khói gateway như sau:

```bash
python scripts/run_smoke_tests.py --target-url http://localhost
```

Python smoke kiểm Web, backend readiness qua gateway và đường nội bộ bị từ chối theo thiết kế. AI Service trong stack dùng `rule` cho phân loại và cấu hình `local-e5` cho embedding. Kiểm `/health/ready` và `/health/embedding` từ mạng nội bộ khi cần xác nhận hai năng lực riêng. Dùng dữ liệu giả lập cho kiểm thử. [Phạm vi kiểm chứng](../docs/release-and-storage.md#kiểm-chứng-và-điều-kiện-dừng)

## Chính sách triển khai theo môi trường

| Thành phần | Luồng deploy | Approval |
|---|---|---|
| Backend Staging | Tự động sau khi CI/publish của ứng viên Staging thành công; Infra xác minh digest rồi deploy qua SSM. | Không cần phê duyệt thủ công. |
| Backend Production | Workflow `.github/workflows/production-deploy.yml`; push `main` chỉ chuẩn bị/kiểm chứng release, deploy thực tế phải dispatch với `confirm_production=DEPLOY-PRODUCTION`. | GitHub Environment `production` phải cấu hình Required reviewers. |
| AI Service dùng chung | CI chỉ build/publish ứng viên. Deploy runtime bằng workflow `.github/workflows/ai-service-deploy.yml` với release ID cụ thể. | GitHub Environment `production` phải cấu hình Required reviewers. |

Không deploy AI Service khi Backend Staging CI chạy. AI Staging và AI Production là hai runtime riêng; deploy một môi trường không recreate, restart hoặc đổi digest của môi trường còn lại.

## Staging và production theo digest

Frontend được host trên Vercel. EC2 chỉ chạy Backend và một NGINX Gateway dùng chung; không chạy frontend container và không chạy gateway riêng trong từng release stack. Hai release vẫn tách biệt theo Compose project, database, volume, credentials và image digest.

### 1. Tạo hai mạng ingress tách biệt cho Production và Staging (chỉ thực hiện một lần trên EC2)

Chọn hai subnet riêng không trùng các mạng Docker, VPN hoặc LAN trên host để Production API và Staging API không thể nhìn thấy nhau ở tầng mạng. Ví dụ dưới đây dùng gateway `172.29.240.2` (production) và `172.29.241.2` (staging); kiểm tra xung đột trước khi chạy:

```bash
docker network create --driver bridge --subnet 172.29.240.0/28 --ip-range 172.29.240.8/29 supportflow-production-ingress
docker network create --driver bridge --subnet 172.29.241.0/28 --ip-range 172.29.241.8/29 supportflow-staging-ingress
docker network inspect supportflow-production-ingress supportflow-staging-ingress
```

Hai mạng này là external network, không thuộc quyền sở hữu của bất kỳ release project nào. Gateway tham gia cả hai mạng để định tuyến HTTPS theo tên miền, còn API của mỗi môi trường chỉ tham gia mạng ingress tương ứng (`supportflow-${DEPLOY_ENV}-ingress`). Cần khai báo `ALLOWED_ORIGIN` trong `.env` của từng môi trường để Backend mở CORS đúng origin Vercel; rate-limit ingress được nạp từ `nginx/rate-limit/{http,server,api}/` và sao lưu PostgreSQL định kỳ dùng `scripts/backup_postgres.sh`.

### 2. Chuẩn bị TLS cho gateway

Cấp certificate bao phủ cả `api.vonguyenanhkiet.id.vn` và `api-staging.vonguyenanhkiet.id.vn`. Có thể dùng Cloudflare Origin CA khi các DNS record được proxy qua Cloudflare và SSL/TLS mode đặt Full (strict), hoặc certificate từ CA công khai nếu cần truy cập origin trực tiếp. Đặt hai tệp `fullchain.pem` và `privkey.pem` trong một thư mục host chỉ root đọc được; không commit certificate/private key vào Git.

Tạo `deploy/.env.gateway` từ [gateway.env.example](gateway.env.example), đặt `TLS_CERT_DIR` là đường dẫn tuyệt đối tới thư mục certificate. Gateway lắng nghe 80/443; port 80 chỉ redirect sang HTTPS. Không khởi động gateway trước khi certificate và hai tệp đã tồn tại.

### DNS trên Cloudflare

Sau khi zone `vonguyenanhkiet.id.vn` chuyển sang trạng thái Active, tạo hai bản ghi A trỏ cùng Elastic IP của EC2 Backend:
- `api` → IP Elastic của EC2.
- `api-staging` → IP Elastic của EC2.

Giữ cả hai ở DNS only trong giai đoạn nghiệm thu ban đầu. Không đổi `@` và `www`: hai hostname frontend tiếp tục trỏ về Vercel. Không trỏ `storage` về gateway; R2 custom domain/storage endpoint là luồng riêng. Chỉ bật Cloudflare proxy cho API sau khi TLS origin và cấu hình real-IP trust đã được kiểm tra.

### 3. Chuẩn bị từng release

Dùng `deploy/compose.release.yml` cùng `releases/RELEASE_ID/images.env` của ứng viên được chọn. Release manifest giữ năm image bất biến để truy vết và triển khai theo từng host. API, Worker và Database/Migrator cùng SHA Backend; `AI_IMAGE` được triển khai riêng trên AI VM, không nằm trong Compose Backend EC2. Tạo và kiểm manifest theo [hướng dẫn bản phát hành](../docs/release-and-storage.md#tạo-manifest). Stack dùng image đã phát hành và không cần các checkout ứng dụng.

Chuẩn bị một env file riêng trên EC2 cho từng môi trường (ví dụ `.env.staging`, `.env.production`), ngoài Git. Đặt:
- `DEPLOY_ENV=staging` hoặc `production` để tạo Compose project và volume riêng.
- `ASPNETCORE_ENVIRONMENT=Staging` / `Production`; `DOTNET_ENVIRONMENT` tương ứng.
- `REVERSE_PROXY_GATEWAY_IPV4`: đặt `172.29.240.2` cho Production (`supportflow-production-ingress`) và `172.29.241.2` cho Staging (`supportflow-staging-ingress`), trùng địa chỉ gateway cố định của từng mạng.
- Database connection strings, R2 bucket/token, JWT/OTP/AI/SMTP secrets riêng theo môi trường. `AI_SERVICE_BASE_URL` phải là IP/DNS riêng tư của AI VM qua WireGuard; không dùng hostname public hoặc loopback.
- `R2_BUCKET` và toàn bộ credentials phải là giá trị riêng cho môi trường; không dùng chung token production với staging.

Compose release không khai báo gateway hoặc frontend. Mỗi API instance gắn alias chung `${DEPLOY_ENV}-api` trên external ingress network; do đó NGINX phân phối request qua Docker DNS. API chỉ tin IPv4 của gateway qua `KnownProxies`. NGINX gửi một hop `X-Forwarded-For` dựa trên địa chỉ peer. Mặc định hãy để DNS record API ở chế độ DNS only khi kiểm tra trực tiếp. Nếu bật Cloudflare proxy, cần cấu hình và duy trì danh sách Cloudflare IP ranges trong NGINX real-IP trust chain trước; không tin tùy tiện `X-Forwarded-For` do client gửi.

### 4. Khởi động gateway và release

Dùng cùng Docker context đã xác minh. Tạo mạng ingress ở bước 1, chuẩn bị certificate, rồi kiểm tra và chạy gateway:

```bash
docker compose --env-file deploy/.env.gateway -f deploy/compose.gateway.yml config --quiet
docker compose --env-file deploy/.env.gateway -f deploy/compose.gateway.yml up -d
docker compose --env-file deploy/.env.gateway -f deploy/compose.gateway.yml ps
docker compose --env-file deploy/.env.gateway -f deploy/compose.gateway.yml logs --tail 100 gateway
```

Với mỗi môi trường, thay `ENV_FILE` và `RELEASE_ID` bằng đúng file/manifest đã duyệt. Luôn giữ cùng env, manifest và project trong mọi lệnh của một lượt triển khai:

```bash
docker compose --env-file deploy/ENV_FILE --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml config --quiet
docker compose --env-file deploy/ENV_FILE --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml config --images
docker compose --env-file deploy/ENV_FILE --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml pull
docker compose --env-file deploy/ENV_FILE --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml up -d postgres
# Chờ postgres healthy rồi chạy provision_postgres_roles.sql bằng admin (POSTGRES_USER)
# Tiếp theo chạy migration bằng servicedesk_migrator, chạy lockdown_post_migrate.sql rồi seed-roles:
docker compose --env-file deploy/ENV_FILE --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml run --rm migration migrate
# Chạy scripts/sql/lockdown_post_migrate.sql bằng servicedesk_migrator
docker compose --env-file deploy/ENV_FILE --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml up -d seed-roles
docker compose --env-file deploy/ENV_FILE --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml ps -a migration seed-roles
docker compose --env-file deploy/ENV_FILE --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml logs migration seed-roles
# Xác minh bằng scripts/sql/verify_postgres_roles.sql (servicedesk_migrator) và verify_app_runtime_boundaries.sql (servicedesk_app)
```

Đợi cả migration và seed job kết thúc, đối chiếu exit code 0 và mốc schema trên đúng database. Trên production, chạy `check-production` theo hướng dẫn bên dưới trước khi mở lưu lượng. Sau đó khởi động API/Worker trên Backend EC2. Triển khai `AI_IMAGE` trên AI VM bằng quy trình riêng; hiện tại release workflow chưa tự động deploy AI VM:

```bash
docker compose --env-file deploy/ENV_FILE --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml up -d api-1 api-2 worker
docker compose --env-file deploy/ENV_FILE --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml ps -a
```

Khi API container được tạo lại hoặc thay IP, NGINX dùng Docker embedded DNS với cache 10 giây. Kiểm tra NGINX log, HTTPS readiness, API Staging và Production riêng biệt. Không coi việc `config --quiet` thành công là bằng chứng migration, healthcheck hoặc smoke test đã đạt.

Trước khi pull image hoặc áp migration, xác nhận đúng Docker context, database, volume, bản sao lưu đã thử phục hồi, khả năng tương thích migration với ứng dụng đang chạy và bản quay lui. Khi cần cửa sổ dừng ghi, thực hiện theo phương án Backend đã duyệt. Compose kiểm thứ tự khởi động tiến trình mới; drain lưu lượng của bản cũ cần quản lý riêng. [Runbook Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/dev/docs/runbooks/backend-refactor-rollout.md) · [Sao lưu và phục hồi](../docs/infra/operations-runbook.md)

Compose release dùng chuỗi kết nối migration riêng với API/Worker. Trước khi mở lưu lượng, xác minh role ứng dụng không sở hữu schema và không có quyền DDL. [Kiểm quyền DB của ứng viên](../docs/infra/operations-runbook.md#vai-trò-cơ-sở-dữ-liệu-khi-phát-hành)

**Khi nâng qua B1-PR3**, dừng mọi API của bản cũ đang ghi trước lượt backfill cuối. Kiểm **0 phiếu chưa kết thúc thiếu `support_team_id`** trước khi bật API có phạm vi đọc mới. Nếu số đếm còn khác 0, dừng quy trình và dùng mục “Nhóm hỗ trợ (ADR-016, B1)” trong `ai-it-service-desk/docs/runbooks/backend-hardening-verification.md` của checkout ứng viên. Chạy lại job migration đã ghi lịch sử sẽ bỏ qua bước backfill.

Trên production, chạy kiểm tra tài khoản sau hai job và trước khi đưa bản API/Worker mới lên:

```bash
docker compose --env-file deploy/.env.production --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml run --rm --no-deps migration check-production
```

Dừng nếu `check-production` lỗi. Thực hiện cấp quản trị viên đầu tiên khi cần bằng lệnh riêng theo runbook Backend. CI smoke cấp dữ liệu demo trên stack dùng một lần. Trình tự release chỉ seed vai trò. [Các lệnh Migrator](https://github.com/supportflow-ai/ai-it-service-desk/blob/dev/docs/runbooks/environment-runbook.md#các-lệnh-tài-khoản-và-check-production)

`check-production` hiện kiểm tra mật khẩu demo mặc định; nó không xác nhận số lượng tài khoản Admin. Sau khi bootstrap Admin trên **từng database** (Staging và Production độc lập), chạy gate sau từ gốc repository Infra. Gate truy vấn database container và dừng release nếu số tài khoản có role Admin khác đúng một:

```bash
COMPOSE_ENV_FILE=deploy/.env.production \
RELEASE_IMAGES_ENV_FILE=releases/RELEASE_ID/images.env \
bash scripts/check_admin_count.sh
```

Thay `.env.production` bằng env file Staging khi kiểm tra Staging. Không dùng chung database, bootstrap credentials hoặc kết quả kiểm tra giữa hai môi trường.

R2 không phải service trong Compose và phải được provision sẵn ngoài hệ thống. Gateway chỉ route API; frontend production/staging tiếp tục được phân phối bởi Vercel qua các domain frontend riêng. Storage được truy cập trực tiếp từ trình duyệt theo presigned URL. [Compose release](compose.release.yml)

## Triển khai AI Service cùng Backend trên EC2

AI Staging và AI Production chạy trên cùng Backend EC2 nhưng trong hai Compose project độc lập: `supportflow-ai-staging` và `supportflow-ai-production`. Mỗi runtime có container, release state, env file và Docker network internal riêng (`supportflow-ai-staging-network`, `supportflow-ai-production-network`). Backend Compose chỉ nối vào network theo `DEPLOY_ENV`; endpoint vẫn là `http://ai-service:8000` trong network riêng của môi trường. AI không có `ports:`, không tham gia public ingress, không kết nối PostgreSQL và không có DB credentials.

### 1. Provision secret trên EC2

Tạo `deploy/.env.ai-runtime` trên EC2 từ [ai-runtime.env.example](ai-runtime.env.example). Đặt quyền file `0600`. Hai token phải là hai secret ngẫu nhiên khác nhau, tối thiểu 32 ký tự, và phải khớp chính xác với `AI_S2S_BEARER_TOKEN` trong từng Backend env file:

- `AI_STAGING_S2S_TOKEN` khớp `deploy/.env.staging:AI_S2S_BEARER_TOKEN`.
- `AI_PRODUCTION_S2S_TOKEN` khớp `deploy/.env.production:AI_S2S_BEARER_TOKEN`.

Không dùng lại cùng một token cho hai môi trường. Không commit hoặc in giá trị token vào log/chat. Backend Compose dùng endpoint nội bộ cố định `http://ai-service:8000`; `AI_SERVICE_BASE_URL` cũ (nếu còn trong env file) không còn được sử dụng.

### 2. Triển khai image đã được duyệt

AI image phải là digest bất biến trong `releases/RELEASE_ID/release.json`. CI chỉ build/publish candidate; deploy shared runtime bằng workflow thủ công [AI Service Shared Deploy](../.github/workflows/ai-service-deploy.yml) trên nhánh `main`, cung cấp `release_id` và nhập `confirm_ai_deploy=DEPLOY-SHARED-AI`. GitHub Environment `production` phải bật Required reviewers. Workflow dùng OIDC + SSM tới Backend EC2 và script `scripts/deploy_ai_runtime_ec2.sh`; script kiểm tra network isolation, pull digest, health check và rollback về digest trước đó khi thất bại.

Backend Staging CI không cập nhật AI runtime dùng chung. Vì runtime phục vụ đồng thời Staging và Production, thay đổi AI chỉ được triển khai qua approval gate; sau đó cả hai Backend environment sử dụng runtime đã được duyệt. Điều này tránh Staging release vô tình thay đổi AI đang phục vụ Production.

### 3. Resource và health gate

Compose giới hạn AI runtime ở `1.5 CPU`, `4 GB RAM`, `256 PIDs`; không dùng cấu hình cũ `4 CPU` vốn có thể tranh chấp CPU với Backend trên instance `t3.xlarge`. Đây là giới hạn khởi điểm, cần theo dõi CPU credit, CPU utilization, memory, OOM, latency và thời gian embedding trước khi tăng tải.

Healthcheck của AI container yêu cầu đồng thời:

- `GET /health/ready`: classifier provider sẵn sàng.
- `GET /health/embedding`: embedding provider sẵn sàng.

Không bật `AI_ENABLED=true` hoặc Knowledge indexing chỉ vì container healthy. Trước tiên kiểm tra từ Staging API/Worker rằng DNS `ai-service` phân giải được, token Staging hợp lệ, token Production hợp lệ, token sai bị HTTP 401, và AI unavailable không làm hỏng core ticket workflow. Sau nghiệm thu mới bật capability theo release/config change được duyệt.

Các lệnh kiểm tra trên EC2:

```bash
docker network inspect supportflow-ai-staging-network\ndocker network inspect supportflow-ai-production-network
docker compose --project-name supportflow-ai-runtime \
  --env-file deploy/.env.ai-runtime \
  --env-file .deploy-state/ai-runtime/current-images.env \
  -f deploy/compose.ai-ec2.yml ps
docker inspect --format '{{json .NetworkSettings.Networks}}' \
  supportflow-ai-runtime-ai-service-1
docker compose --project-name supportflow-ai-runtime \
  --env-file deploy/.env.ai-runtime \
  --env-file .deploy-state/ai-runtime/current-images.env \
  -f deploy/compose.ai-ec2.yml exec -T ai-service \
  python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=5); urllib.request.urlopen('http://127.0.0.1:8000/health/embedding', timeout=5)"
```

Ghi release ID, AI source SHA, image digest, provider, kết quả hai health probe, kết quả Bearer test và resource metrics vào release evidence. Không ghi token hoặc dữ liệu ticket.

## Scanner ClamAV cho ứng viên R2

Release stack đã tích hợp ClamAV bắt buộc trực tiếp trong [compose.release.yml](compose.release.yml); không dùng profile/overlay cho Staging hoặc Production. API-1, API-2 và Worker chỉ được khởi động sau khi ClamAV healthy. Scanner không publish cổng 3310; chỉ API/Worker và scanner tham gia mạng `scanner-network` internal. Riêng scanner có thêm bridge `scanner-updates` để tải chữ ký. Volume chữ ký tách theo môi trường. Overlay [compose.scanner.yml](compose.scanner.yml) chỉ còn dành cho `compose.system.yml` khi phát triển từ source.

Đặt `CLAMAV_CONFIG_PATH` trong tệp env ngoài Git thành **đường dẫn tuyệt đối tới tệp** `config/clamav/clamd.conf` của đúng checkout backend ứng viên. Release không cần checkout để chạy image ứng dụng nhưng cần cung cấp tệp cấu hình này từ đúng SHA đã chọn; đối chiếu nội dung/hash trước khi chạy. Không lấy nhầm checkout anh em mặc định. Bind mount chỉ đọc và `create_host_path: false` ngăn Docker tự tạo thư mục khi thiếu tệp. Overlay system nối hai API và Worker tới `clamav:3310`; release stack đã khai báo sẵn scanner và dependency health.

Từ gốc repo, kiểm cấu hình mà không in bí mật. Các lệnh khởi động chỉ dùng sau khi xác minh Docker context, project và đích đã được giao:

```bash
# Stack build từ source
docker compose --env-file deploy/.env -f deploy/compose.system.yml -f deploy/compose.scanner.yml --profile scanner config --quiet
docker compose --env-file deploy/.env -f deploy/compose.system.yml -f deploy/compose.scanner.yml --profile scanner up -d --no-deps clamav
docker compose --env-file deploy/.env -f deploy/compose.system.yml -f deploy/compose.scanner.yml --profile scanner ps clamav
docker compose --env-file deploy/.env -f deploy/compose.system.yml -f deploy/compose.scanner.yml --profile scanner logs --tail 100 clamav

# Stack release: ClamAV là dependency bắt buộc, không thêm overlay/profile
docker compose --env-file deploy/.env --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml config --quiet
docker compose --env-file deploy/.env --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml up -d clamav
```

Gate scanner gồm hai bước riêng: (1) freshclam tải/cập nhật chữ ký thành công trên đích hiện tại, có phiên bản và thời gian cập nhật; (2) clamd nạp bộ chữ ký đó và trả `PONG` qua IPv4 `127.0.0.1:3310`. Healthcheck kiểm bước daemon bằng `nPING`/`PONG`, tránh probe `localhost` có thể chọn IPv6. Tải chữ ký xong chưa chứng minh daemon sẵn sàng; `PONG` riêng lẻ cũng chưa chứng minh chữ ký còn mới. Image có sẵn chữ ký; nếu freshclam cập nhật lúc daemon đang khởi động và báo không notify được socket, daemon có thể đang nạp bản cũ. Gửi `nVERSION` qua cùng TCP và đối chiếu phiên bản daily với log freshclam; nếu lệch, gửi `nRELOAD`, đợi log reload hoàn tất rồi kiểm `nVERSION` lại. `RELOADING` chỉ là chấp nhận yêu cầu, chưa phải hoàn tất. Lần đầu tải có thể lâu hơn `start_period: 10m`; nếu tải lỗi, bị giới hạn hoặc hết thời gian thì dừng gate, xử lý rồi kiểm lại, không dùng kết quả cũ làm ready. Ghi image digest, hash cấu hình, project, thời điểm, chữ ký và trạng thái health của chính lần chạy này.

Trước mở luồng tệp, kiểm tiếp trên đúng backend ứng viên: tệp sạch confirm/download được, EICAR bị từ chối, scanner ngừng/lỗi chặn cả confirm và download kể cả legacy, giới hạn/encrypted bị từ chối theo cấu hình backend. Chỉ bật GC sau khi đã drain mọi host xác nhận tệp cũ, migration lease đã áp dụng và đạt toàn bộ gate R2 (bucket private, CORS/browser PUT, TTL, copy/commit/recovery, smoke cùng SHA). Retention đã chốt **7 ngày = 168 giờ**; mẫu vẫn để `ATTACHMENT_ORPHAN_RETENTION_HOURS` rỗng để GC Disabled cho tới lúc đủ các điều kiện đó. Không đổi env thật theo ví dụ.

Muốn dừng riêng scanner, dùng cùng các tham số và `stop clamav`; giữ volume chữ ký. API/Worker thiếu scanner sẽ từ chối luồng tệp. Việc thêm overlay và render Compose không xác nhận R2 cutover hay nghiệm thu production.

## Lưu trữ và bằng chứng trước khi mở lưu lượng

**Cloudflare R2 là storage duy nhất.** Compose không tạo MinIO, không có listener storage trong NGINX. Bucket/token/CORS/lifecycle theo [kế hoạch R2](../docs/infra/r2-storage-plan.md) và cấp bốn biến R2 cho API/Worker trước khi bật stack. Kiểm presigned PUT, confirm và presigned GET từ trình duyệt qua HTTPS trên đúng bucket.


Ghi cấu hình ứng viên, kết quả health/smoke và kiểm thử riêng cho HTTPS, upload/confirm/download, database restore, nâng cấp schema, quyền người dùng và phân loại ML có người duyệt theo `AI-02`. Dùng kết quả đúng đích và đúng digest. Nếu cần quay lui, dùng bản đã giữ khi tương thích schema và dữ liệu storage vẫn phù hợp. [Điều kiện dừng và quay lui](../docs/release-and-storage.md#quay-lui-bản-phát-hành)
