# Bốn ca dễ định tuyến sai

Đối chiếu ngày 21/11/2026. University of Michigan (U-M) công bố hướng dẫn vận hành cho cả bốn ca. Northwestern Feinberg bổ sung một ca có quy trình duyệt quyền thư mục mạng rõ ràng. Các mã và đội ở phần suy luận là phương án thử nghiệm cho SupportFlow.

## 1. Quên mật khẩu của chính mình

### Takeaway

U-M ưu tiên khôi phục tài khoản tự phục vụ, với đầu mối hỗ trợ khi người dùng chưa thiết lập phương thức khôi phục hoặc không thể hoàn tất.

### Cited Findings

- U-M hướng dẫn đặt lại mật khẩu UMICH qua Okta nếu đã cấu hình thông tin khôi phục. Người chưa cấu hình có thể gửi biểu mẫu cập nhật hoặc liên hệ ITS Service Center. Điểm Tech Help hỗ trợ trực tiếp và xác minh danh tính nhưng nhân viên ở đó không có quyền quản trị tài khoản. [Hướng dẫn khôi phục mật khẩu U-M](https://teamdynamix.umich.edu/TDClient/30/Portal/KB/Article/10865/Resetting-a-Forgotten-UMICH-Password)
- Backend mô tả `ACC` bao gồm tài khoản và phân quyền truy cập. Web hiển thị “Tài khoản & Mật khẩu”. [Mã Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Domain/TicketCategories.cs) · [Nhãn Web](https://github.com/supportflow-ai/ai-it-service-desk-web/blob/docs/dong-bo-tai-lieu-2026-11-21/src/features/tickets/model/ticketCategories.ts)

### Inferences

- Ca kiểm thử “tôi quên mật khẩu” → `ACC` → hiển thị hướng dẫn tự khôi phục. Nếu cần người hỗ trợ, đề xuất IT Helpdesk. Tiếp nhận hỗ trợ và thẩm quyền xác minh/đặt lại tài khoản là hai phép kiểm riêng.

### Gaps

- Tài liệu công khai không công bố mã phân loại ticket nội bộ hay đội xử lý cuối của mọi trường hợp ngoại lệ.

## 2. Xin quyền vào thư mục mạng đã có

### Takeaway

Tách quyền chưa được cấp khỏi lỗi sử dụng quyền đã có. Chủ tài nguyên tham gia quyết định cấp quyền. Đường khắc phục phụ thuộc nguyên nhân và có thể thuộc kết nối, tài khoản hoặc nền tảng lưu trữ.

### Cited Findings

- Ở U-M MiStorage, quản trị viên của share cấp quyền người dùng. Với CIFS, quản trị viên đặt quyền sau khi ITS tạo vùng lưu trữ. [U-M MiStorage](https://its.umich.edu/computing/backup-storage/mistorage/getting-started)
- Northwestern Feinberg quy định chỉ chủ thư mục có thể gửi yêu cầu truy cập thư mục FSMResFiles. Người cần quyền liên hệ quản trị viên đơn vị, quản lý phòng thí nghiệm hoặc người phụ trách nghiên cứu. Yêu cầu ghi đường dẫn, định danh người cần quyền và loại quyền. Hướng dẫn kết nối lại đến cùng ổ mạng nêu VPN là điều kiện ở một số bối cảnh và dẫn về Feinberg IT khi cần trợ giúp. [Cấp quyền FSMResFiles](https://services.northwestern.edu/TDClient/30/Portal/Requests/Service/160/File-and-Folder-Access) · [Kết nối hoặc kết nối lại FSMResFiles](https://services.northwestern.edu/TDClient/30/Portal/KB/Article/1595/Feinberg-Connecting-to-the-FSMResFiles-Server)

### Inferences

- Ca kiểm thử “xin quyền đọc thư mục X lần đầu” → đề xuất tạm gắn `ACC` theo nghĩa phân quyền số ở Backend, nhánh cấp quyền tài nguyên, để Access Support tiếp nhận nếu đội hoạt động. Quyết định cấp quyền thuộc chủ tài nguyên hoặc người được ủy quyền. Helpdesk không duyệt thay vì phiếu cùng mã với ca quên mật khẩu.
- Ca “hôm qua còn vào được thư mục X” → hỏi phạm vi ảnh hưởng và hiện trạng quyền. Nếu VPN hỏng thì `VPN`, nếu kết nối mạng nói chung hỏng thì `NET`, nếu sự cố riêng tài khoản/quyền đã cấp thì xét `ACC`. Khi thiếu căn cứ, giữ `MANUAL_TRIAGE`. Định tuyến chỉ dựa trên một Category chưa đủ để phân biệt hai đội nhận ca `ACC`. Cho người trực chọn tay đến khi thống nhất tín hiệu phân nhánh hoặc mã.

### Gaps

- Ghép “cấp quyền số” với `ACC` là cách dùng thử, cần duyệt ở TEAM-03 và đồng nhất nhãn Web, rubric TL04 cùng ca kiểm thử AI. Nguồn công khai xác nhận luồng yêu cầu quyền và hướng dẫn sửa kết nối, không công bố cấu hình định tuyến chi tiết của mọi lỗi thư mục.

## 3. Xin cấp quyền thẻ ra vào

### Takeaway

U-M School of Dentistry có mục Facilities riêng trong hệ thống phiếu cho quyền cửa tòa nhà, với người gửi có thẩm quyền và điều kiện duyệt theo phạm vi.

### Cited Findings

- Quy trình School of Dentistry nhận yêu cầu qua `DENT-Facilities MCard Access`. Trưởng đơn vị hoặc người được ủy quyền gửi yêu cầu. Cấp mới và quyền đặc biệt có điều kiện phê duyệt, và thủ tục này tách cấp quyền mới với thẻ thay do mất hoặc hết hạn. [Quy trình MCard của U-M Dentistry](https://teamdynamix.umich.edu/TDClient/70/Portal/KB/PrintArticle?ID=12898)
- Backend mô tả `ACCESS` là thẻ từ và truy cập vật lý. Web hiện hiển thị nhãn rộng “Cấp quyền truy cập”. [Mã Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/Ticketing/Domain/TicketCategories.cs) · [Nhãn Web](https://github.com/supportflow-ai/ai-it-service-desk-web/blob/docs/dong-bo-tai-lieu-2026-11-21/src/features/tickets/model/ticketCategories.ts)

### Inferences

- Ca “xin thêm quyền mở cửa phòng máy” → đề xuất `ACCESS`, gắn đầu mối Access Support nếu có thẩm quyền vận hành, phối hợp bên quản lý cửa/phòng để phê duyệt. Nếu thiếu đầu mối, giữ triage và bàn giao có xác nhận. Tách việc cấp quyền cửa với khôi phục tài khoản số. Tên nhãn Web nên làm rõ phạm vi vật lý nếu TEAM-03 duyệt giữ nghĩa Backend.

### Gaps

- Đây là quy trình của riêng School of Dentistry. Nguồn không xác nhận các đơn vị U-M khác dùng cùng danh mục hoặc quyền duyệt.

## 4. Máy chủ nội bộ không phản hồi

### Takeaway

U-M có cửa tiếp nhận chung và phạm vi hỗ trợ tách theo loại dịch vụ. Chữ “máy chủ” trong báo lỗi chưa xác nhận lỗi nằm ở lớp máy chủ, ứng dụng hay kết nối.

### Cited Findings

- U-M hướng khách hàng MiServer có máy chủ ảo mất phản hồi và cần trợ giúp ngay đến ITS Service Center. Có trực khôi phục dịch vụ liên tục. Với MiServer Managed Windows, hỗ trợ gồm hệ điều hành, giám sát và sao lưu. Tài liệu loại hỗ trợ ứng dụng khỏi phạm vi. Đối với Wi-Fi, U-M có hướng dẫn chẩn đoán kết nối riêng và cũng chỉ tới ITS Service Center khi cần trợ giúp. [Hỗ trợ MiServer](https://its.umich.edu/computing/virtualization-cloud/miserver/support) · [Phạm vi MiServer Managed Windows](https://documentation.its.umich.edu/miserver/miserver-managed-windows-service-overview) · [Hướng dẫn Wi-Fi](https://documentation.its.umich.edu/content/wifi-common-troubleshooting-tips)
- Hợp đồng nghiệp vụ hiện giữ 11 mã. TL04 đề xuất dùng `OTHER` khi xác nhận máy chủ/hạ tầng nằm ngoài các mã hiện có, ghi `infra_domain=server` ở dữ liệu gán nhãn, và dùng `needs-context` khi thiếu thông tin. `SEC` qua phân loại thủ công. [TL04 và quyết định SupportTeam](../../chuan-hoa-tai-lieu-ai-service.md) · [TriagePolicy Backend](https://github.com/supportflow-ai/ai-it-service-desk/blob/docs/dong-bo-tai-lieu-2026-11-21/src/backend/Modules/AIAssistance/Domain/TriagePolicy.cs)

### Inferences

- Ca “máy chủ VM nội bộ không phản hồi với nhiều người và đường mạng vẫn hoạt động” → xác minh chủ dịch vụ, thời điểm, số người ảnh hưởng và dấu hiệu từ giám sát. Nếu xác nhận sự cố lớp VM/hạ tầng chưa có mã phù hợp, đề xuất `OTHER` kèm thông tin hạ tầng trong dữ liệu nghiệp vụ và cho người có quyền xác nhận Security & Infrastructure Support. Giữ `OTHER` chung ở `MANUAL_TRIAGE` khi thiếu điều kiện phân nhánh. Lỗi chỉ nằm ở dịch vụ ứng dụng có thể đi `SW`/Software Support. Khi xác định lỗi kết nối LAN/Wi-Fi/VPN, đi `NET`/`VPN`/Network Support. Có dấu hiệu an ninh thì phân loại thủ công theo `SEC`.
- Đưa biến thể “không vào được hệ thống” vào ca thử. Kết quả mong đợi là yêu cầu thêm căn cứ, không ép chọn một đội theo từ khóa. Các trường hợp trên là tiêu chí đề xuất, chưa phải luật triển khai hoặc kết quả pilot.

### Gaps

- Chưa có tên chủ dịch vụ và dữ liệu nguyên nhân, số lượng ca, độ nhầm nhãn hoặc khả năng đáp ứng của các đội SupportFlow. Tài liệu U-M không công bố quy tắc chuyển phiếu chi tiết hay mã nội bộ.
