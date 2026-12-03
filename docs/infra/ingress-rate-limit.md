# Thử nghiệm T-04 cho gateway NGINX

T-04 dùng hai vùng bộ nhớ dùng chung giữa các worker NGINX. Khóa là địa chỉ kết nối tới gateway. POST đăng ký, đăng nhập, quên mật khẩu, đặt lại mật khẩu và revoke cùng dùng ngân sách auth. POST refresh dùng ngân sách riêng. Các phương thức và route khác nằm ngoài phạm vi hai ngân sách này. Quota theo email hiện nằm riêng trên từng API. Lockout, quota email và quota IP của Backend tiếp tục hoạt động.

## Chạy QA cách ly

Chuẩn bị image `nginx:1.27-alpine` trong Docker context local. Từ gốc repo chạy:

```sh
python tests/smoke/ingress_rate_limit_test.py --context desktop-linux
```

Smoke tạo project Docker có tên duy nhất, hai upstream giả lập, hai nguồn IP và gateway dùng chính `nginx/conf.d/default.conf`. Các network là nội bộ. CI chạy smoke với profile QA rồi gỡ profile và kiểm tra gateway chuyển request tới upstream như cũ. Profile QA cho mỗi zone `1r/m`, auth burst 1, refresh burst 2 và `Retry-After: 60`. NGINX từ chối request vượt burst ngay. Các giá trị trên chỉ dùng để tạo ranh giới dễ quan sát trong test.

## Duyệt ngưỡng và rollout

1. Infra và Backend Identity duyệt riêng tốc độ auth và refresh, burst, thời gian chờ và kích cỡ zone theo tải đo. Dùng `Retry-After` bảo thủ theo tốc độ phục hồi ngân sách. Một IP dùng chung NAT chịu cùng ngân sách, kể cả khi người dùng khác tài khoản. Đo tỷ lệ 429 ở đăng nhập hợp lệ và phân bố theo nhóm NAT. Roadmap T-04 dùng mốc xem xét lại khi tỷ lệ vượt 1%.
2. Xác định IP kết nối mà gateway nhận ở đích triển khai. Khi có thêm CDN hoặc proxy phía trước, nghiệm thu lại cách xác định IP trước khi kích hoạt. Hai API sau cùng một gateway dùng chung quota IP. Nhiều gateway độc lập có ngân sách riêng và cần quyết định kiến trúc.
3. Sau phê duyệt, đóng gói riêng cấu hình `http`, `api` và `server` theo layout QA rồi mount cả ba vào `/etc/nginx/rate-limit/` qua một cấu hình triển khai có phiên bản. Release Compose hiện tại không nạp profile QA. Chạy `nginx -t` với đúng mount. Kiểm hai API, hai IP, NAT, body 429 và `Retry-After` trên cấu hình được duyệt.
4. Theo dõi 429 ở ingress và Backend riêng. Gateway giữ nguyên body và `Retry-After` do upstream gửi. Nếu cần quay lại, gỡ mount của profile limit đồng thời, kiểm `nginx -t` và tạo lại gateway từ cấu hình trước. Quota Backend và cấu hình trusted proxy của Infra #22 tiếp tục có hiệu lực.

Đối chiếu [tiêu chí T-04 trong roadmap](../audit/2026-11-21/05-upgrade-roadmap.md#t-04--đo-trusted-proxy-và-rate-limit-hai-replica).
