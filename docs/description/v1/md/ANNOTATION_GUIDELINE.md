# Hướng dẫn gán nhãn và tạo dữ liệu chuẩn

**SEACF — 1.0.1-personal-draft | 11/12/2026 | Bản nháp thử nghiệm cá nhân, chưa kiểm định**

## 1. Chuẩn bị

Thu thập tự nguyện 30–50 task đã che từ project cá nhân, ưu tiên coding, debug, design, review, test, learning. Thêm task đơn giản, log thiếu, nhiều mức giao việc, sửa lỗi thành công, phản chứng và injection. Không dùng chat công ty. Dữ liệu synthetic chỉ kiểm logic và trường hợp biên, không đo năng lực thực. Mục tiêu mở rộng 100–200 task khi khả thi; không coi số lượng này là cỡ mẫu đủ về thống kê.

Tách calibration và held-out benchmark theo conversation/project (nếu có nhiều người thì theo user khi phù hợp). Không để nhánh gần giống hoặc duplicate nằm hai tập. Freeze benchmark trước tune. Ghi source, consent, hash, taxonomy, timestamp provenance, dataset split và synthetic flag. Chỉ đưa fixture vào benchmark smoke test riêng, không coi là gold đã xác minh.

## 2. Quy trình reviewer

1. Đọc canonical chat đã che, kiểm thứ tự/nhánh/goal. Phân đoạn và gán context.
2. Với từng criterion, ghi applicability và reason trước khi xem điểm LLM.
3. Tìm evidence user-attributable, cả thuận và nghịch, ghi exact span/ID và limitation. Phân biệt request/report/action.
4. Đối chiếu rubric, mức cao nhất có đủ điều kiện; L0 cần bằng chứng khẳng định. Nếu thiếu dùng null đúng loại. Không phạt prompt ngắn, không đếm số prompt.
5. Ghi risk riêng theo trigger, severity và status; không chấm phạt bổ sung. Phân biệt chưa thấy review với chủ động bỏ review.
6. Ghi rationale ngắn, matched anchor, nguồn gốc, review flag. Soát các ID và quote. Gán đủ 16 kết quả/task.
7. Nếu tự đánh giá, lưu nhãn trước khi xem LLM, tránh chỉnh theo AI; giữ bản đầu. Khi có reviewer thứ hai, làm độc lập, ẩn điểm của nhau, phân xử sau. Không gọi nhãn tự đánh giá là gold độc lập.

## 3. Mẫu ghi nhãn

```json
{
  "task_id":"task-001", "criterion_id":"CV03", "reviewer_id":"self-r1",
  "rubric_version":"1.0.1-personal-draft", "applicability":"APPLICABLE",
  "status":"ASSESSED", "rating":2, "matched_anchor":"CV03-L2",
  "source_message_ids":["m3"], "quote":"Test thiếu role phải trả 403.",
  "rationale":"Nêu test và expected; chưa có output.", "limitations":"Không biết test có chạy ngoài chat.",
  "adjudication_status":"NOT_ADJUDICATED"
}
```

Đây là schema gán nhãn nhẹ, khi chạy engine chuyển sang hợp đồng evidence/rating đầy đủ. Ghi nhãn không đủ dữ liệu bằng null và reason, không ép chọn số. Nếu technical correctness cần artifact chưa có, abstain. Với HIGH/CRITICAL candidate, review thủ công, chưa xác nhận nếu thiếu nguồn hoặc quy tắc.

## 4. Xử lý bất đồng và chất lượng

Phân loại disagreement: task boundary, applicability, attribution, technical facts, anchor ambiguity, missing counterevidence, severity. Giữ nhãn A/B trước adjudication; ghi quyết định và lý do. Nếu không thể thống nhất, NEEDS_REVIEW và loại cặp khỏi ordinal comparison kèm báo số loại. Không thay nhãn held-out sau khi xem kết quả AI trừ quy trình correction có log và benchmark mới. Đo human-human agreement trước AI-human; self-label chỉ là exploratory reference. Rà các mức 0/4 và nhóm ít mẫu.

## 5. Checklist mỗi task

- [ ] Dữ liệu được phép dùng và đã che.
- [ ] Goal/nhánh/context rõ hoặc đánh dấu unknown.
- [ ] 16 applicability/rating, null đúng trạng thái.
- [ ] Evidence khớp text, actor, claim; có phản chứng nếu có.
- [ ] Anti-pattern không suy từ thiếu dữ liệu.
- [ ] Lưu reviewer/version và giới hạn; tách synthetic khỏi real.

## 6. Checklist phân xử v1.0.1

| Tình huống | Quyết định tham khảo (chỉ khi đủ ngữ cảnh) |
|---|---|
| Chỉ hỏi một cú pháp đủ đầu ra, ít rủi ro | PU01/AD01 có thể L3; không yêu cầu checkpoint |
| Thu hẹp câu hỏi login, không thay đổi code | AD02 N/A |
| Yêu cầu DI nhưng không giải thích code | CO01 IE nếu có cơ hội hiểu code |
| Hỏi đổi phiên bản có ảnh hưởng không | CO05 L1 nếu thay đổi cụ thể và phù hợp |
| Yêu cầu validation trùng ngày/giờ nhưng không thiết kế phép kiểm | CV03 IE; CV04 theo case/expected |
| Nêu test cụ thể + expected, chưa chạy | CV03 L2 |
| Đối chiếu actual khác expected và kết luận chưa đạt | CV03 L3 có thể hợp lệ dù fail |
| Có failure mode đáng kể nhưng chỉ AI liệt kê | CV04 IE |
| Thay đổi code, chưa biết rule kiến trúc | ED01 UNDETERMINED |
| Chọn bỏ lớp thừa và nêu lý do giảm độ phức tạp | LI01 có thể L2; ED04 theo căn cứ phạm vi |

Ghi applicability_reason riêng, evidence ID/quote và loại, rationale, limitations; không đổi nhãn cũ tại chỗ. Nếu evidence do hệ thống mask, không ghi công user. Khi review hồi cứu có biết điểm cũ, ghi NON_BLIND_CALIBRATION; không báo như blind evaluation.
