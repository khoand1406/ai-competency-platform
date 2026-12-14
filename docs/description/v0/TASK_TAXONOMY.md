# Phân loại nhiệm vụ phát triển phần mềm

**SEACF — 1.0.0-personal-draft | 08/12/2026 | Bản nháp thử nghiệm cá nhân, chưa kiểm định**

## 1. Đơn vị đánh giá

Task Episode là một mục tiêu hoặc mục tiêu con kỹ thuật nhất quán trên nhánh chat được chọn. Một hội thoại có thể có nhiều task. Tách khi mục tiêu/đầu ra thay đổi đáng kể; không tách chỉ vì đổi file, prompt hoặc sửa tiếp cùng lỗi. MVP dùng đoạn liên tục; message cũ dùng làm context không đếm lại. Một prompt cũng có thể là task hợp lệ. Không cần hoàn tất mới đánh giá hành vi.

| Mã | Loại | Ví dụ | Ranh giới |
|---|---|---|---|
| REQ | Phân tích yêu cầu | Use case, acceptance | Chưa chọn thiết kế là chính |
| DES | Thiết kế | API, DB, architecture | Quyết định thiết kế là đầu ra |
| IMP | Triển khai | Viết feature, CRUD, tích hợp | Đầu ra là thay đổi code |
| DBG | Debug | Lỗi runtime, nguyên nhân | Mục tiêu là chẩn đoán/sửa lỗi |
| TST | Kiểm thử | Unit, integration, regression | Đầu ra chính là kiểm chứng |
| REV | Review/refactor | Diff, tối ưu, bảo trì | Đánh giá hoặc tái cấu trúc code |
| OPS | Vận hành | CI/CD, migration, hạ tầng | Triển khai và vận hành là chính |
| LRN | Học/nghiên cứu | Khái niệm, tài liệu, cú pháp | Mục tiêu là hiểu kiến thức |
| OTHER | Khác/chưa rõ | Ngoài kỹ thuật, thiếu ngữ cảnh | Không ép gán domain |

Một primary type, có thể có secondary types; ví dụ sửa lỗi 403 khi triển khai = DBG + OPS. Nếu tiếp theo thiết kế CI/CD như mục tiêu mới, tách. Hỏi về transaction trong lúc sửa bug vẫn cùng task nếu phục vụ chẩn đoán. Ghi lý do segmentation/classification; không cộng điểm do complexity/risk cao.

## 2. Metadata

```json
{
  "task_id":"task-001", "conversation_id":"conv-001",
  "message_ids":["m1","m2","m3"], "context_message_ids":[],
  "primary_type":"DBG", "secondary_types":["OPS"],
  "goal":"Xác định nguyên nhân API trả 403", "complexity":"MEDIUM",
  "risk_level":"HIGH", "completion_status":"IN_PROGRESS",
  "context_completeness":"PARTIAL", "source_type":"USER_SUBMITTED_CHATLOG",
  "event_time":null, "timestamp_provenance":"UNKNOWN"
}
```

Complexity: LOW/MEDIUM/HIGH/UNKNOWN, dựa số dependency và phạm vi; không đo seniority. Risk: LOW/MEDIUM/HIGH/CRITICAL/UNKNOWN dựa tác động dữ liệu, security, availability, compatibility. Cú pháp read-only thường LOW; auth/migration có thể HIGH hoặc CRITICAL. Completion: IN_PROGRESS/USER_REPORTED_COMPLETE/ARTIFACT_VERIFIED_COMPLETE/ABANDONED/UNKNOWN; chỉ dùng ARTIFACT_VERIFIED_COMPLETE khi có xác minh độc lập phù hợp, không phải lời AI. Completeness: COMPLETE/PARTIAL/UNKNOWN mô tả bản submit, không phải toàn bộ công việc. Timestamp thiếu đưa vào nhóm không ngày; không thay bằng thời gian submit để tạo trend. Task OTHER vẫn có thể có criterion áp dụng nếu có cơ hội rõ, không bắt buộc chấm.

## 3. Kiểm thử

Kiểm một hội thoại nhiều task, follow-up cùng mục tiêu, branch regenerate, chat cắt phần đầu/cuối, chỉ có một lượt, câu hỏi ngoài kỹ thuật, lỗi có nhiều mục tiêu phụ. Bảo đảm không trùng message theo thứ tự nhánh và không đếm context cũ thành task mới. Đánh giá segmentation với human review về ranh giới và lý do, không chỉ so số lượng task.
