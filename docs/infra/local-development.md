# Hướng dẫn phát triển cục bộ

Đối chiếu ngày 21/11/2026 với Infra `df08561`, Backend `3640c33`, Web `89eabc4` và AI Service `b35f08b`. Cách chạy này dùng Docker cho dịch vụ phụ trợ. API, Web và AI Service có thể chạy từ các kho bên cạnh. Xem [cẩm nang nhóm](../team-handbook.md) và [bảng chọn cấu hình Compose](../release-and-storage.md).

## 1. Bố cục thư mục

```text
Workspace/
├── ai-it-service-desk/
├── ai-it-service-desk-web/
├── ai-service/
└── supportflow-ai-infra/
```

## 2. Khởi động môi trường

### Khởi động dịch vụ phụ trợ

Mở terminal tại gốc `supportflow-ai-infra`. Nếu chưa có `.env`, tạo từ [tệp mẫu](../../example.env) và điền cấu hình dành riêng cho máy phát triển. Giữ `.env` và bí mật ngoài Git. Dùng cùng tệp, project và Docker context cho các thao tác đã khởi tạo stack. Các biến đã export trong shell có thể ghi đè giá trị trong tệp env.

```bash
docker compose --env-file .env -f docker-compose.yml -p supportflow-infra config --quiet
docker compose --env-file .env -f docker-compose.yml -p supportflow-infra up -d
docker compose --env-file .env -f docker-compose.yml -p supportflow-infra ps --all
```

Dừng nếu lệnh kiểm cấu hình thất bại. Nếu chỉ cần PostgreSQL, thay lệnh khởi động bằng `docker compose --env-file .env -f docker-compose.yml -p supportflow-infra up -d postgres`. `compose.yaml` là stack smoke của CI, có tệp override và cách cấp cấu hình riêng. [Các môi trường Compose](../release-and-storage.md)

| Dịch vụ đang dùng | Đích từ máy phát triển theo mặc định | Xác nhận |
| --- | --- | --- |
| PostgreSQL 17 + pgvector | `127.0.0.1:5432` | `postgres` healthy. Lấy tên database và tài khoản từ cấu hình của máy |
| Cloudflare R2 | HTTPS S3 endpoint from local `.env` | Backend has all four `R2__*` settings and can complete upload/confirm/download against the private dev bucket |
| Mailpit | SMTP `127.0.0.1:1025`, hộp thư thử `http://127.0.0.1:8025` | Kiểm nhận thư bằng cấu hình SMTP của Backend khi thử quên mật khẩu |

`POSTGRES_PORT`, `MAILPIT_SMTP_PORT` và `MAILPIT_WEB_PORT` điều chỉnh cổng công bố. Nếu đổi cổng, cập nhật địa chỉ kết nối của tiến trình chạy trên host. Cấu hình mặc định bind vào loopback. [Compose phụ trợ](../../docker-compose.yml)

**Lưu trữ tệp dùng Cloudflare R2.** Infra chỉ chạy PostgreSQL và Mailpit; không dựng object-storage container. Backend nhận `R2__Endpoint`, `R2__AccessKeyId`, `R2__SecretAccessKey`, `R2__Bucket` từ `.env` cục bộ. Không commit endpoint thật hoặc khóa. [Kế hoạch R2](r2-storage-plan.md)

### Chạy Backend và Migrator

