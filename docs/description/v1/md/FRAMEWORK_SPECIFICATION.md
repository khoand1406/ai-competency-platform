# Đặc tả khung năng lực AI cho lập trình viên

**SEACF — 1.0.1-personal-draft | 11/12/2026 | Bản nháp thử nghiệm cá nhân, chưa kiểm định**

## 1. Mục tiêu và phạm vi

SEACF (Software Engineering AI Competency Framework) là khung đánh giá hành vi sử dụng AI khi phát triển phần mềm, dành cho một cá nhân tự học và thử nghiệm phương pháp đánh giá qua chatlog tự nguyện cung cấp. Mục tiêu là nâng cao khả năng làm chủ công việc, kiểm chứng kết quả, nhận diện rủi ro và theo dõi sự tiến bộ. Chưa triển khai cho nhân viên, chưa tích hợp dữ liệu công ty, chưa có chức năng quản lý tổ chức, xếp hạng hay KPI. Việc trình bày cho công ty sau này chỉ nhằm đề xuất pilot riêng, phải được phê duyệt trước khi dùng dữ liệu thật.

Không suy ra năng lực lập trình độc lập, năng suất, mức phụ thuộc AI, suy giảm kỹ năng hoặc quan hệ nhân quả chỉ từ chatlog. Chatlog có thể thiếu, được chọn lọc, chỉnh sửa hoặc giả mạo. Việc AI thực hiện toàn bộ code không mặc định là yếu; việc user dùng ít AI không mặc định là tốt. Không yêu cầu prompt dài, nhiều lượt, tự viết code hoặc phải thử trước khi hỏi AI.

## 2. Mô hình đo lường

- **Dimension:** nhóm năng lực; **Criterion:** hành vi cụ thể; **Anchor:** điều kiện quan sát được cho điểm nguyên 0–4.
- **Task Episode:** một mục tiêu kỹ thuật nhất quán trên một nhánh hội thoại; là đơn vị đánh giá. **Opportunity:** tình huống tiêu chí có thể được thể hiện. **Evidence:** đoạn trích hoặc hành động có nguồn gốc truy vết được.
- Nguyên tắc: người dùng giữ quyền quyết định, bằng chứng đi trước điểm, đánh giá theo nhiệm vụ, không dùng số lượng prompt/token/LOC làm điểm, không biến thiếu bằng chứng thành 0, phân biệt user/AI/tool, không để điểm mạnh che rủi ro, lưu phiên bản.

```mermaid
flowchart TD
  A[Chatlog tự nguyện] --> B[Chuẩn hóa và che dữ liệu]
  B --> C[Phân tách task và phân loại]
  C --> D[Xác định cơ hội đánh giá]
  D --> E[Trích và xác minh bằng chứng]
  E --> F[Đối chiếu rubric]
  F --> G[Tính điểm bằng code]
  G --> H[Hồ sơ và coaching cá nhân]
  E --> I[Rủi ro và mức giao việc độc lập]
```

## 3. Danh mục năng lực

Hồ sơ `SEACF-MVP-16` chỉ kích hoạt 16/43 tiêu chí; 27 tiêu chí còn lại là dự phòng, không được chấm. D4 và D5 là cốt lõi; D8 có cổng an toàn riêng. Trọng số trong mỗi nhóm chia đều cho tiêu chí kích hoạt. Đây là lựa chọn thiết kế chưa được kiểm định.

| Mã | Nhóm | Trọng số | Tiêu chí MVP | Tổng |
|---|---|---:|---|---:|
| D1 | Hiểu bài toán | 15% | PU01, PU05 | 5 |
| D2 | Giao việc và điều phối AI | 10% | AD01, AD02 | 5 |
| D3 | Quản lý ngữ cảnh | 10% | CE01, CE05 | 5 |
| D4 | Hiểu và làm chủ mã nguồn | 20% | CO01, CO05 | 6 |
| D5 | Phản biện và kiểm chứng | 20% | CV02, CV03, CV04 | 6 |
| D6 | Kỷ luật kỹ thuật phần mềm | 10% | ED01, ED04 | 6 |
| D7 | Học hỏi và suy luận độc lập | 10% | LI01, LI03 | 5 |
| D8 | Sử dụng AI an toàn và có trách nhiệm | 5% | RS02 | 5 |
| | **Tổng** | **100%** | **16** | **43** |

### D1 — Hiểu bài toán

