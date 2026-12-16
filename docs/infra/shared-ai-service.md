# Shared AI Service — Staging và Production

## Mục tiêu

Triển khai **một AI Service instance duy nhất** trên AI VM riêng. Backend Staging và Backend Production cùng gọi instance này qua WireGuard.

```text
Backend Staging ─┐
                 ├── WireGuard ──> Shared AI Service :8000
Backend Production┘
```

AI Service chỉ cung cấp inference/embedding và gợi ý. Backend vẫn sở hữu authorization, business rules và quyết định thay đổi trạng thái ticket.

## Ranh giới môi trường

| Thành phần | Staging | Production |
|---|---|---|
| Backend API/Worker | Deployment riêng | Deployment riêng |
| PostgreSQL/pgvector | Database/volume riêng | Database/volume riêng |
| JWT, OTP, SMTP secrets | Riêng | Riêng |
| R2 bucket và token | supportflow-staging | supportflow-prod |
| AI endpoint | Shared private endpoint | Shared private endpoint |
| AI bearer token | Cùng shared token | Cùng shared token |

Không kết nối hai Backend vào cùng database hoặc dùng chung JWT/OTP/R2 credentials. Việc dùng chung chỉ áp dụng cho AI Service.

## Cấu hình AI VM

Tạo một env file ngoài Git từ [ai-vm.env.example](../../deploy/ai-vm.env.example). Chỉ có một Compose project:

- AI_DEPLOY_ENV=shared
- AI_BIND_ADDRESS: địa chỉ interface WireGuard của AI VM; không dùng 0.0.0.0 hoặc public IP.
- AI_IMAGE: image bất biến theo digest từ release manifest đã duyệt.
- AI_S2S_BEARER_TOKEN: secret ngẫu nhiên được lưu trong secret manager.

Chạy từ root repository Infra:

```bash
docker compose --env-file deploy/ai-vm.env --env-file releases/RELEASE_ID/images.env -f deploy/compose.ai-vm.yml config --quiet
docker compose --env-file deploy/ai-vm.env --env-file releases/RELEASE_ID/images.env -f deploy/compose.ai-vm.yml pull
docker compose --env-file deploy/ai-vm.env --env-file releases/RELEASE_ID/images.env -f deploy/compose.ai-vm.yml up -d
docker compose --env-file deploy/ai-vm.env --env-file releases/RELEASE_ID/images.env -f deploy/compose.ai-vm.yml ps
docker compose --env-file deploy/ai-vm.env --env-file releases/RELEASE_ID/images.env -f deploy/compose.ai-vm.yml exec -T ai-service python -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8000/health/ready", timeout=3)'
docker compose --env-file deploy/ai-vm.env --env-file releases/RELEASE_ID/images.env -f deploy/compose.ai-vm.yml exec -T ai-service python -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8000/health/embedding", timeout=3)'
```

Không chạy AI Service trong từng Backend release Compose. Không tạo hai AI Compose project theo môi trường Backend.

## Cấu hình Backend Staging và Production

Trong cả hai env file Backend, đặt cùng endpoint private và cùng bearer token:

```dotenv
AI_SERVICE_BASE_URL=http://<AI_BIND_ADDRESS>:8000
AI_S2S_BEARER_TOKEN=<shared-secret>
```

Backend Staging/Production vẫn giữ các cấu hình database, JWT, OTP, SMTP, R2 và image release độc lập. Không đưa giá trị token vào Git, CI log hoặc release evidence.

## Network và bảo mật

- Chỉ allow TCP/8000 từ đúng Backend Staging/Production node hoặc subnet qua WireGuard.
- Không publish AI port trên public interface, Internet Security Group hoặc public reverse proxy.
- AI VM không nhận database connection string và không truy cập PostgreSQL.
- Giới hạn quyền đọc shared secret; không log Authorization header/token.
- Xoay token phải cập nhật AI VM và cả hai Backend trong cùng một change window. Xác minh cả hai môi trường sau khi rotate.

**Trade-off:** AI Service hiện nhận một bearer token qua SUPPORTFLOW_AI_SERVICE_TOKEN. Dùng chung một process đồng nghĩa Staging và Production dùng chung credential, làm tăng blast radius nếu secret của một môi trường bị lộ. Firewall allowlist, secret manager và quyền đọc tối thiểu là biện pháp giảm thiểu. Nếu cần credential độc lập theo caller mà vẫn dùng một AI process, AI Service phải hỗ trợ nhiều token/identity trước khi thay đổi infra.

## Release và kiểm chứng

AI Service có vòng đời release độc lập với Backend. Trước khi cập nhật AI image dùng chung:

1. Đánh giá tương thích API/model với cả hai phiên bản Backend đang chạy.
2. Smoke readiness và embedding readiness trên AI VM.
3. Kiểm tra TCP reachability, Bearer authentication và request thực tế từ Staging.
4. Lặp lại các kiểm tra trên từ Production.
5. Ghi AI image digest, AI source SHA, model/provider, secret reference (không ghi secret), thời điểm và kết quả kiểm tra.

Không bật AI feature chỉ dựa trên việc container healthy. Giữ AI_ENABLED=false hoặc fallback tương ứng cho tới khi nghiệm thu chức năng AI ở cả hai Backend. AI timeout/unavailable không được làm hỏng core ticket workflow; Backend phải xử lý theo fallback đã được kiểm thử.

Khi rollback AI, quay về đúng image digest đã lưu và xác minh lại cả hai Backend. Vì đây là một instance dùng chung, deploy/rollback AI ảnh hưởng đồng thời Staging và Production; cần kiểm tra tương thích ngược trước khi promotion.
