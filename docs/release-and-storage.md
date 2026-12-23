# Chuẩn bị bản phát hành và lưu trữ

Bản đối chiếu 21/11/2026 ở Infra `df08561`. Tài liệu mô tả cấu hình và cách thu bằng chứng. Kết quả phát hành, staging và production ghi theo từng lần chạy và bộ image cụ thể.

## Bốn hồ sơ Compose

| Hồ sơ | Lệnh chạy từ gốc Infra dùng các tham số | Nguồn image và phạm vi |
| --- | --- | --- |
| Local phụ trợ | `--env-file .env -f docker-compose.yml -p supportflow-infra` | PostgreSQL 17 + pgvector và Mailpit (lưu trữ tệp dùng Cloudflare R2). API/Web/AI chạy riêng trên máy nếu cần. Tệp mẫu `example.env`. [Chạy và dừng local](infra/local-development.md) |
| System build | `--env-file deploy/.env -f deploy/compose.system.yml -p supportflow-system` | Build Backend, Web và AI từ checkout cạnh Infra. Ghi SHA và thay đổi local. Tệp mẫu `deploy/example.env`. Kiểm gateway và từng dịch vụ. [Thử system](../deploy/README.md#thử-toàn-hệ-thống-từ-checkout) |
| CI smoke | `--env-file .env.local.example -f compose.yaml -f compose.local.yaml` | Override build Backend/Web từ nguồn của workflow. Dùng stack dùng một lần với PostgreSQL, Migrator, Worker và gateway (không dùng MinIO). Stack CI smoke hiện không có AI Service. [Workflow](../.github/workflows/ci.yml) |
| Staging/production | `--env-file deploy/.env --env-file releases/RELEASE_ID/images.env -f deploy/compose.release.yml` | Release manifest giữ năm image digest: API/Worker/Database/Web và AI. Compose Backend EC2 chạy API/Worker/Database; `AI_IMAGE` được triển khai thành hai Runtime độc lập: Staging dùng `compose.ai-staging-ec2.yml` và `supportflow-staging-ai-network`; Production tiếp tục dùng shared AI Runtime trên `supportflow-ai-network` qua workflow phê duyệt riêng. Web được host trên Vercel. Project, mạng và volume Backend theo `DEPLOY_ENV`. [Triển khai release](../deploy/README.md#staging-và-production-theo-digest) |

Compose system giữ Knowledge Index bật để phục vụ smoke liên kho; Compose release tham số hóa `Ai__Enabled` (`AI_ENABLED`, mặc định `false`) và `SUPPORTFLOW_AI_EMBEDDING_PROVIDER` (`AI_EMBEDDING_PROVIDER`, mặc định `local-e5`; có thể đặt `noop` khi `KnowledgeIndex__Enabled=false` để tiết kiệm ~1.5 GB RAM). Bật AI cho ứng viên `AI-02` cần quyết định riêng, kiểm artifact model, provider thực chạy và luồng có người duyệt. Readiness chỉ kiểm năng lực của tiến trình. [Runtime Knowledge](infra/knowledge-index-runtime.md) · [Nghiệm thu MVP](project/mvp.md)

## Ba loại mốc phiên bản

| Mốc | Dùng để trả lời | Đối chiếu ở đâu |
| --- | --- | --- |
| Checkout | Bản system build lấy file nào | SHA và thay đổi trong working tree của mỗi kho. Đây là nguồn ứng dụng được build trên máy |
| Source lock | CI smoke thử mốc nguồn nào | Hai matrix `locked` và `migrator` đều đọc Backend và Web từ `sources.lock.json`, tránh kiểm thử release bằng một commit Backend cũ đã hết hạn hỗ trợ bảo mật. Matrix `migrator` bổ sung lượt build Migrator, migration/seed/Worker và kiểm tra migration lỗi phải chặn API/Worker trên cùng source lock. Workflow dùng hai SHA Backend/Web để build. Lock còn có mốc AI và digest năm image dành để truy vết, ngoài phạm vi lượt smoke rebuild. |
| Ứng viên release | Chính xác container nào được kéo và chạy | `release.json` và `images.env` từ năm artifact GHCR, cùng SHA Infra dùng cấu hình, ID migration của image Database và bằng chứng riêng của môi trường |

Khi nghiệm thu, ghi riêng cả ba loại mốc nếu đã dùng. System build có thể chứa thay đổi chưa commit. CI smoke đạt tại SHA ghim chỉ bao phủ mốc đó. Release Compose đọc `images.env` và không tự đọc lock. Chỉ đổi lock khi đã có quyết định phát hành tương ứng. [Source lock](../sources.lock.json) · [Compose release](../deploy/compose.release.yml)

## Tạo manifest

Lấy artifact từ workflow build/publish đã đạt ở đúng SHA của từng kho. Job GHCR của Backend, Web và AI tạo image bất biến sau CI thành công trên `staging`; việc publish không tự deploy shared AI Runtime. Production shared Runtime chỉ cập nhật qua workflow `ai-service-deploy.yml` dispatch trên branch `staging`, sau phê duyệt GitHub Environment `production`. Staging AI Runtime có release target riêng, image digest CI và smoke Rule/ML/Embedding độc lập. Workflow nhận `release_id` làm audit reference và `ai_image` là digest; nó kiểm tra định dạng digest/GHCR availability, không tự đối chiếu digest với `release.json`. Giữ link run và tệp bằng chứng gốc cùng ứng viên.

| Artifact CI | Image GHCR | Biến dùng trong release |
| --- | --- | --- |
| `servicedesk-api.json` | `servicedesk-api` | `API_IMAGE` cho hai API |
| `servicedesk-worker.json` | `servicedesk-worker` | `WORKER_IMAGE` |
| `servicedesk-database.json` | `servicedesk-database` | `DATABASE_IMAGE` cho `migration` và `seed-roles` |
| `servicedesk-web.json` | `servicedesk-web` | `WEB_IMAGE` |
| `ai-service.json` | `ai-service` | `AI_IMAGE` |

Mỗi ref theo dạng `ghcr.io/supportflow-ai/<image>@sha256:<digest>`. API, Worker và Database cùng SHA Backend. Gọi `python scripts/assemble_release.py --help`. Khi ghép, truyền đủ năm `--artifact`, `--release-id`, `--migration` là ID đầy đủ trong image Database, `--output` là thư mục release. Giá trị `--contract` là **`contracts/ai/v1/openapi.yaml` từ đúng SHA Backend của ứng viên**. Đối chiếu `aiContractSha256` với `contract.lock.json` phía AI. So riêng OpenAPI HTTP Backend `contracts/backend/openapi-baseline.json` với snapshot Web. [Công cụ ghép manifest](../scripts/assemble_release.py)

Công cụ kiểm tên repo/image, định dạng SHA/digest và cùng commit Backend trước khi ghi `release.json` và `images.env`. Công cụ ghi hash của tệp hợp đồng được truyền và ID migration do người vận hành cung cấp. Phần đối soát nguồn của tệp hợp đồng, sự có mặt của migration trong image, khả năng pull và tình trạng schema phải có bằng chứng riêng.

## Kiểm trước khi bật ứng viên

1. Chốt context Docker, project, đích database/storage, volume mong đợi và cấu hình TLS. Staging và production tách bằng `DEPLOY_ENV`, tên mạng/volume và cấu hình từng môi trường. Network và volume release có tên tường minh theo `DEPLOY_ENV`. Đổi riêng `-p` với cùng `DEPLOY_ENV` chưa tạo vùng dữ liệu độc lập. Khi chuyển từ system sang release, đối chiếu nguồn dữ liệu và kế hoạch phục hồi riêng vì profile release dùng tên volume khác.
2. Chạy `config --quiet`, đối chiếu `config --images` với manifest và xác nhận image đã pull khi triển khai. Kiểm cổng, tên mạng và volume theo đích. Biến shell có thể ghi đè giá trị nội suy từ env. Kết quả tĩnh chỉ xác nhận cấu hình đọc được.
3. Trước `up`, xác nhận role DB của migration và tiến trình ứng dụng, khả năng tương thích schema và bản sao DB đi cùng bộ object có thể khôi phục. Dùng đích cách ly cho diễn tập. [Kiểm quyền DB](infra/operations-runbook.md#vai-trò-cơ-sở-dữ-liệu-khi-phát-hành) · [Diễn tập phục hồi object](infra/operations-runbook.md#sao-lưu-và-phục-hồi-object-cùng-postgresql) · [Runbook Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/dev/docs/runbooks/backend-refactor-rollout.md)
4. Chạy và ghi mã thoát `migration` → `seed-roles` trước khi bật API/Worker. Hai tác vụ DB dùng cùng `DATABASE_IMAGE`. Khi nâng qua B1-PR3, thực hiện điểm dừng kiểm backfill sau khi ngừng các API cũ đang ghi. Trên production, chạy thêm `check-production` và xử lý tài khoản khởi tạo nếu cần theo runbook. Người vận hành kiểm hai điều kiện này trước khi bật ứng dụng. Dependency Compose điều phối job DB; R2 bucket/token/CORS/lifecycle được provision độc lập trên Cloudflare. [Trình tự triển khai](../deploy/README.md#staging-và-production-theo-digest)

## Storage hiện hành: Cloudflare R2

ADR-017 đã chốt Cloudflare R2 cho local, CI, staging và production; không dùng MinIO ở bất kỳ môi trường nào. Compose không chạy object-storage container và NGINX không proxy storage. API/Worker nhận bốn biến `R2__Endpoint`, `R2__AccessKeyId`, `R2__SecretAccessKey`, `R2__Bucket` từ env của môi trường.

- `R2_ENDPOINT` là S3 endpoint HTTPS của tài khoản; `R2_ACCESS_KEY_ID` và `R2_SECRET_ACCESS_KEY` là token S3 giới hạn đúng bucket; `R2_BUCKET` là bucket do Ops tạo trước khi triển khai. Không commit endpoint/account ID/credential thật.
- Mỗi môi trường dùng bucket và token riêng: `supportflow-dev`, `supportflow-ci`, `supportflow-staging`, `supportflow-prod`. Bucket private, không bật public development URL hoặc custom domain. Upload dùng presigned PUT, download dùng presigned GET qua Backend.
- CORS phải cho phép đúng Web origin và PUT với Content-Type, expose ETag. Lifecycle xóa prefix `uploads/pending/` sau một ngày; cấu hình trên Cloudflare R2, không phải Compose.
- Không chuyển object cũ từ MinIO. Attachment metadata/grant cũ trỏ tới object MinIO sẽ không đọc được; phải xử lý dữ liệu thử cũ theo kế hoạch Backend trước khi cutover.
- Local developer đặt khóa trong `.env` không theo dõi bởi Git. CI dùng GitHub Actions secrets riêng; staging/production dùng secret manager hoặc file env được bảo vệ trên host. Không log URL ký hoặc token.

[Kế hoạch R2](infra/r2-storage-plan.md) · [ADR-017](https://github.com/supportflow-ai/ai-it-service-desk/blob/main/docs/adr/ADR-017-cloudflare-r2-object-storage.md)

## Kiểm chứng và điều kiện dừng

| Bằng chứng | Bao phủ | Cần kiểm riêng |
| --- | --- | --- |
| `config --quiet` và test manifest | Nội suy, dependency khai báo, tên tài nguyên và hợp lệ bộ image ref | Pull, chạy, schema và người dùng thực |
| Python smoke gateway | Web, Backend readiness và đường nội bộ bị từ chối | Cả hai API thực chạy đúng image, quyền theo phiếu, TLS thực tế, upload/confirm/download và AI |
| CI smoke Backend/Web | Lượt thử dùng một lần trên SHA ghim, migration/seed, luồng Requester, bình luận/timeline, xin URL upload và Agent queue | File upload/confirm/download thật, HTTPS, backup/restore và AI/HITL |
| Ứng viên staging | Ghi kết quả từng nhóm luồng trên cùng SHA/digest, TLS theo origin, nâng cấp/khôi phục dữ liệu và vận hành suy giảm | Phần nào thiếu kết quả vẫn ghi chờ. Phân loại `rule` smoke chỉ chứng minh đường tích hợp. AI-02 yêu cầu mô hình học máy cục bộ, duyệt đúng quyền và audit |

Dừng trước khi mở lưu lượng nếu sai đích, ảnh không khớp manifest, không xác minh được dữ liệu khôi phục, job lỗi, health hoặc luồng bắt buộc thất bại. Giữ log đã che bí mật, mã lỗi, mốc schema và bộ ảnh còn chạy. Chỉ công bố nghiệm thu khi có bằng chứng đúng ứng viên. [Triển khai theo từng hồ sơ](../deploy/README.md) · [Yêu cầu nghiệm thu chung](project/mvp.md#ghi-nhận-nghiệm-thu)

## Quay lui bản phát hành

1. Ghi tình trạng traffic/ghi, migration và dữ liệu tại thời điểm lỗi. Chọn phiên bản trước đã giữ gồm image, SHA cấu hình Infra, env phù hợp và thông tin phiên bản dữ liệu. Kiểm compatibility với schema đã áp dụng và storage hiện tại trước khi đổi tiến trình.
2. Nếu tương thích, xác minh ảnh quay lui có biện pháp chặn tự tạo tài khoản demo khi khởi động và kiểm quyền/credential theo runbook trước khi chọn. Nếu thiếu kiểm soát đó, ưu tiên bản sửa tiếp. Giữ schema, dữ liệu và đúng project/volume khi khôi phục ảnh ứng dụng. Sau khi đổi image, kiểm lại tài khoản trước nghiệm thu, tình trạng các dịch vụ, gateway, Identity/Ticketing và luồng tệp. Kiểm lại AI nếu cấu hình gợi ý thuộc phạm vi.
3. Nếu schema hoặc storage không tương thích, dùng phương án đã diễn tập cho đích đó. Ưu tiên khôi phục dữ liệu vào môi trường cách ly để kiểm, hoặc đưa bản sửa tương thích tiếp theo. Đối soát các lần ghi mới và tính nhất quán giữa metadata và object trước khi chuyển traffic. Đổi digest ứng dụng không tự đổi khóa, schema hay đưa object R2 về MinIO. [Quy trình khôi phục Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/dev/docs/runbooks/backend-refactor-rollout.md#khôi-phục-phiên-bản-trước)
