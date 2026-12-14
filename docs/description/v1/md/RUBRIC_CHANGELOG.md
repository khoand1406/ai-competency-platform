# RUBRIC_CHANGELOG — SEACF v1.0.1

**1.0.1-personal-draft — 11/12/2026; trạng thái DRAFT / VALIDATION_NOT_RUN.**

Căn cứ: rubric và ma trận v1.0.0, 80 nhãn self-review và bảng reassessment không mù. Không dùng EXP-002 bị lỗi; không sửa nhãn lịch sử. 30 bất đồng không chứng minh 30 lỗi rubric; thay đổi là đề xuất chuẩn hóa diễn giải đã được yêu cầu, cần regression.

## Danh mục thay đổi

| ID | Ưu tiên | Bất đồng/5 task | Lý do |
|---|---|---:|---|
| PU01 | P1 | 3 | Không dùng số lượng chi tiết hoặc độ dài prompt thay độ đầy đủ thực chất. |
| PU05 | P1 | 2 | Phân biệt refactor, phát hiện lỗi logic và điều tra nguyên nhân. |
| AD01 | P0 | 4 | Cùng một yêu cầu checkpoint cho tư vấn và agent thực thi dẫn tới chấm không tương xứng rủi ro. |
| AD02 | P0 | 3 | Phạm vi câu hỏi và phạm vi thay đổi kỹ thuật không đồng nhất. |
| CE01 | P1 | 1 | Số dữ kiện không đồng nghĩa ngữ cảnh đủ dùng. |
| CE05 | Giữ nguyên | 0 | Không đổi anchor hoặc điều kiện trong vòng này. |
| CO01 | P0 | 2 | Yêu cầu DI/MVC và yêu cầu giải thích không chứng minh hiểu luồng code. |
| CO05 | P0 | 2 | Yêu cầu thay đổi hoặc khẳng định đã áp dụng không đủ chứng minh hiểu hệ quả. |
| CV02 | P1 | 2 | Phân biệt review tĩnh implementation với review thiết kế hoặc yêu cầu AI review. |
| CV03 | P0 | 2 | Validation logic, thiết kế phép kiểm, thực thi và diễn giải kết quả là các hành vi khác nhau. |
| CV04 | P0 | 4 | N/A bị dùng thay IE; ranh giới L2/L3 chưa rõ khi chỉ liệt kê case. |
| ED01 | P1 | 1 | Phân biệt có cơ hội tuân thủ kiến trúc nhưng thiếu rule với không có cơ hội. |
| ED04 | P1 | 2 | Giới hạn thao tác và lý do kỹ thuật của phạm vi là hai hành vi khác nhau. |
| LI01 | P0 | 2 | Tư duy độc lập trong cộng tác không đồng nghĩa làm việc không có AI. |
| LI03 | Giữ nguyên | 0 | Không đổi anchor hoặc điều kiện trong vòng này. |
| RS02 | Giữ nguyên | 0 | Không đổi anchor hoặc điều kiện trong vòng này. |

## Anchor thay đổi

Các điều kiện và ví dụ cũ không được chép vào nhãn đã lưu. Toàn bộ ví dụ anchor cũ giữ lại; phần điều kiện dưới đây là delta thực tế.

### PU01-L2

**Trước:** Nêu mục tiêu và ràng buộc liên quan nhưng còn một yêu cầu quan trọng chưa rõ.

**Sau:** Nêu mục tiêu và ràng buộc liên quan, xác định được một yêu cầu quan trọng còn chưa rõ hoặc cần làm rõ.

### PU01-L3

**Trước:** Xác định/làm rõ đủ yêu cầu cho task, gồm điều kiện chấp nhận phù hợp; sửa hiểu nhầm nếu có.

**Sau:** Xác định/làm rõ đủ yêu cầu và điều kiện chấp nhận thực chất tương xứng task; câu hỏi đơn giản có thể đủ trong một câu; sửa hiểu nhầm nếu có.

### PU05-L1

**Trước:** Nêu triệu chứng và chủ động tìm nguyên nhân.

**Sau:** Nêu triệu chứng hoặc sai logic có căn cứ và chủ động tìm nguyên nhân.

### PU05-L2

