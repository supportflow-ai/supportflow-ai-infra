# Chạy thử toàn hệ thống và triển khai bản phát hành

## Vai trò PostgreSQL của release

`deploy/compose.release.yml` nhận hai chuỗi kết nối riêng: `MIGRATOR_DATABASE_CONNECTION_STRING` cho migrate/seed roles và `APP_DATABASE_CONNECTION_STRING` cho API/Worker. `POSTGRES_USER` cùng `POSTGRES_PASSWORD` chỉ dùng để khởi tạo tài khoản quản trị của container PostgreSQL. Tạo trước hai role riêng bằng quy trình quản trị database đã duyệt; role ứng dụng không được sở hữu schema hoặc có quyền DDL. Cấp quyền mặc định để migration tạo bảng/sequence mới mà ứng dụng vẫn dùng được. Đặt các chuỗi kết nối và mật khẩu trong secret manager hoặc env file được bảo vệ, không dùng placeholder trong môi trường triển khai.

Trên cùng một EC2 host có bốn runtime độc lập: Backend Staging, Backend Production, AI Staging và AI Production. Backend có Compose project/database/volume/env/ingress riêng theo môi trường. AI Staging dùng project `supportflow-staging-ai-runtime` và network `supportflow-staging-ai-network`; AI Production dùng project `supportflow-production-ai-runtime` và network `supportflow-production-ai-network`. Mỗi AI runtime có image, env, S2S token, model cache và release state riêng; không publish port 8000, không tham gia public ingress, không nối PostgreSQL và không nhận DB credentials. Backend chỉ gọi AI cùng môi trường qua `http://ai-service:8000`.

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

> P0 đang khóa triển khai từ workflow. Bảng sau mô tả đích vận hành dự kiến. Chưa đủ điều kiện chạy trên host thật. Đọc [điều kiện P0](P0-candidate.md).

| Thành phần | Luồng deploy | Approval |
|---|---|---|
| Backend Staging | Workflow `.github/workflows/staging-backend-deploy.yml`; chỉ triển khai Backend Staging. | Không cần phê duyệt thủ công. |
| Backend Production | Workflow `.github/workflows/production-backend-deploy.yml`; xác minh Backend SHA/image riêng và deploy qua SSM. | GitHub Environment `production` có Required reviewers. |
| AI Staging | Candidate `.github/workflows/staging-ai-candidate.yml` → runtime `.github/workflows/staging-ai-runtime-deploy.yml`; chỉ cập nhật AI Staging. | Staging workflow gate riêng. |
| AI Production | Candidate `.github/workflows/production-ai-candidate.yml` → runtime `.github/workflows/production-ai-runtime-deploy.yml`; chỉ cập nhật AI Production. | GitHub Environment `production` có Required reviewers. |

CI/deploy của mỗi khối chỉ được cập nhật đúng runtime tương ứng. Backend Staging không kéo image AI; Backend Production không kéo image AI; AI Staging không restart Backend hoặc AI Production; AI Production không restart Backend hoặc AI Staging.

## AI Runtime Staging riêng biệt

AI Service CI trên nhánh `staging` build image bất biến từ source SHA. Trước Docker build, CI tải ML model artifact theo `ml-artifact.lock.json`, kiểm tra archive SHA-256, manifest identity, source SHA và checksum từng model file; Docker target `embeddings` đóng gói model vào `/opt/ml-model` và local-e5 cache vào `/opt/models`. Vì vậy EC2 chỉ pull image theo digest do Infra candidate verification xác nhận; không tải ZIP huấn luyện thủ công, không mount model directory từ host và không dùng tag mutable `staging`.

Staging Compose là [compose.ai-staging-ec2.yml](compose.ai-staging-ec2.yml), env template [ai-staging-runtime.env.example](ai-staging-runtime.env.example). Release Host của target `staging-ai-runtime` sẽ tạo network nếu chưa tồn tại, sau đó bắt buộc xác minh `Internal=true`; nếu network đã tồn tại nhưng không Internal thì dừng. Không cần tạo thủ công và không chạy lệnh tạo network ngoài release transaction.

