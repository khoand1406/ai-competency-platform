# SEACF — Báo cáo phân đoạn dữ liệu cá nhân (bản nháp)

## Kết quả
- File xác nhận: 55/55 APPROVE, personal_scope_confirmed=TRUE, ID nguồn khớp danh mục gốc.
- 45 hội thoại đã chuẩn hóa từ đợt trước; 10 hội thoại cách ly ban đầu chỉ có metadata.
- Kiểm tra lại theo mẫu token OAuth/JWT, private key, literal password/secret, connection string và bản ghi bên thứ ba: cách ly thêm 7 hội thoại. Đây là cảnh báo, có thể có false positive; không xác nhận vi phạm.
- 38 hội thoại đủ điều kiện phân đoạn sơ bộ, 82 Task Episode đề xuất, 808 message thuộc episode. Không chép nội dung message vào gói này.
- Chọn 24 calibration, 16 benchmark đề xuất; 42 task dự phòng. Phân theo project_group, không để một conversation hoặc group xuất hiện cả hai tập. Không bảo đảm loại bỏ toàn bộ tương đồng ngữ nghĩa giữa các project khác nhau. Chưa freeze benchmark.

## Phương pháp và hạn chế
Phân đoạn thủ công theo lượt user hiển thị và sự thay đổi mục tiêu/đầu ra, không phải kết quả chạy LLM độc lập hay reviewer thứ hai. Ranh giới và taxonomy đều cần rà soát lại trên nội dung đầy đủ user/assistant; một số task gồm nhiều mục tiêu con liên quan. Các lượt trước được tham chiếu làm context, không tính lại thành message của task; khi triển khai chỉ nạp phần context cần thiết. Các lượt assistant đứng trước user đầu tiên được giữ làm context, không tính thành episode. Complexity, risk và completion được để UNKNOWN cho tới khi annotation. Dữ liệu thiếu attachment/tool log không được suy ra là đầy đủ. Nhãn project_group lấy từ danh mục gốc, chưa kiểm định lại các dự án liên quan.

Việc APPROVE xác nhận phạm vi sử dụng, không tự động xác nhận dữ liệu đã sạch. Tất cả task đều còn cần kiểm tra bảo mật nội dung thực tế. Tập đề xuất không có task TST chuyên biệt; hội thoại Integration vs System Testing là LRN vì hỏi khái niệm. Cần bổ sung test thực nghiệm từ dữ liệu được làm sạch, ưu tiên hội thoại PC-0583 sau khi kiểm tra. Không dùng điểm hay nhãn chưa có để đo năng lực.

## Cách dùng
1. Mở confirmed_inventory.csv, xử lý các HOLD_PRIVACY tại máy cá nhân; thay giá trị nhạy cảm bằng placeholder, ghi provenance masking. Nếu token từng chia sẻ còn hiệu lực, thu hồi/đổi token.
2. Mở task_review.csv; đối chiếu message theo conversation_id và sequence với normalized_candidates.jsonl từ gói staging cũ. Không gửi nội dung chưa rà soát cho provider khác. Xác nhận hoặc sửa boundary/taxonomy và ghi privacy_review.
3. Sau khi kiểm tra, tạo bản sanitized được phép dùng, giữ mapping ID và tính hash mới. Chỉ khi đó tạo canonical personal_tasks.jsonl chứa message text đã che.
4. Gán nhãn độc lập theo ANNOTATION_GUIDELINE.md của SEACF, đủ 16 tiêu chí mỗi task; chỉ xem AI rating sau khi lưu human rating. Không tự điền điểm vào template.
5. Freeze benchmark sau khi sửa ranh giới, rà trùng lặp theo task/project và chốt nhãn; chỉ dùng calibration để tune. Gán nhãn cá nhân không phải Gold Dataset độc lập.

## File
- confirmed_inventory.csv: 55 bản xác nhận và trạng thái xử lý cập nhật.
- task_review.csv: ranh giới đề xuất và cột review.
- task_episode_manifest.jsonl: toàn bộ episode, tham chiếu message IDs và context IDs, không chứa text.
- calibration_manifest.jsonl / benchmark_manifest.jsonl: danh sách đề xuất 24/16, không chứa text hoặc rating.
- summary.json: thống kê và hash của nguồn staging.

## Kiểm tra tự động
Kiểm ID duy nhất, đối chiếu nguồn, ranh giới liên tục và không trùng message trong episode, đủ 24/16 task, không giao project group giữa hai tập. Không có đánh giá năng lực hoặc kiểm định rubric trong đợt này.
