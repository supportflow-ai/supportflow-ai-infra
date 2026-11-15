# Hướng dẫn Môi trường Phát triển Cục bộ (Local Development Guide)

Tài liệu này hướng dẫn thiết lập môi trường phát triển cục bộ cho lập trình viên trên hệ thống SupportFlow AI. Quy trình làm việc chung của dự án ở [cẩm nang](../team-handbook.md).

---

## 1. Cấu trúc thư mục chuẩn trên máy phát triển

Khuyến nghị đặt 4 repository ngang hàng trong cùng một thư mục làm việc:
```text
Workspace/
├── ai-it-service-desk/       # Backend .NET C#
├── ai-it-service-desk-web/   # Frontend React 19
├── ai-service/               # AI Inference Python 3.12
└── supportflow-ai-infra/      # Docker Compose & Infra gateway
```

---

## 2. Các bước khởi động môi trường

### Bước 1: Khởi động dịch vụ phụ trợ (Infra)
Dịch vụ hạ tầng (PostgreSQL 17, MinIO, Mailpit) chạy qua Docker Compose:

> **MinIO đang bị loại bỏ** theo [ADR-017](https://github.com/supportflow-ai/ai-it-service-desk/blob/dev/docs/adr/ADR-017-cloudflare-r2-object-storage.md) (chấp nhận 2026-11-16): lưu trữ tệp chuyển hoàn toàn sang Cloudflare R2. Phần MinIO ở trang này chỉ đúng với cấu hình hiện tại; không thêm cấu hình hay tài liệu mới dựa trên MinIO. Việc gỡ theo [kế hoạch R2](r2-storage-plan.md).

```bash
cd supportflow-ai-infra
cp example.env .env
docker compose -f docker-compose.yml up -d
# Chỉ cần database: docker compose -f docker-compose.yml up -d postgres
```

Phải chỉ rõ `-f docker-compose.yml`: kho có cả `compose.yaml` (stack smoke của CI, đòi image và chuỗi kết nối của bản phát hành), và Compose ưu tiên `compose.yaml` khi gọi không có `-f`.

Nếu máy bạn đã có volume dữ liệu PostgreSQL 16 từ trước (`supportflow-postgres-data`), PostgreSQL 17 **không** khởi động được trên dữ liệu đó vì khác phiên bản chính. Dữ liệu chỉ để thử thì tạo lại volume bằng `docker compose down -v` (xóa toàn bộ dữ liệu local, chỉ làm trên máy của bạn sau khi chắc chắn không cần); cần giữ dữ liệu thì `pg_dump` bằng PostgreSQL 16 rồi khôi phục vào bản 17.

Kiểm tra trạng thái sẵn sàng:
- PostgreSQL 17: `127.0.0.1:5432` (User: `servicedesk`, Pass: `servicedesk_dev_secret_change_me`, DB: `servicedesk`)
- MinIO API: `127.0.0.1:9000` (Console UI: `http://localhost:9001`)
- Mailpit UI: `http://localhost:8025`

### Bước 2: Chạy Database Migration và Backend (.NET)
Mở terminal riêng tại thư mục `ai-it-service-desk`:

```bash
cd ../ai-it-service-desk

# Restore và build
dotnet restore src/backend/ServiceDesk.sln --locked-mode
dotnet build src/backend/ServiceDesk.sln -c Release --no-restore

# Chạy migration schema
python scripts/run_backend.py --no-build database migrate

# Khởi động Backend API
python scripts/run_backend.py --no-build api
```
Backend API sẽ lắng nghe tại `http://localhost:5000`.

### Bước 3 (tùy chọn): Khởi động Dịch vụ AI (Python)
Mở terminal riêng tại thư mục `ai-service`:

```bash
cd ../ai-service

# Tạo venv, cài đặt theo README của ai-service rồi chạy dev server
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install -r requirements-runtime.lock -e ".[dev]"
cp .env.example .env             # đặt SUPPORTFLOW_AI_SERVICE_TOKEN riêng, không commit
uvicorn supportflow_ai.main:create_app --factory --host 127.0.0.1 --port 8000 --reload
```
AI Service sẵn sàng nhận yêu cầu S2S tại `http://localhost:8000`.

### Bước 4: Khởi động Giao diện Web (React)
Mở terminal riêng tại thư mục `ai-it-service-desk-web`:

```bash
cd ../ai-it-service-desk-web

npm ci
npm run dev
```
Frontend Vite sẵn sàng tại `http://localhost:5173`.
Proxy trong `vite.config.ts` sẽ chuyển các cuộc gọi `/api` về `http://localhost:5000`.

---

## 3. Dừng và dọn dẹp môi trường

Khi kết thúc phiên làm việc:
```bash
cd supportflow-ai-infra
docker compose down
```
*Lưu ý: Dữ liệu PostgreSQL và MinIO được lưu trữ trên Docker Named Volumes (`supportflow-postgres-data`, `supportflow-minio-data`). Để xóa trắng dữ liệu kiểm thử:*
```bash
docker compose down -v
```
