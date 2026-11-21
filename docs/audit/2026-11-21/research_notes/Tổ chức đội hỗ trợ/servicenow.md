# ServiceNow ITSM và Advanced Work Assignment

## Nhóm xử lý, cá nhân và bộ phận được mô hình hóa thế nào?

### Takeaway

ServiceNow ITSM tách đội chịu trách nhiệm khỏi cá nhân xử lý. Nền tảng có nhóm người dùng do quản trị tạo, định loại và giới hạn theo quyền.

### Cited Findings

- Biểu mẫu Incident tài liệu Brazil, cập nhật 10/09/2026, có trường Caller, Category/Subcategory, Assignment group và Assigned to. Assignment group là nhóm xử lý sự cố. Assigned to là cá nhân thực hiện. [Tạo incident](https://www.servicenow.com/docs/r/it-service-management/incident-management/create-an-incident.html).
- Department là đối tượng quản trị dùng để phân loại người dùng, nhóm và tài sản. User group cấu hình riêng, có tên, manager/lead, loại nhóm, trạng thái Active và quan hệ cha tùy chọn. Thành viên nhóm con không tự động là thành viên nhóm cha dù nhóm con có thể kế thừa vai trò. Nhóm inactive còn xuất hiện trên bản ghi đã tham chiếu, còn danh sách tra cứu nhóm của người dùng thường ẩn nhóm inactive. [Thêm phòng ban](https://www.servicenow.com/docs/r/platform-administration/user-administration/t_AddANewDepartment.html) · [Tạo nhóm người dùng](https://www.servicenow.com/docs/r/platform-administration/user-administration/t_CreateAGroup.html).
- Kiểu nhóm có thể lọc lựa chọn trên biểu mẫu Incident. Ví dụ minh họa hiển thị Network hoặc Help Desk và loại HR hoặc New York. Reference qualifier mặc định cho task.assignment_group lọc loại itil, có thể cấu hình override. Giới hạn của danh sách chọn cần được phân biệt với quyền đọc bản ghi. [Cấu hình loại nhóm nhận phân công](https://www.servicenow.com/docs/r/platform-administration/user-administration/c_ConfigGroupTypesForAssignGroups.html).
- Biểu mẫu Incident yêu cầu một trong các vai trò itil, sn_incident_write hoặc admin để tạo theo luồng mô tả. Tài liệu ghi cơ chế ACL khiến người chỉ có itil không thể chuyển sang nhóm gắn admin hoặc security_admin, kể cả nhóm con. Việc giới hạn đọc incident cho riêng thành viên của một số nhóm là cấu hình bổ sung được nêu riêng. [Tạo incident](https://www.servicenow.com/docs/r/it-service-management/incident-management/create-an-incident.html).

### Inferences

- TEAM-01 và TEAM-05 có căn cứ để giữ SupportTeam là dữ liệu cấu hình gồm đầu mối, Agent đủ điều kiện và trạng thái hoạt động. Department của người báo là dữ liệu ngữ cảnh. Gán quyền đọc theo quy tắc riêng của SupportFlow, tránh suy từ tên nhóm hoặc từ bộ lọc hiển thị.
- Sáu đội là danh mục mục tiêu phù hợp để phân vai, còn số đội mở pilot phụ thuộc người trực và năng lực bàn giao. Các ví dụ Network/Help Desk chỉ cho thấy sản phẩm cho phép đội theo chức năng, chưa xác lập số đội cụ thể.

### Gaps

- Chưa có bằng chứng nào trong các tài liệu trên quy định số đội cố định, mọi đội phải có đủ L1–L3, hay role mặc định của ServiceNow tương đương Lead/Admin của ADR-016.

## Điều kiện định tuyến, thứ tự và ngoại lệ vận hành thế nào?

### Takeaway

ServiceNow cho định tuyến theo danh mục và các trường ngữ cảnh. Mô-đun Assignment Rules cơ sở có thứ tự rõ và tránh ghi đè một phân công đã tồn tại.

### Cited Findings

- Incident Management có Category/Subcategory có thể mở rộng. Ví dụ Network có VPN và Wireless, Software có Email và Operating System. Nhà cung cấp coi số lần phiếu chuyển sang đội khác là một KPI của Incident Management. [Danh mục incident](https://www.servicenow.com/docs/r/it-service-management/incident-management/r_CategorizingIncidents.html).
- Assignment Data Lookup có điều kiện Category, Subcategory, Configuration item hoặc Location. Đầu ra có Assignment group và Assigned to. Luật hoạt động có giá trị Order thấp nhất trong số luật khớp được chạy. Đây là cơ chế Data Lookup riêng trên nền tảng. [Luật Assignment Data Lookup](https://www.servicenow.com/docs/r/platform-administration/table-administration-and-data-management/t_DataLookupRule.html).
- Assignment Rules cơ sở chỉ áp dụng khi bản ghi được tạo hoặc cập nhật và cả hai trường phân công còn trống. Nếu đã có giá trị ở một trong hai trường, kể cả giá trị mặc định, mô-đun không ghi đè. Nếu có nhiều luật cùng khớp, luật có Order thấp nhất chạy. Ví dụ baseline có luật Networking cho Category Network và luật Service Desk với điều kiện Incident đang active. Tài liệu ví dụ không cho biết Order của từng luật. [Mô-đun Assignment Rules](https://www.servicenow.com/docs/r/platform-administration/table-administration-and-data-management/c_AssignmentRulesModule.html) · [Ví dụ luật baseline](https://www.servicenow.com/docs/r/platform-administration/table-administration-and-data-management/r_BaselineAssignmentRulesExample.html).
- Luồng Incident form mô tả một business rule khác để điền Assignment group theo support group của Configuration item, rồi Service offering. Rule này kiểm tra cả Assignment group và Assigned to còn trống khi tạo hoặc cập nhật. [Điền nhóm theo CI/SO](https://www.servicenow.com/docs/r/it-service-management/incident-management/create-an-incident.html).
- Biểu mẫu Incident tính Priority từ Impact và Urgency. Bản Brazil yêu cầu Work notes khi thay đổi các giá trị đó làm đổi Priority của phiếu đã lưu. [Trường Priority của Incident](https://www.servicenow.com/docs/r/it-service-management/incident-management/create-an-incident.html).

### Inferences

- TEAM-03 và TEAM-04 nên khởi đầu bằng Category đã được xác nhận và chỉ thêm một điều kiện khi ảnh hưởng đến đội đích. Ví dụ VPN → Network nếu nhóm hoạt động, hoặc phiếu SEC, thiếu dữ liệu, nhóm inactive và luật cùng ưu tiên → MANUAL_TRIAGE. Tier là nhu cầu chuyên môn. Priority phục vụ thứ tự xử lý. Ngưỡng ưu tiên của luật định tuyến và Priority của ticket nên có tên và ý nghĩa riêng.
- Đặt quy tắc bảo toàn phân công đã được xác nhận. Trong SupportFlow, MANUAL_TRIAGE có thể đã hiện diện trên phiếu mới theo ADR, nên không thể sao chép nguyên điều kiện “Assignment group trống” của ServiceNow. Có thể gợi ý khi phiếu đang thuộc MANUAL_TRIAGE và chưa có quyết định điều phối có thẩm quyền. Khi đã điều phối, thay đổi đích bằng thao tác bàn giao có kiểm quyền và ghi audit.

### Gaps

- Tài liệu Assignment Rules cơ sở chỉ mô tả điều kiện và thứ tự. Không có căn cứ từ tài liệu đó rằng mọi incident không khớp, mọi nhóm inactive hoặc mọi trường hợp thiếu Agent sẽ tự trả về Service Desk. Cần phân biệt mẫu luật có thể cấu hình và hành vi chung mặc định.

## Đổi nhóm, tự nhận việc và tự phân công có điều kiện gì?

### Takeaway

Khi đổi nhóm phải xét lại cá nhân được giao. ServiceNow mô tả chi tiết khác nhau theo luồng giao diện. Cân tải và phân công tự động thuộc lớp Advanced Work Assignment cần bật plugin Incident riêng.

### Cited Findings

- Tài liệu Incident form ghi đổi Assignment group làm trống Assigned to. Tài liệu Service Operations Workspace mô tả luồng cụ thể khi người đang được gán và đăng nhập thuộc nhiều nhóm. Nếu người đó cũng là thành viên nhóm đích thì giữ lại, còn ngoài nhóm đích thì để trống. Release notes của Workspace cũng mô tả Assigned to me khi phiếu chưa có người xử lý và người đăng nhập thuộc nhóm hiện tại. [Biểu mẫu Incident](https://www.servicenow.com/docs/r/it-service-management/incident-management/create-an-incident.html) · [Xử lý incident trong Workspace](https://www.servicenow.com/docs/r/it-service-management/service-operations-workspace/work-on-incident-sow.html) · [Release notes Workspace, bản 1.1.1](https://www.servicenow.com/docs/r/store-release-notes/store-rn-itsm-service-ops-workspace-apps.html).
- ServiceNow có ví dụ cấu hình nâng cao để giới hạn danh sách Assignment group cho những nhóm có cá nhân đang được chọn ở Assigned to. Tài liệu trình bày đây là tùy biến advanced reference qualifier, không phải chứng cứ rằng mọi API ghi của sản phẩm thực thi bất biến đó mặc định. [Giới hạn trường Assignment group](https://www.servicenow.com/docs/r/platform-administration/t_ExJSConstrainAssignmentGroupField.html).
- Advanced Work Assignment (AWA) có service channel, hàng đợi, nhóm đủ điều kiện và luật chọn Agent. Luật có thể dùng availability, capacity và skills hoặc shifts nếu thiết lập. Kênh Incident khả dụng sau khi kích hoạt Advanced Work Assignment for Incidents, mã com.snc.incident.awa. [Tổng quan AWA](https://www.servicenow.com/docs/r/conversational-interfaces/advanced-work-assignment/awa-overview.html) · [Plugin riêng của Incident](https://www.servicenow.com/docs/r/conversational-interfaces/advanced-work-assignment/awa-related-plugins.html).
- Queue AWA cấu hình Active, lịch, thứ tự và điều kiện. Có thể để queue phục vụ phân công tay. Nếu không cấu hình nhóm đủ điều kiện, work item vẫn có thể được định tuyến vào queue mà AWA không gán Agent. Có thể mở nhóm dự phòng sau một khoảng cấu hình để xử lý quá tải. Tùy chọn nêu trong tổng quan để chuyển lại khi Agent không Available chỉ áp dụng cho messaging conversations. [Cấu hình queue](https://www.servicenow.com/docs/r/conversational-interfaces/advanced-work-assignment/awa-create-queue.html) · [Nhóm dự phòng đủ điều kiện](https://www.servicenow.com/docs/r/conversational-interfaces/advanced-work-assignment/awa-specify-assignment-eligibility.html) · [Giới hạn của thuộc tính reassign](https://www.servicenow.com/docs/r/conversational-interfaces/advanced-work-assignment/awa-overview.html#awa-overview__section_wbk_qjd_nwb).

### Inferences

- TEAM-05 là chỗ nên áp dụng nguyên tắc của ServiceNow sát nhất. Khi đổi nhóm, Backend kiểm thành viên và tính hợp lệ của assignee cũ trong nhóm đích. Gỡ hoặc thay nếu không còn đủ điều kiện. Chỉ giữ assignee khi còn đủ điều kiện và thao tác được xác nhận. Ghi cùng giao dịch đổi nhóm, assignee và audit. Trong SupportFlow, chính sách đọc hiện tại cho phép assignee trực tiếp tiếp tục đọc, nên nếu chỉ chuyển SupportTeam thì có nguy cơ giữ quyền của người ngoài nhóm mới. [Truy vấn phạm vi phiếu của SupportFlow](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Infrastructure/TicketScopeQuery.cs).
- TEAM-06 nên ưu tiên cơ chế Backend xác nhận trong nhóm của Lead hoặc Admin, kết hợp danh mục, quyền thành viên, bàn giao và fallback thủ công. Bổ sung Tier, theo dõi ca trực, tự gán, round-robin hay capacity khi có dữ liệu vận hành chứng minh lợi ích. V1 AI của SupportFlow chưa có trường Tier. [ADR-016](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/adr/ADR-016-support-team-routing-and-agent-scope.md) · [Hợp đồng phân loại v1](https://github.com/supportflow-ai/ai-service/blob/docs/dong-bo-tai-lieu-2026-11-21/contracts/ai/v1/README.md).

### Gaps

- Không có bằng chứng về quy tắc tự động gửi mọi Incident đã gán về hàng đợi chỉ vì người xử lý offline. Không xác minh phiên bản, edition hoặc license cụ thể của một khách hàng bất kỳ ngoài cấu hình plugin được nhà cung cấp mô tả.
- Không kiểm thử trực tiếp trên tenant ServiceNow. Các tài liệu public mô tả hành vi từng UI hoặc module, chưa đủ để suy thành luật nền tảng cho tất cả đường ghi.

## Khách hàng nào thực tế triển khai Tier và phân công tự động?

### Takeaway

USI Insurance Services là ca có tên được nhà cung cấp công bố, dùng AWA round-robin cho sự cố tự báo qua cổng. Ba cấp kỹ thuật đi cùng quy mô và chế độ trực của USI.

### Cited Findings

- USI đưa sự cố tự báo qua portal vào luồng AWA round-robin. Trước đó, một hàng đợi tiếp nhận riêng có hai kỹ thuật viên điều phối. Case study còn mô tả lịch 24/7 với hơn 40 kỹ thuật viên chia ba cấp, và đội đang định nghĩa kỹ năng cùng cấp kỹ năng khi nghiên cứu định tuyến tự động hiệu quả hơn. [Ca USI, ServiceNow](https://www.servicenow.com/uk/customers/usi.html).
- Service Operations Workspace từng công bố góc nhìn ưu tiên công việc cho nhân viên tier-2 qua bảng giao việc, outage và thông báo dịch vụ. Điều này cho biết sản phẩm hỗ trợ cách tổ chức theo nhóm người làm việc ở tier-2 trong Workspace, không cho biết mô-đun định tuyến incident cơ sở bắt buộc điền Tier. [Release notes Workspace, bản 1.2.1](https://www.servicenow.com/docs/r/store-release-notes/store-rn-itsm-service-ops-workspace-apps.html).

### Inferences

- TEAM-02 có thể mô tả mức năng lực bằng L1–L3 theo nhiệm vụ thực tế của từng đội. Chỉ thêm Tier vào RoutingRule khi nó ảnh hưởng đến nhóm nhận hoặc khả năng thực hiện. Điều kiện ca trực và số liệu tồn đọng là căn cứ phù hợp để cân nhắc tự động gán, khác với lấy ba cấp của một khách hàng enterprise làm yêu cầu nghiệm thu SupportFlow.
- Đo tỷ lệ bàn giao lại và thời gian phiếu nằm ở MANUAL_TRIAGE để đánh giá CATEGORY → nhóm có ích hay chưa. Nếu Group đã gán được nhưng Agent không nhận, đây có thể là vấn đề nhân lực và lịch trực riêng với chất lượng định tuyến.

### Gaps

- Case là tài liệu nhà cung cấp, không suy ra thị phần, mức phổ biến của round-robin, hay tỷ lệ cải thiện ở SupportFlow. Tài liệu công khai đã mở không cung cấp cơ cấu nhóm của thị trường nói chung.
