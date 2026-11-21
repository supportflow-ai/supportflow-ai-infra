# Bàn giao tài liệu SupportFlow AI · D6

**Ngày 21/11/2026.** Bốn kho dùng chung phạm vi `AI-02`. Identity, Ticketing và phân loại AI bằng mô hình học máy cục bộ có người duyệt được xét trên cùng một ứng viên. Lượt sửa sau khảo sát bổ sung đường đọc hiện hành, sai khác HTTP, ca bàn giao và các bước dừng khi phát hành. `DEC-08` đang chờ ứng viên, bằng chứng staging và chữ ký. [Brief D6](brief-chinh-sua-tai-lieu.md#d6--cập-nhật-đường-đọc-và-kiểm-tra-bàn-giao) · [Tiêu chí MVP](../../project/mvp.md#ghi-nhận-nghiệm-thu) · [Đối chiếu vận hành ITSM](reports/%C4%90%E1%BB%91i%20chi%E1%BA%BFu%20v%E1%BA%ADn%20h%C3%A0nh%20ITSM.md)

## Đường đọc và nguồn sở hữu

| Đợt | Mở tài liệu nào | Trạng thái và cách dùng |
| --- | --- | --- |
| D1 · Phạm vi | [MVP](../../project/mvp.md) · [Sổ quyết định Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/architecture/pending-business-decisions.md) | `AI-02` là phạm vi đã chốt. `DEC-08` ghi kết quả riêng của ứng viên. |
| D2 · Quyền và phân công | [Ma trận Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/architecture/rbac-permission-matrix.md) · [Hợp đồng hiện hành](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/architecture/current-backend-contract.md) · [Quyền trên Web](https://github.com/supportflow-ai/ai-it-service-desk-web/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/architecture/api-baseline.md#quyền-hiện-hành) · [ADR-016](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/adr/ADR-016-support-team-routing-and-agent-scope.md#phương-án-supportteam-đã-chốt) | Phạm vi xử lý của Agent theo đội hoạt động hoặc phân công trực tiếp. Chủ phiếu có quyền công khai riêng. API gán nhận Agent hoặc Admin. Web còn giới hạn route tạo phiếu ở Requester. Điều kiện sau chuyển đội và chặn gán ở `Resolved` vẫn thuộc công việc triển khai. |
| D3 · Tích hợp dịch vụ | [Kế hoạch Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/architecture/ai-integration-plan.md) · [Căn chỉnh AI v1](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/backend-alignment.md) · [Prepare Knowledge](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/knowledge-index-pipeline.md) | Backend có adapter phân loại. Web còn truyền `result={null}` vào panel. Knowledge có endpoint prepare riêng và chờ consumer Backend theo `AI-09`. |
| D4 · Thiết kế và thực nghiệm | [TL01–TL06](chuan-hoa-tai-lieu-ai-service.md) · [Sơ đồ duyệt](chuan-hoa-tai-lieu-ai-service.md#sơ-đồ-tổng-quan) · [Dữ liệu đánh giá](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/evaluation/DATASET.md) | `rule` là smoke. Chọn mô hình và ngưỡng trên tập phát triển theo `AI-06/07`, khóa trước khi mở test/challenge. Chất lượng ML vẫn `CHƯA ĐO`. Bản nguồn chính thức của nhóm ngoài workspace còn chờ xác nhận. |
| D5 · Vận hành | [Chọn stack và ghép release](../../release-and-storage.md) · [Triển khai](../../../deploy/README.md) · [Sao lưu và phục hồi](../../infra/operations-runbook.md) · [Kế hoạch R2](../../infra/r2-storage-plan.md) | Các cấu hình rà vẫn dùng MinIO. ADR-017 xác định đích R2. Bằng chứng lưu trữ, migration và khôi phục phải gắn với cùng bộ image và schema đang thử. |
| D6 · Chỉ mục | [Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/README.md) · [Web](https://github.com/supportflow-ai/ai-it-service-desk-web/blob/docs/dong-bo-tai-lieu-2026-11-21/README.md#tài-liệu-tích-hợp) · [AI Service](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/README.md#hiện-trạng) · [Infra](../../project/README.md) | Đi từ nguồn hiện hành đến bản chụp, đề xuất hoặc hồ sơ chạy có ngày và SHA. Giữ kết quả Sprint/CI và nội dung hai bản chụp Web. |

## Ba mốc phiên bản cần phân biệt

1. **Mã dùng để đối chiếu tài liệu.** Backend `dev@3640c33`, Web `dev@89eabc4`, AI Service `docs/dinh-huong-phan-loai@b35f08b`, Infra `main@df08561`. Backend từ `07ce07a` đến `3640c33` chỉ đổi chú thích `AIAnalysis.TicketRevision` trong phạm vi `src`, `tests` và `contracts`. Nội dung chú thích xác định `InputHash` cho độ mới của gợi ý. `expectedRevision` vẫn thuộc bước ghi quyết định để kiểm soát ghi đồng thời. [Mốc Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/architecture/source-baseline.md) · [Mốc liên kho](../../project/README.md#mốc-nguồn-ngày-21112026)
2. **Bản ghim của bên tiêu thụ.** OpenAPI AI v1 và fixture hai kho khớp từng byte và được giữ nguyên. Web sinh kiểu dữ liệu từ snapshot Backend `0f189b5`. Baseline HTTP Backend hiện có thêm `429` ở năm thao tác Identity (register, login, refresh, forgot-password, reset-password) và `503` ở xác nhận tệp. 40 đường dẫn, 41 thao tác và các schema giữ nguyên khi so hai bản. Trước khi nghiệm thu cặp Backend–Web theo mốc mới, cần đổi snapshot có chủ đích, chạy `contract:check` với baseline ứng viên và kiểm Web xử lý hai nhóm phản hồi. [Mốc ghim Web](https://github.com/supportflow-ai/ai-it-service-desk-web/blob/docs/dong-bo-tai-lieu-2026-11-21/tests/contracts/backend-source.json) · [OpenAPI Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/contracts/backend/openapi-baseline.json) · [Bản ghim AI](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/contract.lock.json)
3. **Ứng viên chạy thật.** Lấy `release.json`, `images.env`, SHA Infra và ID migration thật trước khi chạy staging. Dùng `contracts/ai/v1/openapi.yaml` từ SHA Backend của ứng viên cho `--contract`. Đối chiếu hash AI v1 và cặp HTTP Backend–Web riêng. Compose release đang đặt provider `rule` và chưa truyền `Ai__Enabled`. Ứng viên cần cấu hình hiệu lực và bằng chứng request thực sự chạy qua model đã ghim tới thao tác duyệt. [Quy trình ghép và kiểm ứng viên](../../release-and-storage.md)

Chạy lệnh sau từ kho Web khi cả hai checkout đã ở đúng SHA ứng viên. Lệnh mặc định `npm run contract:check` kiểm riêng snapshot, manifest và kiểu sinh trong kho Web.

```sh
npm run contract:check -- --backend-file ../ai-it-service-desk/contracts/backend/openapi-baseline.json
```

## Đối chiếu khi công bố trên main

**Trạng thái công bố còn chờ xác nhận.** Sau khi bản tài liệu được hợp nhất, dùng tài khoản người đọc kiểm tệp và anchor theo từng kho. Ghi ref, SHA, người kiểm và thời điểm. Kết quả dưới đây mô tả lượt đọc trong D6.

Lượt kiểm sau khảo sát vẫn nhận `404` qua connector cho `docs/project/mvp.md` của Infra và ADR-017 của Backend trên `main`. Cần kiểm bằng tài khoản người đọc để xác định quyền truy cập và phiên bản đang được công bố.

| Đường đọc | Kết quả trong phiên D6 | Điều kiện bàn giao bản công bố |
| --- | --- | --- |
| Quyền Backend và Web API baseline | GitHub đọc được tệp trên `main`. Ma trận Backend và baseline Web còn mang mốc cũ hơn phần hiện hành trong workspace. ADR-016 tồn tại trên `main`, phần bổ sung 21/11 cần theo bản tài liệu vừa rà. | Sau khi hợp nhất tài liệu từng kho, mở lại đường dẫn và anchor quyền trên `main`. |
| Kế hoạch classifier | GitHub đọc được `ai-service/main:docs/ml-classifier-plan.md` ở bản 17/11. | Xác nhận TL01–TL06, đường vào README và bản dự án AI ở đúng mốc công bố. |
| MVP trên Infra và ADR-017 trên Backend | Connector nhận `404` khi đọc MVP và README của Infra trên `main`, cũng như ADR-017 trên Backend `main` và `dev`. Workspace có đủ tệp với đúng tên. | Kiểm quyền đọc và sự có mặt của đúng tệp tại nhánh đích bằng tài khoản người đọc. Dùng đường dẫn workspace trong lần bàn giao này. |

Ghi chú Web P0 từng trỏ đến thư mục `docs/product-contract` không có trong cây Backend `HEAD` và `origin/main` lưu cục bộ. Đường đọc chuyển sang bảng API và quyền hiện hành. Phần đầu vào P0 v0.2/v0.3 vẫn mang trạng thái chờ đối chiếu theo [chỉ mục Infra](../../project/README.md#phạm-vi-rà-soát).

## Kết quả kiểm tra bàn giao tại mốc D6

| Kiểm tra | Kết quả ngày 21/11/2026 |
| --- | --- |
| Thay đổi tài liệu và nguồn | `git diff --check HEAD` đạt ở bốn kho. Bộ kiểm tài liệu Backend đạt 100 tài liệu và 617 liên kết cục bộ. Phân loại trong `context-sources.json` giữ nguyên vì vai trò của các nguồn giữ nguyên. |
| Liên kết và anchor | Kiểm tên tệp phân biệt hoa thường, anchor tiêu đề và ID do phiếu HTML sinh từ dữ liệu. 48 tệp Markdown/HTML trong diff tài liệu và thư mục audit, 611 lượt liên kết cục bộ và 86 lượt anchor đạt. Kiểm riêng 15 đích tệp còn được dẫn trên GitHub qua `main` hoặc `dev`; các anchor được dẫn trong nhóm này có trong nội dung trả về. |
| Hồ sơ lịch sử | Hai bản chụp Web khớp nội dung gốc sau khi bỏ chú thích dẫn đường đầu trang và chuẩn hóa LF. Mốc, số liệu Sprint/CI và con trỏ SHA của bản chụp được giữ tại hồ sơ tương ứng. |
| OpenAPI và ví dụ | SHA-256 OpenAPI AI v1 là `ad1d9323…`, fixture là `853e194a…`, đều khớp giữa Backend và AI Service. Hai cặp JSON trong TL03 và README AI khớp fixture. Kiểm tra ghim v1 đạt và 2 bài test hợp đồng AI đạt. OpenAPI Backend và snapshot Web giữ hash lần lượt `c60fa717…` và `3884d37d…`. |
| Hợp đồng Web | `npm run contract:check` đạt với 29 schema. Chạy thêm `--backend-file` với baseline Backend tại `3640c33` báo lệch đúng sáu thao tác nêu trên. Ghi nhận để xử lý trong thay đổi tích hợp. |
| Lệnh vận hành và release | Đối chiếu đường gọi và thứ tự lệnh với README/runbook sở hữu. Bộ kiểm ghép manifest Infra đạt 12 bài. Chưa có `release.json` hoặc `images.env` trong phạm vi workspace đã dò. |

Kiểm tra trên workspace và ref có thể truy cập. Kết quả staging, dữ liệu pilot, đo chất lượng ML và chữ ký vẫn chờ bằng chứng ở từng dòng dưới đây.

### Kiểm tra sau lượt hiệu đính

- `git diff --check HEAD` đạt ở bốn kho. Validator Backend kiểm 100 tài liệu và 629 liên kết cục bộ. Bộ rà liên kết kiểm 164 tài liệu Markdown và phiếu HTML trong bốn kho và thư mục audit, với 1.196 lượt liên kết cục bộ và 193 lượt anchor, đều đạt.
- Đạt 6 bài kiểm quy chuẩn tài liệu Backend, 2 bài kiểm hợp đồng AI và 12 bài kiểm manifest Infra. Hai bản OpenAPI AI v1 và fixture giữ hash đã ghim. Các ví dụ TL03 khớp fixture. Lượt kiểm snapshot Web độc lập đạt; kiểm với Backend vẫn ghi đúng năm thay đổi `429` và một thay đổi `503`.
- Phiếu chốt yêu cầu chi tiết khi điền `OPS-01` và `DEC-08`. Kiểm cả kết quả xuất Markdown với thông tin thiếu hoặc đã điền và ba lựa chọn khóa `AI-02`, `TEAM-01`, `TEAM-04`. Khóa lưu bản nháp giữ nguyên.
- Đối chiếu hash xác nhận các tệp ngoài tài liệu trong bốn kho, hồ sơ Sprint/CI, hai bản chụp Web, sổ phát hiện và ảnh D4 lịch sử giữ nguyên so với đầu lượt.

## Biên bản DEC-08 cần điền khi có ứng viên

| Thông tin ứng viên | Giá trị |
| --- | --- |
| ID release, môi trường staging, origin TLS, thời điểm kiểm | Chờ Infra ghi |
| SHA Infra và đường đến `release.json`, `images.env`, các lượt build/publish | Chờ Infra ghi |
| `API_IMAGE`, `WORKER_IMAGE`, `DATABASE_IMAGE` | Chờ ba digest và cùng SHA Backend |
| `WEB_IMAGE`, `AI_IMAGE` | Chờ hai digest và SHA của từng kho |
| ID migration đầy đủ, hash OpenAPI Backend, mốc và hash snapshot Web, hash AI v1 | Chờ giá trị từ đúng ứng viên |
| Role hiệu lực của migration và API/Worker, số phiếu chưa kết thúc thiếu đội khi nâng qua B1-PR3 | Chờ Infra và Backend ghi kết quả hoặc lý do mục backfill không áp dụng |
| Storage, phiên bản cấu hình, ID điểm phục hồi của DB và object | Chờ Infra ghi cấu hình đã che giá trị nhạy cảm và kết quả diễn tập |
| Provider hiệu lực, `Ai__Enabled`, model, cách biểu diễn đầu vào, hash artifact, phiên bản dataset/split/guideline, ngưỡng `AI-07` | Chờ nhóm AI và người duyệt dữ liệu xác nhận |
| Tên hoặc vai trò ký, nhóm QA và mốc dự kiến | Chờ quyết định `DEC-08` và xác nhận người ký |

| Nhóm cần ký | Bằng chứng cần lưu cùng ID ứng viên | Người kiểm · ngày giờ · kết quả |
| --- | --- | --- |
| Identity | Đăng nhập, làm mới/thu hồi phiên, phân quyền, phản hồi giới hạn tốc độ và cách Web xử lý. Kiểm ca bị từ chối trong cùng cấu hình. | QA Identity · chờ ghi tên và thời điểm · chờ chạy |
| Ticketing | Kiểm tạo phiếu theo vai trò đã chốt, ca Agent là chủ phiếu ngoài scope staff, người nhận Admin và ca ngoài phạm vi của lệnh. Kiểm revision cũ, ghi chú nội bộ và audit. Nếu ứng viên có chuyển đội, kiểm hai trạng thái chờ và quyền hiệu lực của người phụ trách cũ. | QA Ticketing · chờ ghi tên và thời điểm · chờ chạy |
| Đính kèm | Xin grant, tải tệp thật bằng đúng cơ chế ứng viên, xác nhận và tải xuống. Kiểm quyền, hạn mức và lỗi tạm thời. Ở ứng viên R2, kiểm `PUT`, CORS và tác động với metadata/object cũ; ghi kết quả diễn tập quay lui. | QA Backend/Web và Infra · chờ ghi tên và thời điểm · chờ chạy |
| AI và audit | Đo Macro-F1, từng lớp và số mẫu, recall `SEC`, tỷ lệ gợi ý đạt ngưỡng và lỗi trong tập gợi ý, p95, RAM. Trên staging, chạy từ phiếu đã lưu đến gợi ý, chấp nhận/chỉnh/từ chối, chặn người thiếu quyền, từ chối gợi ý cũ và ghi audit. Kiểm tính Priority khi đủ Impact/Urgency. Thử AI lỗi, quá thời hạn hoặc trả rỗng để xác nhận xử lý thủ công vẫn tiếp tục. | QA AI và Backend · chờ ghi tên và thời điểm · chờ chạy |
| Vận hành staging | Ghi role DB, migration và seed roles, điểm dừng B1-PR3 nếu áp dụng, readiness, TLS, kết quả đối soát DB và object, RPO/RTO. Xem runbook trước đợt mở production. | Infra và QA · chờ ghi tên và thời điểm · chờ chạy |
| Kết luận | QA ghi kết quả và liên kết bằng chứng cùng ID ứng viên. Người có thẩm quyền theo `DEC-08` xác nhận ba nhóm `AI-02`, ghi ngày và ký. | Chờ đầu mối, bằng chứng, thời điểm và chữ ký |

### Dữ liệu pilot trước khi mở định tuyến theo Tier

Điền đội hoạt động, giờ trực, người trực chính, người dự phòng, người nhận và người xác nhận bàn giao. Chạy bốn ca quên mật khẩu, xin quyền thư mục số, cấp thẻ ra vào và lỗi máy chủ để xác nhận ranh giới `ACC`/`ACCESS` và hạ tầng/`OTHER`. Phiếu `SEC` đưa vào triage thủ công. Giữ hai tình huống chờ theo phương án đã chốt. Khi chuyển đội, kiểm lại quyền của Agent cũ theo nhóm hoạt động ở đích và phân công trực tiếp thực tế.

| Đội mở pilot | Khung giờ và múi giờ | Trực chính | Dự phòng | Người nhận và người xác nhận bàn giao |
| --- | --- | --- | --- | --- |
| Chờ chọn | Chờ ghi | Chờ ghi | Chờ ghi | Chờ ghi |

Đo thời gian từ tạo đến xác nhận đội, thời gian từ xác nhận đội đến gán Agent theo từng lượt và số lần chuyển đội. Ghi số phiếu đang chờ và tuổi phiếu ở từng bước. Với A → triage → B, ghi một lần chuyển đội chuyên môn và một lượt quay lại triage. Chỉ đưa Tier vào luật khi làm đổi đội phù hợp hoặc điều kiện chọn Agent. [Quy ước số đo pilot](reports/V%E1%BA%ADn%20h%C3%A0nh%20%C4%91%E1%BB%99i%20h%E1%BB%97%20tr%E1%BB%A3.md) · [Ca bàn giao ADR-016](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/adr/ADR-016-support-team-routing-and-agent-scope.md#ca-kiểm-chứng-quyền-và-bàn-giao) · [OPS-01](phieu-chot-nghiep-vu.html#OPS-01) · [TEAM-02/03/05/06](phieu-chot-nghiep-vu.html#support-team) · [AI-04](phieu-chot-nghiep-vu.html#AI-04) · [AI-08](phieu-chot-nghiep-vu.html#AI-08)

### Thứ tự gỡ các điều kiện còn mở

1. Chốt `AI-01/03` và `DEC-09` trước khi đặc tả API duyệt và luồng Web. Áp dụng rubric `AI-05` khi thử Impact/Urgency. Chốt `AI-06` trước khi dùng phiếu thật. Dùng tập phát triển chọn mô hình và ngưỡng theo `AI-07`, rồi khóa tập, model, tiền xử lý, ngưỡng và cách đo trước khi mở test/challenge. [Phiếu chốt AI](phieu-chot-nghiep-vu.html#ai) · [Kế hoạch thực nghiệm](chuan-hoa-tai-lieu-ai-service.md#tl05--thực-nghiệm-và-tiêu-chí-nghiệm-thu)
2. Ghép thử Backend–Web cùng API baseline. Chốt `DEC-06/07` cho phần vận hành đính kèm còn mở và chọn cấu hình storage thực tế cần nghiệm thu. Ghi điều kiện khôi phục khi thay schema hoặc storage. [Đối chiếu API](https://github.com/supportflow-ai/ai-it-service-desk-web/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/architecture/api-baseline.md) · [Kế hoạch R2](../../infra/r2-storage-plan.md)
3. Ghim ứng viên, kiểm ba nhóm Identity, Ticketing và AI trên staging, rồi ghi người ký và ngày vào `DEC-08`. Giữ mốc `AI-09` cho consumer Knowledge trong hồ sơ riêng. [MVP](../../project/mvp.md#ghi-nhận-nghiệm-thu)

Các phát hiện kiểm toán và công việc sửa mã tiếp tục được theo dõi qua [sổ phát hiện](_findings-ledger.md) và [lộ trình kỹ thuật](05-upgrade-roadmap.md).
