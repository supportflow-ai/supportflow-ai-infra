# SupportFlow AI — Infrastructure & Gateway

Kho hạ tầng của SupportFlow AI. Repo này sở hữu Docker Compose, NGINX gateway, smoke test hệ thống, cấu hình lưu trữ theo môi trường và runbook phát hành. Backend sở hữu schema và logic nghiệp vụ; Infra không chứa migration SQL/EF Core.

## 1. Kiến trúc và trách nhiệm

- PostgreSQL 17 + pgvector là cơ sở dữ liệu quan hệ/vector.
- Frontend Staging/Production được deploy riêng trên Vercel. NGINX trên EC2 chỉ làm API ingress tới hai Backend API replica theo hostname; chặn `/internal/`.
- Backend và AI Service là hai sản phẩm deploy độc lập. Web có thể xuất hiện trong disposable system/CI smoke, nhưng runtime Frontend chính thức luôn ở Vercel.
- **Cloudflare R2 là object storage duy nhất** theo ADR-017: local, test, CI, staging và production. Không có object-storage container hoặc storage proxy trong Compose/NGINX.
- AI Service ở mạng nội bộ. AI chỉ trả gợi ý; quyết định nghiệp vụ vẫn thuộc Backend và người có quyền.

## 2. Các profile Compose

| Profile | Compose | Dịch vụ / mục đích |
|---|---|---|
| Local phụ trợ | `docker-compose.yml` | PostgreSQL, Mailpit; Backend chạy trên host và kết nối R2 dev qua HTTPS |
| CI smoke | `compose.yaml` + `compose.local.yaml` | PostgreSQL, migration, hai API, Worker, Web, NGINX; R2 credentials có thể để trống nếu không kiểm tệp |
| System build | `deploy/compose.system.yml` | Build Backend, Web, AI Service từ các checkout cạnh Infra; yêu cầu cấu hình R2 |
| Backend Staging/Production | `deploy/compose.release.yml` | Chỉ API/Worker/Database-Migrator Backend theo digest; project, DB, volume, ingress và AI network riêng theo môi trường |\n| AI Staging/Production | `deploy/compose.ai-ec2.yml` | Hai Compose project độc lập trên cùng EC2; image digest, env file, network và rollback state riêng |

Tất cả lệnh Compose chạy từ gốc repo. Luôn dùng cùng Docker context, env file, Compose file và project cho một lượt vận hành.

### Local phụ trợ

```bash
cp example.env .env
# Đặt POSTGRES_PASSWORD thành mật khẩu ngẫu nhiên riêng trước khi chạy Compose.
docker compose --env-file .env -f docker-compose.yml -p supportflow-infra config --quiet
docker compose --env-file .env -f docker-compose.yml -p supportflow-infra up -d
docker compose --env-file .env -f docker-compose.yml -p supportflow-infra ps -a
```

Chỉ cần PostgreSQL thì dùng `up -d postgres`. Infra local không dựng R2 giả lập; Backend kết nối bucket dev của Cloudflare.

### System build

```bash
cp deploy/example.env deploy/.env
docker compose --env-file deploy/.env -f deploy/compose.system.yml -p supportflow-system config --quiet
docker compose --env-file deploy/.env -f deploy/compose.system.yml -p supportflow-system up -d --build
docker compose --env-file deploy/.env -f deploy/compose.system.yml -p supportflow-system ps -a
```

Trước khi chạy, điền đúng database/JWT/AI và bốn biến R2 theo mục 3. Migration và seed roles phải hoàn tất trước API/Worker.

### Release theo digest

Dùng `deploy/compose.release.yml` cùng `releases/RELEASE_ID/images.env` từ ứng viên Backend đã được duyệt. Compose này chỉ triển khai Backend API/Worker/Database-Migrator. AI Staging và AI Production dùng workflow riêng, project/network/env/state riêng trên cùng EC2. Kiểm `config --quiet`, image digest, backup/restore và migration trước khi `up`. Không tự đổi `sources.lock.json` hoặc digest để làm smoke chạy.

## 3. Cloudflare R2 — cấu hình bắt buộc

ADR-017 chọn R2 cho tất cả môi trường và không chuyển dữ liệu object cũ. Compose chỉ truyền cấu hình tới Backend/Worker; việc tạo bucket, token, CORS và lifecycle thực hiện ngoài Compose trên Cloudflare.

