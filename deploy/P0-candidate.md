# P0.2 · Xác minh ứng viên ở chế độ khóa triển khai

Các workflow release tổng quát cho Backend/Production vẫn không gửi SSM, đổi alias hay gọi hook Vercel; giữ khóa cho các luồng đó đến khi hoàn tất bằng chứng P0. Ngoại lệ hẹp là `staging-ai-runtime-deploy.yml`: chỉ triển khai AI Runtime Staging theo digest đã xác minh, không promote Backend hoặc Production và có smoke/ACK riêng.

- Chạy cục bộ từ gốc Infra bằng `python -m unittest discover -s tests/unit -p test_candidate.py`.
- Khi có bản nền A, mỗi đích phải có `runtime[target].comment_replay` trong smoke candidate. Tạo bình luận trên B, quay lui về A rồi lên lại B, gửi cùng tài khoản, ticket, nội dung và UUID trong `Idempotency-Key` cả ba lần. Ghi ba ID phản hồi theo thứ tự vào `ids`, tham chiếu log vào `trace` và đối chiếu DB trên ticket thử riêng. `comment_count` và `receipt_count` phải cùng bằng 1, `receipt_comment_id` phải khớp cả ba ID. Nếu A bỏ qua khóa, chặn cặp này cho đến khi có bản nền tương thích. Không xóa bảng receipt để quay lui.
- Luồng staging xác minh Infra CI trên push đúng SHA. Web chuyển `web_source` qua release-handoff. Token SOURCE_REPO_READ_TOKEN cần quyền đọc Actions và Contents trên nguồn. Khi thiếu Web handoff, đọc đúng một lần releases/staging/current.json từ S3, ghim phiên bản và xác minh hash biên bản trước khi lấy lại cặp Web. Thiếu current thì khởi tạo qua Web handoff.
- Luồng candidate tổng quát cho Backend/Production vẫn yêu cầu máy Linux cô lập có nhãn supportflow-isolated và fixture theo từng đích. Không đặt ISOLATED_SMOKE_READY=true khi chưa có daemon riêng, giới hạn mạng, Docker ID và fixtures được xác minh. Staging AI-only không dùng runner này: nó xác minh CI provenance và chạy smoke trực tiếp trên Staging EC2 qua SSM.
- Trường candidate là JSON có repo, ref (refs/heads/staging), sha (40 hex), run_id và attempt dạng số, release_id dạng stg-<run_id>-<attempt>, artifact và smoke mỗi mục gồm id số và hash SHA-256 hex của ZIP. bundles ánh xạ staging, production, ai-runtime và staging-ai-runtime sang hash tệp tar.gz. Push main đọc biến PRODUCTION_CANDIDATE. Không điền secret. Thiếu định danh, mất artifact hoặc sai run thì cần tạo lại và duyệt ứng viên mới.
- `promote-existing` Backend vẫn bị khóa: chưa có job cấp smoke mức candidate và biên bản staging thật. Trước khi mở luồng này cần xác minh người phát hành bằng chứng, ma trận A/B, CDN, Vercel, AI và trạng thái dưới khóa trên host. Job kiểm tra không cấp quyền thay đổi dịch vụ.

## Tách phạm vi Staging AI khỏi Production

- `staging-ai-runtime` là project release độc lập, dùng `deploy/compose.ai-staging-ec2.yml`, network `supportflow-staging-ai-network` và env host `deploy/.env.staging-ai-runtime`. Không dùng token Production hoặc network AI dùng chung.
- Release Host chỉ tạo network Staging nếu network chưa tồn tại; nếu network đã tồn tại nhưng không phải Internal thì dừng. Trước khi commit, chạy `scripts/smoke_staging_ai_runtime.py` trên đúng container/image để xác nhận Rule, ML, Embedding, auth và readiness. Khi rollback về bản A, chạy lại smoke trên A.
- Backend Staging chỉ được triển khai khi Runtime Staging riêng đã healthy, đúng digest và chỉ nối `supportflow-staging-ai-network`. `deploy/example.env` bật `AI_ENABLED=true`, `KNOWLEDGE_INDEX_ENABLED=true` và ghim `AI_RUNTIME_NETWORK_NAME=supportflow-staging-ai-network`. Production compose/network/credentials không thay đổi.
- Đây là tách biệt phạm vi triển khai, không phải bỏ kiểm soát phát hành. Workflow AI-only có SSM + ACK riêng; nó không mở khóa Backend. Backend Staging cần rollout/ACK riêng, xác minh API/Worker, migration, token, network và rollback trước khi chuyển lưu lượng. Không chạy thủ công để vượt khóa P0.

