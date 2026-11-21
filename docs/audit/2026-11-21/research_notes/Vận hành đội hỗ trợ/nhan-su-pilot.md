# Nhân sự pilot và bàn giao ca trực

## Ba đội vận hành công bố giờ trực, người dự phòng và vai trò nhận bàn giao như thế nào?

### Takeaway

University of Pennsylvania công bố giờ tiếp nhận thường và kênh khẩn cấp ngoài giờ. UW–Madison DoIT quy định người theo dõi phiếu đến khi bên nhận xác nhận. GitLab Support công bố cách đổi ca, chuyển việc dở và báo lên cấp dự phòng riêng cho hỗ trợ khẩn cấp.

### Cited Findings

- **University of Pennsylvania, ISC Client Care.** Đầu mối dành cho nhân viên IT hoạt động từ 08:00 đến 18:00 thứ Hai đến thứ Sáu. Yêu cầu gửi sau giờ, cuối tuần hay ngày nghỉ được xử lý vào đầu ngày làm việc kế tiếp. Tình huống khẩn cấp có kênh điện thoại dẫn đến nhân viên ISC trực. Trang công khai quy định theo tuyến vào, chưa công bố lịch của từng đội sau tuyến đầu. [ISC Client Care · Hours of operation và After hours](https://isc.upenn.edu/isc-client-care-resources-it-staff)
- **UW–Madison DoIT, Incident Management.** Help Desk tiếp nhận vấn đề của người dùng. Systems and Network Control Center (SNCC) Level 1 nhận cả sự cố dịch vụ, máy chủ do Help Desk báo hoặc do giám sát phát hiện. Khi chuyển sự cố P1, bên gửi phải liên hệ hai chiều với bên chuyên môn. SNCC vẫn sở hữu hồ sơ và theo dõi, còn kỹ thuật viên chịu trách nhiệm xử lý. Với P2–P4 gửi đến Level 3 theo tài liệu phản ứng, Help Desk hoặc SNCC kiểm tra bên nhận đã chấp nhận và liên hệ quản lý hàng đợi nếu phiếu vẫn chưa được nhận. [DoIT Operational Framework · mục 4.5–4.6](https://kb.wisc.edu/itsm/11040)
- **GitLab Support, lịch ứng cứu khẩn cho khách Priority Support.** PagerDuty lưu lịch, thứ tự trực và chính sách leo thang. Khi đổi ca, kỹ sư cần được người thay xác nhận, cập nhật lịch và báo quản lý nếu thiếu người phủ ca. GitLab khuyến nghị kỹ sư mới quan sát một ca và nhờ onboarding buddy dự phòng trong tuần trực đầu. Cảnh báo chưa được xác nhận sau 10 phút sẽ báo quản lý trực. Sau thêm 5 phút, hệ thống báo cấp quản lý cao hơn. Người hết ca chủ động chuyển ca đang xử lý, việc đã thử, kết quả và bước tiếp cho kỹ sư ca sau. Các mốc này thuộc kênh khẩn cấp đã công bố của GitLab. [GitLab Support On-Call Guide · Schedule, Swapping on-call duty và Ending your on-call shift](https://handbook.gitlab.com/handbook/support/on-call/)

### Inferences

- **Mẫu dòng lịch pilot.** Điền `đội được kích hoạt | khung giờ và múi giờ | người trực chính | người dự phòng đã xác nhận | người có quyền xác nhận bàn giao | kênh liên hệ | điều kiện báo điều phối`. Ghi riêng ca theo dõi `MANUAL_TRIAGE` và ca của đội chuyên môn. Vai trò trực chính quản lý hàng chờ của ca. Người xác nhận nhận trách nhiệm bàn giao. Agent được giao xử lý một phiếu cụ thể. Một người có thể kiêm vai trò nếu có quyền phù hợp và thực sự trực.
- **Đổi ca.** Người giao ghi mã phiếu, tác động, việc đã làm, căn cứ chuyển, bước kế tiếp và cam kết cập nhật người dùng. Người nhận của ca hoặc đội đích xác nhận. Hết ca mà chưa có xác nhận thì người điều phối dùng lịch để gọi dự phòng, rồi báo Lead hoặc Admin có thẩm quyền nếu tiếp tục thiếu người. Ngưỡng gọi xác định theo mức khẩn và giờ đã công bố của pilot.
- **Giữ đúng hai trạng thái chờ đã chốt.** Chưa xác nhận được đội thì người trực triage tiếp tục theo dõi ở `MANUAL_TRIAGE`. Đội đã nhận mà thiếu Agent thì giữ phiếu trong hàng đợi của đội và đầu mối đội chịu trách nhiệm theo dõi. Với ca khẩn cần liên hệ hai chiều, lấy xác nhận của người nhận và lưu dấu vết cùng bàn giao.

### Gaps

- Các nguồn công bố quy trình và giờ của từng tổ chức. Chưa có dữ liệu về người trực và người dự phòng thực tế của SupportFlow, lưu lượng theo giờ hay khả năng duy trì ca khẩn. Mẫu lịch, ngưỡng gọi dự phòng và cam kết giờ hỗ trợ vẫn cần xác nhận nội bộ. Đối chiếu tài liệu công khai ngày 21/11/2026.
