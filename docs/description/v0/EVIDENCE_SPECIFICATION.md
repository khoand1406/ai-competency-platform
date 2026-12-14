# Đặc tả bằng chứng và hợp đồng dữ liệu

**SEACF — 1.0.0-personal-draft | 08/12/2026 | Bản nháp thử nghiệm cá nhân, chưa kiểm định**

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
  "framework_version":"1.0.0-personal-draft", "rubric_version":"1.0.0-personal-draft",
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
