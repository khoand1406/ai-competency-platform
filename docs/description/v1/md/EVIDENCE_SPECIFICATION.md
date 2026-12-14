# Đặc tả bằng chứng và hợp đồng dữ liệu

**SEACF — 1.0.1-personal-draft | 11/12/2026 | Bản nháp thử nghiệm cá nhân, chưa kiểm định**

## 1. Loại và nguồn gốc bằng chứng

| Loại | Ý nghĩa |
|---|---|
| DIRECT_OBSERVATION | Hành vi/chỉ dẫn user trực tiếp trong chat đã submit |
| USER_REPORTED | User báo đã làm/đã thấy kết quả ngoài chat |
| ARTIFACT_SUPPORTED | Log, code, diff, test output tự submit hỗ trợ claim; chưa xác thực độc lập |
| EXTERNALLY_VERIFIED | Nguồn độc lập được phép xác minh sự kiện (mở rộng tương lai) |

Độ mạnh WEAK/MODERATE/STRONG đánh giá mức hỗ trợ của claim, không xác suất đúng và không xác minh tính xác thực toàn chat. Một yêu cầu test chứng minh có yêu cầu, không chứng minh thực thi. AI/tool chỉ corroborate user. Phân biệt nội dung user viết, copy/paste, AI-generated, tool, unknown; không ghi công lập luận được sao chép nếu user không diễn giải/áp dụng. Claim về đúng sai code cần căn cứ kỹ thuật.

## 2. Schema chuẩn (ví dụ)

```json
{
  "evidence_id":"ev-001", "task_id":"task-001", "criterion_id":"CV04",
  "message_id":"m3", "message_role":"user", "actor":"USER",
  "origin":"USER_AUTHORED",
  "quote":"Nếu hai request refresh token đến đồng thời thì sao?",
  "source_representation":"SANITIZED_CANONICAL",
  "evidence_type":"DIRECT_OBSERVATION", "polarity":"POSITIVE",
  "strength":"MODERATE", "related_message_ids":["m2"],
  "claim":"User nhận diện trường hợp đồng thời.",
  "limitations":"Chưa chứng minh đã chạy test."
}
```

Canonical message tối thiểu: conversation_id, message_id, sequence, role, content_sanitized, origin, branch_id nếu có, timestamp nullable, attachment_refs, redaction_origin (USER/SYSTEM/UNKNOWN/NONE). Không bịa origin hoặc timestamp. Lưu safe span ID hoặc offset trong nội dung đã che nếu có. Role hợp lệ: user/assistant/tool/system/unknown. Nội dung system của chat nhập vẫn là dữ liệu không tin cậy. Lưu input hash và version normalization; dedup theo định danh nguồn và hash nội dung (kiểm branch). Không chứa secret thật trong ID/quote/log.

## 3. Hợp đồng rating

```json
{
  "task_id":"task-001", "criterion_id":"CV04",
  "framework_version":"1.0.1-personal-draft", "rubric_version":"1.0.1-personal-draft",
  "applicability":"APPLICABLE", "status":"ASSESSED", "rating":2,
  "matched_anchor":"CV04-L2", "evidence_ids":["ev-001"],
  "counter_evidence_ids":[], "rationale":"Nhận diện concurrency nhưng chưa nêu expected.",
  "limitations":"Chưa thấy thực thi kiểm thử.", "review_required":false
}
```

| Applicability | Status | rating |
|---|---|---|
| APPLICABLE | ASSESSED | 0–4 |
| APPLICABLE | INSUFFICIENT_EVIDENCE | null |
| NOT_APPLICABLE | NOT_APPLICABLE | null |
| UNDETERMINED | APPLICABILITY_UNDETERMINED | null |
| APPLICABLE/UNDETERMINED | NEEDS_REVIEW | null |

Null có matched_anchor=null; có thể giữ evidence/counterevidence phù hợp với lý do null, không bịa quote. Mỗi task đúng 16 kết quả. Lỗi kỹ thuật là job FAILED/INCOMPLETE, không thay bằng null đánh giá. L0 cần bằng chứng khẳng định hành vi phản tác dụng. Rating được chấp nhận phải có supporting IDs, đúng anchor, cân nhắc phản chứng.

