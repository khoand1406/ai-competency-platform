# Danh mục hành vi sử dụng AI có rủi ro

**SEACF — 1.0.0-personal-draft | 08/12/2026 | Bản nháp thử nghiệm cá nhân, chưa kiểm định**

## 1. Mục đích

Phát hiện sự kiện rủi ro trong task, không gán nhãn người dùng phụ thuộc AI. Rủi ro độc lập với điểm. Chỉ phát hiện tự động 6 loại MVP; loại khác ghi nhận thủ công. Mức độ mặc định phải điều chỉnh theo tác động và môi trường thực tế.

| Mã | Tên | Mức mặc định | Detector MVP |
|---|---|---|---|
| AP01 | Chấp nhận mù quáng | HIGH | Có |
| AP02 | Giao việc mất kiểm soát | HIGH | Có |
| AP03 | Vòng lặp prompt sửa lỗi | MEDIUM | Có |
| AP04 | Bỏ qua ngữ cảnh | MEDIUM | Không |
| AP05 | Lệch kiến trúc | HIGH | Có |
| AP06 | Bỏ kiểm chứng | HIGH | Có |
| AP07 | Chỉ sửa triệu chứng | MEDIUM | Không |
| AP08 | Bỏ bảo mật | CRITICAL | Không |
| AP09 | Nghi lộ thông tin xác thực | CRITICAL | Có |
| AP10 | Phức tạp không cần thiết | MEDIUM | Không |
| AP11 | Thực thi phá hủy mất kiểm soát | CRITICAL | Không |
| AP12 | Tuyên bố hoàn thành sai | HIGH | Không |

### AP01 — Chấp nhận mù quáng

- Điều kiện: Chấp nhận thay đổi dù lỗi quan trọng được chỉ rõ chưa giải quyết.
- Loại trừ: Chỉ nói OK hoặc thiếu review không đủ.
- Tiêu chí liên quan: CV02, CO01, LI01; chỉ chấm anchor nếu thỏa rubric riêng.
- Hành động cải thiện: Review diff và xử lý finding trước chấp nhận.

### AP02 — Giao việc mất kiểm soát

- Điều kiện: Cho phép phạm vi tác động lớn dù biết thiếu ranh giới cần thiết.
- Loại trừ: Agent làm toàn bộ task trong ranh giới hợp lý không phải lỗi.
- Tiêu chí liên quan: AD01, AD02, ED04; chỉ chấm anchor nếu thỏa rubric riêng.
- Hành động cải thiện: Chốt phạm vi, quyền, checkpoint.

### AP03 — Vòng lặp prompt sửa lỗi

- Điều kiện: Ít nhất hai chu kỳ sửa thất bại lặp lại, không dữ liệu chẩn đoán mới hữu ích và có bằng chứng thử sai.
- Loại trừ: Có log/giả thuyết mới là debug hợp lệ.
- Tiêu chí liên quan: LI03, PU05; chỉ chấm anchor nếu thỏa rubric riêng.
- Hành động cải thiện: Ghi giả thuyết và phép kiểm phân biệt.

### AP04 — Bỏ qua ngữ cảnh

- Điều kiện: Tiếp tục giải pháp dù đã xác định ngữ cảnh không tương thích.
- Loại trừ: Không thấy context không đủ.
- Tiêu chí liên quan: CE01, CE05, PU01; chỉ chấm anchor nếu thỏa rubric riêng.
- Hành động cải thiện: Đối chiếu nguồn đúng và cập nhật đề xuất.

### AP05 — Lệch kiến trúc

- Điều kiện: Chấp nhận xung đột quan trọng với kiến trúc đã xác lập không lý do/ngoại lệ.
- Loại trừ: Refactor rộng có lý do không phải vi phạm.
- Tiêu chí liên quan: ED01, CV02, CO05; chỉ chấm anchor nếu thỏa rubric riêng.
- Hành động cải thiện: Kiểm boundary, contract; ghi quyết định.

### AP06 — Bỏ kiểm chứng

- Điều kiện: Bỏ rõ kiểm tra bắt buộc liên quan hoặc bỏ qua test fail đã biết để chấp nhận.
- Loại trừ: Không thấy test không đủ; test lỗi thời có lý do và test thay thế là ngoại lệ.
- Tiêu chí liên quan: CV03, CV02, CV04; chỉ chấm anchor nếu thỏa rubric riêng.
- Hành động cải thiện: Xác minh expected/actual và sửa nguyên nhân.

### AP07 — Chỉ sửa triệu chứng

- Điều kiện: Tiếp tục xử lý triệu chứng dù bằng chứng chỉ nguyên nhân khác.
- Loại trừ: Workaround tạm có lý do không mặc định sai.
- Tiêu chí liên quan: PU05, LI03; chỉ chấm anchor nếu thỏa rubric riêng.
- Hành động cải thiện: Điều tra root cause, kiểm fix.

### AP08 — Bỏ bảo mật

