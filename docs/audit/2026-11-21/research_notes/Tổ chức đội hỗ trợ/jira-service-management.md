# Jira Service Management Cloud

## Hàng đợi, loại yêu cầu, đội và người phụ trách

### Takeaway

Jira Service Management Cloud dùng hàng đợi để hiển thị các phiếu khớp bộ lọc. Cấu hình đội, người phụ trách và quyền đọc nằm ở các cơ chế riêng. SupportFlow có thể giữ một cửa tiếp nhận, đồng thời ghi rõ đội chịu trách nhiệm và Agent xử lý trên phiếu.

### Cited Findings

- Hàng đợi trong service space hiển thị các work item thỏa tiêu chí như Request Type, trạng thái, Assignee hoặc SLA. Quản trị viên có thể dùng JQL, ví dụ lọc riêng các yêu cầu cấp Wi-Fi khách. Đây là cơ chế tổ chức màn hình để Agent phân loại và phân công. [What are queues?](https://support.atlassian.com/jira-service-management-cloud/docs/what-are-queues/) · [Make queues for your team](https://support.atlassian.com/jira-service-management-cloud/docs/make-queues-for-your-team/).
- Request Type phân loại yêu cầu ở cổng tiếp nhận và xác định biểu mẫu phù hợp. Một work type có thể làm nền cho nhiều Request Type. Vì thế loại yêu cầu ở cổng và Category chuyên môn của SupportFlow chỉ tương đồng một phần. [About requests and work items](https://support.atlassian.com/jira-service-management-cloud/docs/what-are-issues-and-requests/) · [What are request types?](https://support.atlassian.com/jira-service-management-cloud/docs/what-are-request-types-in-a-service-project/).
- Jira Cloud cho phép thêm trường Atlassian Team vào work item, dùng trường đó để liên kết phiếu với một đội, lọc và kích hoạt automation. Tài liệu mô tả thiết lập cho cả company-managed và team-managed. Workforce Management kết nối Atlassian Teams vào từng service space và yêu cầu thành viên đủ quyền Agent trong space. [Teams in Jira projects](https://support.atlassian.com/platform-experiences/docs/using-atlassian-teams-in-jira-projects/) · [Set up Workforce Management](https://support.atlassian.com/jira-service-management-cloud/docs/set-up-workforce-management-in-jira-service-management/).
- Customer Organization gom người gửi yêu cầu và phục vụ chia sẻ yêu cầu theo cấu hình. Quyền Agent và cấu hình của quản trị viên dựa vào app role, space role và các quyền tương ứng. Khi bật work item security scheme, mức bảo mật có thể cấp quyền theo nhóm, space role, người phụ trách hiện tại hoặc trường Group picker. [Customers and organizations](https://support.atlassian.com/jira-service-management-cloud/docs/what-are-customers-and-organizations-in-your-service-project/) · [Space roles](https://support.atlassian.com/jira-service-management-cloud/docs/what-users-and-roles-are-there-in-jira-service-management/) · [Work item security levels](https://support.atlassian.com/jira-cloud-administration/docs/grant-users-access-to-security-levels-in-a-work-item-security-scheme/).

### Inferences

- Có căn cứ để tách bốn trục trong SupportFlow. Department mô tả nơi làm việc của người gửi. SupportTeam chịu trách nhiệm xử lý. Assignee là cá nhân. Queue là góc nhìn hoặc cơ chế nhận việc.
- SupportFlow dùng `MANUAL_TRIAGE` là SupportTeam đặc biệt ở tầng nghiệp vụ. Một màn hình lọc việc chờ trong JSM chỉ tương đồng ở cách vận hành của người dùng. Khi tham khảo JSM, ưu tiên làm rõ quyền của người trực triage và người nhận phiếu mới.
- Nhãn đội trên phiếu và quyền xem nội dung nhạy cảm cần được mô tả bằng các quy tắc độc lập. Khi chuyển đội trong SupportFlow, cần quyết định riêng cách xử lý Assignee cũ. Trong Jira, security scheme có thể tham chiếu trực tiếp Assignee hoặc Group picker, nên độ nhạy của liên hệ quyền này phụ thuộc cấu hình.

### Gaps

- Bằng chứng trên xác nhận khả năng cấu hình trong Cloud. Số lượng đội, cách gom chuyên môn và quyền cụ thể phụ thuộc môi trường triển khai. Chưa thấy căn cứ cho việc chuẩn hoá đúng sáu đội.
- Tài liệu Jira Team xác nhận liên kết, lọc và automation. Dựa vào tài liệu phân quyền riêng khi mô tả khả năng xem phiếu, tránh suy quyền từ trường Team hoặc điều kiện hiển thị queue.

## Định tuyến, xác nhận và ngoại lệ

### Takeaway

Workforce Management lộ rõ hai bước chọn đội và chọn người. Có chế độ thủ công, đội mặc định và gán theo Rovo. JSM còn có luồng AI gợi ý đổi Request Type để Agent xem, sửa và bấm áp dụng.

### Cited Findings

- Workforce Management được cấu hình theo service space. Ở bước chọn đội, có thể gán thủ công, gán một đội mặc định, hoặc gán bằng Rovo theo mô tả việc đội phụ trách hoặc theo chủ sở hữu của giá trị trường hoặc dịch vụ. Khi Rovo thiếu tự tin, có thể cấu hình đội mặc định. Một số khả năng Workforce như dịch vụ, dung lượng và lịch trực yêu cầu Premium hoặc Enterprise theo tài liệu thiết lập. Phạm vi gói này dành cho khả năng trong Workforce Management. [Set up Workforce Management in Jira Service Management](https://support.atlassian.com/jira-service-management-cloud/docs/set-up-workforce-management-in-jira-service-management/).
- Khi đã có đội, Workforce Management lọc ứng viên theo điều kiện như thành viên, lịch và trạng thái sẵn sàng, với yếu tố có thể cấu hình. Nếu không có người đủ điều kiện, phiếu vẫn chưa gán cá nhân. Tắt auto-assign thì người điều phối tự chọn trong trường Assignee, với danh sách đề xuất nếu đã bật Workforce. Người có quyền có thể ghi đè phân công. [Route work to the right agent](https://support.atlassian.com/jira-service-management-cloud/docs/route-work-to-the-right-agent-in-workforce-management/).
- Automation chuẩn có thể gán cá nhân từ danh sách, role, group hoặc gán người mặc định. Jira tách quyền `Assign work items` của người thao tác và `Assignable user` của người có thể nhận phiếu. [Jira automation actions](https://support.atlassian.com/cloud-automation/docs/jira-automation-actions/) · [Work item permissions](https://support.atlassian.com/jira-cloud-administration/docs/work-item-permissions/).
- Với AI triage của khách hàng đã bật Atlassian Intelligence, Agent chọn phiếu trong queue, yêu cầu gợi ý Request Type, duyệt hoặc sửa, rồi bấm Apply. Đây là luồng thay đổi loại yêu cầu. Workforce Management có luồng tự gán khác. [AI triage for request types](https://support.atlassian.com/jira-service-management-cloud/docs/update-the-request-types-of-issues-using-atlassian-intelligence/) · [Workforce team assignment](https://support.atlassian.com/jira-service-management-cloud/docs/set-up-workforce-management-in-jira-service-management/).

### Inferences

- G1 của SupportFlow có thể chọn đội đích bằng Category, yêu cầu Lead hoặc Admin có thẩm quyền xác nhận rồi gán cá nhân đủ điều kiện trong đội nhận. Tham chiếu JSM cho thấy cơ chế gợi ý, điều phối thủ công và gán tự động có thể trở thành các khả năng riêng. Việc duyệt tay trong pilot phù hợp khi ACL đổi theo nhóm.
- Tách ngoại lệ ở hai tầng. Thiếu dữ kiện chọn đội thì ở `MANUAL_TRIAGE`. Đội đã được xác nhận nhưng chưa có Agent phù hợp thì giữ quyền sở hữu của đội, để trống Assignee và hiển thị phiếu chờ điều phối. Quy tắc cho `SEC` và kiểm tra quyền xem đặt riêng theo chính sách SupportFlow.
- Các chức năng Rovo, lịch trực, cân bằng tải và cấu hình động là tham chiếu về khả năng mở rộng. Phiên bản nghiệm thu hiện tại có thể dùng luật Backend và người xác nhận mà giữ được ranh giới tương tự.

### Gaps

- Các tài liệu không quy định một quy tắc mặc định toàn sản phẩm dành cho ca Category `OTHER`, `SEC` hoặc giao nhau `ACC/ACCESS`. Đây là điều kiện nghiệp vụ do SupportFlow chốt.
- Cơ chế cụ thể khi hai đội cùng phù hợp phụ thuộc cách cấu hình. Nguồn không xác lập rằng JSM ưu tiên “Category × Tier” cho mọi phiếu.

## Tier, độ ưu tiên, chuyển cấp và trường hợp triển khai

### Takeaway

JSM mô tả Priority theo tác động và khẩn cấp. Service tier mô tả độ thiết yếu của dịch vụ. Quy tắc escalation trong on-call xử lý cảnh báo. Ba khái niệm này cần được đọc đúng phạm vi trước khi tham chiếu cho Tier L1–L3 của SupportFlow.

### Cited Findings

- Atlassian mô tả ma trận Impact–Urgency để tính Priority. SLA có mục tiêu thời gian, lịch làm việc, điều kiện áp dụng bằng JQL và mục tiêu theo Priority. [Impact urgency priority matrix](https://support.atlassian.com/jira-service-management-cloud/docs/how-do-i-create-a-matrix-using-impact-and-urgency-values/) · [Set up SLA goals](https://support.atlassian.com/jira-service-management-cloud/docs/set-up-sla-goals/).
- Service tier là thuộc tính của dịch vụ, với các mức phản ánh tác động doanh nghiệp nếu dịch vụ hỏng. Tài liệu mô tả đặt Priority theo service tier là một automation riêng nếu doanh nghiệp cần. [What are service tiers?](https://support.atlassian.com/jira-service-management-cloud/docs/what-are-service-tiers/) · [How services work with incidents](https://support.atlassian.com/jira-service-management-cloud/docs/how-services-work-with-incidents/).
- Team routing rules trong phân hệ Operations áp dụng cho alert. JSM đánh giá từ trên xuống và dùng luật đầu tiên khớp để thông báo lịch trực hoặc chính sách leo thang. Free và Standard có giới hạn về số custom rule theo tài liệu được đối chiếu. Cơ chế này cho tham chiếu về thứ tự luật, với phạm vi riêng cho alert. [What are routing rules?](https://support.atlassian.com/jira-service-management-cloud/docs/what-are-routing-rules/) · [What are escalation policies?](https://support.atlassian.com/jira-service-management-cloud/docs/what-are-escalation-policies).
- Case do Atlassian công bố cho biết Breville đã gom các service desk tự phát về một đầu mối hỗ trợ, rồi phối hợp giữa IT và nhóm phát triển qua Jira Service Management và Jira. Đây là ví dụ triển khai được nhà cung cấp tường thuật. [Breville](https://www.atlassian.com/customers/breville).

### Inferences

- Mô hình phù hợp cho SupportFlow là Category chọn chuyên môn, SupportTeam giữ trách nhiệm, Priority xác định thứ tự xử lý, Tier kỹ thuật chỉ thêm khi nó thực sự thay đổi khả năng hoặc nơi xử lý. Một số lỗi VPN có thể đi cùng Network Support ở nhiều cấp kỹ thuật.
- Bằng chứng Breville phù hợp với một cửa tiếp nhận và nhiều đội xử lý. Cơ cấu Helpdesk, Network, Software, Hardware, Access và Security & Infrastructure vẫn là thiết kế của SupportFlow. Kích hoạt đội theo người trực, ranh giới dữ liệu và điều kiện tiếp nhận.

### Gaps

- Chưa chạy thử trên tenant. Đối chiếu tài liệu JSM Cloud ngày 21/11/2026 và giới hạn gói tại các nguồn được dẫn.
- Case nhà cung cấp chưa đủ để suy tỷ lệ sử dụng, số đội phổ biến hoặc hiệu quả phân luồng kỳ vọng của SupportFlow.
