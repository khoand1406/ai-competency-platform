# SEACF — Bộ đặc tả tiếng Việt cho thử nghiệm cá nhân

**Phiên bản:** 1.0.0-personal-draft | 08/12/2026

Dự án tự học đánh giá cách sử dụng AI khi phát triển application bằng chatlog tự nguyện. Chưa triển khai cho công ty, chưa có đánh giá nhân viên, chưa dùng dữ liệu nội bộ. Mục đích hiện tại là học, thử nghiệm Evaluation Engine và chuẩn bị demo. Các tài liệu là đặc tả dự thảo; không phải framework đã kiểm định.

## Tài liệu

| Tài liệu | Vai trò | Trạng thái |
|---|---|---|
| [FRAMEWORK_SPECIFICATION](docs/02-framework/FRAMEWORK_SPECIFICATION.md) | 8 nhóm, 43 tiêu chí danh mục, 16 active | Bản nháp tiếng Việt |
| [RUBRIC_SPECIFICATION](docs/02-framework/RUBRIC_SPECIFICATION.md) | 80 anchor, 80 ví dụ, ranh giới | Bản nháp tiếng Việt |
| [ANTI_PATTERN_CATALOG](docs/02-framework/ANTI_PATTERN_CATALOG.md) | 12 rủi ro, 6 detector MVP | Bản nháp |
| [TASK_TAXONOMY](docs/02-framework/TASK_TAXONOMY.md) | 9 loại task, metadata | Bản nháp |
| [APPLICABILITY_MATRIX](docs/02-framework/APPLICABILITY_MATRIX.md) | 16×9 ma trận, điều kiện | Bản nháp |
| [SCORING_METHODOLOGY](docs/02-framework/SCORING_METHODOLOGY.md) | Điểm, độ phủ, gate, trend | Bản nháp |
| [EVIDENCE_SPECIFICATION](docs/02-framework/EVIDENCE_SPECIFICATION.md) | Provenance, trạng thái, JSON | Bản nháp |
| [AI_USAGE_POLICY](docs/02-framework/AI_USAGE_POLICY.md) | Quyền riêng tư, dữ liệu cá nhân | Bản nháp |
| [ANNOTATION_GUIDELINE](docs/02-framework/ANNOTATION_GUIDELINE.md) | Hướng dẫn tự gán nhãn, review | Bản nháp |
| [FRAMEWORK_VALIDATION_REPORT](docs/02-framework/FRAMEWORK_VALIDATION_REPORT.md) | Kế hoạch và biểu mẫu metric | NOT_RUN |
| [Dataset](datasets/README.md) | 12 fixture synthetic + mẫu nhãn | Chưa có gold thật |

## Thứ tự làm việc trước coding

1. Đọc framework và rubric; review 16 tiêu chí, quy tắc null và ranh giới.
2. Review taxonomy, applicability, evidence, scoring, anti-pattern và policy.
3. Dùng fixture để thử LLM thủ công; ghi output và lỗi, không coi kỳ vọng là kết quả đã đạt.
4. Thu thập 30–50 task cá nhân đã che, tự gán nhãn trước AI; mời reviewer độc lập nếu có. Tách calibration và benchmark thật.
5. Chạy manual PoC, ghi metric vào validation report, xử lý lỗi quan trọng, chốt version thử nghiệm.
6. Bắt đầu coding CLI offline; sau đó mới làm API/database/UI nếu engine có tính khả thi.

## Quyết định thay đổi so với bản trước

Giữ nguyên ID, 8 trọng số, 43 danh mục, 16 tiêu chí active, 80 anchor, 9 loại task, 12 anti-pattern và scoring mặc định. Chuyển phần mô tả quy phạm sang tiếng Việt, giữ mã và enum tiếng Anh để dùng cho implementation. Tách đặc tả chuyên sâu thành tài liệu riêng để tránh lặp; đây là bản bản địa hóa và tái cấu trúc theo phạm vi mới, không phải bản dịch từng câu. Thay policy doanh nghiệp bằng policy thử nghiệm cá nhân; self-review được ghi rõ, không giả là reviewer độc lập. Gate và threshold vẫn là giả thuyết. Chưa chọn LLM provider, chưa xác nhận retention, chưa thực hiện pilot.

## Giới hạn và định hướng công ty

Không đánh đồng sử dụng AI nhiều với phụ thuộc, không đo năng suất/kỹ năng độc lập từ chatlog. Demo bằng dữ liệu giả hoặc cá nhân được làm sạch, minh họa bằng chứng, rủi ro và abstention. Trước khi áp dụng nội bộ công ty cần pilot độc lập, phê duyệt governance, bảo mật, mục đích và người dùng tự nguyện; không sử dụng điểm này cho KPI/lương/kỷ luật.
