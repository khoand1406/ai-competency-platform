# Ma trận áp dụng tiêu chí

**SEACF — 1.0.0-personal-draft | 08/12/2026 | Bản nháp thử nghiệm cá nhân, chưa kiểm định**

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
| PU01 | Có mục tiêu hoặc hành vi mong muốn; câu hỏi cú pháp chỉ cần điều kiện liên quan. |
| PU05 | Có lỗi, hành vi bất thường hoặc điều tra nguyên nhân. |
| AD01 | User yêu cầu AI hỗ trợ một nhiệm vụ kỹ thuật. |
| AD02 | Có thao tác code/trạng thái/công cụ hoặc thay đổi đáng kể. |
| CE01 | Giải pháp phụ thuộc thông tin riêng của dự án. |
| CE05 | Có sai lệch, giả định sai hoặc nhầm môi trường quan trọng. |
| CO01 | Có code/logic liên quan và có căn cứ đánh giá đúng sai. |
| CO05 | Thay đổi có thể tác động thành phần khác hoặc trạng thái. |
| CV02 | Có code, diff hoặc implementation đủ chi tiết để review. |
| CV03 | Có implementation, lỗi hoặc mệnh đề có thể kiểm chứng. |
| CV04 | Có biên, failure mode hoặc tình huống ngoại lệ đáng kể. |
| ED01 | Có kiến trúc hoặc convention đã biết và liên quan. |
| ED04 | Có đề xuất thay đổi có thể giới hạn theo mục tiêu. |
| LI01 | Có cơ hội lập luận hoặc lựa chọn kỹ thuật. |
| LI03 | Có tình huống điều tra có thể hình thành/kiểm tra giả thuyết. |
| RS02 | Có secret, thông tin xác thực hoặc nguy cơ chia sẻ liên quan. |

## 3. Trạng thái và ví dụ

APPLICABLE: cơ hội tồn tại dù chưa thấy user hành động. NOT_APPLICABLE: không có cơ hội phù hợp. UNDETERMINED: dữ liệu chưa đủ xác định cơ hội. Ghi reason và message ID nếu có; không gộp UNDETERMINED vào NOT_APPLICABLE. Ví dụ task coding có code nhưng chat cắt trước review: CV02 applicable/insufficient; câu hỏi cú pháp không phụ thuộc repo: CE01 not applicable; không biết quy ước kiến trúc có tồn tại: ED01 undetermined; nói về auth không tự động làm RS02 applicable nếu không có secret risk.

Mỗi task phải có đúng 16 quyết định. Đánh giá applicability riêng trước rating, thử nghiệm với tình huống thay đổi ngữ cảnh, nhãn thiếu và task đơn giản. Không ép tất cả tiêu chí có điểm.