| Biến ở Infra env | Biến Backend | Ý nghĩa |
|---|---|---|
| `R2_ENDPOINT` | `R2__Endpoint` | S3 endpoint HTTPS của account |
| `R2_ACCESS_KEY_ID` | `R2__AccessKeyId` | Access Key ID của token S3 |
| `R2_SECRET_ACCESS_KEY` | `R2__SecretAccessKey` | Secret Access Key |
| `R2_BUCKET` | `R2__Bucket` | Bucket của môi trường |

Bucket/token tách riêng: `supportflow-dev`, `supportflow-ci`, `supportflow-staging`, `supportflow-prod`. Token chỉ có Object Read & Write trên bucket tương ứng. Bucket ticket phải private; không bật `r2.dev` hoặc custom domain. CORS chỉ cho phép Web origin được chỉ định, PUT và Content-Type, expose ETag. Lifecycle xóa prefix `uploads/pending/` sau một ngày.

- Local: đặt khóa trong `.env` cá nhân.
- CI: GitHub Actions secrets `R2_ENDPOINT`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` và variable `R2_CI_BUCKET`. Job live smoke tự skip khi thiếu cấu hình; fork PR không nhận secrets.
- Staging/Production: token/bucket riêng, secrets ngoài Git và ngoài máy lập trình viên.
- Không commit Account ID, endpoint thật, access key hoặc secret key. Không in token hay presigned URL vào log.
- Upload/download đi trực tiếp từ trình duyệt tới R2 qua presigned PUT/GET; NGINX không proxy object storage.

Kế hoạch chi tiết: [R2 storage plan](docs/infra/r2-storage-plan.md) · [Release & storage](docs/release-and-storage.md) · [Backend ADR-017](https://github.com/supportflow-ai/ai-it-service-desk/blob/main/docs/adr/ADR-017-cloudflare-r2-object-storage.md).

## 4. CI và kiểm thử

`.github/workflows/ci.yml` chạy:
- Validate Compose local/system, unit tests cho manifest và các profile.
- Validate NGINX syntax.
- Disposable stack smoke theo SHA Backend/Web đã ghim và profile Migrator.
- R2 S3 API smoke (PUT/HEAD/GET/DELETE) nếu đã cấu hình secrets và CI bucket. Nếu chưa cấp secrets, job báo skipped; không coi skipped là R2 live verification.

Lệnh kiểm tra cục bộ:

```bash
docker compose --env-file example.env -f docker-compose.yml config --quiet
docker compose --env-file deploy/example.env -f deploy/compose.system.yml config --quiet
docker compose --env-file .env.local.example -f compose.yaml -f compose.local.yaml config --quiet
python -m unittest discover -s tests/unit -v
```

Smoke gateway trên stack đã chạy:

```bash
python scripts/run_smoke_tests.py --target-url http://localhost
```

CI xanh không thay thế kiểm tra presigned PUT → confirm → presigned GET trên bucket R2 thật, CORS trên browser, backup/restore hay nghiệm thu DEC-08. Backup offsite dùng AWS S3 ở AWS account riêng; R2 vẫn là object storage runtime. Xem [AWS S3 offsite backup](docs/infra/aws-s3-offsite-backup.md).

## 5. Cấu trúc chính

- `.github/workflows/`: GitHub Actions.
- `deploy/`: Compose system/release, NGINX và smoke.
- `docs/infra/`: local development, R2, runbook và repository boundaries.
- `nginx/`: gateway Web/API.
- `scripts/`: release manifest, smoke gateway, chờ dịch vụ.
- `tests/unit/`, `tests/smoke/`: kiểm thử config/manifest và gateway.
- `sources.lock.json`: SHA nguồn và digest image dùng để truy vết ứng viên.

## 6. Tài liệu

- [Tài liệu chung và phạm vi MVP](docs/project/README.md)
- [Ranh giới các repository](docs/infra/repository-boundaries.md)
- [Hướng dẫn phát triển local](docs/infra/local-development.md)
- [Sổ tay vận hành](docs/infra/operations-runbook.md)
- [Backup PostgreSQL mã hóa lên R2 và restore cô lập](docs/infra/r2-backup-restore.md)
- [Triển khai system/release](deploy/README.md)
- [Release, storage và rollback](docs/release-and-storage.md)
- [Kế hoạch R2](docs/infra/r2-storage-plan.md)
- [AWS S3 offsite backup và restore cách ly](docs/infra/aws-s3-offsite-backup.md)
- [AGENTS.md](AGENTS.md)