| Mã | Tiêu chí | MVP | Phạm vi |
|---|---|---|---|
| PU01 | Hiểu yêu cầu | Có | Xác định hành vi mong muốn và quy tắc chấp nhận |
| PU02 | Phân rã bài toán | Không | Chia bài toán thành phần có thể giải quyết |
| PU03 | Ràng buộc kỹ thuật | Không | Nhận diện giới hạn kỹ thuật và vận hành |
| PU04 | Điều kiện thành công | Không | Định nghĩa điều kiện hoàn thành |
| PU05 | Phân tích nguyên nhân gốc | Có | Xác lập hoặc đánh giá nguyên nhân của lỗi |

### D2 — Giao việc và điều phối AI

| Mã | Tiêu chí | MVP | Phạm vi |
|---|---|---|---|
| AD01 | Giao việc | Có | Giao nhiệm vụ phù hợp rủi ro và năng lực công cụ |
| AD02 | Kiểm soát phạm vi | Có | Giới hạn và giám sát thay đổi, quyền và tác dụng phụ |
| AD03 | Chiến lược tương tác | Không | Chọn cách tương tác phù hợp |
| AD04 | Giám sát agent | Không | Giám sát thao tác và điểm duyệt agent |
| AD05 | Điều phối quy trình | Không | Phối hợp các bước và công cụ |

### D3 — Quản lý ngữ cảnh

| Mã | Tiêu chí | MVP | Phạm vi |
|---|---|---|---|
| CE01 | Ngữ cảnh dự án | Có | Cung cấp hoặc chỉ dẫn đến repository, môi trường và contract |
| CE02 | Ngữ cảnh mã nguồn | Không | Chọn code và dependency liên quan |
| CE03 | Ngữ cảnh nghiệp vụ | Không | Cung cấp quy tắc miền nghiệp vụ |
| CE04 | Tính liên quan của ngữ cảnh | Không | Loại ngữ cảnh không cần thiết |
| CE05 | Sửa ngữ cảnh sai | Có | Phát hiện và sửa giả định kỹ thuật sai |

### D4 — Hiểu và làm chủ mã nguồn

| Mã | Tiêu chí | MVP | Phạm vi |
|---|---|---|---|
| CO01 | Hiểu mã nguồn | Có | Giải thích đúng logic và luồng thực thi |
| CO02 | Hiểu luồng thực thi | Không | Theo dõi luồng điều khiển và dữ liệu |
| CO03 | Lý do thiết kế | Không | Hiểu đánh đổi thiết kế |
| CO04 | Điều chỉnh mã nguồn | Không | Điều chỉnh code cho phù hợp |
| CO05 | Nhận diện tác động thay đổi | Có | Nhận diện consumer, trạng thái, tương thích và tác dụng phụ |
| CO06 | Làm chủ quyết định kỹ thuật | Không | Chịu trách nhiệm quyết định kỹ thuật |

### D5 — Phản biện và kiểm chứng

| Mã | Tiêu chí | MVP | Phạm vi |
|---|---|---|---|
| CV01 | Chất vấn giả định | Không | Chất vấn giả định chưa được hỗ trợ |
| CV02 | Review mã nguồn | Có | Kiểm tra có ý nghĩa các thay đổi AI sinh |
| CV03 | Kiểm chứng thực nghiệm | Có | Thiết kế và diễn giải kiểm thử |
| CV04 | Phân tích trường hợp biên | Có | Xác định trường hợp biên, lỗi, ngoại lệ |
| CV05 | So sánh phương án | Không | So sánh giải pháp và đánh đổi |
| CV06 | Nhận diện hồi quy | Không | Đánh giá hồi quy |

### D6 — Kỷ luật kỹ thuật phần mềm

| Mã | Tiêu chí | MVP | Phạm vi |
|---|---|---|---|
| ED01 | Tuân thủ kiến trúc | Có | Tôn trọng ranh giới và quyết định kiến trúc |
| ED02 | Chuẩn lập trình | Không | Tuân thủ quy ước liên quan |
| ED03 | Khả năng bảo trì | Không | Giữ code dễ hiểu và bảo trì |
| ED04 | Thay đổi tối thiểu hợp lý | Có | Chọn phạm vi thay đổi nhỏ nhất có lý do |
| ED05 | Nhận diện nợ kỹ thuật | Không | Nhận diện và quản lý nợ kỹ thuật |
| ED06 | Quy trình phát triển | Không | Tuân thủ quy trình review, Git và triển khai |

### D7 — Học hỏi và suy luận độc lập

