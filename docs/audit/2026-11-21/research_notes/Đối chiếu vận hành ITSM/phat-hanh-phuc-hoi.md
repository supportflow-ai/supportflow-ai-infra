# Phát hành và phục hồi

## Nâng cấp và phục hồi dữ liệu

### Kết luận

GitLab Self-Managed có điểm dừng khi nâng cấp và yêu cầu migration nền kết thúc trước khi sang mốc sau. Zammad đưa database và tệp đính kèm lưu trên filesystem vào phạm vi backup.

### Bằng chứng

- GitLab công bố đường nâng cấp, điểm dừng theo phiên bản và điều kiện migration. Tài liệu chuẩn bị còn yêu cầu diễn tập backup/restore và kiểm chức năng sau nâng cấp. [Đường nâng cấp](https://docs.gitlab.com/update/upgrade_paths/) · [Kiểm tra trước khi nâng cấp](https://docs.gitlab.com/update/plan_your_upgrade/)
- Zammad mô tả phạm vi backup của database và tệp filesystem, cũng như quy trình restore riêng cho Docker Compose. GitLab khuyến nghị đích cài sạch cùng phiên bản khi phục hồi sang staging, đồng thời yêu cầu đúng phiên bản và loại bản cài. Hai cơ chế thuộc các sản phẩm và kiểu cài tương ứng. [Phạm vi backup Zammad](https://docs.zammad.org/en/latest/appendix/backup-and-restore/configuration.html) · [Restore Zammad trên Docker](https://docs.zammad.org/en/latest/appendix/backup-and-restore/docker-compose.html) · [Restore GitLab](https://docs.gitlab.com/administration/backup_restore/restore_gitlab/)
- PostgreSQL phân biệt quyền dữ liệu được cấp cho role và khả năng thay đổi định nghĩa gắn với quyền sở hữu. Đây là cơ chế nền để tách tài khoản ứng dụng và migration. [PostgreSQL 17 về quyền](https://www.postgresql.org/docs/17/ddl-priv.html)

### Áp dụng cho SupportFlow

- Khi nâng qua B1-PR3, ghi một điểm dừng riêng sau khi dừng các writer cũ. Xác nhận backfill và đếm 0 phiếu chưa kết thúc thiếu đội trước khi mở phạm vi mới. Dựng thử một tập phiếu cũ có và thiếu nhóm, đối chiếu API/queue với scope sau nâng cấp. Điều kiện này theo runbook nội bộ đã có. [Runbook B1-PR3](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/runbooks/backend-hardening-verification.md#nhóm-hỗ-trợ-adr-016-b1)
- Xác nhận role hiệu lực riêng cho migration và API/Worker, kiểm skeleton trên staging bằng tài khoản ứng dụng có thể chạy luồng nghiệp vụ nhưng bị từ chối thay đổi schema. Đây là đề xuất cho cấu hình ứng viên và giải quyết giới hạn Compose dùng chung role.
- Tạo một ID điểm phục hồi chung cho dump PostgreSQL và bộ object tương ứng. Diễn tập trên DB và bucket cách ly, đối soát metadata, object, một tập ca tải xuống và RPO/RTO. Ở mốc R2, ghi xử lý metadata của object MinIO cũ theo chính sách đã duyệt và ghi rõ mốc mà đổi digest riêng lẻ không thể phục hồi. Zammad không cung cấp quy trình MinIO/R2 cho SupportFlow.

## Artifact và tài liệu phát hành

### Kết luận

Digest, nguồn build, kiểm chứng ứng viên, phê duyệt triển khai và bản tài liệu đã công bố trả lời các câu hỏi khác nhau. Mỗi điều kiện cần dấu vết riêng.

### Bằng chứng

- Docker cho phép kéo đúng bản theo digest. GitHub có chứng thực nguồn build gắn container image với digest. GitLab hỗ trợ phê duyệt theo môi trường được bảo vệ ở các gói nêu trong tài liệu. [Docker pull](https://docs.docker.com/reference/cli/docker/image/pull/) · [GitHub build provenance](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations) · [GitLab deployment approvals](https://docs.gitlab.com/ci/environments/deployment_approvals/)
- GitLab tách tài liệu theo phiên bản và yêu cầu xác nhận thay đổi xuất hiện ở đúng bản đã công bố khi backport. [GitLab về tài liệu theo phiên bản](https://docs.gitlab.com/development/documentation/backporting/)

### Áp dụng cho SupportFlow

- Dùng một manifest và biên bản theo cùng ID ứng viên. Ghi năm digest, SHA của từng kho, migration, hash OpenAPI phân loại AI v1, hash HTTP Backend/snapshot Web, model/dataset/guideline và ca nghiệm thu. `--contract` nhận OpenAPI **phân loại AI v1 từ SHA Backend ứng viên** do trường đích là `aiContractSha256`. Đối soát với lock AI riêng với cặp JSON Backend/Web. Digest khóa artifact, kết quả staging và chữ ký xác thực việc nghiệm thu.
- Ghi riêng CI build/test, phát hành GHCR theo yêu cầu và nghiệm thu staging. Đặt smoke tạo phiếu vào đích thử dành riêng. Giữ thay đổi cấu hình hoặc công bố ngoài phạm vi khảo sát.
- Trang hiện hành ghi mốc mã đã đọc, quyết định áp dụng và nguồn chính. Giữ các bản chụp Sprint/CI, bổ sung đường tới bản mới. Kiểm tệp, anchor và quyền đọc trên `main` bằng tài khoản dùng thật, lưu commit của bản công bố. Giữ trạng thái chưa xác minh với liên kết trả 404 qua connector.
