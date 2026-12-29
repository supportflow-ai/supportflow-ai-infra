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

Dùng `deploy/compose.release.yml` cùng `releases/RELEASE_ID/images.env` của ứng viên được chọn. Release manifest giữ năm image bất biến để truy vết và triển khai theo từng host. API, Worker và Database/Migrator cùng SHA Backend; AI Runtime (`AI_IMAGE`) được triển khai riêng trong project `supportflow-ai-runtime` dùng chung trên Backend EC2, không nằm trong Compose Backend release. Tạo và kiểm manifest theo [hướng dẫn bản phát hành](../docs/release-and-storage.md#tạo-manifest). Stack dùng image đã phát hành và không cần các checkout ứng dụng.

Chuẩn bị một env file riêng trên EC2 cho từng môi trường (ví dụ `.env.staging`, `.env.production`), ngoài Git. Đặt:
- `DEPLOY_ENV=staging` hoặc `production` để tạo Compose project và volume riêng.
- `ASPNETCORE_ENVIRONMENT=Staging` / `Production`; `DOTNET_ENVIRONMENT` tương ứng.
- `REVERSE_PROXY_GATEWAY_IPV4`: đặt `172.29.240.2` cho Production (`supportflow-production-ingress`) và `172.29.241.2` cho Staging (`supportflow-staging-ingress`), trùng địa chỉ gateway cố định của từng mạng.
- Database connection strings, R2 bucket/token, JWT/OTP/AI/SMTP secrets riêng theo môi trường. `AI_S2S_BEARER_TOKEN` phải riêng cho từng Backend environment và khớp token đã provision trong AI Runtime. Backend gọi endpoint Docker nội bộ `http://ai-service:8000` trên `supportflow-production-ai-network`; không cấu hình `AI_SERVICE_BASE_URL` trỏ tới AI VM/WireGuard hoặc hostname public. Hai Backend dùng hai token riêng.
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

Đợi migration và seed job kết thúc, đối chiếu exit code 0 và mốc schema trên đúng database. Xác nhận schema trước khi khởi động API/Worker; giữ ingress đóng cho đến khi cả hai API khỏe và đúng digest. Trên Production, chạy `check-production` theo hướng dẫn bên dưới trước khi mở lưu lượng. Lưu riêng deployment ID và SHA Web qua Vercel; image Web không xác nhận được alias. Backend release workflow không triển khai AI Runtime; shared AI được quản lý riêng bằng workflow AI-only ở phần dưới.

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

Backend Staging, Backend Production, AI Staging và AI Production chạy trên cùng Backend EC2 nhưng có bốn Compose project/runtime độc lập. Backend stacks có database, volumes, credentials và ingress riêng. AI Staging và AI Production có network internal riêng; API/Worker chỉ tham gia network AI tương ứng. AI containers không có `ports:`, không tham gia public ingress, không kết nối PostgreSQL và không có DB credentials.

### 1. Provision secret trên EC2

Tạo `deploy/.env.ai-runtime` trên EC2 từ [ai-runtime.env.example](ai-runtime.env.example). Đặt quyền file `0600`. Hai token phải là hai secret ngẫu nhiên khác nhau, tối thiểu 32 ký tự. Token Staging phải khớp chính xác `AI_S2S_BEARER_TOKEN` của Backend Staging đang chạy; token Production được giữ riêng để cấu hình Backend Production sau này:

- `AI_STAGING_S2S_TOKEN` khớp `deploy/.env.staging:AI_S2S_BEARER_TOKEN`.
- `AI_PRODUCTION_S2S_TOKEN` là secret riêng được lưu an toàn trong AI runtime env và secret store; giữ nguyên giá trị này để cấu hình `AI_S2S_BEARER_TOKEN` của Backend Production khi môi trường đó được triển khai. Không cần tạo hoặc khởi động Backend Production trong đợt triển khai AI.

Không dùng lại cùng một token cho hai môi trường. Không commit hoặc in giá trị token vào log/chat. Backend Compose dùng endpoint nội bộ cố định `http://ai-service:8000`; `AI_SERVICE_BASE_URL` cũ (nếu còn trong env file) không còn được sử dụng.

### 2. Preflight bắt buộc trên EC2 (chỉ đọc)

Không bắt đầu deploy nếu chưa xác minh đủ rollback baseline, hai token và quyền đọc GHCR. Các lệnh dưới đây không in giá trị secret, không pull image và không thay đổi container. Chạy từ gốc repository Infra trên EC2:

```bash
AI_CONTAINER='supportflow-ai-runtime-ai-service-1'
AI_IMAGE='ghcr.io/supportflow-ai/ai-service@sha256:<DIGEST_DA_DUYET>'
STATE_FILE='.deploy-state/ai-runtime/current-images.env'

# Image thực tế đang chạy và trạng thái health.
sudo docker inspect --format 'image={{.Config.Image}} image_id={{.Image}} status={{.State.Status}} health={{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$AI_CONTAINER"

# Rollback baseline phải tồn tại và trùng digest container hiện tại.
if sudo test -f "$STATE_FILE"; then
  sudo awk -F= '/^AI_IMAGE=/{print "recorded_rollback_image=" $2}' "$STATE_FILE"
  sudo stat -c 'rollback_state_mode=%a' "$STATE_FILE"
else
  echo 'ROLLBACK_STATE=MISSING — STOP, do not deploy.'
fi

# Chỉ báo trạng thái; không in token và kiểm tra hai giá trị khác nhau.
sudo python3 - deploy/.env.ai-runtime <<'PY'
from pathlib import Path
import sys
values = {}
for raw in Path(sys.argv[1]).read_text().splitlines():
    line = raw.strip()
    if not line or line.startswith('#') or '=' not in line:
        continue
    key, value = line.split('=', 1)
    values[key.strip()] = value.strip().strip('"').strip("'")
names = ('AI_STAGING_S2S_TOKEN', 'AI_PRODUCTION_S2S_TOKEN')
for name in names:
    value = values.get(name, '')
    print(f'{name}: configured={"yes" if len(value) >= 32 else "no"}')
a, b = (values.get(name, '') for name in names)
print(f'tokens_distinct={"yes" if a and b and a != b else "no"}')
if not a or not b or len(a) < 32 or len(b) < 32 or a == b:
    raise SystemExit('AI S2S token preflight failed.')
PY
sudo stat -c 'ai_env_mode=%a' deploy/.env.ai-runtime

# Kiểm tra quyền đọc manifest digest trên GHCR bằng Docker credentials hiện có.
sudo docker manifest inspect "$AI_IMAGE" >/dev/null && echo 'GHCR_DIGEST_READ=OK'
```

Đối chiếu `recorded_rollback_image` với `image` của container; hai digest phải giống hệt. Cả hai token phải có mặt, tối thiểu 32 ký tự và là hai giá trị khác nhau. Token Staging phải khớp `AI_S2S_BEARER_TOKEN` của Backend Staging. Token Production phải được tạo riêng, lưu an toàn và giữ nguyên giá trị để Backend Production dùng sau này; không cần triển khai Backend Production trong đợt này. Env file phải có mode `600`. Nếu rollback state thiếu/sai, token thiếu/sai, hoặc GHCR manifest inspection thất bại, dừng và xử lý trước khi dispatch workflow.

Script chỉ dùng Docker credential store sẵn có trên EC2 để pull nếu đã đăng nhập; workflow GitHub xác minh GHCR trên runner không tự cấp credential cho Docker daemon EC2. Không truyền token qua command-line argument hoặc chat/log. Cấp quyền `read:packages` cho EC2 theo secret-management policy rồi xác minh lại manifest inspection.

### 3. Triển khai image đã được duyệt

Ứng viên AI xuất phát từ run staging thành công trên nhánh staging. Xác minh release ID, SHA nguồn, attempt, ID và hash artifact, biên bản mức candidate và hợp đồng. Environment production phải có người duyệt. Chưa cấp quyền SSM khi chưa đủ điều kiện P0. Không nhập digest tùy ý và không tiêm lỗi lên runtime dùng chung.

### 4. Resource và health gate

Compose giới hạn AI runtime ở `1.5 CPU`, `4 GB RAM`, `256 PIDs`; không dùng cấu hình cũ `4 CPU` vốn có thể tranh chấp CPU với Backend trên instance `t3.xlarge`. Đây là giới hạn khởi điểm, cần theo dõi CPU credit, CPU utilization, memory, OOM, latency và thời gian embedding trước khi tăng tải.

Healthcheck của AI container yêu cầu đồng thời:

- `GET /health/ready`: classifier provider sẵn sàng.
- `GET /health/embedding`: embedding provider sẵn sàng.

Không bật `AI_ENABLED=true` hoặc Knowledge indexing chỉ vì container healthy. Trước tiên kiểm tra từ Staging API/Worker rằng DNS `ai-service` phân giải được, token Staging hợp lệ, token Production hợp lệ, token sai bị HTTP 401, và AI unavailable không làm hỏng core ticket workflow. Sau nghiệm thu mới bật capability theo release/config change được duyệt.

Các lệnh kiểm tra trên EC2:

```bash
docker network inspect supportflow-staging-ai-network\ndocker network inspect supportflow-production-ai-network
state=.deploy-state/ai-runtime
current="$state/releases/$(jq -er .id "$state/current.json")/$(jq -er .sha256 "$state/current.json")"
docker compose --project-name supportflow-ai-runtime \
  --env-file "$current/protected.env" \
  --env-file "$current/images.env" \
  -f "$current/deploy/compose.ai-ec2.yml" ps
docker inspect --format '{{json .NetworkSettings.Networks}}' \
  supportflow-ai-runtime-ai-service-1
docker compose --project-name supportflow-ai-runtime \
  --env-file "$current/protected.env" \
  --env-file "$current/images.env" \
  -f "$current/deploy/compose.ai-ec2.yml" exec -T ai-service \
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