Mở terminal tại gốc `ai-it-service-desk`. Chuẩn bị `.env` riêng theo hướng dẫn Backend. Kiểm tra host, cổng và tên database trước khi chạy. Nếu Backend chạy trên máy host, dùng cổng PostgreSQL đã công bố của dịch vụ phụ trợ. Tên máy `postgres` dành cho tiến trình trong mạng Compose tương ứng; R2 được truy cập qua HTTPS từ Backend. [Hướng dẫn Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/dev/README.md#khởi-chạy-backend-trên-máy-phát-triển) · [Hướng dẫn môi trường Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/dev/docs/runbooks/environment-runbook.md)

```bash
dotnet restore src/backend/ServiceDesk.sln --locked-mode
dotnet build src/backend/ServiceDesk.sln -c Release --no-restore
```

Với database local mới đã xác minh, người phụ trách chạy Migrator trước API. Chỉ chạy tiếp bước sau khi bước trước thành công. Với database dùng chung đã khởi tạo, dùng đúng phiên bản Backend được cấp và theo runbook nếu cần nâng schema.

```bash
python scripts/run_backend.py --env-file .env --no-build database migrate
python scripts/run_backend.py --env-file .env --no-build database seed-roles
```

Khởi động API bằng bản Release vừa build.

```bash
python scripts/run_backend.py --env-file .env --no-build api
```

API mặc định ở `http://localhost:5000`. `/health/live` kiểm tiến trình. `/health/ready` kiểm kết nối PostgreSQL. Schema, role, tệp đính kèm và luồng AI cần kiểm riêng. Một phiên kiểm tra tệp cần bucket R2 dev, token giới hạn bucket và CORS cho origin Web. Một phiên kiểm quên mật khẩu cần cấu hình SMTP của Backend trỏ tới Mailpit và có thư thử thực nhận. [Hướng dẫn môi trường Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/dev/docs/runbooks/environment-runbook.md)

### Chạy AI Service khi cần

Mở terminal tại gốc `ai-service`. Theo README để dựng venv, cài bản phụ thuộc đã ghim và chuẩn bị `.env` riêng có Bearer dịch vụ. Nhà cung cấp mặc định là `noop`. Nếu chỉ thử đường gọi phân loại, chọn `rule` trong cấu hình AI Service.

```bash
uvicorn supportflow_ai.main:create_app --factory --host 127.0.0.1 --port 8000 --reload
```

`/health/live` xác nhận tiến trình phản hồi. `/health/ready` kiểm nhà cung cấp phân loại, trả `503` với `noop`. `/health/embedding` kiểm phần prepare riêng. Backend mặc định NoOp. Bật adapter cần cấu hình riêng ở Backend và chưa nối luồng phiếu tới bước duyệt. [README AI Service](https://github.com/supportflow-ai/ai-service/blob/main/README.md) · [Chẩn đoán AI Service](operations-runbook.md)

### Chạy Web

Mở terminal tại gốc `ai-it-service-desk-web`.

```bash
npm ci
npm run dev
```

Web mặc định ở `http://localhost:5173`. Cấu hình Vite chuyển `/api` tới `http://localhost:5000`. Dùng đúng địa chỉ hiển thị khi khởi động. Cấu hình kết nối database và Bearer dịch vụ ở các tiến trình sở hữu. [Cấu hình Vite](https://github.com/supportflow-ai/ai-it-service-desk-web/blob/dev/vite.config.ts)

## 3. Dừng và giữ dữ liệu

Dừng các tiến trình API, Web và AI ở terminal đã khởi động chúng. Để xem nhật ký hoặc dừng stack phụ trợ, trở lại gốc `supportflow-ai-infra` và dùng đúng tên project, tệp Compose, tệp env và Docker context đã dùng lúc khởi động.

```bash
docker compose --env-file .env -f docker-compose.yml -p supportflow-infra logs --tail 80 postgres
docker compose --env-file .env -f docker-compose.yml -p supportflow-infra down
```

`down` giữ các volume `supportflow-postgres-data`, `supportflow-mailpit-data`. PostgreSQL 17 cần volume có định dạng tương thích. Với volume từ PostgreSQL 16, sao lưu bằng công cụ trên bản cũ rồi khôi phục vào đích mới đã kiểm tra, hoặc thực hiện nâng cấp bằng quy trình đã diễn tập. Giữ volume nguồn trong thời gian kiểm chứng. [Sao lưu và phục hồi](operations-runbook.md#1-sao-lưu-và-phục-hồi-cơ-sở-dữ-liệu-postgresql)

Dọn dữ liệu thử là thao tác riêng sau khi xác nhận đích dùng một lần và không còn dữ liệu cần giữ. Container và volume có tên tường minh vẫn giữ tên đó khi đổi `-p`. Chạy diễn tập cách ly trên cụm và volume riêng đã được xác minh.
