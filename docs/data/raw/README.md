# SEACF — Thu thập chatlog cá nhân

Phiên bản: 1.0.0-personal-draft · 08/12/2026

## Trạng thái

- 24 chủ đề ứng viên cần xác nhận phạm vi cá nhân và truy xuất bản gốc.
- 5 nhóm chủ đề công việc bị loại khỏi pilot; chỉ ghi nhãn khái quát để tránh nhập nhầm.
- 0 chatlog gốc được xác minh, 0 task được gán nhãn. Không có dữ liệu giả được đưa vào tập real.
- Ngày và tên chủ đề trong inventory là gợi ý tìm kiếm, không phải metadata nguồn đã xác minh. Một hội thoại có thể chứa nhiều chủ đề và một chủ đề có thể trùng với chủ đề khác. Không đếm ứng viên như task đã thu thập.

## Tệp

- `candidate_inventory.csv`: danh mục ứng viên, trạng thái, gợi ý tìm lại chat; các cột ID nguồn để trống cho đến khi có bản gốc.
- `sampling_plan.csv`: kế hoạch mục tiêu 40 task episode thực, không phải số liệu đã thu thập.
- `submission_template.json`: mẫu nhập một hội thoại đã che dữ liệu; mẫu trống, không phải fixture thật.

## Quy trình thu thập

1. Tìm các chủ đề trong lịch sử chat hoặc export dữ liệu ChatGPT trên máy cá nhân (Settings → Data controls → Export data; xem https://help.openai.com/en/articles/7260999-exporting-your-chatgpt-history-and-data). Không upload toàn bộ export.
2. Xác nhận chỉ dùng project cá nhân/toy project và bài học không chứa dữ liệu nội bộ hay dữ liệu bên thứ ba không được phép. Chủ đề không rõ nguồn gốc giữ PENDING; không dùng chat công ty trong pilot.
3. Chọn một nhánh thực tế; giữ nguyên thứ tự và văn bản cả user/assistant. Nếu thiếu đoạn, ghi thiếu, không dựng lại. Tool messages và attachments có liên quan chỉ giữ khi có quyền và đã che; ghi rõ nếu không có nội dung artifact.
4. Rà soát và che dữ liệu trên máy trước khi upload: secret, thông tin cá nhân, địa chỉ nội bộ, tên tài khoản, path nhạy cảm. Không ghi secret trong log hoặc ghi chú. Redaction của hệ thống không được tính là hành vi bảo mật của người dùng.
5. Điền mẫu JSON hoặc lưu đoạn chat rõ role, ID nếu có và thứ tự. Giữ timestamp gốc nếu có; không dùng ngày thu thập thay ngày chat. Ghi conversation ID gốc hoặc ID local ổn định; ghi provenance tương ứng. Chỉ giữ phần cần thiết.
6. Phân đoạn task theo TASK_TAXONOMY.md, xác định goal và completeness. Loại duplicate, giữ chung nhóm conversation/branch/project khi chia tập để tránh rò rỉ dữ liệu giữa calibration và benchmark.
7. Tự gán nhãn trước khi cho LLM chấm theo ANNOTATION_GUIDELINE.md. Không gọi self-label là gold độc lập.

## Kế hoạch lấy mẫu

Mục tiêu 40 task đủ đa dạng, có thể điều chỉnh theo dữ liệu thực tế. Lấy cả nhiệm vụ ngắn, nhiệm vụ dang dở, AI-led/agentic và AI consultation; không chọn dựa trên điểm hoặc số lần prompt. Không cố ép đạt quota nếu thiếu chat thật. Tập đầu tiên nên 5–10 task để kiểm tra quy trình.

Chia dự kiến 24 calibration / 16 held-out benchmark, theo nhóm conversation/project hoặc cụm liên quan; tỷ lệ thực tế có thể thay đổi để tránh leakage. Không chia ngẫu nhiên các đoạn gần giống từ cùng một task hoặc các nhánh sang hai tập. Nếu chưa đủ project độc lập, ghi hạn chế và giữ benchmark ở mức exploratory. Không tune prompt trên held-out. Synthetic fixtures của bộ tài liệu trước vẫn lưu riêng.

## Điều kiện chuyển sang annotation

- Phạm vi cá nhân đã xác nhận; bản chat được người sở hữu cho phép sử dụng và rà soát dữ liệu nhạy cảm.
- Có nội dung nguồn, vai trò và thứ tự; nếu thiếu thì đánh dấu PARTIAL/UNKNOWN.
- ID nguồn/local truy vết được; không lấy tóm tắt làm evidence nguyên văn.
- Không trùng lặp, không tự suy luận hoàn thành công việc, không gán điểm khi chưa có rubric/evidence.

Đây là bộ hồ sơ thu thập, không phải dataset chatlog thật hay báo cáo kiểm định.
