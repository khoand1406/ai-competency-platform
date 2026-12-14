# Kết quả kiểm tra cấu hình SEACF v1.0.1

Ngày 11/12/2026. Kết quả dưới đây là kiểm thử tĩnh cấu hình và tính toàn vẹn dữ liệu, không phải kiểm định năng lực hay chạy LLM.

```text
PASS JSON Schema; YAML/JSON equivalence and rubric projection
PASS 8 dimensions, 43 catalog, 16 active, 100% weights, 9 task types, 12 AP/6 MVP
PASS 80 unique anchors; conditions/examples and matrix match Markdown
PASS status contract; 24 new synthetic fixtures, 31 partial expected criterion assertions; 12 legacy fixtures
PASS normative references; no semantic/LLM evaluation performed

PASS 4 negative schema cases: unknown criterion, out of range anchor, missing anchor, invalid matrix flag
PASS 80 ID gốc giữ nguyên, 80 ví dụ gốc giữ nguyên, 26 điều kiện anchor thay đổi
PASS legacy fixtures byte-for-byte unchanged
PASS các liên kết Markdown nội bộ tồn tại
```

**NOT_RUN:** semantic regression 24 task synthetic; re-evaluation 5 task thật; held-out benchmark; human-human agreement; evidence precision/recall; test-retest; injection/risk detector behavior.

Schema kiểm hình dạng; script kiểm liên kết và invariant. Không chứng minh nội dung anchor hợp lệ về mặt đo lường. Các kỳ vọng regression là đề xuất chưa qua adjudication.
