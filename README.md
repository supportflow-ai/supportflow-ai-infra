# SupportFlow AI — Infrastructure & Gateway Repository (`supportflow-ai-infra`)

Mốc cấu hình đối chiếu ngày 21/11/2026 là Infra `df08561`. PostgreSQL dùng image 17 + pgvector. Phần chuẩn bị embedding offline thuộc [runtime Knowledge](docs/infra/knowledge-index-runtime.md).

Kho lưu trữ hạ tầng và cổng truy cập trung tâm của hệ thống **SupportFlow AI** (Hệ thống IT Service Desk hỗ trợ xử lý và phân loại phiếu bằng AI).

Kho này cung cấp cấu hình và môi trường để kiểm chứng ứng viên nghiệm thu chung của Identity, Ticketing và phân loại AI có người duyệt theo `AI-02`. [Phạm vi và tiêu chí nghiệm thu](docs/project/mvp.md)

---

## 1. Vai trò kiến trúc

Theo [ADR-008](https://github.com/supportflow-ai/ai-it-service-desk/blob/main/docs/adr/ADR-008-docker-compose-nginx.md) và [ADR-012](https://github.com/supportflow-ai/ai-it-service-desk/blob/main/docs/adr/ADR-012-ai-contract-and-future-transport.md), kho `supportflow-ai-infra` giữ các trách nhiệm độc quyền:
1. **Dịch vụ phụ trợ Local Dev (`docker-compose.yml`)**: Cung cấp PostgreSQL 17 với pgvector trên Debian, MinIO S3 Object Storage và Mailpit cho lập trình viên chạy local mà không cần cài đặt phần mềm phụ trợ trực tiếp trên máy host.
2. **Cổng NGINX Gateway & Cân bằng tải (`nginx/`)**:
   - Định tuyến `/` tới giao diện người dùng SPA (`ai-it-service-desk-web`).
   - Định tuyến `/api/` tới cụm máy chủ backend (`backend_cluster`: `api-1:8080` và `api-2:8080`).
   - Cấu hình gateway từ chối `/internal/`. System và release giữ AI Service trong mạng Docker mà không publish cổng.
3. **Thử toàn hệ thống (`deploy/compose.system.yml`)**: Build Web, Backend và AI Service từ các checkout đặt cạnh Infra.
4. **Kiểm thử khói**: `scripts/run_smoke_tests.py` kiểm đường đi qua gateway. Workflow CI dùng một stack riêng cho kiểm thử Backend/Web và một bộ kiểm thử MinIO.
5. **Bản phát hành (`deploy/compose.release.yml`)**: Staging và production lấy năm image ứng dụng từ `images.env` của ứng viên. `sources.lock.json` lưu mốc ghim trong repo. Workflow smoke đọc mốc Backend/Web để build thử. [Cách đọc các mốc nguồn](docs/release-and-storage.md#ba-loại-mốc-phiên-bản)

> **Ranh giới quan trọng**: Kho này **không** sở hữu mã nguồn ứng dụng và **không** chứa file migration SQL. Toàn quyền sở hữu schema cơ sở dữ liệu thuộc về `ai-it-service-desk` (EF Core).

---

## 2. Cấu trúc thư mục

```text
supportflow-ai-infra/
├── .github/workflows/ci.yml         # CI: kiểm tra Compose và NGINX, MinIO thật, smoke trên stack dùng một lần
├── deploy/
│   ├── compose.system.yml           # Toàn hệ thống build từ các kho anh em, gồm migration, seed vai trò, init MinIO
│   ├── compose.release.yml          # Staging/production dùng năm image theo digest
│   ├── example.env                  # Bản mẫu cấu hình cho VPS
│   ├── minio/Dockerfile             # Build MinIO từ bản phát hành bảo mật của upstream
│   ├── nginx/nginx.conf             # Cấu hình gateway cho stack CI (compose.yaml)
│   ├── smoke/                       # Smoke nghiệp vụ trên đích thử dùng một lần
│   └── README.md                    # Runbook triển khai chi tiết
├── docs/
│   ├── project/                     # Tài liệu chung: phạm vi MVP, đối chiếu API và quyền, mốc nguồn
│   ├── infra/                       # Ranh giới kho, chạy local, vận hành, runtime Knowledge, tiến độ củng cố
│   ├── release-and-storage.md       # Chuẩn bị bản phát hành và lưu trữ
│   └── team-handbook.md             # Cẩm nang làm việc chung (bản giống hệt ở bốn kho)
├── nginx/                           # Cấu hình gateway cho compose.system.yml và compose.release.yml
│   ├── conf.d/default.conf          # Upstream load balance 2 node API, route / và /api
│   └── nginx.conf
├── scripts/
│   ├── assemble_release.py          # Ghép manifest phát hành từ năm tệp bằng chứng image
│   ├── init_minio_buckets.sh        # Tạo bucket MinIO ban đầu
│   ├── run_smoke_tests.py           # Smoke test gateway (Python stdlib)
│   └── wait_for_services.sh         # Chờ dịch vụ phụ trợ sẵn sàng
├── storage/pending-upload-lifecycle.json
├── tests/
│   ├── unit/                        # Script init MinIO, manifest phát hành, cấu hình Compose
│   ├── integration/                 # MinIO thật
│   └── smoke/                       # Định tuyến gateway
├── AGENTS.md                        # Quy tắc riêng của kho (cho người và trợ lý AI)
├── compose.yaml, compose.local.yaml # Stack dùng trong CI smoke, build từ các checkout cạnh nhau
├── docker-compose.yml               # Dịch vụ phụ trợ local: PostgreSQL, MinIO, Mailpit
├── sources.lock.json                # SHA nguồn ba kho và digest năm image phát hành
├── example.env, .env.example, .env.local.example
└── README.md
```

---

## 3. Chọn cách chạy

Chạy lệnh Compose từ gốc kho Infra. Chọn cùng tệp, env và project cho mọi lệnh trong một lượt.

| Mục đích | Compose và env | Nguồn ứng dụng | Hướng dẫn |
| --- | --- | --- | --- |
| Local phụ trợ | `docker-compose.yml` + `.env` từ `example.env` | PostgreSQL, MinIO và Mailpit. Chạy ứng dụng trên máy theo README của từng kho | [Local](docs/infra/local-development.md) |
| System build | `deploy/compose.system.yml` + `deploy/.env` từ `deploy/example.env` | Build từ checkout Backend, Web, AI Service đặt cạnh Infra. Classifier là `rule` | [System build](deploy/README.md#thử-toàn-hệ-thống-từ-checkout) |
| CI smoke | `compose.yaml` + `compose.local.yaml` + `.env.local.example` | Build Backend/Web theo matrix trong workflow. Stack này không có AI Service | [Workflow smoke](.github/workflows/ci.yml) |
| Staging/production | `deploy/compose.release.yml` + `deploy/.env` + `releases/RELEASE_ID/images.env` | Năm image ứng dụng theo digest. Classifier trong Compose là `rule` | [Release theo digest](deploy/README.md#staging-và-production-theo-digest) |

### Local phụ trợ

Tạo `.env` từ `example.env` khi chưa có tệp. Điền cấu hình local theo hướng dẫn. Chỉ rõ `-f` vì Compose mặc định đọc `compose.yaml`.

```bash
docker compose --env-file .env -f docker-compose.yml -p supportflow-infra config --quiet
docker compose --env-file .env -f docker-compose.yml -p supportflow-infra up -d
docker compose --env-file .env -f docker-compose.yml -p supportflow-infra ps -a
```

Nếu chỉ cần PostgreSQL, dùng `up -d postgres` với cùng tham số. Khi muốn dừng local, chạy lệnh riêng sau. Volume được giữ lại.

```bash
docker compose --env-file .env -f docker-compose.yml -p supportflow-infra down
```

[Thiết lập và dừng local](docs/infra/local-development.md)

**Lưu trữ đã chốt chuyển sang R2 và còn chờ triển khai.** Các Compose tại mốc Infra `main@df08561`, rà ngày 21/11/2026, vẫn dùng MinIO. Tra ADR-017 trong `ai-it-service-desk/docs/adr/ADR-017-cloudflare-r2-object-storage.md` của bộ checkout liên kho. [Kế hoạch cutover](docs/infra/r2-storage-plan.md)

## 4. Tài liệu chi tiết

- [Tài liệu chung SupportFlow AI](docs/project/README.md) — kiến trúc bốn kho, phạm vi MVP và đối chiếu API, quyền truy cập.

Kiểm tra cấu hình và khởi tạo MinIO từ gốc repo:

```bash
docker compose --env-file example.env -f docker-compose.yml config --quiet
docker compose --env-file deploy/example.env -f deploy/compose.system.yml config --quiet
python -m unittest discover -s tests/unit -v
```

Nhóm unit dùng Python standard library, POSIX `sh` và Docker Compose CLI (không cần engine).
Trên Windows có thể đặt `TEST_SH` tới Git `sh.exe`; shell phải chạy được trong môi trường hiện tại.
Nhóm này chạy script thật với `mc` giả để kiểm tra lỗi xác thực/tạo bucket, giới hạn thử lại và che credentials.
Nếu shell không chạy được, kiểm thử báo lỗi môi trường thay vì coi exit code khác 0 là bằng chứng xử lý lỗi đúng.

Khi Docker engine sẵn sàng, chạy kiểm thử MinIO thật:

```bash
python -m unittest discover -s tests/integration -v
```

Kiểm thử tạo project UUID riêng, không publish port, dùng tmpfs cho dữ liệu MinIO và dọn đúng project đó.
Nó xác minh bucket tùy chỉnh tồn tại, init lặp lại thành công và service phụ thuộc bị chặn khi sai credentials.
CI có job riêng chạy nhóm này; đây chưa phải smoke toàn hệ thống/API.

Local, system và release có `minio-init` gọi script dùng chung. CI smoke dùng cấu hình storage riêng. Đối chiếu image và initializer theo hồ sơ đang chạy. Việc đổi credentials của kho có dữ liệu cần cập nhật cả phía lưu trữ và Backend theo quy trình vận hành. [Storage hiện hành](docs/release-and-storage.md#storage-hiện-hành-và-chuyển-r2)

- [Ranh giới các Repository](docs/infra/repository-boundaries.md)
- [Hướng dẫn Phát triển Cục bộ](docs/infra/local-development.md)
- [Sổ tay Vận hành & Khắc phục Sự cố](docs/infra/operations-runbook.md)
- [Hướng dẫn Triển khai Staging/Production](deploy/README.md)
- [Ghim ứng viên, lưu trữ và khôi phục](docs/release-and-storage.md)
- [Chỉ mục liên kho và mốc nguồn](docs/project/README.md) · [Yêu cầu bằng chứng DEC-08](docs/project/mvp.md#ghi-nhận-nghiệm-thu)
- [Cẩm nang làm việc chung](docs/team-handbook.md) (nhánh, commit, PR, giới hạn an toàn) và [AGENTS.md](AGENTS.md) (quy tắc riêng của kho)
