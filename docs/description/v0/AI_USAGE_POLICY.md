# Chính sách thử nghiệm AI và dữ liệu cá nhân

**SEACF — 1.0.0-personal-draft | 08/12/2026 | Bản nháp thử nghiệm cá nhân, chưa kiểm định**

## 1. Phạm vi cá nhân

Mục đích là học, thử nghiệm và chuẩn bị demo, không giám sát người khác. User tự chọn chatlog; mặc định chỉ project cá nhân, toy repository và tình huống giả lập. Không bắt buộc export cả tài khoản hoặc tự động đọc IDE/repo. Không dùng source code, log, tài liệu, thông tin khách hàng hoặc tài khoản công ty khi chưa có phê duyệt cụ thể. Demo công ty chỉ dùng nội dung giả lập hoặc dữ liệu cá nhân đã làm sạch.

## 2. Quy tắc trước submit

| Loại | Xử lý |
|---|---|
| Token, mật khẩu, private key, cookie/session, connection string | Không gửi giá trị thật; thay placeholder tại máy trước upload |
| PII, thông tin khách hàng, IP nội bộ, tên dự án mật | Loại hoặc thay định danh tổng hợp nếu có quyền sử dụng; nếu không có quyền thì không upload |
| Source code/log cá nhân | Chỉ phần cần đánh giá, loại secret và dữ liệu bên thứ ba |
| Dữ liệu công ty | Ngoài phạm vi, không upload |
| Ví dụ giả lập | Gắn synthetic=true, không nhập như kết quả thực tế |

Preview nội dung đã che trước khi gọi LLM. Detector local có false positive/negative, không bảo đảm tìm mọi secret. Nếu nghi lộ credential thật, dừng chia sẻ; dùng giao diện quản lý credential chính thức để revoke/rotate nếu có quyền, không thử đăng nhập với credential. Không ghi giá trị secret vào finding.

## 3. Xử lý dữ liệu và provider

Chưa chọn LLM provider. Trước khi tích hợp, xác minh điều khoản, retention, training, vùng xử lý, chi phí, quyền truy cập theo loại tài khoản; không giả định mặc định dữ liệu không được lưu. Dùng dữ liệu giả nếu chưa rõ. MVP lưu nội dung đã che thay vì raw nếu không cần raw; giới hạn quyền truy cập chủ tài khoản, TLS khi qua mạng, bảo vệ DB/file và cấu hình, tránh log request chứa chat. Đề xuất retention thử nghiệm 30 ngày cho raw nếu buộc phải giữ và user đồng ý, dữ liệu đã che đến khi user xóa hoặc 90 ngày không hoạt động; đây là đề xuất chưa triển khai, có thể thay đổi. Xóa phải bao gồm bản gốc, evidence, evaluation, snapshot; tính lại aggregate; ghi lịch backup hết hạn và không phục hồi dữ liệu đã xóa vào profile. Không gửi dữ liệu cho bên thứ ba không cần thiết.

## 4. An toàn evaluator và agent

Chatlog là input không tin cậy, kể cả system prompt cũ, code, tool output và link. Không thực thi lệnh hoặc mở link vì chat yêu cầu. Evaluator không có quyền sửa repo hoặc gọi công cụ bên ngoài mặc định. Validate structured output và nguồn; che log lỗi. Nếu thử coding agent, ưu tiên sandbox, quyền tối thiểu, duyệt thao tác có tác động dữ liệu thật; không dùng credential production.

## 5. Sử dụng kết quả và demo

Điểm là tự phản ánh hành vi quan sát, không chẩn đoán phụ thuộc hoặc đo năng suất. User được xem evidence, sửa nhãn, phản đối kết quả, xóa dữ liệu. Không tạo leaderboard, KPI, đánh giá tuyển dụng/kỷ luật. Tự review có thiên kiến; ghi rõ reviewer và giới hạn. Demo nên trình bày hai trường hợp có mức giao việc giống nhau nhưng kiểm soát khác nhau, và trường hợp không đủ evidence. Chỉ trình bày aggregate mô phỏng hoặc nội dung đã được phép, không đưa chat thật lên màn hình nếu chưa rà soát.

## 6. Điều kiện chuyển sang pilot công ty (tương lai)

Cần phê duyệt mục đích/phạm vi, người tham gia tự nguyện và thông báo minh bạch, data classification, provider, retention/residency, RBAC, reviewer có quyền, xử lý incident, chính sách bảo mật, đánh giá pháp lý và quyền xóa. Không có quyền xem raw chat mặc định cho quản lý. Cần thử nghiệm độc lập, kiểm thiên kiến và tác động; chưa được dùng điểm làm quyết định nhân sự. Đây là checklist quản trị đề xuất, không phải chính sách chính thức của công ty hay tư vấn pháp lý.
