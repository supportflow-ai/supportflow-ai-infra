# Smoke HTTP cho quyết định AI ở mức infra

Chỉ dùng trên máy thử riêng có PostgreSQL và API qua loopback. Không mở tunnel tới hệ thống thật. Xác minh ID máy, DB và tài khoản dùng một lần trước khi chạy. Dùng role PostgreSQL chỉ đọc qua PGUSER và PGPASSFILE. Xóa mọi biến PGHOSTADDR, PGSERVICE và cấu hình proxy chuyển tiếp. Cấp JWT Agent qua P0_AGENT_JWT, không lưu trong fixture.

Theo runbook postgresql-role-provisioning.md của backend, cấp migrator và app trước migrate, lockdown sau migrate, seed-roles một lần rồi bootstrap-admin trên DB trống. Xác minh danh tính Admin, check-production và check_admin_count.sh. Không dùng seed-demo. Đăng ký Requester và kỹ thuật viên, Admin cấp Agent và thêm vào nhóm, đăng nhập lại, kiểm quyền rồi phân công. Tạo ba phiếu riêng chưa có bình luận với ba phân tích thành công, có đề xuất và chưa duyệt. Accept bắt buộc có hai gợi ý Impact và Urgency hợp lệ. Chỉ có Category sẽ trả 409. Chọn dữ liệu để cả Accept và Override đều tạo thay đổi thực. Override dùng High/High và mã danh mục từ fixture.

Chạy từ gốc Infra với Python 3 và psql. Đặt tệp JSON ngoài repo, thay giá trị minh họa bằng ID UUID thật.

```json
{
  "database": "p0_test_run01",
  "dbPort": 5432,
  "apiPort": 8080,
  "agentId": "<agent>",
  "cases": {
    "Accept": {"ticketId": "<t1>", "analysisId": "<a1>", "revision": 101},
    "Reject": {"ticketId": "<t2>", "analysisId": "<a2>", "revision": 102},
    "Override": {"ticketId": "<t3>", "analysisId": "<a3>", "revision": 103, "categoryId": "NET"}
  }
}
```

`python scripts/p0_smoke.py --fixtures /tmp/p0-private/fixture.json` gửi mỗi quyết định hai lần, kiểm trạng thái phân tích, người duyệt, revision và số bình luận sau từng lần. Nếu lỗi giữa chừng, kiểm tra DB trước khi chuẩn bị fixture mới. Kết quả này không bao gồm smoke Web, kiểm chứng danh tính máy hoặc phê duyệt candidate.
