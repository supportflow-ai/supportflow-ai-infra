# Freshservice và ManageEngine ServiceDesk Plus Cloud

## Nhóm hỗ trợ, phòng ban và hàng đợi

### Takeaway

Cả hai mô hình hóa nhóm nhận việc và cá nhân được giao bằng dữ liệu riêng. Phòng ban người gửi và các chế độ xem phiếu phục vụ mục đích khác với nhóm nhận việc.

### Cited Findings

- Freshservice cho tạo Agent Groups trong workspace theo kỹ năng, dịch vụ, khu vực hoặc múi giờ. Một Agent có thể tham gia nhiều nhóm. Department dùng để nhóm Requester theo công việc hoặc vị trí. Group, Category, Agent và Department là các thuộc tính phiếu riêng. [Agent Groups](https://support.freshservice.com/support/solutions/articles/50000005578-managing-agent-groups) · [Quản lý người dùng](https://support.freshservice.com/support/solutions/articles/233754-user-management) · [Cập nhật phiếu](https://support.freshservice.com/support/solutions/articles/234437-viewing-and-updating-tickets).
- Freshservice cho tạo chế độ xem bằng bộ lọc Agent, Group hoặc trạng thái. Một nhóm có thể nhận phiếu trước khi có Agent cụ thể. Trong bước sau, Agent trong nhóm có thể nhận phiếu hoặc supervisor gán theo phạm vi được cấp. [Ticket views](https://support.freshservice.com/support/solutions/articles/154774-filtering-tickets-using-views) · [Gán Agent trong nhóm](https://support.freshservice.com/support/solutions/articles/157134-auto-assigning-tickets-to-agents-in-a-group-round-robin-).
- Mô hình Request của ManageEngine Cloud tách `group`, `technician`, `department` (phòng ban của Requester, chỉ đọc ở thuộc tính Request), `category`, `subcategory`, `item`, `level` và `priority`. FAQ Cloud cho phép tạo Technician Groups, thêm thành viên và điều chỉnh quyền xem phiếu theo nhóm. [REST API Cloud](https://www.manageengine.com/products/service-desk/sdpod-v3-api/requests/request.html) · [FAQ quản trị Cloud](https://www.manageengine.com/products/service-desk/cloud/faq/admin-management.html).

### Inferences

- **TEAM-01 và TEAM-03.** Sáu đội là danh mục mục tiêu có thể cấu hình. Chọn nhóm hoạt động theo nhân sự, hình thức trực, phạm vi nhận việc và dự phòng. Giữ `DepartmentId`, `SupportTeamId` và `AssignedToId` riêng. Một hàng đợi như “chưa có Agent” có thể là chế độ xem. `MANUAL_TRIAGE` của SupportFlow đang là nhóm mặc định có ý nghĩa quyền và vận hành.
- Quy tắc cho nhóm nhận việc cần mô tả ca cụ thể. Mô hình thị trường không giải quyết giúp SupportFlow ranh giới `ACC` và `ACCESS`, mã hạ tầng hoặc việc tách Security khỏi Infrastructure. Duyệt định nghĩa trong danh mục và ví dụ trước khi kích hoạt luật.

### Gaps

- Những tài liệu đã xem mô tả cấu hình linh hoạt. Chưa có bằng chứng các hãng đặt sẵn sáu đội với các tên của SupportFlow, hoặc dữ liệu về số nhóm được dùng phổ biến ở doanh nghiệp khách hàng.

## Điều phối theo Category, thứ tự luật và đường xử lý ngoại lệ

### Takeaway

Cả hai có bằng chứng cho luồng chọn nhóm bằng quy tắc rồi chọn cá nhân ở bước khác. Freshservice có danh sách Unassigned khi chính sách không chọn được Agent. ManageEngine Cloud minh họa thứ tự luật cụ thể trước luật tổng quát.

### Cited Findings

- Hướng dẫn Workflow Automator của Freshservice dùng sự kiện tạo phiếu, điều kiện `Category` rồi gán Hardware Team, Software Team hoặc Network Team. FAQ Workflow Automator nêu nhiều workflow chạy theo thứ tự cấu hình. Người vận hành có thể giữ tắt tự gán Agent khi chỉ muốn gán nhóm. [Hướng dẫn Workflow Automator](https://support.freshservice.com/support/solutions/articles/232139-create-workflows-using-workflow-automator) · [FAQ Workflow Automator](https://support.freshservice.com/support/solutions/articles/50000014339-frequently-asked-questions-faqs-).
- Freshservice có round-robin theo nhóm. Gán theo Ticket Assignment Policies có thể từ chi tiết phiếu, thao tác hàng loạt hoặc theo sự kiện gán nhóm nếu bật. Khi áp dụng chính sách phù hợp, hệ thống có thể lọc theo lịch/khả dụng, xếp theo tải, kỹ năng hoặc cả hai. Quản trị viên chỉnh thứ tự chính sách và độ ưu tiên tải/kỹ năng. Nếu không có Agent đáp ứng, phiếu nằm trong danh sách Unassigned để Agent/Admin có quyền điều phối lại. Skillsets là tính năng trên Pro và Enterprise với Freddy AI Copilot add-on theo tài liệu hãng. [Gán Agent trong nhóm](https://support.freshservice.com/support/solutions/articles/157134-auto-assigning-tickets-to-agents-in-a-group-round-robin-) · [Thiết lập policy](https://support.freshservice.com/support/solutions/articles/50000011530-optimise-ticket-assignment-based-on-agent-work-schedule-and-load) · [Kết quả khi không tìm được người](https://support.freshservice.com/support/solutions/articles/50000011671-ticket-assignment-with-the-new-policy-framework) · [Phạm vi gói của Skillsets](https://support.freshservice.com/support/solutions/articles/50000012044-configure-skillsets-in-freshservice).
- FAQ ManageEngine Cloud minh họa các luật Hardware + Server và Hardware + Workstation cần đứng trước Hardware tổng quát để tránh xung đột và đưa phiếu đến đúng nhóm. Technician Auto Assign dùng round-robin hoặc tải, tính khả dụng theo lịch, và bó ứng viên theo site hoặc group khi phiếu đã ghi các giá trị đó. Service Request có tùy chọn đợi phê duyệt rồi mới tự gán kỹ thuật viên. [FAQ quản trị Cloud](https://www.manageengine.com/products/service-desk/cloud/faq/admin-management.html).
- FAQ automation Cloud nêu thuật toán Technician Auto Assign dùng chung qua các Technician Groups và việc bật theo từng template incident/service không được hỗ trợ ở cách mô tả này. Bảng gói Cloud quốc tế liệt kê Business Rules, SLA Management và Technician Auto Assign cho Standard, Professional và Enterprise. [FAQ automation Cloud](https://www.manageengine.com/products/service-desk/cloud/no-code-automation.html) · [Bảng gói Cloud](https://www.manageengine.com/products/service-desk/cloud/online-helpdesk-comparison.html).

### Inferences

- **TEAM-04.** Làm luật `Category → nhóm gợi ý` trước, thêm điều kiện Tier chỉ khi cùng danh mục có hai đích chuyên môn xác thực. Với luật mở rộng, quy định thứ tự ưu tiên rõ ràng và từ chối cấu hình mâu thuẫn. Thiếu đích đủ điều kiện, thiếu căn cứ hoặc còn hai luật ngang hàng thì giữ ở `MANUAL_TRIAGE`, ghi lý do và để người điều phối quyết định.
- **TEAM-05.** Phân biệt phiếu chưa chọn được nhóm với phiếu đã có nhóm nhưng chưa có Agent. Bài học Unassigned hỗ trợ giữ phiếu chưa gán người trong hàng đợi được theo dõi, kể cả khi đã xác định được nhóm. Khi chuyển nhóm ở SupportFlow, nên rà người đang phụ trách và phạm vi đọc liên quan trước khi duyệt. Không suy diễn đối thủ triển khai giao dịch hay quyền thu hồi giống SupportFlow.

### Gaps

- Không dùng ví dụ Freshservice Unassigned để khẳng định hãng chuyển phiếu vào một nhóm mặc định như `MANUAL_TRIAGE`. Nguồn không nói điều đó.
- Tài liệu xác nhận thứ tự luật và cấu hình. Chưa thử trực tiếp giao diện quản trị hay tình huống tất cả luật trùng ưu tiên.
- Các trang có thể khác theo gói, thế hệ account hoặc data center. Dùng bảng gói tích hợp đúng phiên bản nếu quyết định mua sản phẩm.

## Quyền điều phối, Tier kỹ thuật và AI

### Takeaway

Vai trò, phạm vi nhóm, năng lực Agent và mốc escalations là các cơ chế khác nhau. AI có thể hỗ trợ gợi ý hoặc tự áp dụng ở một số cấu hình thương mại, còn SupportFlow có thể lấy cơ chế duyệt và lưu quyết định phù hợp với phạm vi đã chốt.

### Cited Findings

- Freshservice tách quyền thao tác và phạm vi truy cập, chẳng hạn theo nhóm thành viên hoặc theo phiếu được giao. Tài liệu RBAC ghi thêm phạm vi nhóm chỉ định và Observers ở Pro/Enterprise. Observers có thể xem theo quyền được cấp và không thể nhận việc của nhóm. Tài liệu Agent Groups ghi tài khoản mới có thể dùng restricted workspace thay kiểu restricted group của tài khoản trước mốc được nêu, do đó cần tránh coi restricted group là mặc định cho mọi tenant. [RBAC Freshservice](https://support.freshservice.com/support/solutions/articles/50000002933-setting-up-roles-role-based-access-controls) · [Agent Groups](https://support.freshservice.com/support/solutions/articles/50000005578-managing-agent-groups).
- Freshservice định nghĩa escalation liên quan thời điểm phản hồi/giải quyết theo SLA. Tài liệu nêu tối đa bốn mốc giải quyết và một mốc phản hồi, có thể chọn đích theo nhóm. Tài liệu On-call sử dụng ví dụ Agent L1 gọi nhóm chuyên môn có lịch trực. Skillsets có các độ thành thạo như Expert, Intermediate, Beginner trong ngữ cảnh xếp Agent. Những nguồn này không quy định tất cả phiếu hoặc mọi nhóm phải có L1/L2/L3. [Escalation SLA](https://support.freshservice.com/support/solutions/articles/156464-managing-ticket-escalations-in-freshservice) · [Phối hợp nhóm trực](https://support.freshservice.com/support/solutions/articles/50000009371-getting-more-agents-or-agent-groups-to-respond-to-a-ticket-multiple-responders-) · [Khung gán Agent](https://support.freshservice.com/support/solutions/articles/50000011672-ticket-assignment-policies-framework).
- Freshservice Ticket Field Suggester cập nhật 03/11/2026 có gợi ý Category, Group, Priority và trường khác. Admin thiết lập tính năng. Agent phải có Freddy Copilot license và có quyền với phiếu. Agent có thể chấp nhận để điền trường rồi xem lại, chấp nhận và lưu ngay, hoặc thay bằng giá trị khác. [Ticket Field Suggester](https://support.freshservice.com/support/solutions/articles/50000014357-configure-ticket-field-suggester).
- ManageEngine Cloud hướng dẫn đặt vai trò để kỹ thuật viên chỉ xem phiếu nhóm của mình trong ví dụ phân chia đội, còn SDAdmin xem xuyên nhóm trong cấu hình ví dụ. API có thuộc tính `level` riêng với `priority` và trạng thái `is_escalated`. Bảng Cloud/on-premises xác nhận cả Cloud có cấu hình các mốc escalation, escalation tự động và thông báo trước/sau vi phạm SLA. [FAQ quản trị Cloud](https://www.manageengine.com/products/service-desk/cloud/faq/admin-management.html) · [REST API Cloud](https://www.manageengine.com/products/service-desk/sdpod-v3-api/requests/request.html) · [Bảng tính năng Cloud/on-premises](https://www.manageengine.com/products/service-desk/hosted-on-premise-vs-saas-cloud.html).
- Zia Cloud hỗ trợ nhóm được gợi ý khi tạo/sửa phiếu. Release notes ghi tối đa ba nhóm sau khi huấn luyện và tùy chọn tự áp dụng dự đoán khi tạo yêu cầu. Hướng dẫn cho tính năng Group Prediction nêu cần dữ liệu phiếu có nhóm theo từng site. [Thông báo phát hành](https://www.manageengine.com/products/service-desk/sdp-new-release.html) · [Tài liệu Cloud cho Zia](https://www.manageengine.com/latam/service-desk/help/cloud/zia-ai.html).

### Inferences

- **TEAM-02.** Tier, nếu thêm, mô tả mức chuyên môn cần cho ca và chỉ có giá trị khi thay đổi đích hoặc yêu cầu người đủ kỹ năng. Scope truy cập đi theo quyền nhóm hoặc quyền được gán. Mốc escalation đi theo SLA. Một lỗi VPN L1 và một lỗi VPN L2 có thể thuộc cùng Network Support. Nếu cấu hình chỉ có một đội có chuyên môn, Tier có thể lợi cho bàn giao hoặc mất giá trị nếu chỉ thêm một trường bắt buộc.
- **TEAM-05 và TEAM-06.** Thiết lập quyền Lead trong nhóm và Admin điều phối ngoài phạm vi dựa trên ADR của dự án. Chốt hai quyết định chuyển nhóm và gán người, bảo vệ thao tác theo quyền và ghi vết trước khi thêm cân bằng tải hoặc tự gán. Hình thức Agent duyệt gợi ý của Freshservice củng cố tính khả thi của bước xác nhận tại SupportFlow. Không coi tính năng gợi ý nhóm/auto-apply của Zia là yêu cầu đối với hợp đồng AI v1. Thiết kế thứ tự backend trước, AI v1 gợi ý Category/Impact/Urgency, Tier ở giai đoạn cần thiết.

### Gaps

- ManageEngine REST API chỉ chứng minh có trường `level`. Chưa thấy nguồn Cloud hiện hành ấn định L1/L2/L3 hay bộ mặc định cụ thể theo Cloud edition. Không dùng các phiên bản on-premises cũ để suy ra mặc định của Cloud.
- RBAC thị trường gợi ý cách tách quyền, song tài liệu khảo sát không chứng minh từng sản phẩm thu hồi quyền người cũ và ghi chú nội bộ theo đúng semantics của SupportFlow.

## Trường hợp khách hàng đã công bố

### Takeaway

Có ví dụ triển khai thực tế của mỗi hãng, nhưng đây là câu chuyện khách hàng công bố bởi nhà cung cấp.

### Cited Findings

- Freshworks công bố Fine Hygienic Holding dùng Freshservice để hợp nhất nhiều đội hỗ trợ nội bộ. Case nêu luồng tạo và điều phối phiếu đã được cải thiện. [Case Freshworks](https://www.freshworks.com/customers/stories/fine-hygienic-holding/).
- ManageEngine công bố Farmlands Co-operative Society sử dụng ServiceDesk Plus Cloud Enterprise cho service requests, incidents và asset management. Case nêu cổng tự phục vụ và tài liệu cho vấn đề L1, cùng SLA riêng phục vụ vận hành. [Case ManageEngine](https://www.manageengine.com/products/service-desk/customers/cloud-based-itsm-solutions-for-co-operative-society.html).

### Inferences

- Có thể dùng hai case để minh họa nhu cầu phối hợp nhiều nhóm và tự phục vụ với ca đơn giản. So sánh thiết kế cần dựa vào cơ chế chính thức, quy mô trực và nhu cầu của SupportFlow.

### Gaps

- Chưa khảo sát thị phần, tỷ lệ dùng từng tính năng, số nhóm ở những khách hàng này hoặc cấu hình hàng đợi của họ. Các case của hãng không phải benchmark hiệu năng độc lập.