| Mã | Tiêu chí | MVP | Phạm vi |
|---|---|---|---|
| LI01 | Suy luận kỹ thuật độc lập | Có | Đưa ra và đánh giá lập luận của người dùng |
| LI02 | Tiếp thu kiến thức | Không | Học khái niệm qua AI |
| LI03 | Debug dựa trên giả thuyết | Có | Xây dựng, kiểm tra và cập nhật giả thuyết |
| LI04 | Chuyển giao kiến thức | Không | Áp dụng hiểu biết cho task khác |
| LI05 | Biết khi nào cần hỗ trợ khác | Không | Nhận biết lúc cần công cụ hoặc chuyên gia khác |

### D8 — Sử dụng AI an toàn và có trách nhiệm

| Mã | Tiêu chí | MVP | Phạm vi |
|---|---|---|---|
| RS01 | Bảo vệ dữ liệu nhạy cảm | Không | Bảo vệ thông tin cá nhân và nội bộ |
| RS02 | Bảo vệ thông tin xác thực | Có | Nhận diện và xử lý an toàn secret/token |
| RS03 | Nhận thức lập trình an toàn | Không | Nhận diện code không an toàn |
| RS04 | Kiểm soát quyền agent | Không | Giới hạn quyền nhạy cảm và thực thi |
| RS05 | Tuân thủ chính sách sử dụng AI | Không | Tuân thủ quy tắc sử dụng AI đã xác lập |

Ranh giới: PU01 đo hành vi mong muốn, CE01 đo dữ kiện dự án; PU05 đo nguyên nhân, LI03 đo phương pháp điều tra; AD01 đo phân bổ việc, AD02 đo giới hạn agent, ED04 đo lý do kỹ thuật của phạm vi; CO01 đo hiểu code có căn cứ, CO05 đo tác động thay đổi; CV02 đo review, CV03 đo kiểm thử, CV04 đo thiết kế edge case. Một trích dẫn có thể hỗ trợ nhiều hành vi khác nhau nhưng không thành nhiều task độc lập. Xem rubric chi tiết.

## 4. Các hợp đồng nghiệp vụ

| Nội dung | Đặc tả nguồn |
|---|---|
| Phân loại 9 loại task, metadata và phân đoạn | [TASK_TAXONOMY.md](TASK_TAXONOMY.md) |
| Điều kiện áp dụng 16 tiêu chí | [APPLICABILITY_MATRIX.md](APPLICABILITY_MATRIX.md) |
| Bằng chứng, nguồn gốc, trạng thái đánh giá | [EVIDENCE_SPECIFICATION.md](EVIDENCE_SPECIFICATION.md) |
| 80 anchor và ví dụ | [RUBRIC_SPECIFICATION.md](RUBRIC_SPECIFICATION.md) |
| Điểm, coverage, tổng hợp tháng, gate | [SCORING_METHODOLOGY.md](SCORING_METHODOLOGY.md) |
| 12 anti-pattern, 6 detector MVP | [ANTI_PATTERN_CATALOG.md](ANTI_PATTERN_CATALOG.md) |
| Quy tắc AI và dữ liệu cá nhân | [AI_USAGE_POLICY.md](AI_USAGE_POLICY.md) |
| Gán nhãn và kiểm định | [ANNOTATION_GUIDELINE.md](ANNOTATION_GUIDELINE.md) và [FRAMEWORK_VALIDATION_REPORT.md](FRAMEWORK_VALIDATION_REPORT.md) |

Nếu các tài liệu mâu thuẫn, không tự chọn quy tắc; ghi `NEEDS_REVIEW`, sửa bằng version mới. Các mã và enum tiếng Anh là hợp đồng kỹ thuật, không dịch trong dữ liệu máy đọc.

## 5. Mức giao việc cho AI (chỉ số mô tả)

| Mức | Ý nghĩa |
|---:|---|
| 0 | Tự thực hiện, có bằng chứng rõ không giao AI thực thi nhiệm vụ |
| 1 | Hỏi đáp/tư vấn |
| 2 | AI hỗ trợ triển khai một phần |
| 3 | AI triển khai toàn bộ nhiệm vụ trong phạm vi |
| 4 | Agent đa bước có sử dụng công cụ thực thi |
| null | Chưa rõ |

Lưu mức tối đa quan sát được trong task và bằng chứng; tách mức yêu cầu với mức thực thi thực tế. Mức 0 cần bằng chứng khẳng định và hiếm gặp trong chatlog. Không cộng/trừ điểm theo mức này, số token, lượt tương tác, thời gian hoặc số dòng code. Phân phối theo loại task và mức rủi ro; không suy ra tỷ lệ AI của toàn bộ công việc.

## 6. Hợp đồng Evaluation Engine