Tạo `deploy/.env.staging-ai-runtime` trên EC2 từ template, đặt token Staging riêng, cache revision và immutable `AI_IMAGE=ghcr.io/supportflow-ai/ai-service@sha256:...` lấy từ candidate đã xác minh; đặt quyền file `600`. Không đưa token vào command line, shell history, Git hay log. Cache volume có tên gắn với `AI_EMBEDDING_CACHE_REVISION`; Docker copy-up cache local-e5 đã đóng gói trong image vào volume trống ở lần tạo đầu tiên. Volume được mount read-only để tránh thay đổi model cache; khi model/cache đổi, tăng revision để tạo cache volume mới, không xóa volume cũ.

### Phát hành AI Runtime Staging qua SSM

Sau khi đã cấu hình đầy đủ SSM/S3 và env host, đặt repository variable `STAGING_AI_DEPLOY_ENABLED=true`. Mỗi push lên `staging` sẽ đợi `staging-release.yml` cùng SHA hoàn tất thành công, tự phát hiện candidate artifact và triển khai AI Runtime Staging. Nếu variable chưa bật, không có auto-deploy. Có thể dispatch thủ công `.github/workflows/staging-ai-runtime-deploy.yml` trên branch `staging`, nhập candidate JSON từ phần **Staging AI Runtime candidate pin** và xác nhận `DEPLOY-STAGING-AI`. Workflow xác minh artifact ZIP, bundle SHA-256, Infra SHA, AI source SHA, AI Service CI thành công và GHCR digest trước khi publish bundle bất biến vào `releases/staging-ai-runtime/<infra_sha>/<bundle_sha>.tar.gz`.

Cấu hình GitHub:
- Secret `SOURCE_REPO_READ_TOKEN`: token chỉ đọc Actions/Contents của repo `supportflow-ai/ai-service`.
- Variables `STAGING_AI_DEPLOY_ENABLED`, `AWS_DEPLOY_ROLE_ARN`, `EC2_INSTANCE_ID`, `RELEASE_BUCKET`, `RELEASE_ACCOUNT_ID`.
- OIDC deploy role cần quyền giới hạn để ghi object vào prefix `releases/staging-ai-runtime/*`, gửi SSM command và đọc trạng thái command cho đúng EC2.
- EC2 instance profile cần `AmazonSSMManagedInstanceCore` và `s3:GetObject` chỉ trên prefix release Staging AI. Bucket phải private, Block Public Access bật, encryption và versioning bật; không dùng bucket lưu model training hoặc dữ liệu ticket.

Trên EC2, `/opt/supportflow-ai-infra/deploy/.env.staging-ai-runtime` phải tồn tại với mode `600`; `AI_STAGING_S2S_TOKEN` phải khớp chính xác `AI_S2S_BEARER_TOKEN` trong `.env.staging`, và `AI_EMBEDDING_CACHE_REVISION` phải được đặt. Workflow dùng SSM tải bundle theo SHA, kiểm tra lại bundle, triển khai Compose project riêng, chạy smoke tại host và yêu cầu một SSM process độc lập chạy lại Rule/ML/Embedding + auth negative cases rồi ghi ACK. Thiếu smoke/ACK thì host rollback. Luồng này không cần self-hosted isolated runner, không dùng Production fixtures và không recreate Backend API/Worker.

Sau khi workflow thành công, AI Runtime Staging mới chỉ sẵn sàng độc lập; API/Worker Staging vẫn giữ kết nối cũ cho tới khi Backend Staging có release riêng. Không tự chuyển Backend bằng Compose thủ công.

Trong `.env.staging` của Backend release, đặt:

```dotenv
AI_RUNTIME_NETWORK_NAME=supportflow-staging-ai-network
AI_ENABLED=true
KNOWLEDGE_INDEX_ENABLED=true
```

`AI_S2S_BEARER_TOKEN` phải khớp chính xác `AI_STAGING_S2S_TOKEN` trong env Runtime Staging; `Ai__Endpoint` và `KnowledgeIndex__Endpoint` cùng trỏ `http://ai-service:8000`. Release Host sẽ từ chối Backend Staging nếu một trong hai capability bị tắt hoặc token lệch. Backend env phải dùng `AI_RUNTIME_NETWORK_NAME` khớp môi trường: `supportflow-staging-ai-network` cho Staging và `supportflow-production-ai-network` cho Production. Mỗi Backend chỉ tham gia network AI của chính môi trường đó.

Preflight cấu hình (không thay đổi container):

```bash
docker compose --env-file deploy/.env.staging-ai-runtime -f deploy/compose.ai-staging-ec2.yml config --quiet
docker compose --env-file deploy/.env.staging --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml config --quiet
```

Việc tạo network, pull image, khởi động Runtime, smoke và rollback do workflow `staging-ai-runtime-deploy.yml` thực hiện trong một release transaction. Các lệnh Compose bên dưới chỉ dùng preflight `config --quiet`; không chạy `up`, `down` hoặc recreate container thủ công. Backend API/Worker sẽ được chuyển trong một rollout riêng sau khi AI Runtime Staging đã commit.

Runtime smoke chạy từ một container tạm gắn vào network Staging (script không in token):

```bash
docker run --rm --network supportflow-staging-ai-network \
  --env-file deploy/.env.staging-ai-runtime \
  -e STAGING_AI_BASE_URL=http://ai-service:8000 \
  -v "$PWD/scripts/smoke_staging_ai_runtime.py:/smoke.py:ro" \
  python:3.12-slim python /smoke.py
```

Smoke kiểm tra:
- Bearer Staging hợp lệ và readiness liệt kê cả `ml` + `rule`.
- Phân loại cùng fixture qua `X-SupportFlow-Classifier: rule` và `ml`, xác nhận category VPN.
- Embedding local-e5 thực thi thật qua `/v1/knowledge-indexes:prepare`, vector 384 chiều, chuẩn hóa và kết quả ổn định giữa hai lần gọi.
- API/Worker Staging resolve `ai-service` trên network riêng; không cần expose cổng AI ra host.

Backend adapter hiện gửi Bearer nhưng chưa cấu hình header `X-SupportFlow-Classifier`; do đó luồng phân loại Backend mặc định dùng provider Staging đã cấu hình (ML). Rule vẫn được expose và kiểm thử trực tiếp qua header ở runtime; nếu yêu cầu nghiệp vụ là Backend chọn Rule/ML theo từng use case thì cần thay đổi riêng ở repo Backend trước khi tuyên bố luồng đó đã được tích hợp.

Production non-regression phải đối chiếu trước/sau: image digest của Production API/Worker, env hash không chứa giá trị secret, network membership chỉ còn `supportflow-production-ai-network` cho AI Production, endpoint và bearer identity giữ nguyên; Backend Production và AI Production containers không được recreate khi deploy Staging. Chỉ sau khi các đối chiếu này cùng smoke Staging đạt mới ghi nhận tách môi trường hoàn tất.

**Release gate hiện tại vẫn khóa deploy** theo [P0 candidate gate](P0-candidate.md). Các lệnh trên là runbook cho sau khi gate được mở; không dùng thay thế hoặc bypass xác minh runtime, staging receipt, ACK và candidate evidence.

## Staging và production theo digest

Frontend được host trên Vercel. EC2 chạy Backend, AI runtime nội bộ và một NGINX Gateway dùng chung; không chạy frontend container và không chạy gateway riêng trong từng release stack. Hai release vẫn tách biệt theo Compose project, database, volume, credentials và image digest.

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