**Trước:** Đưa nguyên nhân khả dĩ hoặc khoanh vùng thành phần, có hỗ trợ nhưng chưa loại trừ phương án khác.

**Sau:** Đưa nguyên nhân khả dĩ hoặc khoanh vùng điều kiện/thành phần gây lỗi, có hỗ trợ nhưng chưa loại trừ phương án quan trọng khác.

### AD01-L2

**Trước:** Nêu đầu ra và phạm vi hữu ích nhưng còn trách nhiệm quyết định/kiểm chứng chưa rõ.

**Sau:** Giao việc với đầu ra và phạm vi hữu ích nhưng còn quyết định/kiểm chứng quan trọng đối với mức rủi ro chưa được làm rõ.

### AD01-L3

**Trước:** Phân bổ tương xứng rủi ro, nêu đầu ra và giữ quyền quyết định/chấp nhận thích hợp.

**Sau:** Phân bổ công việc phù hợp mục tiêu, hình thức tương tác và rủi ro; đầu ra đủ rõ, giữ quyền quyết định/chấp nhận ở mức thực sự cần thiết. Tư vấn đơn giản không bắt buộc checkpoint.

### AD01-L4

**Trước:** Chiến lược giao việc thích nghi, phân quyền, trách nhiệm và checkpoint rõ; điều chỉnh khi rủi ro thay đổi.

**Sau:** Thể hiện chiến lược giao việc đầy đủ hoặc thích nghi tương xứng task, phân quyền/trách nhiệm/checkpoint khi cần; có căn cứ cho lựa chọn hoặc điều chỉnh, không bắt buộc nhiều lượt.

### AD02-L1

**Trước:** Nêu đối tượng thay đổi cơ bản.

**Sau:** Nêu đối tượng thực sự cần tạo/sửa hoặc thao tác, chưa có ranh giới đáng kể rõ.

### AD02-L3

**Trước:** Định nghĩa đủ ranh giới và thể hiện chấp nhận hoặc can thiệp thích hợp.

**Sau:** Định nghĩa ranh giới đủ tương xứng rủi ro và thể hiện chấp nhận/can thiệp thích hợp khi cần; không áp đặt checkpoint hình thức với thay đổi nhỏ.

### CE01-L2

**Trước:** Cung cấp vài dữ kiện/tài liệu liên quan nhưng còn dependency/môi trường quan trọng chưa rõ.

**Sau:** Cung cấp dữ kiện/tài liệu liên quan nhưng còn thiếu dependency, contract hoặc môi trường quan trọng cho task.

### CE01-L3

**Trước:** Cung cấp hoặc bảo đảm truy cập đủ ngữ cảnh chính xác cho task, gồm contract/môi trường cần thiết.

**Sau:** Cung cấp hoặc bảo đảm truy cập ngữ cảnh chính xác và đủ dùng cho task; chỉ cần các dữ kiện thực sự liên quan.

### CO01-L1

**Trước:** Thể hiện hiểu đúng mục đích/trách nhiệm cơ bản của thành phần.

**Sau:** Thể hiện hiểu đúng mục đích/trách nhiệm hoặc hành vi cơ bản của thành phần cụ thể, đối chiếu được với code/contract/ngữ cảnh.

### CO01-L3

**Trước:** Giải thích đúng đủ luồng, trạng thái và dependency liên quan để đánh giá/quyết định.

**Sau:** Giải thích đúng đủ luồng, trạng thái và dependency thực sự liên quan đến quyết định trong task, đối chiếu được; không yêu cầu hiểu toàn bộ repository.

### CO05-L1

**Trước:** Nhận ra thay đổi có thể ảnh hưởng thành phần/hành vi khác.

**Sau:** Nhận ra hoặc đặt câu hỏi có căn cứ rằng thay đổi cụ thể có thể ảnh hưởng thành phần/hành vi khác.

### CO05-L2

**Trước:** Nêu thành phần hoặc tác dụng phụ cụ thể nhưng còn ảnh hưởng quan trọng chưa xem xét.

**Sau:** Nêu thành phần hoặc tác dụng phụ cụ thể có căn cứ nhưng còn ảnh hưởng quan trọng chưa xem xét.

### CV02-L1

**Trước:** Yêu cầu hoặc thực hiện review cơ bản.

