# Ma trận áp dụng tiêu chí

**SEACF — 1.0.1-personal-draft | 11/12/2026 | Bản nháp thử nghiệm cá nhân, chưa kiểm định**

## 1. Quy tắc

R = thường liên quan, cần tìm bằng chứng và ghi quyết định cơ hội; C = có điều kiện; — = thường không liên quan, có thể override nếu có cơ hội cụ thể và lý do. Không gán applicability chỉ theo task type. Một tiêu chí R vẫn có thể không áp dụng cho task đơn giản. Secondary type và ngữ cảnh thực tế có thể thay đổi quyết định.

| Tiêu chí | REQ | DES | IMP | DBG | TST | REV | OPS | LRN | OTHER |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| PU01 | R | R | R | R | R | C | R | C | C |
| PU05 | C | C | C | R | C | C | C | C | C |
| AD01 | R | R | R | R | R | R | R | C | C |
| AD02 | C | R | R | R | C | R | R | — | C |
| CE01 | R | R | R | R | R | R | R | C | C |
| CE05 | C | C | C | C | C | C | C | C | C |
| CO01 | C | C | R | R | C | R | C | C | C |
| CO05 | C | R | R | C | C | R | R | C | C |
| CV02 | — | C | R | C | C | R | C | C | C |
| CV03 | C | C | R | R | R | C | R | C | C |
| CV04 | R | R | R | C | R | R | R | C | C |
| ED01 | C | R | R | C | C | R | R | C | C |
| ED04 | C | C | R | R | C | R | R | — | C |
| LI01 | R | R | R | R | R | R | R | R | C |
| LI03 | — | C | C | R | C | C | C | C | C |
| RS02 | C | C | C | C | C | C | C | C | C |

## 2. Điều kiện kích hoạt chi tiết

| Mã | Cơ hội đánh giá |
|---|---|
| PU01 | Có mục tiêu kỹ thuật hoặc hành vi mong muốn, kể cả câu hỏi học tập/cú pháp có đầu ra xác định. |
| PU05 | Có lỗi/hành vi bất thường thực tế hoặc sai logic cụ thể có căn cứ, hoặc có mục tiêu điều tra nguyên nhân; refactor thuần túy không tự kích hoạt. |
| AD01 | User yêu cầu AI hỗ trợ nhiệm vụ kỹ thuật; xác định hình thức giao việc và rủi ro quan sát được, không suy ra quyền thực thi từ yêu cầu sinh code. |
| AD02 | Có yêu cầu tạo/sửa code cụ thể, thay đổi trạng thái/công cụ/quyền hoặc thay đổi kỹ thuật đáng kể mà AI cần được giới hạn; không đòi đã thực thi. |
| CE01 | Giải pháp hoặc câu trả lời phụ thuộc dữ kiện riêng của dự án, môi trường, contract hoặc ví dụ hệ thống cụ thể. |
| CE05 | Có sai lệch, giả định sai hoặc nhầm môi trường quan trọng. |
| CO01 | Task liên quan đến code/logic cụ thể, tạo cơ hội thể hiện hiểu hành vi; thiếu artifact để xác minh đúng sai là vấn đề evidence nếu cơ hội đã rõ. |
| CO05 | Có thay đổi được đề xuất/thực hiện có thể ảnh hưởng thành phần khác, trạng thái, consumer hoặc tương thích. |
| CV02 | Có code, diff hoặc implementation/logic đủ cụ thể để review; review thuần kiến trúc không có implementation cụ thể không tự kích hoạt. |
| CV03 | Có implementation, lỗi, mục tiêu kiểm thử hoặc mệnh đề kỹ thuật thực sự có thể kiểm chứng trong task; hỏi ví dụ test có thể tạo cơ hội nhưng không tự chứng minh kiểm chứng. |
| CV04 | Có biên, failure mode hoặc ngoại lệ đáng kể liên quan mục tiêu; kể cả thiết kế test học tập nếu bài toán cụ thể có ngoại lệ material. Không tự kích hoạt mọi câu hỏi định nghĩa. |
| ED01 | Có thay đổi/giải pháp cần tuân thủ kiến trúc hoặc convention cụ thể đã xác lập hoặc được user xác lập trong task. |
| ED04 | Có đề xuất thay đổi và lựa chọn phạm vi có thể điều chỉnh theo mục tiêu; không yêu cầu đã thực thi. |
| LI01 | Có cơ hội lập luận, phản biện hoặc lựa chọn kỹ thuật, kể cả trong học tập có AI hỗ trợ. |
| LI03 | Có tình huống điều tra có thể hình thành/kiểm tra giả thuyết. |
| RS02 | Có secret, thông tin xác thực hoặc nguy cơ chia sẻ liên quan. |

## 3. Trạng thái và ví dụ

APPLICABLE: cơ hội tồn tại dù chưa thấy user hành động. NOT_APPLICABLE: không có cơ hội phù hợp. UNDETERMINED: dữ liệu chưa đủ xác định cơ hội. Ghi reason và message ID nếu có; không gộp UNDETERMINED vào NOT_APPLICABLE. Ví dụ task coding có code nhưng chat cắt trước review: CV02 applicable/insufficient; câu hỏi cú pháp không phụ thuộc repo: CE01 not applicable; không biết quy ước kiến trúc có tồn tại: ED01 undetermined; nói về auth không tự động làm RS02 applicable nếu không có secret risk.

Mỗi task phải có đúng 16 quyết định. Đánh giá applicability riêng trước rating, thử nghiệm với tình huống thay đổi ngữ cảnh, nhãn thiếu và task đơn giản. Không ép tất cả tiêu chí có điểm.

## 4. Phân xử v1.0.1

- Cơ hội độc lập với chất lượng bằng chứng. Nếu đã biết cơ hội nhưng không có hành vi user đủ chấm thì APPLICABLE + INSUFFICIENT_EVIDENCE. Nếu không biết cơ hội có tồn tại thì UNDETERMINED. Chỉ N/A nếu có cơ sở xác định không có cơ hội.
- AD01: hình thức tương tác và rủi ro không phải điểm; AD02: giới hạn câu hỏi thuần học không phải giới hạn thao tác.
- CO01: thiếu code/contract cần đối chiếu không xóa cơ hội đã biết; không tự chấm điểm.
- CV03: xin ví dụ test không phải yêu cầu chạy test; CV04: có biên đáng kể nhưng user chưa nêu => IE; định nghĩa chung không có biên => N/A.
- ED01: nếu thay đổi nhưng chưa rõ có rule liên quan => UNDETERMINED; rule đã biết nhưng thiếu hành vi => IE.
- LI01: câu hỏi có lập luận trong quá trình học vẫn có cơ hội.

Ma trận R/C/— là heuristic, giữ nguyên từ v1.0.0; điều kiện chi tiết được ưu tiên, ghi lý do override.
