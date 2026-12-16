# AGENTS.md — SupportFlow AI Infrastructure

Áp dụng cho mọi thay đổi trong repository `supportflow-ai-infra`. Quy trình nhánh/PR chung nằm trong [team handbook](docs/team-handbook.md); luồng riêng của Infra được quy định bên dưới và được CI kiểm tra.

## 1. Phạm vi sở hữu

Infra sở hữu Docker Compose, NGINX, GitHub Actions, smoke tests, cấu hình môi trường và runbook. Backend sở hữu schema EF Core, migrations, authorization và nghiệp vụ. Web sở hữu SPA. AI Service sở hữu inference/embedding.

## 2. Bất biến kiến trúc

1. PostgreSQL 17 + pgvector là database; Infra không tạo hoặc sửa schema nghiệp vụ.
2. NGINX là ingress Web/API duy nhất. Không expose `/internal/` hoặc cổng AI Service.
3. Hai API replica dùng cùng image digest trong release.
4. Migration rồi seed roles phải thành công trước khi API/Worker khởi động.
5. Release dùng năm image theo digest; không thay `sources.lock.json` hoặc digest nếu chưa có quyết định chọn ứng viên.
6. **Cloudflare R2 là object storage duy nhất** theo ADR-017 cho local, test, CI, staging và production. Không cấu hình MinIO, biến `MINIO_*`/`STORAGE_*`, container object storage hoặc storage listener trong NGINX.
7. Bucket R2 được provision ngoài Compose. Backend/Worker nhận `R2__Endpoint`, `R2__AccessKeyId`, `R2__SecretAccessKey`, `R2__Bucket`. Mỗi môi trường dùng bucket/token riêng; bucket ticket private, presigned PUT/GET qua HTTPS.
8. Không commit Account ID, endpoint thật, access key, secret key, JWT hoặc AI bearer token. Không log secrets/presigned URLs.
9. Không migrate object MinIO cũ theo ADR-017. Phải xử lý metadata cũ theo kế hoạch Backend trước cutover.
10. Không xóa volume, chạy `down -v`, thao tác VPS/staging/production hoặc triển khai nếu không có chỉ định rõ đích và thao tác.

## 3. Compose profiles

| File | Phạm vi |
|---|---|
| `docker-compose.yml` | PostgreSQL + Mailpit; không có object-storage container |
| `compose.yaml` + `compose.local.yaml` | CI disposable stack |
| `deploy/compose.system.yml` | Build liên kho, yêu cầu đủ R2 env |
| `deploy/compose.release.yml` | Staging/production theo image digest, yêu cầu R2 env |

Dùng đúng Docker context, env file, Compose file và project cho toàn bộ lệnh của một lượt.

## 4. Cấu hình R2

Infra env ánh xạ:
- `R2_ENDPOINT` → `R2__Endpoint`
- `R2_ACCESS_KEY_ID` → `R2__AccessKeyId`
- `R2_SECRET_ACCESS_KEY` → `R2__SecretAccessKey`
- `R2_BUCKET` → `R2__Bucket`

CI live smoke chỉ chạy thật khi có secrets `R2_ENDPOINT`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` và variable `R2_CI_BUCKET`. Thiếu cấu hình thì job skip, không tuyên bố R2 đã được kiểm chứng. Fork PR không được cấp secrets. Bucket/token phải giới hạn đúng môi trường.

## 5. Lệnh kiểm chứng

Chạy từ gốc repo:

```bash
docker compose --env-file example.env -f docker-compose.yml config --quiet
docker compose --env-file deploy/example.env -f deploy/compose.system.yml config --quiet
docker compose --env-file .env.local.example -f compose.yaml -f compose.local.yaml config --quiet
python -m unittest discover -s tests/unit -v
python scripts/run_smoke_tests.py --target-url http://localhost
```

CI chạy trên push vào `dev`, `staging`, `main` và PR nhắm vào các nhánh này. Job `branch-flow` chặn sai hướng PR: working branch → `dev`, `dev` → `staging`, `staging` → `main`. CI validate Compose/NGINX, unit tests, disposable stack smoke và R2 S3 API smoke nếu secrets được cấp.

## 6. Quy tắc thay đổi

- Luồng bắt buộc: working branch (`feature/*`, `fix/*`, `bugfix/*`, `chore/*`, `refactor/*`, `hotfix/*`, `docs/*`, `test/*`) → PR vào `dev` → CI PASS trên commit PR mới nhất → PR `dev` vào `staging` → CI PASS trên PR và sau merge → PR `staging` vào `main` → ít nhất một người khác APPROVE và CI PASS trước khi merge.\n- Không tạo PR trực tiếp từ working branch vào `staging` hoặc `main`; không bỏ qua nhánh promotion.\n- Không push trực tiếp vào `dev`, `staging` hoặc `main`; promotion phải qua PR.
- Thay Compose/env phải cập nhật unit test và runbook liên quan trong cùng PR.
- Không chỉnh business logic hoặc migration ở repo này.
- Không làm CI xanh bằng cách bỏ test, `|| true`, hoặc cho phép lỗi.
- Không deploy, merge PR hoặc publish image khi chưa được yêu cầu rõ ràng.
- Báo cáo phải ghi phạm vi, files, lệnh/test thực sự chạy, skipped/not verified, branch, SHA và trạng thái PR.
