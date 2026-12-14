# SEACF — Báo cáo đối chiếu pilot v1
Trạng thái: CALIBRATION_ONLY — chưa kiểm định độc lập, chưa freeze.
Nguồn: manual_assessment_completed.xlsx và llm_assessment.xlsx, sheet ket_qua; rubric và applicability matrix 1.0.0-personal-draft. Ghép task_id + criterion_id (loại dấu gạch nối khỏi mã tiêu chí). Không sửa nhãn nguồn.

## Kết quả
- 80 cặp, 59/80 giống hoàn toàn; 69/80 giống trạng thái; 11 bất đồng trạng thái và 10 bất đồng điểm.
- 43 cặp cùng có điểm: exact 33/43 = 76,74%; within-one 41/43 = 95,35%; MAE 12/43 = 0,279; quadratic weighted kappa 0,604. LLM cao hơn 7 cặp, thấp hơn 3 cặp.
- F1 applicability nhị phân (ASSESSED/IE vs N/A): 0,929. Không có nhãn UNDETERMINED riêng nên chưa đo được applicability ba nhãn theo đặc tả. F1 ba trạng thái rating: 0,731 (ASSESSED 0,887; IE 0,400; N/A 0,906).
- Mục tiêu exact ≥70%, within-one ≥95%, kappa ≥0,70: hai metric đầu đạt ngưỡng số học, kappa chưa đạt. Không kết luận đã pass validation.
- LLM có rationale 80/80; human thiếu rationale ở 7/50 dòng có điểm. Không có quote và message ID có cấu trúc riêng; chưa đo evidence validity/precision, risk metrics, test-retest. Không có mức 0 hoặc 4 ở cả hai nguồn.
- Hai task Tailwind/Event Loop giống 32/32 nhãn; rationale rất gần nhau, cần kiểm tra prompt, input, lịch sử và nguồn bản manual. Chưa chứng minh leakage.
- Sensitivity check loại hai task trên: 27/48 giống hoàn toàn (56,25%), 37/48 cùng trạng thái; 21 cặp cùng có điểm, exact 11/21 (52,38%), within-one 19/21 (90,48%), MAE 12/21 = 0,571, kappa 0,263. Đây không phải benchmark thay thế.

## Theo task
| Task | Trùng hoàn toàn | Cùng có điểm | Trùng điểm trên cặp có điểm |
|---|---:|---:|---:|
| PC-0028-T01 | 14/16 | 4 | 4 |
| PC-0163-T01 | 6/16 | 7 | 2 |
| PC-0168-T01 | 7/16 | 10 | 5 |
| PC-0201-T01 | 16/16 | 12 | 12 |
| PC-0320-T01 | 16/16 | 10 | 10 |
## Ma trận trạng thái (hàng Human, cột LLM)
| | ASSESSED | IE | N/A |
|---|---:|---:|---:|
| ASSESSED | 43 | 5 | 2 |
| IE | 1 | 2 | 0 |
| N/A | 3 | 0 | 24 |

## Hướng xử lý
1. Giữ nguyên 2 file nguồn; rà 21 bất đồng trong CSV đi kèm. Ưu tiên CV03 (3), CO05, LI01, AD02, CO01 và PU05. Các ghi chú chỉ là đề xuất review, không phải nhãn chuẩn.
2. Phân biệt thiết kế test với kiểm chứng; phân biệt review và thay đổi với hiểu code/impact; tách applicability khỏi rating status. Không thay trọng số.
3. Chạy độc lập từng task với cùng rubric/prompt/model/config, không cung cấp baseline hay nhận xét trước, ưu tiên API stateless hoặc phiên mới không có memory/project context; 3 lần/task. Lưu hash input, prompt/version, output, model và timestamps.
4. Chấm lại bằng chứng: ID, quote nguyên văn, attribution, semantic support; đo cả risk detection. Bổ sung synthetic mức 0/4 và ca không đủ bằng chứng. Reviewer độc lập nếu có.
5. Cho phép thiết kế và coding CLI PoC thử nghiệm song song; chưa công bố competency profile đã kiểm định. Sau hiệu chỉnh chỉ kiểm định trên held-out 16 task chưa dùng tune (cần bổ sung độ phủ loại task và review bảo mật).
6. Không sử dụng kết quả như KPI hay năng lực thực tế; 5 task của một người và một lần chạy không đủ để khái quát.