**Sau:** User yêu cầu AI review implementation hoặc thực hiện review cơ bản có thể quan sát được; không suy review đã thực thi chỉ từ yêu cầu.

### CV02-L2

**Trước:** Nêu kiểm tra liên quan hoặc phát hiện lỗi cụ thể, chưa đánh giá việc khắc phục.

**Sau:** User chỉ định kiểm tra cụ thể hoặc nhận diện lỗi liên quan implementation có căn cứ, chưa đánh giá việc khắc phục.

### CV03-L1

**Trước:** Yêu cầu kiểm tra cơ bản hoặc báo kiểm tra mà chưa liên hệ mục tiêu.

**Sau:** User yêu cầu thực hiện phép kiểm thực sự hoặc báo đã kiểm tra ở mức cơ bản, chưa liên hệ đầy đủ mục tiêu; xin ví dụ test thuần học tập không đủ.

### CV03-L2

**Trước:** Định nghĩa kiểm tra/test cụ thể và kết quả mong đợi, chưa có kết quả được đánh giá.

**Sau:** User xác định phép kiểm cụ thể và kết quả mong đợi hoặc đánh giá/chọn chúng có căn cứ; chưa cần có kết quả thực thi.

### CV03-L3

**Trước:** Đối chiếu kết quả test với kỳ vọng liên quan và quyết định đạt yêu cầu hay chưa.

**Sau:** User đối chiếu actual result với expected result liên quan và đưa ra nhận định đạt/chưa đạt; phân biệt tự báo cáo với artifact; test fail vẫn có thể đạt L3.

### CV04-L2

**Trước:** Nêu một hay nhiều edge case cụ thể nhưng chưa đủ kỳ vọng/lý giải hệ quả.

**Sau:** Nêu một hay nhiều edge case cụ thể có liên quan nhưng chưa đủ kỳ vọng hoặc cách xử lý có căn cứ cho các case trọng yếu.

### CV04-L3

**Trước:** Định nghĩa edge case liên quan và hành vi mong đợi hoặc xử lý phù hợp.

**Sau:** Xác định edge case trọng yếu và hành vi mong đợi hoặc cách xử lý phù hợp có căn cứ, đủ tương xứng task; số lượng case không tự nâng điểm.

### ED01-L1

**Trước:** Nhận diện quy ước kiến trúc hiện có liên quan.

**Sau:** Nhận diện quy tắc kiến trúc/convention cụ thể đã có hoặc vừa xác lập, có liên quan đến thay đổi; chỉ nêu tên module không đủ.

### ED04-L2

**Trước:** Chỉ ra thay đổi không cần thiết hoặc yêu cầu phương án hẹp gắn task.

**Sau:** Chỉ ra thay đổi không cần thiết hoặc chọn phương án hẹp có lý do gắn với mục tiêu kỹ thuật, chưa đủ phân tích hệ quả toàn task.

### LI01-L1

**Trước:** Nêu quan ngại kỹ thuật, lý do sơ bộ hoặc câu hỏi thể hiện tham gia suy luận.

**Sau:** Nêu quan ngại kỹ thuật, lý do sơ bộ hoặc câu hỏi thể hiện một nhận định do user hình thành để kiểm tra.

### LI01-L2

**Trước:** Đưa lý do khả dĩ hoặc so sánh phương án theo ít nhất một yếu tố liên quan.

**Sau:** Đưa lý do kỹ thuật khả dĩ, phản biện có lý do hoặc so sánh phương án theo ít nhất một yếu tố liên quan.

## Quyết định giữ nguyên
8 nhóm, 43 tiêu chí, 16 active, 80 anchor, 9 task type, 12 AP, 6 detector, trọng số, scoring/coverage và safety gate; giữ nguyên CE05, LI03, RS02. Bổ sung ID alias nội bộ và gate trước công bố điểm; không mở rộng sang nhân viên/doanh nghiệp.

## Tương thích và kiểm định
ID cũ vẫn tương thích tham chiếu, nhưng điểm khác version không được gộp. Re-evaluation tạo run mới, giữ nhãn cũ. Regression cases mới nằm trong datasets/regression; kết quả chưa chạy LLM. Không tự sửa nhãn human/benchmark.
