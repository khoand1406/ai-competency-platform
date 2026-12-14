# Kế hoạch và biểu mẫu báo cáo kiểm định

**SEACF — 1.0.0-personal-draft | 08/12/2026 | Bản nháp thử nghiệm cá nhân, chưa kiểm định**

## 1. Trạng thái hiện tại

**NOT_RUN — chưa thực hiện pilot.** Tài liệu là kế hoạch và biểu mẫu báo cáo, không phải kết quả kiểm định. Chưa có chatlog thực được gán nhãn, chưa chạy LLM, chưa có reviewer độc lập; fixture synthetic đi kèm chỉ kiểm hợp đồng và edge case. Không tuyên bố đạt độ chính xác.

## 2. Thiết kế thử nghiệm

- 30–50 task cá nhân đã che làm pilot đầu, mở rộng theo khả năng và độ phủ tiêu chí. Tách calibration/held-out theo conversation/project, không tune trên held-out. Giữ synthetic suite riêng.
- Tự gán nhãn trước LLM; nếu có thể mời reviewer kỹ thuật độc lập, đánh giá cùng rubric và giữ nhãn trước adjudication. Ghi số cặp đủ điểm và số abstain.
- Manual PoC: phân task → applicability → evidence → judge → validation → scoring. Chạy lại cùng input/config để đo stability. So sánh nhiều model chỉ nếu ngân sách cho phép; pin version/config.
- Rà ca short prompt, agentic workflow có kiểm soát, review ngoài chat, injection, masking do hệ thống, test fail, task trùng, data thiếu. Kiểm rủi ro nghiêm trọng riêng, không dùng secret thật.

## 3. Chỉ số và mục tiêu pilot (đề xuất)

| Chỉ số | Định nghĩa | Mục tiêu thử | Thực tế |
|---|---|---|---|
| Source reference validity | Rating được chấp nhận có ID/quote hợp lệ | 100% | Chưa đo |
| Evidence precision | evidence claim đúng / claim trích xuất | ≥90% | Chưa đo |
| Evidence recall | evidence đúng tìm được / evidence chuẩn | Báo cáo | Chưa đo |
| Applicability macro F1 | F1 theo 3 nhãn, báo support | ≥0.85 | Chưa đo |
| Exact agreement | rating bằng reviewer / cặp cùng assessed | ≥70% | Chưa đo |
| Within-one | abs(AI − reviewer) ≤1 / cặp cùng assessed | ≥95% | Chưa đo |
| Weighted Cohen kappa | kappa trọng số bậc (chọn quadratic, ghi rõ) | ≥0.70 | Chưa đo |
| MAE | mean abs rating error trên cặp cùng assessed | Báo cáo | Chưa đo |
| Human–human agreement | cùng phép đo trên reviewer độc lập | Báo cáo | Chưa đo |
| Abstention / coverage | null theo trạng thái; độ phủ | Báo cáo | Chưa đo |
| Test-retest | tỷ lệ nhãn giống trên chạy lại cùng config | Báo cáo | Chưa đo |
| Risk precision/recall | theo AP và severity, candidate/confirmed riêng | Không bỏ qua ca nghiêm trọng đã biết trong suite | Chưa đo |
| Chi phí/latency | token, cost/task, p50/p95 | Chốt sau PoC | Chưa đo |

Mỗi metric ghi numerator/denominator, support từng criterion, uncertainty khi phù hợp. Mẫu số 0 hoặc kappa không xác định: null, không ghi 100%. Exact reference match không bảo đảm claim đúng. Chỉ agreement trên cặp assessed có thể thiên lệch; báo mismatch/null riêng. Qua suite hữu hạn không bảo đảm chống injection tuyệt đối. Không suy tính hợp lệ tổng thể từ độ đồng thuận.

## 4. Biểu mẫu kết quả (điền sau)

| Trường | Kết quả |
|---|---|
| Run/date/dataset hash | Chưa thực hiện |
| Framework/rubric/prompt/model config | Chưa chốt model/prompt |
| Số task real calibration/benchmark | 0 / 0 |
| Reviewer độc lập | Chưa có |
| Findings và bất đồng | Chưa đo |
| Chi phí và thời gian | Chưa đo |
| Quyết định | Chưa sẵn sàng chốt framework đã kiểm định |

Bảng theo criterion cần ghi số opportunity, assessed, null, evidence precision/recall, exact agreement, kappa, false L0/L4; bảng AP ghi TP/FP/FN và review status. Ghi 3 lỗi điển hình với task ID, anchor, lý do, quyết định sửa và regression test. Không chỉnh kết quả benchmark để đạt target.

## 5. Go/no-go

Cho phép bắt đầu CLI PoC khi rubric có thể sử dụng, có nhãn thủ công thử nghiệm, hợp đồng null/evidence rõ và test cơ bản đã thiết kế. Chỉ công bố profile thử nghiệm sau khi validation và privacy checks đáp ứng yêu cầu, ghi mọi giới hạn. Nếu fail source attribution, risk nghiêm trọng, injection hoặc sai null, dừng công bố và chỉnh version. Trình bày công ty dưới dạng demo tự học với hạn chế, không kết luận hiệu quả nhân sự. Pilot công ty là quyết định riêng.
