# Giai đoạn 2 · Phản biện nghiệp vụ và đối chiếu thị trường

> **Mốc quyết định sau lần kiểm toán.** `BIZ-05` vẫn ghi thiếu luồng duyệt AI ở SHA đã đọc. Phần triển khai tối thiểu có người duyệt nay thuộc nghiệm thu chung theo `AI-02`. [Điều chỉnh T-18](05-upgrade-roadmap.md#thứ-tự-áp-dụng-sau-ai-02)

## 1. Tiền đề kiểm toán

SupportFlow AI tiếp nhận yêu cầu IT, đưa phiếu vào hàng đợi kỹ thuật viên, trao đổi theo phạm vi truy cập và kết thúc phiếu sau xử lý. **MVP nội bộ** là mốc có bằng chứng trong kho. Tài liệu dự án ghi nhận Identity và Ticketing trong phạm vi đã duyệt. Knowledge có chức năng sử dụng được nhưng phạm vi sản phẩm cần quyết định riêng. Tích hợp AI, SLA, thông báo và phân tích thuộc giai đoạn sau. [Phạm vi MVP và yêu cầu nghiệm thu](../../project/mvp.md).

Dữ liệu hiện có mô hình một tổ chức. `Department` mô tả phòng ban người gửi và `SupportTeam` là nhóm xử lý độc lập. Kho chưa có cam kết 12 tháng, số liệu tải, năng lực nhân sự hay ngân sách đã xác nhận. Các ngưỡng bên dưới là ngưỡng quyết định đề xuất. Đánh giá thí điểm theo một tổ chức, nhóm vận hành nhỏ và ưu tiên chạy được luồng cấp quyền → nhận phiếu → xử lý → phản hồi → đóng trên cùng cấu hình. Nếu mục tiêu đổi sang SaaS nhiều tổ chức, phải xác lập chủ thể thuê bao, phạm vi dữ liệu, quota, đo lường và chính sách tính phí trước khi nhận dữ liệu tổ chức thứ hai. [ADR-016 về nhóm hỗ trợ](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/adr/ADR-016-support-team-routing-and-agent-scope.md).

Mâu thuẫn đáng xử lý là giao diện và chức năng đã chuẩn bị Knowledge/AI có thể tạo kỳ vọng rằng hai luồng này thuộc tiêu chí nghiệm thu. Trang AI hiện không có dữ liệu hay thao tác duyệt hoạt động, trong khi Knowledge có API và UI riêng. Khi demo hoặc quyết định go-live, ghi rõ phạm vi theo từng hành trình, giữ Identity/Ticketing làm cổng trước và nghiệm thu Knowledge bằng bộ tiêu chí riêng nếu chủ dự án mở phạm vi. [Màn hình duyệt triage](https://github.com/supportflow-ai/ai-it-service-desk-web/blob/docs/dong-bo-tai-lieu-2026-11-21/src/features/ai-assistance/components/WorkspaceTriagePanel.tsx) · [Định tuyến Web](https://github.com/supportflow-ai/ai-it-service-desk-web/blob/docs/dong-bo-tai-lieu-2026-11-21/src/app/router/routeConfig.ts).

### Tiêu chí chọn đối chiếu

Jira Service Management Cloud, Freshservice và ManageEngine ServiceDesk Plus Cloud đều phục vụ helpdesk/ITSM nội bộ qua cổng tự phục vụ, hàng đợi nhân viên và quy trình xử lý có ưu tiên. Chọn các chức năng cơ bản có tài liệu chính thức và điều kiện gói sản phẩm rõ ở nguồn cung cấp. Đây là ba sản phẩm đã trưởng thành. So sánh lát cắt helpdesk cơ bản để đặt cổng thí điểm cho MVP. Tài liệu hãng xác nhận tính năng được công bố tại thời điểm tra cứu 21/11/2026, còn hiệu quả triển khai và chi phí từng tổ chức cần dữ liệu riêng.

## 2. Ma trận đối chiếu

| Nhóm nghiệp vụ | Hiện trạng code | Jira Service Management Cloud | Freshservice | ManageEngine ServiceDesk Plus Cloud | Phán quyết |
| --- | --- | --- | --- | --- | --- |
| Cổng và vòng đời phiếu | Một biểu mẫu theo danh mục, ticket tạo ở `Submitted`, có nhận/xử lý/mở lại/đóng/hủy theo trạng thái và revision. Vẫn phân công được khi `Resolved`. | Cổng có loại yêu cầu và cấu hình trường theo loại. [Request types](https://support.atlassian.com/jira-service-management-cloud/docs/whats-the-difference-between-request-types-and-issue-types) | Người gửi yêu cầu dịch vụ qua cổng và catalog. [Service Catalog](https://support.freshservice.com/support/solutions/articles/199785-requesting-a-service-from-the-service-catalog-end-user-guide-) | Cổng tự phục vụ và Request Life Cycle trong các edition Cloud. [Edition matrix](https://www.manageengine.com/products/service-desk/cloud/online-helpdesk-comparison.html) | Hổng bất biến · BIZ-01 |
| Quyền nhận phiếu, điều phối và hàng đợi | Hàng đợi xét nhóm đang hoạt động hoặc phân công trực tiếp. Mới triển khai chỉ có `MANUAL_TRIAGE` với quyền thành viên được cấp theo chủ đích. | Hàng đợi cấu hình bộ lọc và sắp theo SLA. [Queues](https://support.atlassian.com/jira-service-management-cloud/docs/what-are-queues/) | Thiết lập sự kiện, điều kiện và hành động để phân công theo agent/nhóm. [Workflow Automator](https://support.freshservice.com/support/solutions/articles/50000011845-manage-workflows-for-service-desk) | Business Rules và tự phân công theo vòng quay, tải hoặc Zia. [Edition matrix](https://www.manageengine.com/products/service-desk/cloud/online-helpdesk-comparison.html) | Thiếu Must-have trước thí điểm dùng vai trò Agent · BIZ-03 |
| Trao đổi và tự phục vụ | Có bình luận công khai, ghi chú nội bộ và Knowledge Draft/Published/Archived. Gửi lại bình luận sau phản hồi thất lạc có thể nhân đôi. | Bình luận công khai/nội bộ và knowledge base. [Quyền của agent](https://support.atlassian.com/jira-service-management-cloud/docs/what-do-agents-do-in-jira-service-management/) | Cổng có thể giới hạn bài giải pháp Knowledge theo đối tượng. [General Settings](https://support.freshservice.com/support/solutions/articles/232990-general-settings) | Knowledge Base có chế độ Public/Private/Shared và phê duyệt. [Edition matrix](https://www.manageengine.com/products/service-desk/cloud/online-helpdesk-comparison.html) | Đủ cho trao đổi cơ bản. Hổng bất biến khi mất phản hồi · BIZ-02 |
| Thời hạn phản hồi và xử lý | Có Priority và lịch sử dạng dòng thời gian. Chưa có hạn phản hồi đầu/giải quyết hoặc cảnh báo quá hạn theo policy. | Điều kiện bắt đầu, dừng, tạm dừng và lịch làm việc. [SLA](https://support.atlassian.com/jira-service-management-cloud/docs/what-are-slas/) | Hai mốc hạn và chuyển cấp theo mức ưu tiên, tùy policy. [Due By và SLA](https://support.freshservice.com/support/solutions/articles/156455-understanding-due-by-times-and-sla-policies) | Quản lý SLA trong cả ba edition Cloud. [Edition matrix](https://www.manageengine.com/products/service-desk/cloud/online-helpdesk-comparison.html) | Should-have trước mở rộng · BIZ-04 |
| Gợi ý khi phân loại | Có aggregate gợi ý và khung UI. Nhân viên chưa thể ghi quyết định duyệt gắn với phiếu và dữ liệu nguồn. | Rovo hỗ trợ gợi ý loại yêu cầu trong hàng đợi. [AI features](https://support.atlassian.com/organization-administration/docs/atlassian-intelligence-features-in-jira-service-management/) | Gợi ý giá trị trường. Agent có thể chọn, áp dụng hoặc đổi. [Ticket Field Suggester](https://support.freshservice.com/support/solutions/articles/50000014357-configure-ticket-field-suggester) | Zia hỗ trợ dự đoán trường và có thể bật tự áp dụng. [Zia Cloud](https://www.manageengine.com/latam/service-desk/help/cloud/zia-ai.html) | Should-have có người duyệt · BIZ-05 |
| CMDB, khám phá thiết bị và tự động hóa tổng quát | Chưa có mô hình tài sản, catalog có lược đồ theo loại hay workflow editor trong phạm vi ứng dụng. | Assets liên kết tài sản và mục cấu hình. [Object schemas](https://support.atlassian.com/jira-service-management-cloud/docs/what-are-object-schemas/index.html) | Discovery thu thập thiết bị/hạ tầng. [Discovery Jobs](https://support.freshservice.com/support/solutions/articles/50000011879-configure-discovery-and-autodiscovery-jobs) | Khám phá tài sản tự động và vòng đời tài sản theo edition. [Edition matrix](https://www.manageengine.com/products/service-desk/cloud/online-helpdesk-comparison.html) | Khuyên từ chối hiện tại |

### Tính năng đối thủ khuyên từ chối ở giai đoạn hiện tại

- **CMDB và khám phá tự động** tạo thêm dữ liệu nhận dạng thiết bị, mapping, tích hợp nguồn và trách nhiệm vận hành. Chỉ đánh giá lại khi ít nhất hai nhóm cần liên kết thiết bị trong trên 20% phiếu, đo trong hai tháng. [Atlassian Assets](https://support.atlassian.com/jira-service-management-cloud/docs/what-are-object-schemas/index.html) · [Freshservice Discovery](https://support.freshservice.com/support/solutions/articles/50000011879-configure-discovery-and-autodiscovery-jobs) · [ManageEngine Cloud editions](https://www.manageengine.com/products/service-desk/cloud/online-helpdesk-comparison.html).
- **Trình dựng workflow và catalog tùy ý** làm thay đổi tổ hợp trạng thái, chính sách quyền và ma trận kiểm thử. Biểu mẫu theo danh mục và một đồ thị vòng đời đủ để xác nhận nhu cầu thí điểm. Xem lại khi ít nhất ba loại yêu cầu đã có luồng được phê duyệt và mỗi loại chiếm trên 10% phiếu trong hai tháng. [JSM Request types](https://support.atlassian.com/jira-service-management-cloud/docs/whats-the-difference-between-request-types-and-issue-types) · [Freshservice Workflow Automator](https://support.freshservice.com/support/solutions/articles/50000011845-manage-workflows-for-service-desk).
- **Agent hội thoại tự giải quyết, tự chọn kỹ thuật viên hoặc tự áp dụng gợi ý** tăng hậu quả của dự đoán sai và mở rộng quyền ghi. Quyết định sử dụng đề xuất ở MVP mở rộng vẫn thuộc người duyệt. Chỉ đánh giá lại tự tuyến sau 200 phiếu chạy quan sát, đạt ít nhất 95% đồng thuận cho nhóm đủ điều kiện và không có ca SEC tự áp dụng. Tự chọn cá nhân hay tự đóng cần một quyết định nghiệp vụ riêng. [Atlassian Virtual Service Agent](https://support.atlassian.com/jira-service-management-cloud/docs/about-the-virtual-agent/) · [ManageEngine Zia Cloud](https://www.manageengine.com/latam/service-desk/help/cloud/zia-ai.html).
- **SLA nhiều lịch, nhiều workspace, nhiều hợp đồng** chỉ có lợi khi quy trình được chốt và audit đo đáng tin. Mốc UTC theo chính sách duy nhất tạo nền có thể kiểm thử. Xem lại lịch làm việc riêng khi có hai lịch trực khác nhau được sử dụng thực tế trong ít nhất một tháng. [JSM SLA](https://support.atlassian.com/jira-service-management-cloud/docs/what-are-slas/) · [Freshservice SLA](https://support.freshservice.com/support/solutions/articles/156455-understanding-due-by-times-and-sla-policies).

## 3. Phá vỡ bất biến nghiệp vụ

### [BIZ-01][High][CONFIRMED] Phiếu Resolved vẫn có thể bị đổi người phụ trách

Vị trí gốc `ai-it-service-desk/src/backend/Modules/Ticketing/Domain/Ticket.cs :: Ticket.Assign`, dòng 148–154. Web hiển thị thao tác theo `ai-it-service-desk-web/src/features/tickets/model/ticketPermissions.ts :: canAssignTicket`, dòng 77–80.

```csharp
        if (agentId == Guid.Empty) throw new ArgumentException("Agent ID is required.");
        if (Status == TicketStatus.Closed || Status == TicketStatus.Cancelled)
            throw new InvalidOperationException($"Cannot assign ticket in status {Status}");
        AssignedToId = agentId;
        AssignedAt = now;
        if (Status == TicketStatus.Submitted) Status = TicketStatus.Assigned;
        UpdatedAt = now;
```

**Kiểm chứng phản biện.** Cho phép điều phối lại trước khi đóng có thể hữu ích khi nhân viên nghỉ hoặc có người hỗ trợ nghiệm thu. Chủ dự án đã chốt ngược lại với `Resolved` vào 13/11. Route `MapTicketAssignment` kiểm vai trò. `AssignTicketUseCase.ExecuteAsync` kiểm phạm vi phiếu, danh bạ staff và revision, rồi gọi trực tiếp `Assign`. `PostgresTicketWriter.UpdateTicketWithAuditAsync` ghi cả cập nhật và audit trong cùng lần `SaveChanges`. `TicketConfiguration` dùng `xmin` và FK nhóm, nhưng các ràng buộc này không áp dụng chính sách chuyển người xử lý theo trạng thái. [DEC-05](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/architecture/pending-business-decisions.md) · [Use case](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Application/AssignTicket/AssignTicketUseCase.cs) · [Cấu hình Ticket](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Infrastructure/Configurations/TicketConfiguration.cs).

**Kịch bản và tác động.** Phiếu đã được A giải quyết. Điều phối viên đủ quyền gán B bằng revision mới. Người phụ trách đổi, trạng thái vẫn `Resolved`, timeline thêm sự kiện phân công. Khi mở lại, `Ticket.Reopen` chỉ đổi trạng thái và thời gian, nên B giữ trách nhiệm của một ca B chưa giải quyết. Số liệu vận hành suy ra từ người phụ trách hiện tại có thể quy sai công việc.

**Thiết kế luồng chuẩn.** Thêm từ chối `Resolved` tại `Ticket.Assign`, giữ lỗi HTTP 400 hiện hành cho trạng thái sai và đồng bộ điều kiện nút ở Web. Một ca PG/HTTP kiểm tra revision và timeline giữ nguyên khi từ chối, một ca UI kiểm nút bị ẩn, một ca phiếu đang được phép phân công tiếp tục thành công. Nếu đội cần điều phối sau giải quyết, dùng luồng mở lại theo quyền và chỉ đổi assignee khi phiếu trở lại trạng thái xử lý. Đảo quyết định khi chủ dự án duyệt lại DEC-05 kèm điều kiện, người có quyền và sự kiện điều phối riêng. Sau khi khóa đường cũ, đo số lần bị từ chối và số ca phải nhờ Admin để phát hiện cụm quy trình cần xử lý.

### [BIZ-02][Medium][CONFIRMED] Gửi lại một thao tác trao đổi có thể tạo hai bản ghi

Vị trí gốc `ai-it-service-desk/src/backend/Modules/Ticketing/Infrastructure/PostgresTicketTimelineStore.cs :: AddAsync`, dòng 22–27. Hai vị trí gọi qua `TicketEndpoints.Conversation.cs :: MapTicketConversation`, nhánh `AddTicketComment` và `AddTicketInternalNote`.

```csharp
    public async Task<TimelineItemDto> AddAsync(TicketComment comment, CancellationToken cancellationToken = default)
    {
        context.Set<TicketComment>().Add(comment);
        await context.SaveChangesAsync(cancellationToken);
        return new TimelineItemDto(
            comment.Id,
```

**Kiểm chứng phản biện.** Append đơn giản giữ được hai tin nhắn thật có cùng nội dung. `useTicketWrite` tắt retry tự động. `TicketCommentComposer` giữ nội dung khi lỗi để người dùng thử lại. Cả hai POST nhận `Content` và tạo ID mới trong `TicketComment`. Bình luận công khai khóa trạng thái với `AddToOpenTicketAsync`, rồi gọi chính `AddAsync`. Ghi chú nội bộ gọi `AddAsync` trực tiếp theo chính sách hiện hành. Khóa phiếu, ID bản ghi và chỉ mục `(TicketId, CreatedAt)` không biểu diễn danh tính của thao tác gửi. Biên nhận tạo phiếu chỉ được nhận ở POST tạo phiếu. [Route trao đổi](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Presentation/TicketEndpoints.Conversation.cs) · [Mô hình bình luận](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Domain/TicketComment.cs) · [Cấu hình bảng](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Infrastructure/Configurations/TicketCommentConfiguration.cs) · [Ô nhập Web](https://github.com/supportflow-ai/ai-it-service-desk-web/blob/docs/dong-bo-tai-lieu-2026-11-21/src/features/tickets/components/TicketCommentComposer.tsx).

**Kịch bản và tác động.** PostgreSQL đã lưu bình luận nhưng kết nối mất trước khi trình duyệt nhận kết quả. Người nhập giữ nguyên nội dung và nhấn gửi lại. Nếu phiếu vẫn mở, thao tác tạo bình luận lần hai thành công. Ghi chú nội bộ có tình huống tương đương. Bản ghi trùng làm nhiễu lịch sử và nếu có thông báo ở đợt sau, cùng tình huống có thể phát thông báo trùng. Lệnh cập nhật trạng thái đã có `xmin` nên hai thao tác cùng revision không cùng thắng, nhưng đây là kiểm đồng thời, chưa có ngữ nghĩa trả kết quả cũ sau commit.

**Thiết kế luồng chuẩn.** Đưa biên nhận của bình luận/ghi chú vào cùng giao dịch ghi, phạm vi gồm người gọi, phiếu, loại thao tác, khóa và dấu vân tay payload. Kiểm quyền hiện hành trước khi phát lại một biên nhận. Trả 409 khi khóa trùng nhưng nội dung khác. Web giữ khóa theo lần gửi đang chờ và cấp khóa mới khi người dùng chủ động bắt đầu tin nhắn mới. Thử mất phản hồi sau commit, hai gửi đồng thời qua hai kết nối và hai tin cố ý giống nhau dùng hai khóa. Bất biến phụ thuộc thời gian lưu biên nhận, thêm chi phí storage và hành vi trả lại kết quả khi phạm vi đọc thay đổi. Nếu đo một tháng cho thấy tỷ lệ trùng dưới 0,1% và chưa có downstream, có thể xếp sau các mục go-live. Khi có thông báo hoặc downstream tính theo sự kiện, giữ yêu cầu định danh thao tác xuyên đường ghi.

## 4. Khoảng trống nghiệp vụ

### Must-have trước khi giao hàng đợi cho Agent

#### [BIZ-03][High][CONFIRMED] Quyền Agent không tự tạo khả năng tiếp nhận phiếu mới trên môi trường dựng sạch

Vị trí gốc `ai-it-service-desk/src/backend/Modules/Ticketing/Infrastructure/TicketScopeQuery.cs :: Apply`, dòng 18–22.

```csharp
        var memberships = PostgresSupportTeamMembershipReader.ActiveMembers(context)
            .Where(member => member.UserId == actorId);
        return query.Where(ticket => ticket.AssignedToId == actorId ||
            (includeOwn && ticket.RequesterId == actorId) ||
            memberships.Any(member => member.TeamId == ticket.SupportTeamId));
```

**Kiểm chứng phản biện.** Cấp thành viên theo chủ đích bảo vệ nội dung ngoài phạm vi. Migration tạo đúng hàng đợi `MANUAL_TRIAGE` và không seed thành viên. `Ticket.Create` gửi phiếu mới vào hàng đợi này với `AssignedToId` mặc định chưa có. `GetAgentQueueUseCase` truyền phạm vi Agent với `includeOwn` mặc định false và `PostgresTicketQueries` áp dụng bộ lọc trước khi đếm hoặc trả kết quả. `DatabaseMaintenance.SeedDemoAsync` cấp vai trò hệ thống, còn host Migrator, các route của Ticketing và dependency injection chỉ có đường đọc membership. Admin nhìn thấy toàn bộ phiếu và vẫn có thể phân công trực tiếp. Runbook đã yêu cầu kiểm tra team/thành viên trước khi thử hàng đợi. Kết luận áp dụng cho cài mới hoặc cấp Agent qua các entrypoint trong kho. Cấu hình và thao tác cấp quyền ngoài kho có thể đã bảo đảm membership trên môi trường cụ thể. [Migration](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Platform/Persistence/Migrations/20261108120000_AddSupportTeams.cs) · [Cấp vai trò mẫu](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Platform/Persistence/DatabaseMaintenance.cs) · [Hợp đồng hiện hành](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/architecture/current-backend-contract.md) · [Runbook](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/runbooks/backend-hardening-verification.md).

**Tác động.** Một Agent chỉ có vai trò mới không thấy phiếu chưa phân công và không thể tự nhận trong luồng hàng đợi. Nếu đội dựng môi trường bằng seed chức năng rồi giao ca cho Agent, người gửi vẫn tạo phiếu được nhưng ca xử lý có thể phải đợi Admin phân phối. Ca HTTP vòng đời hiện chủ động thêm membership để kiểm được đường nhận của Agent. [Bài kiểm thử vòng đời](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/tests/ServiceDesk.IntegrationTests/TicketLifecycleEndpointTests.cs).

**Đặc tả tối thiểu.** Giữ `SupportTeam` và `SupportTeamMember` hiện hành. Có thao tác vận hành được kiểm soát để một Admin hoặc vận hành viên được ủy quyền cấp/thu hồi thành viên `MANUAL_TRIAGE`, ghi ai làm, ai được cấp, nhóm, thời điểm và lý do. Kiểm tra nhóm đang hoạt động và người nhận có vai trò Agent. Nghiệm thu ở DB dựng sạch bằng ba bước `Requester gửi phiếu` → `Agent đã cấp thấy và nhận` → `Agent vừa thu hồi mất phạm vi nhóm ở yêu cầu kế tiếp`, với một phiếu đối chứng chưa từng phân công trực tiếp. Phiếu được giao trực tiếp giữ quyền theo ADR-016. Hai thao tác cấp giống nhau giữ một dòng. Audit và membership phải commit cùng nhau. Tối thiểu một người được giao trách nhiệm triage mỗi ca và có người dự phòng.

**Hệ quả và điều kiện đổi hướng.** Membership mở quyền xem toàn bộ phiếu trong hàng đợi, kể cả ghi chú theo ADR-016. Giới hạn danh sách người được cấp, kiểm tra quyền sau thu hồi và có công tắc dừng cấp khi audit lỗi. Pilot với một nhóm và tối đa hai thay đổi thành viên/tháng có thể dùng quy trình có kiểm soát trong công cụ vận hành, tránh xây màn hình quản trị đầy đủ. Khi có từ hai nhóm xử lý thực tế hoặc trên hai thay đổi/tháng liên tiếp hai tháng, bổ sung quyền điều phối Lead, chuyển nhóm và hành trình thu hồi có kiểm thử. Các nhánh đó cần kiểm toán tác động tới ghi chú và các URL đã phát.

### Should-have sau nghiệm thu MVP

#### [BIZ-04][Medium][CONFIRMED] Phiếu có Priority nhưng chưa có hợp đồng đo thời hạn phản hồi và xử lý

Vị trí `ai-it-service-desk/src/backend/Modules/Ticketing/Domain/Ticket.cs :: Ticket.Resolve`, dòng 195–202.

```csharp
    {
        if (Status != TicketStatus.InProgress)
        {
            throw new InvalidOperationException($"Cannot resolve ticket in status {Status}");
        }

        Status = TicketStatus.Resolved;
        UpdatedAt = now;
```

`Resolve` gọi writer ghi timeline trong cùng lần cập nhật. `UpdatedAt` lại có thể thay đổi ở các lệnh sau. `TicketCommandGuard.SaveWithSystemAuditAsync` hiện ghi một bình luận công khai mang thông điệp hệ thống, chưa có loại sự kiện ổn định dùng cho đo thời hạn. Đối chiếu `Ticket`, `TicketDto`, các route Ticketing, schema và roadmap nghiệp vụ trong kho. Hiện chưa có hạn phản hồi đầu, hạn xử lý, phiên bản policy hay số liệu vi phạm được phục vụ bởi Backend. Staff còn có thể dùng Priority và timeline để xem tình hình thủ công. [TicketDto](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Application/Contracts/TicketDto.cs) · [Ghi timeline](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Application/Common/TicketCommandGuard.cs) · [Phạm vi MVP](../../project/mvp.md).

**Tác động nếu bỏ qua.** Khi có cam kết hỗ trợ, vận hành phải đối chiếu thủ công và khó phân biệt một bình luận hệ thống với phản hồi thật của staff. Mở lại nhiều lần gây nhầm giữa sửa xong lần đầu và lần giải quyết hiện tại.

**Đặc tả tối thiểu.** Khi mở phạm vi, ghi sự kiện có kiểu và thời điểm UTC cho `Submitted`, phản hồi công khai đầu tiên của staff, `Resolved` và `Reopened`. `TicketServiceTarget` giữ phiên bản policy, hai mốc hạn và chu kỳ giải quyết. Mốc phản hồi đầu chỉ được ghi một lần. Ghi lại các chu kỳ khi mở lại và phân biệt dữ liệu lịch sử chưa có sự kiện với số đo mới. Hiển thị mức ưu tiên và số ca quá hạn cho đội triage. Giữ vòng đời hiện tại cho tới khi DEC-03/04/05 làm rõ pause, resume và reopen.

**Hệ quả và điều kiện đổi hướng.** Policy cố định UTC ít phức tạp, có thể tạo hạn sai nếu dùng như lịch trực. Bật đo nội bộ trước khi dùng làm cam kết, phản ánh dữ liệu cũ là chưa xác định. Thực hiện khi có cam kết thời gian được duyệt hoặc đạt 100 phiếu/tháng trong hai tháng. Nếu một tháng đo cho thấy trên 10% ca cần dừng đồng hồ vì chờ người dùng, chốt trạng thái chờ, lịch làm việc và khôi phục đồng hồ trước khi công bố số liệu SLA.

#### [BIZ-05][Medium][CONFIRMED] Người xử lý chưa thể quyết định áp dụng gợi ý phân loại trên dữ liệu phiếu hiện hành

Vị trí `ai-it-service-desk-web/src/features/ai-assistance/components/WorkspaceTriagePanel.tsx :: WorkspaceTriagePanel`, dòng 15–17.

```tsx
export function WorkspaceTriagePanel({ ticketId, onTicketChanged }: WorkspaceTriagePanelProps) {
  return <AgentReviewPanel key={ticketId} result={null} ticketRevision={null} onDecided={onTicketChanged} />;
}
```

Màn hình bảo toàn trải nghiệm xử lý thủ công và hiển thị trạng thái chưa bật. Aggregate `AISuggestion` đã có `Pending`, `Accepted`, `Overridden`, `Rejected`, `Expired` cùng người/thời điểm duyệt. `AIAnalysis` giữ `InputHash` và revision để truy vết. `TriagePolicy` giữ phiếu `SEC` cho triage thủ công. Bảng route hiện hành không cho người dùng đọc đề xuất gắn với phiếu hoặc lưu quyết định. [Suggestion aggregate](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/AIAssistance/Domain/AISuggestion.cs) · [Analysis aggregate](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/AIAssistance/Domain/AIAnalysis.cs) · [Rào chắn triage](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/AIAssistance/Domain/TriagePolicy.cs).

**Tác động nếu bỏ qua.** Đội vẫn xử lý phiếu thủ công nhưng không đo được chất lượng gợi ý, nguyên nhân override hoặc hiệu quả giảm thao tác. Bật UI trước khi có nguồn sự thật cho quyết định có thể làm người dùng tin rằng một lựa chọn đã áp dụng.

**Đặc tả tối thiểu.** Chủ dự án chốt DEC-09 về vị trí của triage trong vòng đời. Dùng lại `AIAnalysis` và `AISuggestion`. Người có quyền theo nhóm/phiếu xem đề xuất, chấp nhận, từ chối hoặc chỉnh với lý do. Điều kiện áp dụng gồm đề xuất đang chờ, nội dung đầu vào hiện tại còn khớp hash, revision lệnh hiện tại và trạng thái phiếu phù hợp. Phân biệt hash dùng cho độ mới của dữ liệu phân loại với revision dùng để chống ghi đè đồng thời. Ghi nguyên tử quyết định, thay đổi trường cho phép và bằng chứng audit. Phiếu `SEC` chuyển luồng thao tác thủ công. Backend tính Priority từ Impact/Urgency. Thao tác duyệt chỉ chọn giá trị nghiệp vụ đã duyệt và giữ sự phân công dưới quyền điều phối Backend.

**Hệ quả và điều kiện đổi hướng.** Ghi quyết định tăng công việc cho Agent và dữ liệu cần lưu giữ. Bật theo nhóm qua cờ tính năng sau khi có chính sách và tập đánh giá ít nhất 100 phiếu đã gán nhãn, trong đó ít nhất 20 phiếu nhóm nhạy cảm hoặc SEC. Ngưỡng đề xuất là tối thiểu 90% đồng thuận nhãn tổng trên tập đánh giá và 0 ca SEC tự áp dụng. Nếu không đạt hoặc thời gian triage trung vị không giảm ít nhất 15% sau thí điểm, tắt UI quyết định qua cờ và giữ quy trình thủ công. Cần tối thiểu hai người review lại chất lượng nhãn trước khi quy kết tỷ lệ thấp cho mô hình. [DEC-09](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/docs/architecture/pending-business-decisions.md).

## 5. Kết quả phản biện và giới hạn

| Câu hỏi nghiệp vụ | Bằng chứng và phán quyết |
| --- | --- |
| Hai thao tác phân công/đóng chạy đồng thời với cùng revision có thể cùng ghi thành công? | Kiểm `expectedRevision` trong Application, ánh xạ `xmin` trong EF Core và xử lý `DbUpdateConcurrencyException` khi lưu. Luồng trạng thái lưu cập nhật và bản ghi timeline trong cùng một `SaveChangesAsync`. Bác bỏ nghi vấn ghi đè mù hoặc commit tách hai bước trên đường ghi này. |
| Có thể phát lại khóa tạo phiếu để nhận dữ liệu của Requester khác? | Biên nhận được giới hạn theo Requester, phương thức, tài nguyên và key hash, kiểm fingerprint, kiểm lại quyền sở hữu, giao dịch/khóa PostgreSQL cho nhiều replica. Bác bỏ cáo buộc cache toàn cục của mốc lịch sử. Bảo đảm áp dụng cho khóa được gửi và biên nhận còn hạn, mặc định 10 phút. |
| Bình luận công khai có thể đua với đóng phiếu qua lần kiểm trạng thái đầu tiên? | Đường `AddToOpenTicketAsync` kiểm lại bên trong giao dịch có khóa `FOR SHARE` trước khi ghi. Bác bỏ lỗ hổng chỉ kiểm trước giao dịch cho bình luận công khai. Ghi chú nội bộ trên phiếu kết thúc là lựa chọn hiện hành. |
| Hai xác nhận tệp đồng thời có thể độc lập vượt quota của cùng phiếu? | `PostgresTicketAttachmentStore` gọi `TicketRowLock.RequireOpenAsync` với `serializeWrites: true` và tính tổng kích thước/tệp trong giao dịch. `TicketAttachment` áp 10 tệp và 50 MiB đã xác nhận mỗi phiếu. Quota grant đang chờ và retention thuộc quyết định riêng. |
| Quota thanh toán và cách ly tenant có bị bỏ qua? | Sản phẩm nội bộ một tổ chức có nhóm/phòng ban và quyền theo phiếu. Billing, quota theo tenant và event/webhook nhà cung cấp thanh toán không áp dụng. Phạm vi nhóm chịu ADR-016. Đối soát các rủi ro bảo mật, tránh xem `Department` là ranh giới tenant. |
| Có bằng chứng về hiệu quả SLA hay giá trị gợi ý phân loại không? | Kiểm toán đọc mã và đối chiếu thị trường, chưa có log triển khai, số liệu vận hành, dữ liệu mẫu có nhãn hoặc phiên phỏng vấn để xác nhận các ngưỡng đề xuất. |

Tệp đối chiếu cho bốn câu hỏi đầu: [Command guard](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Application/Common/TicketCommandGuard.cs) · [Ticket writer](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Infrastructure/PostgresTicketWriter.cs) · [Timeline store](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Infrastructure/PostgresTicketTimelineStore.cs) · [Khóa theo phiếu](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Infrastructure/TicketRowLock.cs) · [Attachment store](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Infrastructure/PostgresTicketAttachmentStore.cs) · [Giới hạn đính kèm](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Domain/TicketAttachment.cs).

<!-- PHASE_COMPLETE -->
