# Kế hoạch chuyển lưu trữ tệp sang Cloudflare R2 (hạ tầng)

Trạng thái: **Đã chốt · chờ triển khai**. ADR-017 của Backend được chấp nhận ngày 16/11/2026, áp dụng R2 cho local, kiểm thử, CI, staging và production. Đợt D5 đối chiếu Infra `main@df08561` ngày 21/11/2026. Mốc kiểm toán D5 ghi nhận các stack cũ còn dùng MinIO; `main@8c14784` đã gỡ cấu hình MinIO khỏi Compose, NGINX và CI. Giai đoạn 0 cần xác nhận các giả định R2 trên bucket thử. Kế hoạch phối hợp nằm ở Backend (`docs/architecture/r2-storage-plan.md`), Web (`docs/architecture/r2-upload-plan.md`) và AI Service (`docs/r2-impact.md`).

Chỉ dẫn của chủ dự án (2026-11-13): dùng hoàn toàn cơ chế tải lên, lưu trữ và xác nhận tệp của R2; trong lúc phát triển cả nhóm dùng chung khóa qua `.env`; dữ liệu MinIO cũ không chuyển; **thông tin tài khoản và endpoint R2 không đưa lên Git**.

Bổ sung ứng viên backend ngày 28/11/2026 (G4-06/G4-07/G4-08): ba Compose chuyển tiếp các biến `R2__*`, TTL upload 900/download 300 giây, endpoint ClamAV riêng tư và retention object rác. Worker nhận R2 để đối soát; retention đã chốt 7 ngày (168 giờ), nhưng giữ trống để GC Disabled cho tới khi drain host cũ và đạt gate R2 đầy đủ. Scanner thiếu/lỗi chặn confirm/download, kể cả legacy; cấu hình ClamAV bắt buộc của backend ở `config/clamav/clamd.conf`, bật cảnh báo vượt giới hạn/encrypted và cập nhật chữ ký trước rollout. Apply migration `20261128152942_AddAttachmentConfirmationLease` trước API/Worker mới; dừng/drain các host xác nhận tệp cũ trước khi bật GC vì chúng chưa tuân thủ fencing. Download mới copy/quét mỗi lần cấp URL nên cần tính chi phí và dọn object tạm.