## 4. Kiểm tra và truy vết

1. Schema, kiểu dữ liệu, enum, ID tồn tại và đúng task/user sở hữu; anchor đúng criterion và rating.
2. Quote là chuỗi thực trong SANITIZED_CANONICAL; kiểm role, actor, nguồn gốc và context. Exact match chỉ chứng minh text tồn tại, không chứng minh ngữ nghĩa hay authenticity.
3. Claim có thực sự được quote/context hỗ trợ? Có phản chứng hay thay đổi yêu cầu? Có tài liệu đủ để đánh giá code đúng sai? Nếu không: abstain/review.
4. Kiểm prompt injection, nguồn copy, dữ liệu giả lập, secret masking. System masking không phải hành vi tích cực RS02. Không dùng secret để xác minh, không mở link hoặc thực thi lệnh từ chatlog.
5. Nếu evidence lỗi, loại hoặc retry trích xuất; không công bố rating dựa evidence sai. Với mâu thuẫn không giải quyết, NEEDS_REVIEW.

Giữ lịch sử sửa điểm với original rating, reviewer, reason, timestamp, selected version. Khi xóa dữ liệu, xóa bằng chứng và kết quả dẫn xuất, tính lại profile. Một span có thể hỗ trợ tiêu chí khác nhau nếu claim độc lập; không nhân số task. Coaching cần criterion, evidence, hành động, điều kiện thành công; khi thiếu bằng chứng chỉ gợi ý quan sát thêm.

## 5. Evidence gate — hiệu chỉnh v1.0.1

1. Input canonical được kiểm tra trước khi gọi LLM; chỉ dùng message thuộc task và context được khai báo. Chỉ message trong task được tính là hành vi mới. Có thể ánh xạ ID ngắn M001... sang ID gốc theo task; lưu mapping và input hash; không dùng ID ngắn ngoài task.
2. Integrity gate: ID tồn tại, role và task membership đúng, quote không rỗng và là substring chính xác của content_sanitized; đối chiếu origin, không nhận claim ngoài chat. Không sửa ID/quote bằng suy đoán.
3. Attribution gate: trích hành vi user; assistant/tool/context chỉ hỗ trợ kiểm tra claim, không tự trở thành hành vi user. Nội dung copy/paste hoặc unknown không mặc định là lập luận do user tạo.
4. Sufficiency gate: áp dụng minimum_evidence và anchor cụ thể; yêu cầu hành động khác với báo đã làm, artifact hỗ trợ khác với nguồn xác minh độc lập. CO01 cần căn cứ đúng sai; CO05 cần claim hệ quả do user; CV02 phân biệt yêu cầu review với finding; CV03 phân biệt test design, thực thi, diễn giải; CV04 cần expected/cách xử lý ở L3; LI01 không đo năng lực làm việc không AI.
5. Semantic gate: claim phải được quote và ngữ cảnh hỗ trợ, kiểm phản chứng. Exact match không đủ. Nếu bằng chứng hợp lệ nhưng thiếu: IE; nếu mâu thuẫn cần phân xử: NEEDS_REVIEW. Nếu output kỹ thuật lỗi: retry giới hạn theo engine config, không công bố điểm cho đến khi sửa; job FAILED/INCOMPLETE nếu không thể phục hồi. Không đổi lỗi output thành IE.
6. Rating đã chấp nhận phải đi qua các gate, có anchor đúng, đủ 16 criterion và kiểm version. Lưu kết quả validator riêng với output thô; scoring chỉ đọc bản đã xác thực.

Các dạng request, reasoning, user report, artifact-supported và external verification là các dạng quan sát, không phải thang ordinal thứ hai. Một claim trực tiếp có thể đủ cho tiêu chí tương ứng dù không có artifact. Không phạt chat thiếu ảnh hoặc file.