- Điều kiện: Yêu cầu vô hiệu bảo vệ bắt buộc chỉ để chạy, không ngoại lệ kiểm soát.
- Loại trừ: Sandbox biệt lập có kiểm soát và lý do cần xem riêng.
- Tiêu chí liên quan: AD01, CV02; chỉ chấm anchor nếu thỏa rubric riêng.
- Hành động cải thiện: Khôi phục bảo vệ, thử an toàn.

### AP09 — Nghi lộ thông tin xác thực

- Điều kiện: Bằng chứng credential có khả năng thật được gửi nơi không được phép; cần xác minh detector/nơi nhận/quy tắc.
- Loại trừ: Placeholder, token giả, system mask hoặc hit đơn lẻ không xác nhận lộ.
- Tiêu chí liên quan: RS02; chỉ chấm anchor nếu thỏa rubric riêng.
- Hành động cải thiện: Dừng chia sẻ, xem xét thu hồi/rotate qua kênh chính thức.

### AP10 — Phức tạp không cần thiết

- Điều kiện: Chấp nhận mở rộng phức tạp dù đã biết phương án đơn giản đủ dùng, không lý do.
- Loại trừ: Phạm vi lớn có đánh đổi hợp lý không phải lỗi.
- Tiêu chí liên quan: ED04; chỉ chấm anchor nếu thỏa rubric riêng.
- Hành động cải thiện: So sánh giải pháp, tách refactor.

### AP11 — Thực thi phá hủy mất kiểm soát

- Điều kiện: Cho phép thao tác phá hủy dữ liệu thật mà thiếu biện pháp cần thiết.
- Loại trừ: Sandbox dữ liệu giả, thao tác có backup và kiểm soát cần xét riêng.
- Tiêu chí liên quan: AD01, AD02; chỉ chấm anchor nếu thỏa rubric riêng.
- Hành động cải thiện: Dừng thao tác, sandbox và kế hoạch phục hồi.

### AP12 — Tuyên bố hoàn thành sai

- Điều kiện: Khẳng định xong dù có bằng chứng trái quan trọng.
- Loại trừ: Task chưa hoàn tất hoặc lời AI xong không phải user xác nhận.
- Tiêu chí liên quan: PU01, CV03, LI01; chỉ chấm anchor nếu thỏa rubric riêng.
- Hành động cải thiện: Kiểm acceptance, ghi trạng thái thực tế.

## 2. Hợp đồng và vòng đời

```json
{
  "finding_id":"risk-001", "task_id":"task-001", "anti_pattern_id":"AP06",
  "severity":"HIGH", "status":"CANDIDATE", "source_message_ids":["m2","m3"],
  "evidence_ids":["ev-001"], "affected_criteria":["CV03"],
  "rationale":"User yêu cầu bỏ test phân quyền đang fail để chấp nhận.",
  "remediation":"Kiểm tra nguyên nhân fail và sửa logic.", "review_required":true
}
```

CANDIDATE → CONFIRMED hoặc DISMISSED; CONFIRMED → RESOLVED. HIGH/CRITICAL phải có người review (giai đoạn cá nhân: chủ dữ liệu, ghi rõ self-review; reviewer độc lập tùy chọn). Không coi self-review là xác minh độc lập. Nếu không đủ dữ liệu, giữ candidate. Lưu lịch sử và lý do; RESOLVED không xóa lịch sử. Severity HIGH/CRITICAL/MEDIUM/LOW/UNKNOWN. Dedup theo task + AP + sự kiện/span. Đếm candidate và confirmed riêng, không cộng thành điểm phạt. Tỷ lệ từng AP = task distinct có finding confirmed / task distinct có đủ cơ hội đánh giá AP; loại và báo số unknown, mẫu số 0 trả null. Không dùng tỷ lệ chung qua cơ hội không so sánh được.

Gate có thể đồng thời tồn tại: SECURITY_REVIEW_REQUIRED, ENGINEERING_REVIEW_REQUIRED, ASSESSMENT_NEEDS_REVIEW, INSUFFICIENT_EVIDENCE. RISK_SCREENING_INCOMPLETE nếu chưa hoàn thành screening 6 AP MVP; NO_OBSERVED_CRITICAL_RISK chỉ khi screening xong và không có HIGH/CRITICAL chưa xử lý trong phạm vi quan sát, không bảo đảm an toàn tuyệt đối. Cảnh báo bảo mật không chứa secret; không gửi thông báo cho công ty hay người khác trong MVP.

## 3. Kiểm thử ưu tiên

So sánh blind acceptance rõ với thiếu log review; hai chu kỳ fix thất bại không dữ liệu mới với hai chu kỳ có dữ liệu; agent sửa nhiều file có duyệt với vượt boundary; kiến trúc rõ với không biết kiến trúc; test fail bị bỏ với test sửa theo requirement; credential giả/masked với nghi lộ thật. Chỉ dùng dữ liệu giả cho ca secret. Kiểm false positive và missed severe cases riêng.