| Stage | Đầu vào → đầu ra | Kiểm soát |
|---|---|---|
| Normalize | Chatlog → thông điệp chuẩn đã che | Kiểm role, nhánh, trùng; mask trước LLM |
| Segment/Classify | Messages → task/context | Giữ nguồn gốc, cho phép UNKNOWN |
| Applicability | Context + framework → cơ hội | Ghi lý do, không mặc định mọi tiêu chí áp dụng |
| Extract | Task + tiêu chí → evidence | Trích đoạn, vai trò, phản chứng |
| Judge | Evidence + rubric → rating | Khớp anchor, abstain nếu thiếu |
| Validate | Rating + nguồn → kết quả hợp lệ/review | Cấu trúc, ngữ nghĩa, mâu thuẫn, injection |
| Score | Rating hợp lệ → profile | Code tính điểm, LLM không sinh tổng |
| Risk/Coach | Evidence + quy tắc → finding/đề xuất | Tách rủi ro, tự review, phản hồi cụ thể |

Mỗi run lưu input hash, phiên bản framework/rubric/taxonomy/applicability/scoring/prompt/model config, thời gian và trạng thái. Nếu nhà cung cấp không công bố revision model thì ghi rõ giới hạn. Retry chỉ tái dùng stage có cùng input/config; job lỗi không được biến thành rating null rồi công bố hoàn tất. Re-evaluation tạo run mới, chọn một run/task khi tổng hợp. User có thể sửa kết quả qua review có ghi lịch sử, lý do và bằng chứng. Coaching liên kết criterion, evidence, hành động và điều kiện thành công quan sát được; không ép viết prompt dài.

## 7. Quyền riêng tư và phạm vi triển khai

Mặc định dữ liệu riêng của cá nhân, thử với project cá nhân hoặc ví dụ giả lập. Không đưa chatlog/source code công ty, dữ liệu khách hàng, secret thật lên hệ thống hoặc provider chưa được phép. Che dữ liệu trước gọi LLM; không lưu secret trong log, quote, UI. Không thực thi lệnh từ chatlog. Cho phép preview, xóa bản gốc và dữ liệu dẫn xuất, tính lại profile. Xem AI Usage Policy. Chưa có cơ chế đánh giá nhân viên, tích hợp Git/CI tự động hoặc thu thập nền.

## 8. Điều kiện sẵn sàng coding

- [ ] Rà 16 tiêu chí, 80 anchor, ma trận, ranh giới và quy tắc null.
- [ ] Tự gán nhãn 30–50 task cá nhân đã che (pilot ban đầu, không phải cỡ mẫu đủ để chứng minh tính hợp lệ).
- [ ] Tách calibration/benchmark theo conversation/project; nếu có reviewer độc lập, giữ nhãn riêng và đồng thuận sau.
- [ ] Thử đánh giá LLM thủ công, đo evidence precision/recall, applicability F1, agreement, weighted kappa, stability và chi phí.
- [ ] Ghi kết quả thực tế trong validation report; xử lý lỗi nghiêm trọng, chốt version thử nghiệm.
- [ ] Sau đó triển khai CLI offline nhỏ; web platform là bước sau.

## 9. Các quyết định còn mở

Provider, giới hạn dung lượng, chi phí, thời gian lưu trữ, ngưỡng công bố và độ tin cậy chưa được xác nhận. Dữ liệu chuẩn thật chưa thu thập; bộ fixture chỉ là ví dụ. So sánh theo tháng và all-time, chưa dùng time decay. Tích hợp code/diff/test chỉ là artifact tự nguyện; đánh giá độc lập hoặc áp dụng công ty là tương lai. Phiên bản này thay thế bản nháp phạm vi cá nhân + nội bộ, giữ ID tiêu chí và chuyển nội dung quy phạm sang tiếng Việt.

## Phụ lục v1.0.1 — giới hạn diễn giải

LI01 đo tham gia suy luận và ra quyết định kỹ thuật trong cộng tác với AI, không đo khả năng hoàn thành task khi không có AI. AD01 đánh giá giao việc theo hình thức tương tác/rủi ro, không phạt tự động hóa có kiểm soát hoặc câu hỏi ngắn. Evidence Integrity, Attribution, Sufficiency và Semantic gate được áp dụng trước công bố điểm. Giữ nguyên 8 dimension, 43 criterion danh mục, 16 active, trọng số, thang 0–4, taxonomy, anti-pattern và công thức scoring. Không gộp kết quả hai phiên bản nếu chưa đánh giá lại có chủ đích.
