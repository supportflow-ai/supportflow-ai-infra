# Runtime Knowledge indexing

Cập nhật đối chiếu ngày 21/11/2026. Mốc Infra `df08561` có cấu hình runtime. AI Service `b35f08b` có route prepare và embedding. Backend `dev@3640c33` còn thiếu consumer, hợp đồng nguồn, migration chỉ mục, job và lưu vector. Mốc `AI-09` xác định khi nào nối Backend. Tài liệu ngày 05/11 ghi khảo sát TC-348–TC-350 trên nền local `77ba2db53c6971adc182a0de60dab607109ed163`.

## Cấu hình hiện có

Local, system, release và stack CI smoke dùng image PostgreSQL 17 + pgvector 0.8.1 ghim `pgvector/pgvector:0.8.1-pg17-bookworm@sha256:3e8b3adfd27b5707128f60956f62a793c3c9326ea8cfaf0eab7adccb5d700b21`. Backend sở hữu extension đang dùng, migration và schema nghiệp vụ. Image chỉ cung cấp khả năng chạy pgvector.

Compose system đặt `KnowledgeIndex__Enabled=true` để phục vụ smoke liên kho. Compose release giữ `KnowledgeIndex__Enabled=false` cho lần ra mắt cơ bản; nếu bật cho một ứng viên, phải xác minh Backend ở SHA đó thực sự đọc cấu hình và hoàn tất luồng end-to-end. AI Service nằm trong mạng Docker nội bộ và không publish cổng. Hai cấu hình dùng `rule` cho phân loại và `local-e5` cho embedding. Stage `embeddings` chuẩn bị model/tokenizer tại `/opt/models` khi build và dùng cache offline ở runtime. Image phát hành cần có đúng model trước khi kiểm prepare.

`GET /health/ready` kiểm provider phân loại. `GET /health/embedding` kiểm bộ prepare. Healthcheck image tại mốc rà dùng `/health/ready`. Ghi riêng kết quả embedding khi kiểm chứng Knowledge. Các mốc runtime này không xác nhận Backend đã nối job, lưu vector hay hỗ trợ truy hồi. [Compose system](../../deploy/compose.system.yml) · [Compose release](../../deploy/compose.release.yml)

## Kế hoạch triển khai consumer theo AI-09

1. Khi Backend có consumer và hợp đồng nguồn, ghim đúng commit/digest API, Worker, Migrator và AI Service. Đối chiếu manifest, profile và byte của hợp đồng Knowledge. Release manifest phân loại chỉ kiểm phạm vi phân loại v1.
2. Xác minh đích thử, bản sao lưu và khả năng phục hồi. PostgreSQL 16 sang 17 cần `pg_upgrade` hoặc dump/restore. Với volume có dữ liệu, thử khôi phục vào volume mới và kiểm collation/index vì image cũng đổi Alpine sang Debian.
3. Kiểm extension vector và dùng Migrator của ứng viên sau khi migration chỉ mục được công bố. `AddKnowledgeIndexPipeline` là tên thiết kế. API/Worker khởi động theo trình tự migrate và seed của release.
4. Xác nhận embedding sẵn sàng rồi chạy prepare với snapshot giả lập. Khi Backend đã nối consumer, kiểm publish, job thành công, chunk thuộc đúng phiên bản bài và vector 384 chiều. Kiểm thêm re-publish, archive, job cũ và rebuild trên ứng viên.

AI Service xử lý tối đa một yêu cầu prepare đồng thời cho mỗi bộ prepare trong tiến trình. Khi bận trả `503`. Đo thời gian nạp model, RAM, đĩa và độ trễ trên ứng viên. Retry hữu hạn và các số đo tuổi job, số lần thử, số job lỗi thuộc thiết kế consumer.

## Kiểm chứng và dừng

```powershell
docker compose --env-file example.env -f docker-compose.yml config --quiet
docker compose --env-file deploy/example.env -f deploy/compose.system.yml config --quiet
python -m unittest discover -s tests/unit -v
```

Trên Windows dùng Python UTF-8 mode (`PYTHONUTF8=1`) và đặt `TEST_SH` tới Git `sh.exe` cho test shell. Test release Compose dùng digest thử và kiểm cấu hình. CI phía AI có bước smoke HTTP embedding. Kiểm đầu cuối publish → lưu vector cần ứng viên Backend có consumer và kết quả riêng. [Phát hành và lưu trữ](../release-and-storage.md)

Thiết kế rollback sau khi có consumer là dừng xử lý job và giữ dữ liệu snapshot/vector, sau đó quay về phiên bản tương thích schema. Bỏ schema cần kế hoạch khôi phục riêng vì làm mất lịch sử chỉ mục. Truy hồi và RAG được lên kế hoạch riêng.