Dùng `deploy/compose.release.yml` cùng `releases/RELEASE_ID/images.env` của ứng viên Backend. Release manifest giữ metadata image bất biến để truy vết; Compose Backend chỉ triển khai API/Worker/Database-Migrator. AI Staging và AI Production được triển khai riêng trong hai project `supportflow-staging-ai-runtime` và `supportflow-production-ai-runtime`, không nằm trong Compose Backend release. Tạo và kiểm manifest theo [hướng dẫn bản phát hành](../docs/release-and-storage.md#tạo-manifest). Stack dùng image đã phát hành và không cần các checkout ứng dụng.

Chuẩn bị một env file riêng trên EC2 cho từng môi trường (ví dụ `.env.staging`, `.env.production`), ngoài Git. Đặt:
- `DEPLOY_ENV=staging` hoặc `production` để tạo Compose project và volume riêng.
- `ASPNETCORE_ENVIRONMENT=Staging` / `Production`; `DOTNET_ENVIRONMENT` tương ứng.
- `REVERSE_PROXY_GATEWAY_IPV4`: đặt `172.29.240.2` cho Production (`supportflow-production-ingress`) và `172.29.241.2` cho Staging (`supportflow-staging-ingress`), trùng địa chỉ gateway cố định của từng mạng.
- Database connection strings, R2 bucket/token, JWT/OTP/AI/SMTP secrets riêng theo môi trường. `AI_S2S_BEARER_TOKEN` phải riêng cho từng Backend environment và khớp token đã provision trong AI Runtime cùng môi trường. Backend gọi endpoint Docker nội bộ `http://ai-service:8000` trên network Staging hoặc Production tương ứng (`supportflow-staging-ai-network` / `supportflow-production-ai-network`); không cấu hình `AI_SERVICE_BASE_URL` trỏ tới VM/WireGuard hoặc hostname public.
- `R2_BUCKET` và toàn bộ credentials phải là giá trị riêng cho môi trường; không dùng chung token production với staging.

Compose release không khai báo gateway hoặc frontend. Mỗi API instance gắn alias chung `${DEPLOY_ENV}-api` trên external ingress network; NGINX chỉ dùng IP tĩnh của từng replica trong pool đã kiểm chứng. API chỉ tin IPv4 của gateway qua `KnownProxies`. NGINX gửi một hop `X-Forwarded-For` dựa trên địa chỉ peer. Mặc định hãy để DNS record API ở chế độ DNS only khi kiểm tra trực tiếp. Nếu bật Cloudflare proxy, cần cấu hình và duy trì danh sách Cloudflare IP ranges trong NGINX real-IP trust chain trước; không tin tùy tiện `X-Forwarded-For` do client gửi.

### 4. Chuẩn bị trong đợt bảo trì riêng

Chỉ dùng các bước thủ công dưới đây trong diễn tập cài mới cô lập. Với đích có dữ liệu, kiểm tra trước khi bảo trì và nhập bản A đã xác minh. Không chạy lại lệnh up cả stack trong lượt rolling.

Đặt API_1_IPV4 và API_2_IPV4 lần lượt tại offset 3, 4 trên subnet /28 của đích. Gateway ở offset 2, pool động dùng nửa trên. Chuẩn bị hai thư mục /var/lib/supportflow/pools và /var/lib/supportflow/availability chỉ root được ghi, NGINX đọc được. Mỗi đích có production.inc hoặc staging.inc chứa một dòng server IP:8080; cho mỗi replica khỏe. Đích mới dùng server 127.0.0.1:1; và chưa có cờ. Chỉ tạo production.ready hoặc staging.ready cho stack hiện hữu đã xác minh. Kiểm nginx -t, nginx -T, readiness và tuyến cả hai host trước thay đổi. Thiếu cờ phải trả 503. Không tự thêm cờ để vượt kiểm tra.

Dùng cùng Docker context đã xác minh. Tạo mạng ingress ở bước 1, chuẩn bị certificate, rồi kiểm tra và chạy gateway:

```bash
docker compose --env-file deploy/.env.gateway -f deploy/compose.gateway.yml config --quiet
docker compose --env-file deploy/.env.gateway -f deploy/compose.gateway.yml up -d
docker compose --env-file deploy/.env.gateway -f deploy/compose.gateway.yml ps
docker compose --env-file deploy/.env.gateway -f deploy/compose.gateway.yml logs --tail 100 gateway
```

Các tệp scripts/sql dưới đây thuộc checkout Backend đã ghim. Cài mới cần cấp role, lockdown, bootstrap quản trị và kiểm chứng DB trong cửa sổ bảo trì. Script host chưa tự cấp những điều kiện này. Với mỗi môi trường, thay `ENV_FILE` và `RELEASE_ID` bằng đúng file/manifest đã duyệt. Luôn giữ cùng env, manifest và project trong mọi lệnh của một lượt triển khai:

```bash
set -eu
unset API_IMAGE WORKER_IMAGE DATABASE_IMAGE AI_IMAGE WEB_IMAGE COMPOSE_PROJECT_NAME DEPLOY_ENV
docker compose --env-file deploy/ENV_FILE --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml config --quiet
docker compose --env-file deploy/ENV_FILE --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml config --images
docker compose --env-file deploy/ENV_FILE --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml pull
docker compose --env-file deploy/ENV_FILE --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml up -d --wait postgres clamav
# Chờ postgres healthy rồi chạy provision_postgres_roles.sql bằng admin (POSTGRES_USER)
# Tiếp theo chạy migration bằng servicedesk_migrator, chạy lockdown_post_migrate.sql rồi seed-roles:
docker compose --env-file deploy/ENV_FILE --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml run --rm --no-deps migration migrate
# Chạy scripts/sql/lockdown_post_migrate.sql bằng servicedesk_migrator
docker compose --env-file deploy/ENV_FILE --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml run --rm --no-deps seed-roles
# Dừng ngay nếu từng bước trên không trả mã 0. Container run --rm không lưu lại để tra cứu.
# Xác minh bằng scripts/sql/verify_postgres_roles.sql (servicedesk_migrator) và verify_app_runtime_boundaries.sql (servicedesk_app)
```

Đợi migration và seed job kết thúc, đối chiếu exit code 0 và mốc schema trên đúng database. Xác nhận schema trước khi khởi động API/Worker; giữ ingress đóng cho đến khi cả hai API khỏe và đúng digest. Trên Production, chạy `check-production` theo hướng dẫn bên dưới trước khi mở lưu lượng. Lưu riêng deployment ID và SHA Web qua Vercel; image Web không xác nhận được alias. Backend release workflow không triển khai AI Runtime; AI Staging và AI Production được quản lý bằng hai workflow AI-only riêng.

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

## Bốn runtime độc lập trên cùng EC2

Một EC2 host chạy bốn khối runtime độc lập:

| Khối | Compose project | Internal AI network | Database/volume |
|---|---|---|---|
| Backend Staging | `supportflow-staging` | Chỉ `supportflow-staging-ai-network` | PostgreSQL/volume Staging |
| Backend Production | `supportflow-production` | Chỉ `supportflow-production-ai-network` | PostgreSQL/volume Production |
| AI Staging | `supportflow-staging-ai-runtime` | `supportflow-staging-ai-network` | Không có DB |
| AI Production | `supportflow-production-ai-runtime` | `supportflow-production-ai-network` | Không có DB |

Frontend Staging/Production tiếp tục chạy trên Vercel. NGINX trên EC2 chỉ làm API ingress. AI không publish port 8000, không tham gia public ingress, không nối PostgreSQL và không nhận DB credentials. Backend chỉ gọi AI cùng môi trường qua DNS nội bộ `http://ai-service:8000`.

### AI Staging

- Candidate workflow: `.github/workflows/staging-ai-candidate.yml`.
- Deploy workflow: `.github/workflows/staging-ai-runtime-deploy.yml`.
- Compose: `deploy/compose.ai-staging-ec2.yml`.
- Network: `supportflow-staging-ai-network`.
- Host env file: `deploy/.env.staging-ai-runtime`, được bootstrap từ `.env.staging`; token là `AI_STAGING_S2S_TOKEN`, khớp với `AI_S2S_BEARER_TOKEN` trong Backend Staging.
- Model cache volume: `supportflow-staging-ai-embedding-cache-<revision>`.

AI Service CI tạo candidate từ đúng source SHA, tải model artifact đã khóa checksum và đóng gói image digest bất biến. Infra xác thực candidate artifact, SHA nguồn, run/attempt, bundle digest và GHCR image trước khi publish release bundle vào S3 release bucket. SSM trên EC2 tải bundle, bootstrap env, deploy đúng Compose project và chạy smoke độc lập Rule/ML/Embedding + auth. ACK thất bại thì release host rollback AI Staging. Không recreate Backend Staging hoặc bất kỳ runtime Production nào.

### AI Production

- Candidate workflow: `.github/workflows/production-ai-candidate.yml`.
- Deploy workflow: `.github/workflows/production-ai-runtime-deploy.yml`.
- Compose: `deploy/compose.ai-ec2.yml`.
- Network: `supportflow-production-ai-network`.
- Host env file: `deploy/.env.production-ai-runtime`, được bootstrap riêng từ `.env.production`; token là `AI_PRODUCTION_S2S_TOKEN`, khớp với `AI_S2S_BEARER_TOKEN` trong Backend Production.
- Model cache volume: `supportflow-production-ai-embedding-cache-<revision>`.

Production AI có candidate, digest, bundle, release state, token và model cache riêng. Workflow chạy trên Infra `main`, bắt buộc GitHub Environment `production` approval, sau đó deploy qua SSM và yêu cầu smoke/ACK độc lập. Không cập nhật AI Staging hoặc Backend.

### Backend Staging và Production

Backend release dùng `deploy/compose.release.yml` và release host transaction. Đặt `AI_RUNTIME_NETWORK_NAME` theo môi trường:

```dotenv
# deploy/.env.staging
AI_RUNTIME_NETWORK_NAME=supportflow-staging-ai-network

# deploy/.env.production
AI_RUNTIME_NETWORK_NAME=supportflow-production-ai-network
```

Mỗi Backend env file giữ S2S token riêng, khớp với AI runtime cùng môi trường. Backend deploy chỉ pull API/Worker/Database-Migrator digest, chạy migration/seed/production gates và health check; không pull hoặc recreate AI image. AI deploy không pull hoặc recreate Backend images.

### Cấu hình GitHub/AWS và điều kiện dừng

- Cả bốn workflow dùng cùng EC2 instance ID nhưng cùng một SSM target đã được xác minh; staging/production deployment role và GitHub Environment permissions phải đúng scope.
- AI workflows cần `SOURCE_REPO_READ_TOKEN`, `RELEASE_BUCKET`, `RELEASE_ACCOUNT_ID`, `AWS_DEPLOY_ROLE_ARN`, `EC2_INSTANCE_ID`; EC2 instance profile chỉ được đọc đúng release prefixes.
- GitHub Environment `production` phải có Required reviewers cho Backend Production và AI Production.
- Trước khi chuyển khỏi AI runtime cũ, xác minh cả hai AI runtime mới healthy, đúng digest, token và network membership; xác minh Backend Staging/Production nối đúng network tương ứng. Chỉ sau khi nghiệm thu bốn khối mới được dừng container/network AI cũ.
- Không dùng chung S2S token, DB, volume, model cache, env file hoặc release state giữa Staging và Production. Không xóa network cũ trước khi xác minh không còn container nào phụ thuộc.