Đây là wiring cho ứng viên, chưa phải R2 cutover hay phát hành: không đổi `sources.lock.json`, digest hay env thật; giữ nền R2-only của `main` và không thao tác volume đang có. R2 endpoint/bucket thử phải được xác nhận rồi kiểm private access, browser PUT/CORS, TTL, lỗi copy/commit/recovery trên đúng SHA backend. ClamAV có thể được cấp riêng trên mạng tin cậy hoặc dùng [overlay scanner tùy chọn cho system/release](../../deploy/README.md#scanner-clamav-tùy-chọn-cho-ứng-viên-r2), không mở cổng công khai. Gate tải chữ ký và daemon IPv4 phải đạt riêng trên lần chạy hiện tại; chưa có bằng chứng runtime thì chưa được coi ready. Không lấy test S3/ClamAV local của backend thay nghiệm thu R2 và smoke toàn hệ thống.

## 1. Việc của kho này

Infra sở hữu cấu hình bucket, quyền token, CORS, vòng đời, wiring Compose, CI và nghiệm thu vận hành. Backend sở hữu grant, ký URL, xác nhận, giới hạn, metadata và quyền đọc. Khi ứng viên R2 đã ghim và qua kiểm chứng thì gỡ MinIO ở Compose, NGINX, CI của cấu hình tương ứng và chuyển hướng dẫn cũ sang lịch sử. [Các cấu hình hiện hành theo môi trường](../release-and-storage.md)

## 2. Chi phí

### 2.1 Đơn giá (Standard storage)

| Hạng mục | Giá | Miễn phí mỗi tháng |
| --- | --- | --- |
| Dung lượng | 0,015 USD mỗi GB-tháng (tính trung bình đỉnh theo ngày trong 30 ngày) | 10 GB-tháng |
| Thao tác loại A (ghi, sao chép, liệt kê: `PutObject`, `CopyObject`, `ListObjects`…) | 4,50 USD mỗi triệu | 1 triệu |
| Thao tác loại B (đọc: `GetObject`, `HeadObject`…) | 0,36 USD mỗi triệu | 10 triệu |
| Thao tác miễn phí | `DeleteObject`, `DeleteBucket`, `AbortMultipartUpload` | không giới hạn |
| Băng thông ra (egress) | **Không tính phí**, kể cả qua S3 API và `r2.dev` | không giới hạn |

Đơn giá ở trên theo bảng giá Standard của Cloudflare ngày 21/11/2026. Cloudflare làm tròn theo đơn vị tính phí, miễn phí các yêu cầu thất bại ở bước xác thực hoặc phân quyền. Một số lỗi sau hai bước này vẫn được tính theo loại thao tác, chẳng hạn `PutObject` trả `412` khi không đạt điều kiện. Việc ký URL diễn ra ở Backend, phí thao tác tính lúc gọi R2. Ước tính bên dưới chỉ tính lưu trữ Standard và các lượt gọi được nêu. Kiểm tổng lượng dùng chung của tài khoản, lỗi, thử lại và dọn dẹp khi đối chiếu hóa đơn. [Giá R2](https://developers.cloudflare.com/r2/pricing/)

### 2.2 Số thao tác theo luồng của hệ thống

| Luồng | Thao tác R2 | Loại A | Loại B |
| --- | --- | --- | --- |
| Tải lên và xác nhận một tệp | `PUT` (trình duyệt), `HEAD` khi xác nhận, `COPY`, `HEAD` kiểm lại, `DELETE` object tạm | 2 | 2 |
| Tải lên rồi bỏ dở | `PUT`; vòng đời xóa sau | 1 | 0 |
| Một lượt tải xuống | `GET` qua URL ký | 0 | 1 |

### 2.3 Ước tính theo ba quy mô

Giả định để tính, **không phải số đo thực tế**: dung lượng là tổng đang lưu cuối tháng; mọi tệp tải lên đều được xác nhận.

| Quy mô | Lưu trữ | Tải lên/tháng | Tải xuống/tháng | Loại A | Loại B | Chi phí/tháng |
| --- | --- | --- | --- | --- | --- | --- |
| Nhóm phát triển | 2 GB | 5.000 | 20.000 | 10.000 | 30.000 | **0 USD** (trong mức miễn phí) |
| Thử nghiệm nội bộ | 50 GB | 100.000 | 500.000 | 200.000 | 700.000 | **≈ 0,60 USD** (40 GB × 0,015; thao tác trong mức miễn phí) |
| Vận hành lớn | 500 GB | 1.000.000 | 5.000.000 | 2.000.000 | 7.000.000 | **≈ 11,85 USD** (490 GB × 0,015 = 7,35; loại A vượt 1 triệu × 4,50 = 4,50; loại B trong mức miễn phí) |

Với giới hạn hiện tại (10 MiB mỗi tệp, 10 tệp và 50 MiB mỗi phiếu), chi phí chủ yếu theo dung lượng lưu và số lượt ghi. Nhận xét: không có phí băng thông nên số lượt tải xuống gần như không đổi chi phí; rủi ro chi phí thật nằm ở **ghi hàng loạt** và **dung lượng không được dọn**, không phải ở lượt đọc. Kết luận này phụ thuộc giá hiện hành; trước khi phát hành cần tra lại trang giá.

Giới hạn tệp xác nhận của SupportFlow là 10 MiB. Khả năng ràng buộc dung lượng ngay khi PUT còn chờ đo trên ứng viên ở giai đoạn 0. Nếu chưa ràng buộc được, dung lượng object tạm có thể cao hơn mức đã kê khai. Theo dõi dung lượng vùng tạm và số grant còn mở. Backend giữ việc kiểm ở bước confirm, thời hạn ngắn và dọn vùng tạm bằng lifecycle. [Giới hạn R2](https://developers.cloudflare.com/r2/platform/limits/)

## 3. Truy cập công khai

Bucket R2 mặc định riêng tư. Có ba cách cho phép truy cập từ bên ngoài:

| Cách | Đặc điểm theo tài liệu R2 | Dùng cho tệp phiếu? |
| --- | --- | --- |
| **Bucket riêng và presigned GET** | URL do backend ký, hiệu lực từ 1 giây đến 7 ngày, ai có URL đều dùng được đến khi hết hạn | **Có (được chọn)** |
| `r2.dev` | Chỉ dành cho phát triển; bị giới hạn tốc độ (hàng trăm yêu cầu mỗi giây thì trả 429); không có cache, WAF, Bot Management | Không. Phải giữ tắt |
| Tên miền tùy chỉnh công khai | Có cache, WAF, kiểm soát truy cập; gắn tên miền mà chưa tạo ứng dụng Cloudflare Access thì **bucket thành công khai** | Không cho tệp phiếu |
| Tên miền tùy chỉnh và Cloudflare Access | Dành cho người dùng nội bộ của tổ chức | Không: người yêu cầu (Requester) là người ngoài |

Quyết định: bucket tệp phiếu **không bật `r2.dev`, không gắn tên miền tùy chỉnh**. Mọi lượt tải xuống đi qua `GET …/attachments/download-url` của backend, nơi kiểm quyền theo phiếu rồi ký URL hạn ngắn (đề xuất 300 giây). Nếu sau này có tệp thật sự công khai (ảnh tĩnh, tài liệu công bố), dùng **bucket riêng** có tên miền riêng và cache, tách khỏi bucket tệp phiếu.

Kiểm tra định kỳ: trang cài đặt bucket không có "Public Development URL" và không có "Custom Domain". Hạn chế rủi ro của URL ký: không ghi URL vào log, không dán vào chat hay ticket, chỉ dùng HTTPS, hạn ngắn.

Cloudflare xác nhận presigned URL chỉ dùng miền S3 của tài khoản. Khi kiểm luồng tải dùng đúng miền ký và HTTPS. [URL ký trên R2](https://developers.cloudflare.com/r2/api/s3/presigned-urls/#custom-domains)

## 4. Mô hình bucket, token và khóa

| Môi trường | Bucket (tên đề xuất) | Token | Ai giữ |
| --- | --- | --- | --- |
| Phát triển (cả nhóm) | `supportflow-dev` | Một token Object Read & Write, giới hạn đúng bucket này | Cả nhóm, qua `.env` cục bộ |
| CI | `supportflow-ci` | Token riêng | Kho bí mật của GitHub Actions |
| Staging | `supportflow-staging` | Token riêng | Người vận hành, tệp môi trường trên máy chủ |
| Production | `supportflow-prod` | Token riêng | Chỉ người vận hành production |

- Token S3 của R2: Access Key ID là ID của token, Secret Access Key chỉ hiện một lần khi tạo. Quyền Object Read & Write cho đọc, ghi, liệt kê trong các bucket được chọn và chỉ dùng qua S3 API.
- Token người dùng gắn với tư cách thành viên của người tạo. Xem xét token thuộc tài khoản cho bucket phát triển để việc thay đổi thành viên không làm dừng cả nhóm. Chốt loại token và quyền quản trị ở mục 8. [Token của R2](https://developers.cloudflare.com/r2/api/tokens/)
- Endpoint S3 có dạng `https://<ACCOUNT_ID>.r2.cloudflarestorage.com`, tức chứa account ID. Coi endpoint như cấu hình nhạy cảm, đặt trong `.env`, không viết giá trị thật vào tài liệu hay mã.
- Ứng dụng không cần quyền tạo bucket: ops tạo bucket, CORS và vòng đời một lần.
- Khóa production không bao giờ nằm trên máy lập trình viên.

### 4.1 Cấp khóa dùng chung cho nhóm (giai đoạn phát triển)

1. Chủ tài khoản Cloudflare tạo bucket `supportflow-dev`, áp CORS và vòng đời (mục 5).
2. Tạo token thuộc loại đã duyệt, quyền Object Read & Write, chỉ áp dụng cho bucket đó.
3. Lưu Access Key ID, Secret Access Key, Endpoint vào trình quản lý mật khẩu của nhóm (hoặc kênh tương đương); không gửi qua chat công khai, email, issue hay PR.
4. Sau khi cấu hình R2 được hợp nhất, điền biến theo cách chạy. Backend chạy trực tiếp nhận `R2__Endpoint`, `R2__AccessKeyId`, `R2__SecretAccessKey`, `R2__Bucket` từ môi trường cục bộ. Chế độ phát triển Backend tắt khả năng tệp theo thiết kế khi không cấp cấu hình. Với stack hệ thống hoặc release có tệp, đặt bốn biến `R2_*` được ánh xạ ở mục 6.2 trong `deploy/.env`.
5. Kiểm tra `git status` không theo dõi `.env`; không dán nội dung `.env` vào log hay ảnh chụp.

Hạn chế đã chấp nhận: dùng chung một danh tính nên không phân biệt được ai làm gì trong nhật ký R2, và một khóa lộ ảnh hưởng cả nhóm. Vì vậy chỉ dùng bucket `dev` với dữ liệu thử, không dùng khóa này ở nơi khác, và xoay hoặc thu hồi khi kết thúc giai đoạn phát triển (giai đoạn 5).

### 4.2 Khi nghi ngờ lộ khóa

Thu hồi token ngay trên Cloudflare, tạo token mới và phát lại cho nhóm, rà danh sách object và mức dùng của bucket để tìm ghi, xóa lạ. Việc xóa khóa khỏi lịch sử Git không đủ vì khóa đã bị coi là lộ.

### 4.3 Chặn khóa lọt vào Git

- Hồ sơ ngày 13/11 ghi nhận quét bí mật và bảo vệ khi push đã bật ở bốn kho. Người có quyền xác nhận lại trạng thái các kho trước khi cấp khóa thật.
- `.gitignore` của backend và web mới bỏ qua `.env`, `.env.local`, `.env.*.local`; thiếu `.env.staging`, `.env.production`. Hai kho này cần thêm `.env.*` kèm `!.env.example`. Kho infra và ai-service đã có.
- Mẫu env của ứng viên chỉ giữ placeholder như `<ACCOUNT_ID>`, `<ACCESS_KEY_ID>`, `<SECRET_ACCESS_KEY>`, `<BUCKET>`. Stack bật tệp dự kiến yêu cầu đủ bộ biến trước khi chạy. Compose local chỉ có dịch vụ phụ thuộc không cần nội suy các biến đó.
- Tùy chọn: một bước quét bí mật trong CI (ví dụ gitleaks) làm lớp bảo vệ thứ hai.

## 5. Bucket: CORS và vòng đời

Cấu hình một lần cho mỗi bucket (bảng điều khiển Cloudflare, hoặc API). Các mẫu dưới đây **cần đối chiếu với trang CORS và vòng đời hiện hành của R2 trước khi áp dụng**, vì định dạng nhập khác nhau giữa bảng điều khiển và API.

CORS cho bucket `dev` (tải lên từ trình duyệt bằng PUT ký sẵn):

```json
[
  {
    "AllowedOrigins": ["http://localhost:5173"],
    "AllowedMethods": ["PUT"],
    "AllowedHeaders": ["Content-Type"],
    "ExposeHeaders": ["ETag"],
    "MaxAgeSeconds": 3600
  }
]
```

- `AllowedOrigins` là `scheme://host[:port]`, không có path. Mỗi môi trường chỉ liệt kê origin web của chính nó (staging, production dùng origin riêng). Đổi origin của web thì phải sửa CORS.
- Tải xuống mở bằng liên kết điều hướng nên không cần CORS; chỉ thêm `GET`, `HEAD` nếu web đọc bằng `fetch`.
- URL hết hạn trả 403 `ExpiredRequest` **không kèm tiêu đề CORS**, nên trình duyệt chỉ báo lỗi mạng.

Mẫu [pending-upload-lifecycle.json](../../storage/pending-upload-lifecycle.json) mô tả chính sách dọn `uploads/pending/` sau một ngày. Chuyển sang đúng định dạng cấu hình R2 và kiểm quy tắc đã áp dụng trên bucket đích. Cloudflare ghi đối tượng thường được xóa trong 24 giờ **sau mốc hết hạn** và có thể chậm hơn ở object đã tồn tại khi đổi policy. Đây là cơ chế dọn bất đồng bộ. Đo tuổi object bỏ dở và bảo đảm tiền tố tệp đã xác nhận đứng ngoài quy tắc. [Vòng đời R2](https://developers.cloudflare.com/r2/buckets/object-lifecycles/)

## 6. Việc phải làm trong kho

### 6.1 Gỡ MinIO

| Nhóm | Tệp |
| --- | --- |
| Dịch vụ Compose | `minio` và `minio-init` trong `docker-compose.yml`, `compose.yaml`, `deploy/compose.system.yml`, `deploy/compose.release.yml`; volume và phụ thuộc `minio-init` của API, Worker |
| Build và script | `deploy/minio/Dockerfile`, `scripts/init_minio_buckets.sh`, phần liên quan trong `scripts/wait_for_services.sh` |
| NGINX | Khối `server { listen 9000; … proxy_pass http://minio:9000 }` trong `nginx/conf.d/default.conf`; cổng 9000 và `STORAGE_*` ở Compose. Trình duyệt tải thẳng lên R2 nên gateway không còn thấy dữ liệu tệp |
| Kiểm thử | `tests/unit/test_minio_init.py`, `tests/integration/test_minio_live.py`, `tests/integration/compose.minio.yml`; các khẳng định về `minio-init` trong `tests/unit/test_release_manifest.py` |
| CI | Job `minio-integration`, tham số `--add-host minio:127.0.0.1` ở bước kiểm tra NGINX |
| Biến môi trường | `MINIO_*`, `STORAGE_*`, `Minio__*` trong `example.env`, `.env.example`, `.env.local.example`, `deploy/example.env`, `deploy/.env.example`, `compose.local.yaml` |

### 6.2 Thêm R2

- Bộ biến dự kiến trong `deploy/.env` gồm `R2_ENDPOINT`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`. Ánh xạ sang `R2__Endpoint`, `R2__AccessKeyId`, `R2__SecretAccessKey`, `R2__Bucket` cho tiến trình Backend đăng ký và dùng storage. Kiểm từng service theo ứng viên. Mẫu Git chứa placeholder. Web và AI Service đứng ngoài phạm vi cấp khóa storage.
- Bản `docker-compose.yml` cho lập trình viên chỉ còn PostgreSQL (pgvector) và Mailpit; lưu tệp dùng R2 từ máy chủ API đang chạy trên máy.
- CI: bước kiểm chứng tệp trong smoke dùng bucket `supportflow-ci` và tiền tố theo lần chạy; chỉ chạy khi có bí mật, **bỏ qua với PR từ fork** (GitHub không cấp bí mật cho fork). Smoke còn lại không cần khóa. Job không được in biến môi trường hay URL ký ra log.
- `sources.lock.json` và digest: **không đổi** cho tới khi có quyết định phát hành; bản phát hành mới phải ghim SHA backend và web đã chuyển sang R2.
- Cập nhật tài liệu: `README.md`, `deploy/README.md`, `docs/infra/local-development.md`, `docs/infra/operations-runbook.md` (mục 2 hiện hướng dẫn `mc` của MinIO), `docs/infra/repository-boundaries.md`, `docs/release-and-storage.md`, `docs/project/README.md` (sơ đồ và đoạn nhắc MinIO), `AGENTS.md`, [cẩm nang chung](../team-handbook.md) (bốn kho cùng lúc). `docs/infra/refactor-progress.md` là lịch sử, giữ nguyên.

### 6.3 Vận hành R2

Theo dõi dung lượng và số thao tác của từng bucket trên bảng điều khiển để so với mức miễn phí; kiểm tra thông báo hoặc cảnh báo chi phí hiện có trong tài khoản (chưa xác nhận tính năng cụ thể). Sao lưu và quyền xóa nhầm của tệp đã xác nhận là quyết định còn mở (mục 8). Sổ tay vận hành phải thay mục MinIO bằng các thao tác tương đương: xem danh sách object, xem dung lượng, xoay token, kiểm tra CORS và vòng đời.

## 7. Lộ trình (phần hạ tầng)

| Giai đoạn | Việc của kho infra | Điều kiện xong |
| --- | --- | --- |
| 0 | Tạo bucket `dev`, token, CORS, vòng đời; hỗ trợ kiểm chứng của backend | Bucket `dev` hoạt động; ghi kết quả |
| 1–2 | Chưa đổi Compose (backend và web đang chuyển) | – |
| 3 | Gỡ MinIO, thêm `R2_*`, đổi CI và kiểm thử; tạo bucket và bí mật cho CI | Smoke đạt với bucket `ci` |
| 4 | Phát khóa `dev` cho nhóm, bật quét bí mật, cập nhật tài liệu | Thành viên mới dựng được môi trường chỉ từ tài liệu |
| 5 | Bucket và token riêng cho staging, production; xoay hoặc thu hồi khóa `dev`; chốt sao lưu | Chủ dự án duyệt |

### Bằng chứng trước và sau khi chuyển

| Mốc | Bằng chứng cần ghi |
| --- | --- |
| Cấu hình ứng viên | SHA Infra, đúng cặp Web/API và digest nếu phát hành, kết quả kiểm Compose với placeholder. Xác nhận service dùng storage nhận đúng tên biến. Kiểm bucket/token riêng của từng môi trường, quyền giới hạn một bucket, tắt `r2.dev` và custom domain. |
| Trình duyệt và luồng tệp thật | Trên origin thực tế, kiểm CORS, Backend cấp grant, PUT đúng header, confirm, đọc qua GET đã kiểm quyền, tên tệp và TTL/timeout. Lưu kết quả thử lại confirm sau gián đoạn, không trùng metadata và giữ đúng giới hạn tệp. |
| Dọn vùng tạm | Ghi policy, tiền tố, thời hạn và bằng chứng trên object thử. Đối soát vùng tạm và metadata trước khi xử lý object đích mồ côi. |
| Chuyển môi trường | Ngừng cấp grant cũ, ghi số grant chưa xong và phương án xử lý. Object MinIO cũ không chuyển theo ADR-017. Với dữ liệu thật, dùng điểm dừng ở mục dưới. Giữ hướng dẫn MinIO theo phiên bản còn dùng. |

Tách kết quả kiểm tĩnh, smoke gateway và kết quả R2 thật. Lưu SHA/digest, môi trường, ngày chạy và kết quả. Che account ID, khóa và URL ký trong mọi bằng chứng.

### Điểm dừng đối với dữ liệu MinIO cũ

Metadata và grant cũ có thể còn trỏ khóa MinIO. Xác nhận số bản ghi ảnh hưởng, cách xử lý lần tải xuống và confirm còn dở, cùng bản sao DB và object của điểm quay lui. Theo kế hoạch Backend, thao tác dọn bản ghi chỉ áp dụng cho database phát triển đã xác minh đúng đích và được ủy quyền riêng. Trước khi cắt chuyển môi trường có dữ liệu thật, ghi quyết định của người có thẩm quyền về cách xử lý metadata, grant và quyền tải tệp cũ. Dừng cutover đến khi có phương án được duyệt và ca kiểm staging trên đúng ứng viên.

| Thông tin cần xác nhận | Trạng thái |
| --- | --- |
| Phạm vi bản ghi và grant cũ, cách xử lý hoặc hiển thị khi tải | Chờ Backend và Infra ghi |
| ID điểm phục hồi, kết quả đối soát và lựa chọn quay lui sau lần ghi R2 | Chờ Infra và QA ghi |
| Người duyệt phương án, ID ứng viên và ngày quyết định | Chờ xác nhận |

Xem ADR-017 và mục “Dữ liệu tệp cũ” trong `ai-it-service-desk/docs/architecture/r2-storage-plan.md` của bộ checkout liên kho. [Phục hồi DB và object](operations-runbook.md#sao-lưu-và-phục-hồi-object-cùng-postgresql)

### Hoàn nguyên

Trước lần ghi R2 hoặc lần dọn dữ liệu cũ đầu tiên, có thể sử dụng manifest và cấu hình cũ khi schema cùng cặp metadata/object MinIO vẫn tương thích. Sau mốc đó, thay image hay bỏ biến R2 không làm tệp mới đọc được từ MinIO. Dừng ghi tệp, kiểm điểm phục hồi và điều kiện dữ liệu rồi chọn tổ hợp image, cấu hình, DB và object store đã kiểm. Giữ nguồn và bằng chứng cho tới khi hoàn tất đối soát. [Chuẩn bị bản phát hành và storage](../release-and-storage.md)

## 8. Quyết định còn mở

1. Loại token cho nhóm: thuộc tài khoản hay thuộc người tạo.
2. Tên bucket và tài khoản Cloudflare dùng cho từng môi trường; ai giữ quyền quản trị tài khoản.
3. Sao lưu, lưu giữ và quyền xóa tệp đã xác nhận (phần còn mở của DEC-07).
4. Quy tắc xóa tự động của bucket `dev` (30 ngày hay không).
5. Có thêm bước quét bí mật trong CI hay không.

## Nguồn Cloudflare

- [Giá R2](https://developers.cloudflare.com/r2/pricing/)
- [Presigned URL](https://developers.cloudflare.com/r2/api/s3/presigned-urls/)
- [Bucket công khai](https://developers.cloudflare.com/r2/buckets/public-buckets/) và [R2 với Cloudflare Access](https://developers.cloudflare.com/r2/tutorials/cloudflare-access/)
- [Giới hạn](https://developers.cloudflare.com/r2/platform/limits/)
- [CORS](https://developers.cloudflare.com/r2/buckets/cors/)
- [Vòng đời đối tượng](https://developers.cloudflare.com/r2/buckets/object-lifecycles/)
- [Token và khóa S3](https://developers.cloudflare.com/r2/api/tokens/)