## Biên bản staging trong S3

Cấp OIDC STAGING_RECEIPT_READER_ROLE chỉ có GetObject và GetObjectVersion trên releases/staging/current.json và releases/staging/receipts/*.json trong RELEASE_BUCKET có versioning, chủ sở hữu RELEASE_ACCOUNT_ID, vùng ap-southeast-2. Chỉ tiến trình tin cậy sau khi hoàn tất staging được ghi current. Chưa có tiến trình ghi trong nhánh này.

- current.json gồm project=staging, state=committed, release_id và receipt gồm version và hash. Đọc releases/staging/receipts/<hash>.json đúng version và xác minh SHA-256 trước khi giải mã.
- Biên bản gồm project=staging, state=committed, level=candidate, conclusion=success, logs, source (các trường candidate trừ staging), web (web_source) và runtime (images, web_sha, deployment_id).
- Candidate production bắt buộc có staging gồm pointer_version, receipt_version và hash. Trước và sau duyệt, current phải khớp cả ba giá trị và biên bản phải khớp nguồn, Web và runtime staging trong smoke. Nếu thay đổi, duyệt lại từ đầu.

## Kiểm tra gói và host

Trong smoke, runtime từng đích cần ai_probes theo A và B có digest AI, trace và mã HTTP authorized, wrong, missing. Nếu A từ chối token của đích thì AI phải tắt ở cả hai cấu hình của đích này trong đợt chuyển. Không bật lại trước khi có bản dự phòng tương thích. Đầu vào candidate cần thêm gateway và baseline từng đích theo scripts/verify_candidate.py. Chỉ biên bản đủ ma trận, nguồn và runtime mới qua bước kiểm tra. Production còn cần staging_deployment_id đã duyệt. ID này có thể khác ID cô lập với cùng SHA. Đối chiếu ID thực, trạng thái Ready và alias trước và sau đổi.

CI tạo bốn gói bằng scripts/release_bundle.py từ checkout sạch. Tệp scripts/release_transport.py hỗ trợ put-object với If-None-Match và tải thử để kiểm hash. Cần AWS CLI, bucket riêng, RELEASE_ACCOUNT_ID, RELEASE_BUCKET và quyền theo prefix. Không dùng bucket ticket. Cài trước bootstrap cùng release_bundle.py đã duyệt ở đường dẫn chỉ đọc. Không chạy script từ gói trước khi xác minh. Workflow `staging-ai-runtime-deploy.yml` publish bundle `staging-ai-runtime` vào prefix riêng và dùng SSM; các project Backend/Production tổng quát vẫn chưa được nối vào luồng deploy.

Trên host Linux, cây /opt/supportflow-ai-infra/.deploy-state/<project> chỉ root được đọc. current.json tham chiếu releases/<id>/<sha256> gồm payload, cấu hình được lưu riêng với quyền 0600 và checksum. Không tải protected.env hoặc env.sha lên artifact. Cần khóa chung rồi khóa project. pending.json còn tồn tại buộc dừng để đối soát container, DB, Web và AI. Không xóa trạng thái hay chạy ngược migration. Nếu thiếu current và có dấu vết cũ, nhập lại từ bản đã xác minh trong bảo trì.

Hai entrypoint đòi RELEASE_ARCHIVE và RELEASE_APPROVAL. Biên bản cục bộ tin cậy phải gắn repo, workflow, project, run_id, run_attempt, release_id, sha256, infra_sha, config_sha256, baseline, first_install, schema_compatible và nginx_sha256, previous_web, web (id, sha, state READY) cho backend. Hash nginx -T lấy trên máy thử đã duyệt sau chuẩn hóa các dòng pool theo release_gateway.py. Giới hạn quyền đọc biên bản. ACK phải khớp toàn bộ ready.json gồm nonce và result bằng success. Thiếu ACK phải phục hồi. `staging-ai-runtime-deploy.yml` chạy ACK độc lập cho AI Runtime Staging. Backend Staging và Production chưa có đường ACK/deploy tổng quát ở workflow này. Cấm tự tạo ACK hoặc bật triển khai ngoài workflow.

## Bằng chứng thử cục bộ

- Chạy python -m unittest discover -s tests/unit -v từ gốc Infra. Nhóm transaction dùng filesystem thật, thay Docker, NGINX và đồng hồ bằng đối tượng thử. Test bundle chạy Compose config trên tệp mẫu.
- Chạy tests/smoke/release_locks.py trong container Linux dùng một lần với PYTHONPATH trỏ gốc Infra, không gắn socket Docker. Chỉ phép thử này giữ flock thật trong tiến trình cạnh tranh.
- Workflow ci.yml chạy gateway_availability.sh trên đúng image NGINX, mạng none, TLS tự ký với fixture loopback. Không dùng tùy chọn bỏ kiểm chứng chứng thư của fixture bên ngoài container thử. release-origin.conf cần CA thử, gateway nội bộ và hai bản Web, DNS staging.test và production.test, chặn egress.
- release_assets.verify đối chiếu preview và từng tài nguyên với bản prebuilt đã xác minh. Truyền origin CDN, preview, Web từ cấu hình tin cậy độc lập. Cần chạy bằng reader HTTPS thật trước duyệt và trước đổi alias. Chưa cấp CDN hoặc job dọn tài nguyên. Hàm deletable chỉ đánh giá điều kiện thời gian, không xóa tệp.
- release_decision.deliver chỉ dùng từ tiến trình ràng buộc với lượt thử đã xác thực. Workflow reconcile-release chỉ bật đối soát máy thử khi cấu hình riêng. Không có quyền đổi alias thật. Không gỡ khóa phát hành chỉ vì unit test đạt.

## Diễn tập rollback không dùng đích vận hành

Từ gốc Infra chạy python tests/smoke/rollback_lab.py THU_MUC_MOI ID_DAEMON_DA_XAC_MINH trên Docker Desktop thử. Dùng thư mục cha riêng, có lib chứa pg8000==1.31.5 và phụ thuộc Python thuần. Chuẩn bị trước bốn image theo digest trong IMAGES. Xác nhận daemon thử, không dùng Docker context từ xa. Script không tải image, không publish cổng, tạo project ngẫu nhiên trên mạng internal riêng và chỉ dừng project vừa tạo. PostgreSQL dùng tmpfs và xác thực trust trong mạng dùng một lần. Không dùng dữ liệu hay token thật.

Bài này kiểm thay container, digest, biến SETTING, upstream và đối chiếu ID lưu PostgreSQL. Chỉ dùng rolling_change, roll và kiểm tra định danh dịch vụ của host. Pool NGINX, HTTP, dữ liệu, log Worker và sự kiện mất ACK là fixture. Cần chạy thêm ma trận release đầy đủ trên daemon chuyên dụng.

## Đối soát máy thử

reconcile-release.yml kiểm thử khi workflow kết thúc, chạy theo lịch và chạy tay trên nhánh mặc định. Job có tác động chỉ dành cho runner isolated-test với ISOLATED_RECONCILE_READY=true. Giữ tắt khi chưa cấp máy. Cần cài sẵn bản đã kiểm của reconcile_pending.py cùng release_decision.py, release_bundle.py và release_gateway.py trong /opt/supportflow-test/bin, marker /etc/supportflow/isolated-test và adapter preview-control chỉ thao tác đích thử. Không tải script từ artifact.

Adapter nhận --isolated-only, hành động, project và mảng JSON qua stdin. verify-host kiểm tra runtime so với pointer, read-alias trả web, owner và version, compare-exchange chỉ đổi nếu dữ liệu quan sát chưa thay đổi, smoke kiểm đích mong đợi hoặc đóng ingress khi giá trị null. Các thao tác ngoài read-alias trả JSON true khi thành công. Không có thao tác ghi có điều kiện thì phải dừng. Phiên bản này chưa cung cấp adapter cloud. Nếu trạng thái AI dùng chung chưa rõ, tiếp tục đối soát riêng bằng tay.
